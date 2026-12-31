#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
function description: 父母微信定时提醒脚本（支持每日 / 每月含月底兜底 / 每周 / 固定间隔 / 单次定时，
                      基于 30 分钟时间桶防漏防重，支持 PushPlus 好友消息分别推送与手动模拟调试）
author: TangKan
IDE: PyCharm Community Edition 2026.1.1
version: V1.0
Target Python: 3.12
"""

import argparse
import calendar
import json
import os
import traceback
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

import requests

CONFIG_FILE = "reminders.json"
LOCAL_TEST_FILE = "local_test.json"
BJ_TZ = timezone(timedelta(hours=8))


def load_secrets() -> dict[str, str]:
    """优先读取 GitHub Actions 注入的 ALL_SECRETS，本地调试时兼容 local_test.json"""
    secrets: dict[str, str] = {}

    if os.path.exists(LOCAL_TEST_FILE):
        try:
            with open(LOCAL_TEST_FILE, "r", encoding="utf-8") as f:
                local_data = json.load(f)
            if isinstance(local_data, dict):
                secrets.update({str(k): str(v) for k, v in local_data.items() if v is not None})
        except Exception as e:
            print(f"[警告] 读取本地 {LOCAL_TEST_FILE} 失败: {e}")

    raw_all = os.environ.get("ALL_SECRETS", "").strip()
    if raw_all:
        try:
            env_data = json.loads(raw_all)
            if isinstance(env_data, dict):
                secrets.update({str(k): str(v) for k, v in env_data.items() if v is not None})
        except json.JSONDecodeError as e:
            print(f"[警告] 解析 ALL_SECRETS 失败: {e}")

    return secrets


ALL_SECRETS = load_secrets()


def get_secret(key: str) -> str:
    return (ALL_SECRETS.get(key, "") or os.environ.get(key, "")).strip()


def parse_bool(val: str | bool | None) -> bool:
    if isinstance(val, bool):
        return val
    return str(val or "").strip().lower() in ("1", "true", "yes", "y", "on")


def get_target_datetime(mock_str: str) -> datetime:
    """获取当前北京时间；若传入 mock_datetime 则解析模拟时间"""
    mock_str = (mock_str or "").strip()
    if not mock_str:
        return datetime.now(tz=BJ_TZ)

    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(mock_str, fmt).replace(tzinfo=BJ_TZ)
        except ValueError:
            continue
    raise ValueError(f"mock_datetime 格式错误：`{mock_str}`，请使用 `YYYY-MM-DD HH:MM`（如 2026-02-28 09:00）")


def get_half_hour_bucket(hour: int, minute: int) -> tuple[int, int]:
    """将时间归入 30 分钟时间桶：(H, 0) 表示 H:00~H:29，(H, 30) 表示 H:30~H:59"""
    return hour, (0 if minute < 30 else 30)


def parse_hhmm(time_str: str) -> tuple[int, int]:
    parts = str(time_str or "").strip().split(":")
    if len(parts) != 2 or not parts[0].isdigit() or not parts[1].isdigit():
        raise ValueError(f"时间格式错误：`{time_str}`，应为 HH:MM")
    h, m = int(parts[0]), int(parts[1])
    if not (0 <= h <= 23 and 0 <= m <= 59):
        raise ValueError(f"时间超出范围：`{time_str}`")
    return h, m


def is_date_matched(schedule: dict, today: date) -> bool:
    """判断提醒规则在指定日期是否到期"""
    if not isinstance(schedule, dict):
        return False

    stype = str(schedule.get("type") or "").strip().lower()

    if stype == "daily":
        return True

    if stype == "monthly":
        raw_days = schedule.get("days") or []
        fallback_month_end = bool(schedule.get("fallback_month_end", True))
        last_day = calendar.monthrange(today.year, today.month)[1]
        effective_days: set[int] = set()

        for d in raw_days:
            if not isinstance(d, int):
                continue
            if d == -1:
                effective_days.add(last_day)
            elif 1 <= d <= last_day:
                effective_days.add(d)
            elif d > last_day and fallback_month_end:
                # 例如 2 月没有 30 号时，自动回退到 2 月最后一天（28 或 29 号）
                effective_days.add(last_day)
        return today.day in effective_days

    if stype == "weekly":
        # 1=周一 ... 7=周日
        weekdays = schedule.get("weekdays") or []
        return today.isoweekday() in weekdays

    if stype == "interval":
        start_str = str(schedule.get("start_date") or "").strip()
        every_days = schedule.get("every_days")
        if not start_str or not isinstance(every_days, int) or every_days <= 0:
            return False
        start_date = datetime.strptime(start_str, "%Y-%m-%d").date()
        delta = (today - start_date).days
        return delta >= 0 and (delta % every_days == 0)

    if stype == "once":
        target_str = str(schedule.get("date") or "").strip()
        if not target_str:
            return False
        return today == datetime.strptime(target_str, "%Y-%m-%d").date()

    print(f"[警告] 未知的周期类型：{stype}")
    return False


def send_pushplus(title: str, content: str, to_token: str = "", recipient_label: str = "本人"):
    """
    通过 PushPlus 发送微信通知：
    - to_token 非空时：走「好友消息」一对一推送到指定好友微信
    - to_token 为空时：默认推送到 Token 持有者本人微信
    """
    pushplus_token = get_secret("PUSHPLUS_TOKEN")
    if not pushplus_token:
        raise RuntimeError("未在 GitHub Secrets 中配置 PUSHPLUS_TOKEN")

    payload = {
        "token": pushplus_token,
        "title": title,
        "content": content,
        "template": "markdown",
    }
    if to_token:
        payload["to"] = to_token

    resp = requests.post("https://www.pushplus.plus/send", json=payload, timeout=15)
    res_json = resp.json()
    if resp.status_code == 200 and res_json.get("code") == 200:
        print(f"[推送成功-PushPlus] 目标={recipient_label} | 标题={title}")
        return

    raise RuntimeError(
        f"PushPlus 推送失败（目标={recipient_label}, HTTP {resp.status_code}, "
        f"code={res_json.get('code')}, msg={res_json.get('msg')}）"
    )


def send_owner_alert(title: str, content: str):
    """脚本运行或推送异常时，仅通知你自己排查，绝不打扰父母"""
    try:
        send_pushplus(title, content, to_token="", recipient_label="本人(告警)")
        return
    except Exception as e:
        print(f"[告警降级] PushPlus 本人告警失败：{e}")

    serverchan_key = get_secret("SERVERCHAN_KEY")
    if serverchan_key:
        try:
            url = f"https://sctapi.ftqq.com/{serverchan_key}.send"
            resp = requests.post(url, data={"title": title, "desp": content}, timeout=15)
            resp.raise_for_status()
            print(f"[告警成功-方糖备用] {title}")
        except Exception as e:
            print(f"[告警失败] 方糖备用通道也失败：{e}")


def format_recipient_message(items: list[dict], now_dt: datetime) -> tuple[str, str]:
    """生成适老化、清晰易读的微信推送标题与 Markdown 正文"""
    time_label = now_dt.strftime("%Y年%m月%d日 %H:%M")

    if len(items) == 1:
        item = items[0]
        title = item.get("title") or f"⏰ {item.get('name', '贴心提醒')}"
        body = (
            f"### {title}\n\n"
            f"{item.get('content', '')}\n\n"
            f"---\n"
            f"提醒时间：{time_label}"
        )
        return title, body

    title = f"⏰ 您有 {len(items)} 条重要提醒"
    sections = []
    for idx, item in enumerate(items, start=1):
        sub_title = item.get("title") or item.get("name") or f"提醒 {idx}"
        sections.append(f"### {idx}. {sub_title}\n\n{item.get('content', '')}")

    body = "\n\n---\n\n".join(sections) + f"\n\n---\n提醒时间：{time_label}"
    return title, body


def run_reminders(mock_datetime: str = "", dry_run: bool = False, force_id: str = ""):
    if not os.path.exists(CONFIG_FILE):
        raise FileNotFoundError(f"找不到提醒配置文件：{CONFIG_FILE}")

    with open(CONFIG_FILE, "r", encoding="utf-8") as f:
        reminders = json.load(f)

    if not isinstance(reminders, list):
        raise ValueError(f"{CONFIG_FILE} 根节点必须是 JSON 数组")

    now_dt = get_target_datetime(mock_datetime)
    today = now_dt.date()
    current_bucket = get_half_hour_bucket(now_dt.hour, now_dt.minute)

    print(
        f"[启动] 北京时间={now_dt.strftime('%Y-%m-%d %H:%M:%S')} | "
        f"时间桶={current_bucket[0]:02d}:{current_bucket[1]:02d} | "
        f"dry_run={dry_run} | force_id={force_id or '无'}"
    )

    matched_items: list[dict] = []

    if force_id:
        for item in reminders:
            if item.get("id") == force_id:
                matched_items.append(item)
                break
        if not matched_items:
            raise ValueError(f"未在 {CONFIG_FILE} 中找到 id=`{force_id}` 的提醒项")
    else:
        for item in reminders:
            if not isinstance(item, dict) or not item.get("enabled", True):
                continue

            item_id = item.get("id", "unknown")
            try:
                h, m = parse_hhmm(item.get("time", ""))
                item_bucket = get_half_hour_bucket(h, m)
                if item_bucket != current_bucket:
                    continue
                if is_date_matched(item.get("schedule") or {}, today):
                    matched_items.append(item)
            except Exception as e:
                print(f"[配置异常] 跳过提醒 `{item_id}`：{e}")

    if not matched_items:
        print("[静默退出] 当前时段无到期提醒，不发送微信通知。")
        return

    print(f"[命中] 共匹配到 {len(matched_items)} 条到期提醒：{[i.get('id') for i in matched_items]}")

    # 按接收人（Secret 变量名）分组，实现：
    # 1) 爸妈分别独立推送，互不串消息
    # 2) 同一个人同一时段命中多条提醒时，自动合并为 1 条推送
    grouped_by_recipient: dict[str, list[dict]] = defaultdict(list)
    for item in matched_items:
        to_secrets = item.get("to_secrets")
        if not to_secrets:
            grouped_by_recipient["SELF"].append(item)
        elif isinstance(to_secrets, list):
            for sec_key in dict.fromkeys(to_secrets):
                grouped_by_recipient[str(sec_key).strip()].append(item)
        else:
            grouped_by_recipient[str(to_secrets).strip()].append(item)

    failures: list[str] = []
    for sec_key, items in grouped_by_recipient.items():
        title, content = format_recipient_message(items, now_dt)

        if dry_run:
            print(f"\n[DRY RUN 模拟推送] 目标={sec_key}")
            print(f"  标题：{title}")
            print(f"  内容：\n{content}\n")
            continue

        if sec_key == "SELF":
            to_token = ""
        else:
            to_token = get_secret(sec_key)
            if not to_token:
                err = f"缺少 GitHub Secret `{sec_key}`，无法推送提醒 {[i.get('id') for i in items]}"
                print(f"[错误] {err}")
                failures.append(err)
                continue

        try:
            send_pushplus(title, content, to_token=to_token, recipient_label=sec_key)
        except Exception as e:
            print(f"[错误] {e}")
            failures.append(str(e))

    if failures:
        detail = "\n\n".join(f"- {msg}" for msg in failures)
        send_owner_alert("【父母提醒推送异常】请检查配置", detail)
        raise RuntimeError("部分或全部提醒推送失败，详情已通过告警通知本人")


def main():
    parser = argparse.ArgumentParser(description="父母微信定时提醒云端脚本")
    parser.add_argument("--mock-datetime", default=os.environ.get("MOCK_DATETIME", ""), help="模拟北京时间 (YYYY-MM-DD HH:MM)")
    parser.add_argument("--dry-run", action="store_true", default=parse_bool(os.environ.get("DRY_RUN", "")), help="仅打印不实际推送")
    parser.add_argument("--force-id", default=os.environ.get("FORCE_ID", ""), help="强制触发指定 id 的提醒")
    args = parser.parse_args()

    try:
        run_reminders(
            mock_datetime=args.mock_datetime,
            dry_run=args.dry_run,
            force_id=args.force_id.strip(),
        )
    except Exception as e:
        print(f"[崩溃] 脚本执行异常: {e}\n{traceback.format_exc()}")
        if not args.dry_run:
            send_owner_alert("【父母提醒任务崩溃】脚本执行异常", f"错误详情：`{str(e)[:200]}`")
        raise


if __name__ == "__main__":
    main()