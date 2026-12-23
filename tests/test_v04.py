"""v0.4 新功能测试：实体脉络、每周风向、信源画像、RSS Feed 与后台可观测性。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from xml.etree import ElementTree as ET

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.config import ADMIN_TOKEN
from app.db import engine
from app.main import app
from app.models import Article, ArticleEvent, AskLog, Event, Source, StoryClaim, Topic
from app.pipeline.entities import extract_pending
from app.pipeline.radar import annotate_event_articles, compute_source_radar
from app.pipeline.weekly import generate_weekly


def _seed_sample() -> tuple[int, int]:
    now = datetime.now(UTC)
    with Session(engine) as session:
        topic = Topic(slug="ai", name="AI", description="test")
        session.add(topic)
        session.commit()
        session.refresh(topic)

        s1 = Source(topic_id=topic.id, name="量子位", feed_url="https://example.com/1.xml")
        s2 = Source(topic_id=topic.id, name="TechCrunch", feed_url="https://example.com/2.xml")
        session.add(s1)
        session.add(s2)
        session.commit()
        session.refresh(s1)
        session.refresh(s2)

        e1 = Event(
            topic_id=topic.id,
            title="谷歌发布 Gemini 4 Carbon",
            summary="谷歌发布 Gemini 4 Carbon，推理成本下降。",
            first_seen_at=now - timedelta(hours=4),
            last_seen_at=now - timedelta(hours=2),
            article_count=2,
            source_count=2,
            story="谷歌今日正式发布了 Gemini 4 Carbon 模型。",
            story_meta='{"tokens_in": 1000, "tokens_out": 500, "cost": 0.002}',
        )
        e2 = Event(
            topic_id=topic.id,
            title="谷歌开源新工具链",
            summary="谷歌发布新开源工具。",
            first_seen_at=now - timedelta(days=1),
            last_seen_at=now - timedelta(days=1),
            article_count=1,
            source_count=1,
        )
        session.add(e1)
        session.add(e2)
        session.commit()
        session.refresh(e1)
        session.refresh(e2)

        a1 = Article(
            topic_id=topic.id,
            source_id=s1.id,
            title="谷歌发布 Gemini 4 Carbon，价格砍四成",
            url="https://example.com/a1",
            url_hash="h1",
            content="谷歌发布 Gemini 4 Carbon 模型，API 价格下降 40%。",
            content_length=40,
            published_at=now - timedelta(hours=4),
        )
        a2 = Article(
            topic_id=topic.id,
            source_id=s2.id,
            title="Google ships Gemini 4 Carbon",
            url="https://example.com/a2",
            url_hash="h2",
            content="Google launched Gemini 4 Carbon for developers.",
            content_length=48,
            published_at=now - timedelta(hours=2),
        )
        a3 = Article(
            topic_id=topic.id,
            source_id=s1.id,
            title="谷歌开源工具链细节",
            url="https://example.com/a3",
            url_hash="h3",
            content="架构细节与基准测试结果公布。",
            content_length=20,
            published_at=now - timedelta(days=1),
        )
        session.add(a1)
        session.add(a2)
        session.add(a3)
        session.commit()
        session.refresh(a1)
        session.refresh(a2)
        session.refresh(a3)

        session.add(ArticleEvent(article_id=a1.id, event_id=e1.id, similarity=0.95))
        session.add(ArticleEvent(article_id=a2.id, event_id=e1.id, similarity=0.90))
        session.add(ArticleEvent(article_id=a3.id, event_id=e2.id, similarity=1.0))

        session.add(AskLog(event_id=e1.id, question="价格多少？", answer="下降四成", unanswered=False, tokens_in=200, tokens_out=50))
        session.add(AskLog(event_id=e1.id, question="谁负责？", answer="未提及", unanswered=True, tokens_in=200, tokens_out=30))
        session.add(StoryClaim(event_id=e1.id, ordinal=1, start=0, end=10, text="谷歌发布模型", status="supported"))
        session.commit()
        return e1.id, e2.id


def test_entities_and_timeline():
    _seed_sample()
    with Session(engine) as session:
        stats = extract_pending(session, limit=10)
        assert stats["processed"] == 2
        assert stats["linked"] >= 2

    client = TestClient(app)
    entities = client.get("/api/entities").json()
    assert len(entities) >= 1
    slug = entities[0]["slug"]

    detail = client.get(f"/api/entities/{slug}")
    assert detail.status_code == 200
    assert detail.json()["event_count"] >= 1


def test_weekly_and_trends():
    _seed_sample()
    with Session(engine) as session:
        extract_pending(session, limit=10)
        res = generate_weekly(session, force=True)
        assert res["status"] == "ok"

    client = TestClient(app)
    weekly = client.get("/api/weekly")
    assert weekly.status_code == 200
    assert weekly.json()["event_count"] == 2

    trends = client.get("/api/trends?days=7")
    assert trends.status_code == 200
    body = trends.json()
    assert len(body["days"]) == 7
    assert len(body["top_events"]) == 2


def test_radar_and_annotate():
    e1_id, _ = _seed_sample()
    with Session(engine) as session:
        radar = compute_source_radar(session)
        by_name = {r["name"]: r for r in radar}
        assert by_name["量子位"]["first_count"] == 1
        assert by_name["量子位"]["exclusive_count"] == 1
        assert by_name["TechCrunch"]["avg_lag_hours"] == 2.0

        res = annotate_event_articles(session, e1_id)
        assert res["updated"] == 2

    client = TestClient(app)
    resp = client.get("/api/sources/radar")
    assert resp.status_code == 200
    assert len(resp.json()) == 2


def test_rss_feed_and_observability():
    _seed_sample()
    client = TestClient(app)

    rss = client.get("/feed.xml")
    assert rss.status_code == 200
    assert "application/rss+xml" in rss.headers["content-type"]
    root = ET.fromstring(rss.text)
    items = root.findall("./channel/item")
    assert len(items) == 2

    unauth = client.get("/api/admin/observability")
    assert unauth.status_code in (401, 403)

    obs = client.get("/api/admin/observability", headers={"X-Admin-Token": ADMIN_TOKEN})
    assert obs.status_code == 200
    data = obs.json()
    assert data["ask"]["total"] == 2
    assert data["ask"]["unanswered"] == 1
    assert data["claims"]["total"] == 1
    assert data["llm_cost"]["total"] > 0
