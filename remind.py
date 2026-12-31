#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
function description: 父母微信定时提醒主入口（动态时间桶防漏防重 / PushPlus 好友分别推送 / 单项失败隔离与本人告警）
author: TangKan
IDE: PyCharm Community Edition 2026.1.1
version: V1.1
Target Python: 3.12
"""

import argparse
import os
import time
import traceback
from collections import defaultdict

from core.config import get_secret, load_reminders, parse_bool, parse_bucket_minutes
from core.notifier import format_recipient_message, send_owner_alert, send_pushplus
from core.scheduler import get_target_datetime, get_time_bucket, match_reminders


def group_by_recipient(items: list[dict]) -> dict[str, list[dict]]:
    """按接收人 Secret 名称分组：爸妈独立推送，同一人同时段多条自动合并"""
    grouped: dict[str, list[dict]] = defaultdict(list)
    for item in items:
        to_secrets = item.get("to_secrets")
        if not to_secrets:
            grouped["SELF"].append(item)
        elif isinstance(to_secrets, list):
            for sec_key in dict.fromkeys(to_secrets):
                cleaned = str(sec_key).strip()
                if cleaned:
                    grouped[cleaned].append(item)
        else:
            cleaned = str(to_secrets).strip()
            if cleaned:
                grouped[cleaned].append(item)
    return grouped


def run_reminders(
    mock_datetime: str = "",
    dry_run: bool = False,
    force_id: str = "",
    bucket_minutes: int = 30,
):
    reminders = load_reminders()
    now_dt = get_target_datetime(mock_datetime)
    _, bucket_label = get_time_bucket(now_dt.hour, now_dt.minute, bucket_minutes)

    print(
        f"[启动] 北京时间={now_dt.strftime('%Y-%m-%d %H:%M:%S')} | "
        f"时间桶={bucket_label}（宽度 {bucket_minutes} 分钟）| "
        f"dry_run={dry_run} | force_id={force_id or '无'}"
    )

    matched_items, config_warnings = match_reminders(
        reminders=reminders,
        now_dt=now_dt,
        bucket_minutes=bucket_minutes,
        force_id=force_id,
    )

    failures: list[str] = []

    if not matched_items:
        print("[静默退出] 当前时段无到期提醒，不发送微信通知。")
    else:
        print(f"[命中] 共匹配到 {len(matched_items)} 条到期提醒：{[i.get('id') for i in matched_items]}")
        grouped = group_by_recipient(matched_items)

        for idx, (sec_key, items) in enumerate(grouped.items()):
            title, content = format_recipient_message(items, now_dt)

            if dry_run:
                print(f"\n[DRY RUN 模拟推送] 目标={sec_key}")
                print(f"  标题：{title}")
                print(f"  内容：\n{content}\n")
                continue

            if idx > 0:
                time.sleep(1.5)  # 避免多好友连续请求触发 PushPlus 频控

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

    # 汇总配置告警或推送失败，仅通知本人，绝不打扰父母
    if not dry_run and (config_warnings or failures):
        alert_lines = [f"- [推送失败] {m}" for m in failures] + [f"- [配置告警] {w}" for w in config_warnings]
        send_owner_alert("【父母提醒运行告警】请检查配置或推送状态", "\n\n".join(alert_lines))

    if failures:
        raise RuntimeError("存在推送失败项，已发送本人告警，请查看上方日志")


def main():
    parser = argparse.ArgumentParser(description="父母微信定时提醒云端脚本")
    parser.add_argument("--mock-datetime", default=os.environ.get("MOCK_DATETIME", ""), help="模拟北京时间 (YYYY-MM-DD HH:MM)")
    parser.add_argument("--dry-run", action="store_true", default=parse_bool(os.environ.get("DRY_RUN", "")), help="仅打印不实际推送")
    parser.add_argument("--force-id", default=os.environ.get("FORCE_ID", ""), help="强制触发指定 id 的提醒")
    parser.add_argument("--bucket-minutes", default=os.environ.get("BUCKET_MINUTES", "30"), help="时间桶宽度（分钟，默认 30）")
    args = parser.parse_args()

    try:
        bucket_min = parse_bucket_minutes(args.bucket_minutes, default=30)
        run_reminders(
            mock_datetime=args.mock_datetime,
            dry_run=args.dry_run,
            force_id=args.force_id.strip(),
            bucket_minutes=bucket_min,
        )
    except Exception as e:
        print(f"[崩溃] 脚本执行异常: {e}\n{traceback.format_exc()}")
        if not args.dry_run:
            send_owner_alert("【父母提醒任务崩溃】脚本执行异常", f"错误详情：`{str(e)[:200]}`")
        raise


if __name__ == "__main__":
    main()