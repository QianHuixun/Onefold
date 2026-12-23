"""公开的按需长文生成。

访客打开一个还没有长文的事件时，前端 POST 一次，后台开始写，前端轮询
GET /api/events/{id} 等正文出现。三道闸：总开关、每日额度、同事件去重。
"""

from __future__ import annotations

import threading

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlmodel import Session

from . import llm
from .config import STORY_DAILY_LIMIT, STORY_ONDEMAND
from .db import engine, get_session
from .models import Event
from .pipeline.story import generate_story, generated_today, has_material

router = APIRouter(prefix="/api")

_inflight: set[int] = set()
_lock = threading.Lock()


def _run(event_id: int, force: bool = False) -> None:
    try:
        with Session(engine) as session:
            event = session.get(Event, event_id)
            if event is None:
                return
            result = generate_story(session, event, force=force)
            print(f"  长文 {event_id}：{result}")
    finally:
        with _lock:
            _inflight.discard(event_id)


@router.post("/events/{event_id}/story")
def request_story(
    event_id: int,
    background: BackgroundTasks,
    force: bool = Query(default=False, description="已有长文也重写"),
    session: Session = Depends(get_session),
):
    event = session.get(Event, event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="event not found")
    if event.story and not force:
        return {"state": "ready", "event_id": event_id}
    if not STORY_ONDEMAND:
        raise HTTPException(status_code=403, detail="按需生成已关闭，等每日任务生成")
    if not llm.available():
        raise HTTPException(status_code=503, detail="服务端没有配置模型密钥")
    if not has_material(session, event):
        raise HTTPException(status_code=422, detail="这个事件的正文太少，写不出长文，先看原文")
    if generated_today(session) >= STORY_DAILY_LIMIT:
        raise HTTPException(status_code=429, detail="今天的生成额度用完了，明天再来")

    with _lock:
        if event_id in _inflight:
            return {"state": "pending", "event_id": event_id}
        _inflight.add(event_id)

    background.add_task(_run, event_id)
    return {"state": "started", "event_id": event_id}
