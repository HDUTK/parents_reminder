#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""通知与告警模块：适老化文案格式化、PushPlus 好友推送（带重试）及本人异常告警"""

import re
import time
from datetime import datetime

import requests

from core.config import get_secret


def _sanitize_text(text: str, max_len: int = 120) -> str:
    cleaned = re.sub(r"<[^>]+>", " ", str(text))
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:max_len]


def format_recipient_message(items: list[dict], now_dt: datetime) -> tuple[str, str]:
    """生成适老化、重点清晰的微信推送标题与 Markdown 正文"""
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


def send_pushplus(
    title: str,
    content: str,
    to_token: str = "",
    recipient_label: str = "本人",
    max_retries: int = 3,
):
    """
    通过 PushPlus 发送微信通知（内置网络与网关异常退避重试）：
    - to_token 非空：走「好友消息」一对一私发至指定好友微信
    - to_token 为空：推送至 Token 持有者本人微信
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

    last_err = ""
    for attempt in range(1, max_retries + 1):
        try:
            resp = requests.post("https://www.pushplus.plus/send", json=payload, timeout=15)
            if resp.status_code >= 500:
                last_err = f"PushPlus 网关异常 HTTP {resp.status_code}"
            else:
                try:
                    res_json = resp.json()
                except Exception:
                    last_err = f"HTTP {resp.status_code} 非JSON响应({_sanitize_text(resp.text, 60)})"
                else:
                    code = res_json.get("code")
                    if resp.status_code == 200 and code == 200:
                        print(f"[推送成功-PushPlus] 目标={recipient_label} | 标题={title}")
                        return

                    msg = _sanitize_text(res_json.get("msg") or res_json, 80)
                    # 明确的参数/令牌/权限类业务错误不再盲目重试
                    if code in (900, 901, 902, 903, 999):
                        raise RuntimeError(
                            f"PushPlus 业务拒绝（目标={recipient_label}, code={code}, msg={msg}）"
                        )
                    last_err = f"HTTP {resp.status_code}, code={code}, msg={msg}"
        except requests.RequestException as e:
            last_err = f"网络请求异常({_sanitize_text(e, 80)})"

        if attempt < max_retries:
            wait_sec = 1.5 * attempt
            print(f"[推送重试] 目标={recipient_label} 第 {attempt}/{max_retries} 次失败（{last_err}），{wait_sec:.1f}s 后重试...")
            time.sleep(wait_sec)

    raise RuntimeError(f"PushPlus 连续 {max_retries} 次推送失败（目标={recipient_label}）：{last_err}")


def send_owner_alert(title: str, content: str):
    """系统或配置异常时，仅告警通知你自己，绝不打扰父母，且自身绝不抛出未捕获异常"""
    try:
        send_pushplus(title, content, to_token="", recipient_label="本人(告警)", max_retries=2)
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