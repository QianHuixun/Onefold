"""事件追踪：一次管道一批只记一次更新，回填可重复执行。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlmodel import Session, select

from app.db import engine, init_db
from app.models import Article, ArticleEvent, Event, EventUpdate, Source, Topic
from app.pipeline.tracking import backfill, close_stale, record_correction, record_updates


def _seed_event(
    session: Session,
    slug: str,
    *,
    first_seen: datetime,
    story: str = "",
) -> tuple[Event, Source]:
    topic = Topic(slug=slug, name=slug)
    session.add(topic)
    session.commit()
    source = Source(topic_id=topic.id, name=f"{slug} 来源", feed_url=f"https://example.com/{slug}")
    session.add(source)
    session.commit()
    event = Event(
        topic_id=topic.id,
        title="测试追踪事件",
        summary="旧摘要",
        first_seen_at=first_seen,
        last_seen_at=first_seen,
        article_count=1,
        source_count=1,
        story=story,
    )
    session.add(event)
    session.commit()
    return event, source


def _article(session: Session, event: Event, source: Source, index: int, when: datetime) -> Article:
    body = "公司发布了一款产品，价格 1999 元，十二月开售。"
    article = Article(
        topic_id=event.topic_id,
        source_id=source.id,
        title=f"后续报道 {index}",
        url=f"https://example.com/{event.id}/{index}",
        url_hash=f"track-{event.id}-{index}",
        content=body,
        content_length=len(body),
        published_at=when,
    )
    session.add(article)
    session.commit()
    session.add(ArticleEvent(article_id=article.id, event_id=event.id, similarity=0.9))
    session.commit()
    return article


def test_record_updates_groups_one_batch():
    init_db()
    now = datetime.now(UTC)
    with Session(engine) as session:
        event, source = _seed_event(
            session, "track-group", first_seen=now - timedelta(hours=12), story="旧长文"
        )
        first = _article(session, event, source, 1, now - timedelta(hours=1))
        second = _article(session, event, source, 2, now)

        stats = record_updates(session, {event.id: [first.id, second.id]})
        session.refresh(event)

        assert stats["updates"] == 1
        updates = session.exec(select(EventUpdate).where(EventUpdate.event_id == event.id)).all()
        assert len(updates) == 1
        assert updates[0].seq == 1
        assert event.update_count == 1
        assert event.tracking_state == "ongoing"
        assert event.story_stale is True
        assert "新增 2 篇" in updates[0].headline


def test_close_stale_only_closes_old_ongoing():
    init_db()
    old = datetime.now(UTC) - timedelta(days=9)
    fresh = datetime.now(UTC) - timedelta(days=1)
    with Session(engine) as session:
        stale_event, _ = _seed_event(session, "track-close-old", first_seen=old)
        stale_event.tracking_state = "ongoing"
        stale_event.last_seen_at = old
        session.add(stale_event)

        fresh_event, _ = _seed_event(session, "track-close-new", first_seen=fresh)
        fresh_event.tracking_state = "ongoing"
        fresh_event.last_seen_at = fresh
        session.add(fresh_event)
        session.commit()

        assert close_stale(session) == 1
        session.refresh(stale_event)
        session.refresh(fresh_event)
        assert stale_event.tracking_state == "ended"
        assert fresh_event.tracking_state == "ongoing"


def test_backfill_is_idempotent():
    init_db()
    base = datetime(2020, 2, 1, 4, 0, tzinfo=UTC)
    with Session(engine) as session:
        event, source = _seed_event(session, "track-backfill", first_seen=base)
        _article(session, event, source, 1, base)
        _article(session, event, source, 2, base + timedelta(days=1))
        _article(session, event, source, 3, base + timedelta(days=2))
        event.last_seen_at = base + timedelta(days=2)
        session.add(event)
        session.commit()

        first = backfill(session)
        assert first["updates"] >= 1
        session.refresh(event)
        assert event.update_count == 2
        assert event.tracking_state == "ended"

        before = session.exec(select(EventUpdate).where(EventUpdate.event_id == event.id)).all()
        second = backfill(session)
        after = session.exec(select(EventUpdate).where(EventUpdate.event_id == event.id)).all()
        assert len(after) == len(before)
        assert second["updates"] == 0


def test_correction_appends_update_without_articles():
    init_db()
    now = datetime.now(UTC)
    with Session(engine) as session:
        event, _ = _seed_event(session, "track-correction", first_seen=now)
        record_correction(session, event.id, "人工拆出 1 篇报道")
        session.refresh(event)
        assert event.update_count == 1
        row = session.exec(select(EventUpdate).where(EventUpdate.event_id == event.id)).first()
        assert row is not None
        assert row.kind == "correction"
        assert row.article_ids_json == ""
