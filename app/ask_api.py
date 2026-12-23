"""追问接口：公开，按 IP 和全局两层限流。"""

from __future__ import annotations

import hashlib
import threading
import time
from collections import defaultdict, deque

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlmodel import Session

from . import llm
from .config import ASK_DAILY_LIMIT, ASK_IP_HOURLY, ASK_IP_MINUTE
from .db import get_session
from .models import Event
from .pipeline.ask import ask, daily_count
from .schemas import AskOut

router = APIRouter(prefix="/api")

_lock = threading.Lock()
_seen: dict[str, deque[float]] = defaultdict(deque)


class Turn(BaseModel):
    role: str
    content: str = Field(default="", max_length=500)


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=200)
    history: list[Turn] = Field(default_factory=list)


def _client_ip(request: Request) -> str:
    # nginx 会带 X-Real-IP；X-Forwarded-For 兼容多层代理
    real = request.headers.get("x-real-ip", "").strip()
    if real:
        return real
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _hash_ip(ip: str) -> str:
    return hashlib.sha256(ip.encode("utf-8")).hexdigest()[:16]


def _allow(ip: str) -> bool:
    now = time.time()
    with _lock:
        bucket = _seen[ip]
        while bucket and now - bucket[0] > 3600:
            bucket.popleft()
        hour = len(bucket)
        minute = sum(1 for stamp in bucket if now - stamp <= 60)
        if hour >= ASK_IP_HOURLY or minute >= ASK_IP_MINUTE:
            return False
        bucket.append(now)
        return True


@router.post("/events/{event_id}/ask", response_model=AskOut)
def ask_event(
    event_id: int,
    payload: AskIn,
    request: Request,
    session: Session = Depends(get_session),
):
    event = session.get(Event, event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="event not found")
    if not llm.available():
        raise HTTPException(status_code=503, detail="服务端没有配置模型密钥")
    if daily_count(session) >= ASK_DAILY_LIMIT:
        raise HTTPException(status_code=429, detail="今天的追问额度用完了，明天再来")

    ip = _client_ip(request)
    if not _allow(ip):
        raise HTTPException(status_code=429, detail="问得太频繁了，歇一会儿再来")

    history = [
        {"role": turn.role, "content": turn.content}
        for turn in payload.history
        if turn.role in ("user", "assistant")
    ]
    try:
        result = ask(session, event, payload.question.strip(), history, _hash_ip(ip))
    except llm.LLMError as exc:
        raise HTTPException(status_code=502, detail=f"模型调用失败：{exc}") from exc

    return AskOut(**result)
