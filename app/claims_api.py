"""句级核查的公开接口：读已生成结果，按需触发后台生成。"""

from __future__ import annotations

import json
import threading

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlmodel import Session

from . import llm
from .config import CLAIMS_DAILY_LIMIT, CLAIMS_ONDEMAND
from .db import engine, get_session
from .models import Event
from .pipeline.claims import (
    claim_summary,
    generate_claims,
    generated_today,
    has_material,
    load_claims,
)
from .schemas import ClaimEvidenceOut, ClaimOut, ClaimsOut

router = APIRouter(prefix="/api")

_inflight: set[int] = set()
_lock = threading.Lock()


def _claim_out(row) -> ClaimOut:
    try:
        evidence = json.loads(row.evidence_json) if row.evidence_json else []
    except ValueError:
        evidence = []
    return ClaimOut(
        ordinal=row.ordinal,
        start=row.start,
        end=row.end,
        text=row.text,
        status=row.status,
        evidence=[
            ClaimEvidenceOut(**item)
            for item in evidence
            if isinstance(item, dict) and item.get("sentence")
        ],
    )


def _response(session: Session, event: Event) -> ClaimsOut:
    rows = load_claims(session, event)
    if rows is None:
        return ClaimsOut(state="missing", story_at=event.story_at)
    return ClaimsOut(
        state="ready",
        story_at=event.story_at,
        summary=claim_summary(rows),
        claims=[_claim_out(row) for row in rows],
    )


def _run(event_id: int, force: bool = False) -> None:
    try:
        with Session(engine) as session:
            event = session.get(Event, event_id)
            if event is None:
                return
            print(f"  核查 {event_id}：{generate_claims(session, event, force=force)}")
    finally:
        with _lock:
            _inflight.discard(event_id)


@router.get("/events/{event_id}/claims", response_model=ClaimsOut)
def get_claims(event_id: int, session: Session = Depends(get_session)):
    event = session.get(Event, event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="event not found")
    return _response(session, event)


@router.post("/events/{event_id}/claims")
def request_claims(
    event_id: int,
    background: BackgroundTasks,
    force: bool = Query(default=False),
    session: Session = Depends(get_session),
):
    event = session.get(Event, event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="event not found")
    if not event.story:
        raise HTTPException(status_code=409, detail="这篇还没有长文，先写长文再核查")
    if not CLAIMS_ONDEMAND:
        raise HTTPException(status_code=403, detail="按需核查已关闭")
    if not llm.available():
        raise HTTPException(status_code=503, detail="服务端没有配置模型密钥")
    if not has_material(session, event):
        raise HTTPException(status_code=422, detail="这篇文章的原文太少，核不了")

    rows = load_claims(session, event)
    if rows is not None and not force:
        return {"state": "ready", "event_id": event_id}
    if generated_today(session) >= CLAIMS_DAILY_LIMIT:
        raise HTTPException(status_code=429, detail="今天的核查额度用完了，明天再来")

    with _lock:
        if event_id in _inflight:
            return {"state": "pending", "event_id": event_id}
        _inflight.add(event_id)

    background.add_task(_run, event_id, force)
    return {"state": "started", "event_id": event_id}


def is_inflight(event_id: int) -> bool:
    with _lock:
        return event_id in _inflight
