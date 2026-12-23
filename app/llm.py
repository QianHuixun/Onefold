"""与大模型通信的唯一出口。

OpenAI 兼容的 /chat/completions，默认 DeepSeek。摘要与长文都走这里，
换模型、换网关只改 .env，不动业务代码。
"""

from __future__ import annotations

import json
from typing import Any

import httpx

from .config import (
    LLM_API_KEY,
    LLM_BASE_URL,
    LLM_MODEL,
    LLM_PRICE_IN,
    LLM_PRICE_OUT,
    LLM_TIMEOUT,
)


class LLMError(RuntimeError):
    """调用失败、返回为空或 JSON 解析失败。调用方负责降级。"""


def available() -> bool:
    return bool(LLM_API_KEY)


def estimate_cost(tokens_in: int, tokens_out: int) -> float:
    return tokens_in / 1e6 * LLM_PRICE_IN + tokens_out / 1e6 * LLM_PRICE_OUT


def chat(
    messages: list[dict[str, str]],
    *,
    temperature: float = 0.2,
    max_tokens: int = 1200,
    json_mode: bool = False,
    timeout: float | None = None,
) -> tuple[str, dict[str, int]]:
    """发一次 chat/completions，返回 (文本, usage)。失败抛 LLMError。"""
    if not LLM_API_KEY:
        raise LLMError("没有配置 ONEFOLD_LLM_API_KEY")

    payload: dict[str, Any] = {
        "model": LLM_MODEL,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}

    try:
        resp = httpx.post(
            f"{LLM_BASE_URL.rstrip('/')}/chat/completions",
            headers={
                "Authorization": f"Bearer {LLM_API_KEY}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=timeout or LLM_TIMEOUT,
        )
        resp.raise_for_status()
        body = resp.json()
    except httpx.HTTPError as exc:
        raise LLMError(f"{type(exc).__name__}: {exc}") from exc
    except ValueError as exc:
        raise LLMError("模型返回的不是 JSON") from exc

    try:
        text = body["choices"][0]["message"]["content"]
    except (KeyError, IndexError) as exc:
        raise LLMError("模型返回结构不对") from exc
    if not isinstance(text, str) or not text.strip():
        raise LLMError("模型返回了空内容")

    usage = body.get("usage") or {}
    return text.strip(), {
        "in": int(usage.get("prompt_tokens", 0)),
        "out": int(usage.get("completion_tokens", 0)),
    }


def parse_json_object(text: str) -> dict[str, Any]:
    """从模型输出里抠出 JSON 对象。容忍 ```json 围栏和前后废话。"""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[-1]
        if cleaned.rstrip().endswith("```"):
            cleaned = cleaned.rstrip()[:-3]
    try:
        value = json.loads(cleaned)
    except ValueError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start < 0 or end <= start:
            raise LLMError("返回里没有 JSON 对象") from None
        try:
            value = json.loads(cleaned[start : end + 1])
        except ValueError as exc:
            raise LLMError("JSON 解析失败") from exc
    if not isinstance(value, dict):
        raise LLMError("JSON 顶层不是对象")
    return value


def chat_json(
    messages: list[dict[str, str]],
    *,
    temperature: float = 0.2,
    max_tokens: int = 1200,
    timeout: float | None = None,
) -> tuple[dict[str, Any], dict[str, int]]:
    text, usage = chat(
        messages,
        temperature=temperature,
        max_tokens=max_tokens,
        json_mode=True,
        timeout=timeout,
    )
    return parse_json_object(text), usage
