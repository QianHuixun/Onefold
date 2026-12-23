"""管理接口：数据源的增删改查、手动触发抓取、抓取日志。

全部挂在 /api/admin 下，统一走 require_admin 鉴权。
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel, field_validator
from sqlmodel import Session, func, select

from .auth import require_admin
from .db import engine, get_session
from .models import Article, AskLog, Digest, Event, FetchLog, Source, StoryClaim, Topic, WeeklyDigest, utcnow

router = APIRouter(prefix="/api/admin", dependencies=[Depends(require_admin)])


class SourceOut(BaseModel):
    id: int
    name: str
    feed_url: str
    topic_slug: str
    topic_name: str
    enabled: bool
    last_fetch_at: datetime | None
    fail_count: int
    article_count: int


class SourceCreate(BaseModel):
    name: str
    feed_url: str
    topic_slug: str

    @field_validator("feed_url")
    @classmethod
    def _check_url(cls, value: str) -> str:
        if not value.startswith(("http://", "https://")):
            raise ValueError("feed_url 必须以 http:// 或 https:// 开头")
        return value.strip()

    @field_validator("name")
    @classmethod
    def _check_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("名称不能为空")
        return value.strip()


class SourceUpdate(BaseModel):
    name: str | None = None
    feed_url: str | None = None
    topic_slug: str | None = None
    enabled: bool | None = None


class FetchLogOut(BaseModel):
    source_name: str
    started_at: datetime
    finished_at: datetime | None
    new_count: int
    dup_count: int
    error: str


def _to_out(session: Session, source: Source, topic: Topic) -> SourceOut:
    count = session.exec(
        select(func.count()).select_from(Article).where(Article.source_id == source.id)
    ).one()
    return SourceOut(
        id=source.id,
        name=source.name,
        feed_url=source.feed_url,
        topic_slug=topic.slug,
        topic_name=topic.name,
        enabled=source.enabled,
        last_fetch_at=source.last_fetch_at,
        fail_count=source.fail_count,
        article_count=int(count),
    )


def _topic_by_slug(session: Session, slug: str) -> Topic:
    topic = session.exec(select(Topic).where(Topic.slug == slug)).first()
    if topic is None:
        raise HTTPException(400, f"主题 {slug} 不存在")
    return topic


@router.get("/sources", response_model=list[SourceOut])
def list_sources(session: Session = Depends(get_session)):
    rows = session.exec(
        select(Source, Topic).join(Topic, Topic.id == Source.topic_id).order_by(Source.id)
    ).all()
    return [_to_out(session, s, t) for s, t in rows]


@router.post("/sources", response_model=SourceOut, status_code=201)
def create_source(payload: SourceCreate, session: Session = Depends(get_session)):
    topic = _topic_by_slug(session, payload.topic_slug)
    if session.exec(select(Source).where(Source.feed_url == payload.feed_url)).first():
        raise HTTPException(409, "这个 feed 已经加过了")
    source = Source(topic_id=topic.id, name=payload.name, feed_url=payload.feed_url)
    session.add(source)
    session.commit()
    session.refresh(source)
    return _to_out(session, source, topic)


@router.patch("/sources/{source_id}", response_model=SourceOut)
def update_source(source_id: int, payload: SourceUpdate, session: Session = Depends(get_session)):
    row = session.exec(
        select(Source, Topic).join(Topic, Topic.id == Source.topic_id).where(Source.id == source_id)
    ).first()
    if row is None:
        raise HTTPException(404, "数据源不存在")
    source, topic = row

    if payload.name is not None:
        source.name = payload.name.strip() or source.name
    if payload.feed_url is not None:
        if not payload.feed_url.startswith(("http://", "https://")):
            raise HTTPException(400, "feed_url 必须以 http:// 或 https:// 开头")
        source.feed_url = payload.feed_url.strip()
    if payload.topic_slug is not None:
        topic = _topic_by_slug(session, payload.topic_slug)
        source.topic_id = topic.id
    if payload.enabled is not None:
        source.enabled = payload.enabled
        if payload.enabled:
            source.fail_count = 0

    session.add(source)
    session.commit()
    session.refresh(source)
    return _to_out(session, source, topic)


@router.delete("/sources/{source_id}", status_code=204)
def delete_source(source_id: int, session: Session = Depends(get_session)):
    source = session.get(Source, source_id)
    if source is None:
        raise HTTPException(404, "数据源不存在")
    count = session.exec(
        select(func.count()).select_from(Article).where(Article.source_id == source_id)
    ).one()
    if count:
        raise HTTPException(409, f"这个源下还有 {count} 篇文章，先停用，不要删除")
    session.delete(source)
    session.commit()


def _run_fetch_job(limit: int) -> None:
    from .cli import _run_fetch

    with Session(engine) as session:
        _run_fetch(session, limit)


@router.post("/fetch", status_code=202)
def trigger_fetch(background: BackgroundTasks, limit: int = Query(default=10, ge=1, le=50)):
    background.add_task(_run_fetch_job, limit)
    return {"started": True, "limit": limit, "at": utcnow()}


@router.get("/fetch-log", response_model=list[FetchLogOut])
def fetch_log(limit: int = Query(default=20, ge=1, le=100), session: Session = Depends(get_session)):
    rows = session.exec(
        select(FetchLog, Source.name)
        .join(Source, Source.id == FetchLog.source_id)
        .order_by(FetchLog.started_at.desc())
        .limit(limit)
    ).all()
    return [
        FetchLogOut(
            source_name=name,
            started_at=log.started_at,
            finished_at=log.finished_at,
            new_count=log.new_count,
            dup_count=log.dup_count,
            error=log.error,
        )
        for log, name in rows
    ]


def _run_story_batch(limit: int, force: bool) -> None:
    from .pipeline.story import generate_pending

    with Session(engine) as session:
        stats = generate_pending(session, limit=limit, force=force)
    print(f"长文批量：{stats}")


@router.post("/story", status_code=202)
def trigger_story_batch(
    background: BackgroundTasks,
    limit: int = Query(default=10, ge=1, le=100),
    force: bool = Query(default=False),
):
    """后台给最近的事件补 AI 长文，和访客打开事件页时按需生成是同一套。"""
    background.add_task(_run_story_batch, limit, force)
    return {"started": True, "limit": limit, "force": force, "at": utcnow()}


@router.post("/events/{event_id}/story", status_code=202)
def trigger_event_story(
    event_id: int,
    background: BackgroundTasks,
    force: bool = Query(default=True),
    session: Session = Depends(get_session),
):
    from .story_api import _run as run_story

    if session.get(Event, event_id) is None:
        raise HTTPException(404, "事件不存在")
    background.add_task(run_story, event_id, force)
    return {"started": True, "event_id": event_id, "force": force, "at": utcnow()}


def _run_digest(day: str | None, force: bool) -> None:
    from .pipeline.digest import generate_digest

    with Session(engine) as session:
        print(f"每日简报：{generate_digest(session, day, force=force)}")


@router.post("/digest", status_code=202)
def trigger_digest(
    background: BackgroundTasks,
    day: str | None = Query(default=None, description="YYYY-MM-DD，默认最近有事件的一天"),
    force: bool = Query(default=True),
):
    background.add_task(_run_digest, day, force)
    return {"started": True, "day": day, "force": force, "at": utcnow()}


def _run_tracking_backfill() -> None:
    from .pipeline.tracking import backfill

    with Session(engine) as session:
        print(f"事件追踪回填：{backfill(session)}")


@router.post("/tracking/backfill", status_code=202)
def trigger_tracking_backfill(background: BackgroundTasks):
    background.add_task(_run_tracking_backfill)
    return {"started": True, "at": utcnow()}


@router.post("/tracking/close", status_code=202)
def trigger_tracking_close(background: BackgroundTasks):
    from .pipeline.tracking import close_stale

    def run() -> None:
        with Session(engine) as session:
            print(f"结束追踪：{close_stale(session)} 个事件")

    background.add_task(run)
    return {"started": True, "at": utcnow()}


@router.post("/events/{event_id}/close")
def close_tracking(event_id: int, session: Session = Depends(get_session)):
    event = session.get(Event, event_id)
    if event is None:
        raise HTTPException(404, "事件不存在")
    event.tracking_state = "ended"
    session.add(event)
    session.commit()
    return {"event_id": event_id, "state": "ended"}


@router.post("/events/{event_id}/reopen")
def reopen_tracking(event_id: int, session: Session = Depends(get_session)):
    event = session.get(Event, event_id)
    if event is None:
        raise HTTPException(404, "事件不存在")
    event.tracking_state = "ongoing"
    session.add(event)
    session.commit()
    return {"event_id": event_id, "state": "ongoing"}


def _run_claims_batch(limit: int, force: bool) -> None:
    from .pipeline.claims import generate_pending

    with Session(engine) as session:
        print(f"批量核查：{generate_pending(session, limit=limit, force=force)}")


@router.post("/claims", status_code=202)
def trigger_claims_batch(
    background: BackgroundTasks,
    limit: int = Query(default=5, ge=1, le=50),
    force: bool = Query(default=False),
):
    background.add_task(_run_claims_batch, limit, force)
    return {"started": True, "limit": limit, "at": utcnow()}


@router.post("/events/{event_id}/claims", status_code=202)
def trigger_event_claims(
    event_id: int,
    background: BackgroundTasks,
    force: bool = Query(default=True),
    session: Session = Depends(get_session),
):
    from .claims_api import _run as run_claims

    event = session.get(Event, event_id)
    if event is None:
        raise HTTPException(404, "事件不存在")
    if not event.story:
        raise HTTPException(409, "这篇还没有长文")
    background.add_task(run_claims, event_id, force)
    return {"started": True, "event_id": event_id, "at": utcnow()}


def _run_entities_batch(limit: int, force: bool) -> None:
    from .pipeline.entities import extract_pending

    with Session(engine) as session:
        print(f"批量抽取实体：{extract_pending(session, limit=limit, force=force)}")


@router.post("/entities", status_code=202)
def trigger_entities_batch(
    background: BackgroundTasks,
    limit: int = Query(default=30, ge=1, le=200),
    force: bool = Query(default=False),
):
    background.add_task(_run_entities_batch, limit, force)
    return {"started": True, "limit": limit, "at": utcnow()}


def _run_weekly(force: bool) -> None:
    from .pipeline.weekly import generate_weekly

    with Session(engine) as session:
        print(f"每周风向：{generate_weekly(session, force=force)}")


@router.post("/weekly", status_code=202)
def trigger_weekly(background: BackgroundTasks, force: bool = Query(default=True)):
    background.add_task(_run_weekly, force)
    return {"started": True, "at": utcnow()}


@router.get("/observability")
def observability(session: Session = Depends(get_session)):
    """后台可观测性看板：LLM 成本、追问质量、句级核查分布。"""
    import json
    from . import llm

    def _parse_meta(raw: str) -> tuple[int, int, float]:
        try:
            data = json.loads(raw or "{}")
        except ValueError:
            return 0, 0, 0.0
        if not isinstance(data, dict):
            return 0, 0, 0.0
        tin = int(data.get("tokens_in", 0) or 0)
        tout = int(data.get("tokens_out", 0) or 0)
        cost = float(data.get("cost") or llm.estimate_cost(tin, tout))
        return tin, tout, cost

    story_in = story_out = 0
    story_cost = 0.0
    for meta_raw in session.exec(select(Event.story_meta).where(Event.story != "")).all():
        tin, tout, cost = _parse_meta(meta_raw)
        story_in += tin
        story_out += tout
        story_cost += cost

    digest_in = digest_out = 0
    digest_cost = 0.0
    for meta_raw in session.exec(select(Digest.meta)).all():
        tin, tout, cost = _parse_meta(meta_raw)
        digest_in += tin
        digest_out += tout
        digest_cost += cost

    weekly_in = weekly_out = 0
    weekly_cost = 0.0
    for meta_raw in session.exec(select(WeeklyDigest.meta)).all():
        tin, tout, cost = _parse_meta(meta_raw)
        weekly_in += tin
        weekly_out += tout
        weekly_cost += cost

    ask_rows = session.exec(select(AskLog).order_by(AskLog.created_at.desc())).all()
    ask_in = sum(r.tokens_in for r in ask_rows)
    ask_out = sum(r.tokens_out for r in ask_rows)
    ask_cost = llm.estimate_cost(ask_in, ask_out)
    unanswered_rows = [r for r in ask_rows if r.unanswered]

    claim_rows = session.exec(select(StoryClaim.status, func.count()).group_by(StoryClaim.status)).all()
    claims_dist = {status: int(cnt) for status, cnt in claim_rows}

    total_cost = round(story_cost + digest_cost + weekly_cost + ask_cost, 4)
    return {
        "llm_cost": {
            "total": total_cost,
            "breakdown": [
                {"module": "AI 长文", "tokens_in": story_in, "tokens_out": story_out, "cost": round(story_cost, 4)},
                {"module": "事件追问", "tokens_in": ask_in, "tokens_out": ask_out, "cost": round(ask_cost, 4)},
                {"module": "每日简报", "tokens_in": digest_in, "tokens_out": digest_out, "cost": round(digest_cost, 4)},
                {"module": "每周风向", "tokens_in": weekly_in, "tokens_out": weekly_out, "cost": round(weekly_cost, 4)},
            ],
        },
        "ask": {
            "total": len(ask_rows),
            "unanswered": len(unanswered_rows),
            "unanswered_rate": round(len(unanswered_rows) / len(ask_rows), 3) if ask_rows else 0.0,
            "recent_unanswered": [
                {
                    "event_id": r.event_id,
                    "question": r.question,
                    "created_at": r.created_at,
                }
                for r in unanswered_rows[:12]
            ],
        },
        "claims": {
            "total": sum(claims_dist.values()),
            "distribution": claims_dist,
        },
    }
