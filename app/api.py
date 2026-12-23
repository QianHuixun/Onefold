"""HTTP 接口。前缀 /api，前端只读这些。"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_
from sqlmodel import Session, select

from .db import get_session
from .models import Article, ArticleEvent, Entity, Event, EventEntity, EventUpdate, Source, Topic
from .schemas import (
    ArticleOut,
    DigestOut,
    Disagreement,
    EntityBrief,
    EntityDetailOut,
    EntityOut,
    EventDetail,
    EventOut,
    EventPage,
    SearchHit,
    SearchOut,
    SourcePublic,
    SourceRadarOut,
    StatsOut,
    StoryOut,
    TopicOut,
    TrendsOut,
    UpdateOut,
    UpdatePoint,
    WeeklyDigestOut,
)

router = APIRouter(prefix="/api")


def _json_load(raw: str, fallback: object) -> object:
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except ValueError:
        return fallback


def story_out(event: Event) -> StoryOut | None:
    """把库里三段 JSON 还原成前端可以直接用的长文结构。"""
    if not event.story:
        return None
    points = _json_load(event.story_points, [])
    disagreements = _json_load(event.story_disagreements, [])
    meta = _json_load(event.story_meta, {})

    parsed: list[Disagreement] = []
    if isinstance(disagreements, list):
        for row in disagreements:
            if not isinstance(row, dict):
                continue
            try:
                parsed.append(Disagreement(**row))
            except (TypeError, ValueError):
                continue

    return StoryOut(
        body=event.story,
        model=event.story_source,
        points=[p for p in points if isinstance(p, str)] if isinstance(points, list) else [],
        disagreements=parsed,
        generated_at=event.story_at,
        reading_minutes=max(1, round(len(event.story) / 400)),
        meta=meta if isinstance(meta, dict) else {},
    )


def update_out(row: EventUpdate) -> UpdateOut:
    points = _json_load(row.points_json, [])
    article_ids = _json_load(row.article_ids_json, [])
    return UpdateOut(
        seq=row.seq,
        at=row.occurred_at,
        kind=row.kind,
        headline=row.headline,
        points=(
            [UpdatePoint(**p) for p in points if isinstance(p, dict)]
            if isinstance(points, list)
            else []
        ),
        article_ids=[int(i) for i in article_ids] if isinstance(article_ids, list) else [],
        created_at=row.created_at,
    )


def _sources_for(session: Session, event_ids: list[int]) -> dict[int, list[str]]:
    """一次查出这批事件涉及的所有来源名，避免逐条查。"""
    if not event_ids:
        return {}
    rows = session.exec(
        select(ArticleEvent.event_id, Source.name)
        .join(Article, Article.id == ArticleEvent.article_id)
        .join(Source, Source.id == Article.source_id)
        .where(ArticleEvent.event_id.in_(event_ids))
    ).all()
    out: dict[int, list[str]] = {}
    for event_id, name in rows:
        names = out.setdefault(int(event_id), [])
        if name not in names:
            names.append(name)
    return out


def _entities_for(session: Session, event_ids: list[int]) -> dict[int, list[EntityBrief]]:
    if not event_ids:
        return {}
    rows = session.exec(
        select(EventEntity.event_id, Entity.slug, Entity.name, Entity.kind)
        .join(Entity, Entity.id == EventEntity.entity_id)
        .where(EventEntity.event_id.in_(event_ids))
    ).all()
    out: dict[int, list[EntityBrief]] = {}
    for event_id, slug, name, kind in rows:
        out.setdefault(int(event_id), []).append(EntityBrief(slug=slug, name=name, kind=kind))
    return out


def _event_out(
    e: Event,
    t: Topic,
    sources: dict[int, list[str]],
    entities: dict[int, list[EntityBrief]],
) -> EventOut:
    return EventOut(
        id=e.id,
        title=e.title,
        summary=e.summary,
        summary_source=e.summary_source,
        topic_slug=t.slug,
        topic_name=t.name,
        first_seen_at=e.first_seen_at,
        last_seen_at=e.last_seen_at,
        article_count=e.article_count,
        source_count=e.source_count,
        sources=sources.get(e.id, []),
        entities=entities.get(e.id, []),
        has_story=bool(e.story),
        tracking_state=e.tracking_state,
        update_count=e.update_count,
        last_update_at=e.last_update_at,
        story_stale=e.story_stale,
    )


@router.get("/topics", response_model=list[TopicOut])
def list_topics(session: Session = Depends(get_session)):
    topics = session.exec(select(Topic).order_by(Topic.id)).all()
    return [TopicOut(slug=t.slug, name=t.name) for t in topics]


@router.get("/events", response_model=EventPage)
def list_events(
    topic: str | None = Query(default=None, description="主题 slug"),
    scope: str | None = Query(default=None, description="ongoing 只看进行中的事件"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    session: Session = Depends(get_session),
):
    stmt = select(Event, Topic).join(Topic, Topic.id == Event.topic_id)
    count_stmt = select(func.count()).select_from(Event).join(Topic, Topic.id == Event.topic_id)
    if topic:
        stmt = stmt.where(Topic.slug == topic)
        count_stmt = count_stmt.where(Topic.slug == topic)
    if scope == "ongoing":
        stmt = stmt.where(Event.tracking_state == "ongoing")
        count_stmt = count_stmt.where(Event.tracking_state == "ongoing")

    total = session.exec(count_stmt).one()
    rows = session.exec(
        stmt.order_by(Event.first_seen_at.desc()).offset(offset).limit(limit)
    ).all()

    ids = [e.id for e, _ in rows]
    sources = _sources_for(session, ids)
    entities = _entities_for(session, ids)
    items = [_event_out(e, t, sources, entities) for e, t in rows]
    return EventPage(items=items, total=total, offset=offset, limit=limit)


@router.get("/events/{event_id}", response_model=EventDetail)
def get_event(event_id: int, session: Session = Depends(get_session)):
    row = session.exec(
        select(Event, Topic).join(Topic, Topic.id == Event.topic_id).where(Event.id == event_id)
    ).first()
    if row is None:
        raise HTTPException(status_code=404, detail="event not found")
    event, topic = row

    arts = session.exec(
        select(Article, Source, ArticleEvent.similarity)
        .join(ArticleEvent, ArticleEvent.article_id == Article.id)
        .join(Source, Source.id == Article.source_id)
        .where(ArticleEvent.event_id == event_id)
        .order_by(ArticleEvent.similarity.desc())
    ).all()

    articles = [
        ArticleOut(
            id=a.id,
            title=a.title,
            url=a.url,
            source_name=s.name,
            published_at=a.published_at,
            content_length=a.content_length,
            similarity=round(sim, 2),
            angle=a.angle,
            title_zh=a.title_zh,
            lead_zh=a.lead_zh,
        )
        for a, s, sim in arts
    ]
    names: list[str] = []
    for article in articles:
        if article.source_name not in names:
            names.append(article.source_name)

    return EventDetail(
        id=event.id,
        title=event.title,
        summary=event.summary,
        summary_source=event.summary_source,
        topic_slug=topic.slug,
        topic_name=topic.name,
        first_seen_at=event.first_seen_at,
        last_seen_at=event.last_seen_at,
        article_count=event.article_count,
        source_count=event.source_count,
        sources=names,
        entities=_entities_for(session, [event_id]).get(event_id, []),
        articles=articles,
        has_story=bool(event.story),
        story=story_out(event),
        tracking_state=event.tracking_state,
        update_count=event.update_count,
        last_update_at=event.last_update_at,
        story_stale=event.story_stale,
        updates=[update_out(u) for u in _updates(session, event_id)],
    )


def _updates(session: Session, event_id: int, limit: int = 20):
    from .pipeline.tracking import updates_for

    return updates_for(session, event_id, limit)


@router.get("/events/{event_id}/updates", response_model=list[UpdateOut])
def list_updates(
    event_id: int,
    limit: int = Query(default=20, ge=1, le=100),
    session: Session = Depends(get_session),
):
    if session.get(Event, event_id) is None:
        raise HTTPException(status_code=404, detail="event not found")
    return [update_out(row) for row in _updates(session, event_id, limit)]


@router.get("/sources", response_model=list[SourcePublic])
def list_public_sources(session: Session = Depends(get_session)):
    """关于页用：只暴露来源名、主题和文章数，不给 feed 地址。"""
    rows = session.exec(
        select(Source, Topic, func.count(Article.id))
        .join(Topic, Topic.id == Source.topic_id)
        .join(Article, Article.source_id == Source.id, isouter=True)
        .where(Source.enabled == True)  # noqa: E712
        .group_by(Source.id, Topic.id)
        .order_by(func.count(Article.id).desc())
    ).all()
    return [SourcePublic(name=s.name, topic=t.name, articles=int(n)) for s, t, n in rows]


@router.get("/digest", response_model=DigestOut | None)
def get_digest(session: Session = Depends(get_session)):
    """最新一期每日简报；还没生成就返回 null。"""
    from .pipeline.digest import latest_digest

    digest = latest_digest(session)
    if digest is None:
        return None
    return DigestOut(
        day=digest.day,
        text=digest.text,
        model=digest.model,
        event_count=digest.event_count,
        created_at=digest.created_at,
    )


@router.get("/stats", response_model=StatsOut)
def stats(session: Session = Depends(get_session)):
    events = session.exec(select(func.count()).select_from(Event)).one()
    sources = session.exec(select(func.count()).select_from(Source)).one()
    articles = session.exec(select(func.count()).select_from(Article)).one()
    updated = session.exec(select(func.max(Event.last_seen_at))).one()
    return StatsOut(events=events, sources=sources, articles=articles, updated_at=updated)


@router.get("/search", response_model=SearchOut)
def search(
    q: str = Query(min_length=1, max_length=80),
    limit: int = Query(default=20, ge=1, le=50),
    session: Session = Depends(get_session),
):
    like = f"%{q}%"
    hits: list[SearchHit] = []

    events = session.exec(
        select(Event)
        .where(or_(Event.title.like(like), Event.summary.like(like), Event.story.like(like)))
        .order_by(Event.first_seen_at.desc())
        .limit(limit)
    ).all()
    for e in events:
        hits.append(
            SearchHit(kind="event", id=e.id, title=e.title, snippet=e.summary,
                      published_at=e.first_seen_at)
        )

    from .search import search_articles

    # 事件已经命中的话，它下面的文章不再重复出现
    linked: set[int] = set()
    if events:
        linked = {
            int(x)
            for x in session.exec(
                select(ArticleEvent.article_id).where(
                    ArticleEvent.event_id.in_([e.id for e in events])
                )
            ).all()
        }

    for a, s in search_articles(session, q, limit):
        if a.id in linked:
            continue
        hits.append(
            SearchHit(kind="article", id=a.id, title=a.title,
                      snippet=a.content[:160], source_name=s.name if s else "", url=a.url,
                      published_at=a.published_at)
        )

    # 事件按时间在前，文章按相关度在后：搜索里相关度比时间重要
    return SearchOut(q=q, hits=hits[:limit], total=len(hits))


@router.get("/entities", response_model=list[EntityOut])
def list_entities(
    limit: int = Query(default=30, ge=1, le=100),
    session: Session = Depends(get_session),
):
    rows = session.exec(
        select(Entity).where(Entity.event_count > 0).order_by(Entity.event_count.desc(), Entity.id.desc()).limit(limit)
    ).all()
    return [EntityOut(slug=e.slug, name=e.name, kind=e.kind, event_count=e.event_count) for e in rows]


@router.get("/entities/{slug}", response_model=EntityDetailOut)
def get_entity(slug: str, session: Session = Depends(get_session)):
    entity = session.exec(select(Entity).where(Entity.slug == slug)).first()
    if entity is None:
        raise HTTPException(status_code=404, detail="entity not found")
    rows = session.exec(
        select(Event, Topic)
        .join(Topic, Topic.id == Event.topic_id)
        .join(EventEntity, EventEntity.event_id == Event.id)
        .where(EventEntity.entity_id == entity.id)
        .order_by(Event.first_seen_at.desc())
    ).all()
    ids = [e.id for e, _ in rows]
    sources = _sources_for(session, ids)
    entities = _entities_for(session, ids)
    return EntityDetailOut(
        slug=entity.slug,
        name=entity.name,
        kind=entity.kind,
        event_count=len(rows),
        events=[_event_out(e, t, sources, entities) for e, t in rows],
    )


@router.get("/weekly", response_model=WeeklyDigestOut | None)
def get_weekly(session: Session = Depends(get_session)):
    from .pipeline.weekly import latest_weekly

    row = latest_weekly(session)
    if row is None:
        return None
    highlights = _json_load(row.highlights_json, [])
    top_entities = _json_load(row.top_entities_json, [])
    return WeeklyDigestOut(
        week=row.week,
        start_day=row.start_day,
        end_day=row.end_day,
        text=row.text,
        highlights=[str(x) for x in highlights] if isinstance(highlights, list) else [],
        top_entities=top_entities if isinstance(top_entities, list) else [],
        model=row.model,
        event_count=row.event_count,
        created_at=row.created_at,
    )


@router.get("/trends", response_model=TrendsOut)
def get_trends(
    days: int = Query(default=7, ge=3, le=30),
    session: Session = Depends(get_session),
):
    local_tz = datetime.now().astimezone().tzinfo
    today = datetime.now(local_tz).date()
    day_keys = [(today - timedelta(days=offset)).strftime("%Y-%m-%d") for offset in range(days - 1, -1, -1)]
    day_map = {k: {"day": k, "events": 0, "articles": 0} for k in day_keys}

    cutoff = datetime.now(UTC) - timedelta(days=days)
    rows = session.exec(
        select(Event, Topic)
        .join(Topic, Topic.id == Event.topic_id)
        .where(Event.first_seen_at >= cutoff)
        .order_by(Event.source_count.desc(), Event.article_count.desc())
    ).all()

    for event, _ in rows:
        dt = event.first_seen_at
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        key = dt.astimezone(local_tz).strftime("%Y-%m-%d")
        if key in day_map:
            day_map[key]["events"] += 1
            day_map[key]["articles"] += event.article_count

    top_rows = rows[:6]
    top_ids = [e.id for e, _ in top_rows]
    sources = _sources_for(session, top_ids)
    entities_map = _entities_for(session, top_ids)

    all_ids = [e.id for e, _ in rows]
    entity_counts: dict[str, dict] = {}
    if all_ids:
        erows = session.exec(
            select(Entity.slug, Entity.name, Entity.kind)
            .join(EventEntity, EventEntity.entity_id == Entity.id)
            .where(EventEntity.event_id.in_(all_ids))
        ).all()
        for slug, name, kind in erows:
            item = entity_counts.setdefault(slug, {"slug": slug, "name": name, "kind": kind, "count": 0})
            item["count"] += 1

    return TrendsOut(
        days=[day_map[k] for k in day_keys],
        top_entities=sorted(entity_counts.values(), key=lambda x: -x["count"])[:12],
        top_events=[_event_out(e, t, sources, entities_map) for e, t in top_rows],
    )


@router.get("/sources/radar", response_model=list[SourceRadarOut])
def get_source_radar(session: Session = Depends(get_session)):
    from .pipeline.radar import compute_source_radar

    return [SourceRadarOut(**row) for row in compute_source_radar(session)]


@router.post("/events/{event_id}/annotate-sources")
def annotate_event_sources(
    event_id: int,
    force: bool = Query(default=False),
    session: Session = Depends(get_session),
):
    from .pipeline.radar import annotate_event_articles

    if session.get(Event, event_id) is None:
        raise HTTPException(status_code=404, detail="event not found")
    return annotate_event_articles(session, event_id, force=force)
