#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""时间与调度匹配模块：北京时间解析、动态时间桶计算与 5 种周期规则判定"""

import calendar
from datetime import date, datetime, timedelta, timezone

BJ_TZ = timezone(timedelta(hours=8))


def get_target_datetime(mock_str: str = "") -> datetime:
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


def parse_hhmm(time_str: str) -> tuple[int, int]:
    """宽容解析时间字符串，兼容 08:30 / 8:30 / 8：30 / 8.30"""
    cleaned = str(time_str or "").strip().replace("：", ":").replace(".", ":")
    parts = cleaned.split(":")
    if len(parts) != 2 or not parts[0].isdigit() or not parts[1].isdigit():
        raise ValueError(f"时间格式错误：`{time_str}`，请使用 HH:MM（如 08:30）")
    h, m = int(parts[0]), int(parts[1])
    if not (0 <= h <= 23 and 0 <= m <= 59):
        raise ValueError(f"时间超出 24 小时范围：`{time_str}`")
    return h, m


def get_time_bucket(hour: int, minute: int, bucket_minutes: int) -> tuple[int, str]:
    """
    从 00:00 起按 bucket_minutes 划分时间桶，返回 (桶序号, 可读区间字符串)
    例如 bucket_minutes=30 时，08:19 -> (16, "08:00~08:29")
    """
    total_min = hour * 60 + minute
    bucket_idx = total_min // bucket_minutes
    start_min = bucket_idx * bucket_minutes
    end_min = min(start_min + bucket_minutes - 1, 1439)
    label = f"{start_min // 60:02d}:{start_min % 60:02d}~{end_min // 60:02d}:{end_min % 60:02d}"
    return bucket_idx, label


def is_date_matched(schedule: dict, today: date) -> bool:
    """判断单条周期规则在指定日期是否到期"""
    if not isinstance(schedule, dict):
        raise ValueError("schedule 字段必须是 JSON 对象")

    stype = str(schedule.get("type") or "").strip().lower()

    if stype == "daily":
        return True

    if stype == "monthly":
        raw_days = schedule.get("days")
        if not isinstance(raw_days, list) or not raw_days:
            raise ValueError("monthly 规则缺少有效的 days 列表")
        fallback_month_end = bool(schedule.get("fallback_month_end", True))
        last_day = calendar.monthrange(today.year, today.month)[1]
        effective_days: set[int] = set()

        for d in raw_days:
            if not isinstance(d, int) or isinstance(d, bool):
                raise ValueError(f"monthly.days 包含非法日期值：{d}")
            if d == -1:
                effective_days.add(last_day)
            elif 1 <= d <= last_day:
                effective_days.add(d)
            elif d > last_day and fallback_month_end:
                # 例如 2 月无 30 号时，自动回退到 2 月最后一天（28 或 29 号）
                effective_days.add(last_day)
        return today.day in effective_days

    if stype == "weekly":
        weekdays = schedule.get("weekdays")
        if not isinstance(weekdays, list) or not weekdays:
            raise ValueError("weekly 规则缺少有效的 weekdays 列表（1=周一 ... 7=周日）")
        return today.isoweekday() in weekdays

    if stype == "interval":
        start_str = str(schedule.get("start_date") or "").strip()
        every_days = schedule.get("every_days")
        if not start_str or not isinstance(every_days, int) or isinstance(every_days, bool) or every_days <= 0:
            raise ValueError("interval 规则需配置有效的 start_date (YYYY-MM-DD) 与正整数 every_days")
        start_date = datetime.strptime(start_str, "%Y-%m-%d").date()
        delta = (today - start_date).days
        return delta >= 0 and (delta % every_days == 0)

    if stype == "once":
        target_str = str(schedule.get("date") or "").strip()
        if not target_str:
            raise ValueError("once 规则缺少 date (YYYY-MM-DD)")
        return today == datetime.strptime(target_str, "%Y-%m-%d").date()

    raise ValueError(f"不支持的周期类型：`{stype}`")


def match_reminders(
    reminders: list[dict],
    now_dt: datetime,
    bucket_minutes: int,
    force_id: str = "",
) -> tuple[list[dict], list[str]]:
    """
    筛选当前应触发的提醒列表；
    单条配置异常时自动跳过并记录告警，绝不阻断其他正常提醒。
    返回: (matched_items, config_warnings)
    """
    if force_id:
        for item in reminders:
            if isinstance(item, dict) and item.get("id") == force_id:
                return [item], []
        raise ValueError(f"未在配置中找到 id=`{force_id}` 的提醒项")

    today = now_dt.date()
    current_bucket_idx, _ = get_time_bucket(now_dt.hour, now_dt.minute, bucket_minutes)

    matched: list[dict] = []
    warnings: list[str] = []

    for idx, item in enumerate(reminders):
        if not isinstance(item, dict):
            warnings.append(f"第 {idx + 1} 项不是合法对象，已跳过")
            continue
        if not item.get("enabled", True):
            continue

        item_id = item.get("id") or f"第{idx + 1}项"
        try:
            h, m = parse_hhmm(item.get("time", ""))
            item_bucket_idx, _ = get_time_bucket(h, m, bucket_minutes)
            if item_bucket_idx != current_bucket_idx:
                continue
            if is_date_matched(item.get("schedule"), today):
                matched.append(item)
        except Exception as e:
            msg = f"提醒 `{item_id}` 配置异常，已跳过：{e}"
            print(f"[配置告警] {msg}")
            warnings.append(msg)

    return matched, warnings