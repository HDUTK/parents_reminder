#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""配置与密钥管理模块：统一加载 GitHub Secrets、本地调试密钥及 reminders.json"""

import json
import os

CONFIG_FILE = "reminders.json"
LOCAL_TEST_FILE = "local_test.json"


def load_all_secrets() -> dict[str, str]:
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
            print(f"[警告] 解析环境变量 ALL_SECRETS 失败: {e}")

    return secrets


ALL_SECRETS = load_all_secrets()


def get_secret(key: str) -> str:
    return (ALL_SECRETS.get(key, "") or os.environ.get(key, "")).strip()


def parse_bool(val: str | bool | None) -> bool:
    if isinstance(val, bool):
        return val
    return str(val or "").strip().lower() in ("1", "true", "yes", "y", "on")


def parse_bucket_minutes(val: str | int | None, default: int = 30) -> int:
    """解析时间桶宽度（分钟），非法或留空时安全回退默认值"""
    raw = str(val or "").strip()
    if not raw:
        return default
    if not raw.isdigit():
        raise ValueError(f"bucket_minutes 必须为正整数（当前值：`{raw}`）")
    minutes = int(raw)
    if not (1 <= minutes <= 1440):
        raise ValueError(f"bucket_minutes 需在 1~1440 分钟之间（当前值：{minutes}）")
    return minutes


def load_reminders(config_path: str = CONFIG_FILE) -> list[dict]:
    """加载提醒配置表，JSON 语法错误时精准定位行列号"""
    if not os.path.exists(config_path):
        raise FileNotFoundError(f"找不到提醒配置文件：{config_path}")

    try:
        with open(config_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError as e:
        raise ValueError(
            f"{config_path} JSON 格式错误（第 {e.lineno} 行，第 {e.colno} 列）：{e.msg}。"
            f"请检查是否多了末尾逗号或漏了引号。"
        ) from e

    if not isinstance(data, list):
        raise ValueError(f"{config_path} 根节点必须是 JSON 数组 [...]")
    return data