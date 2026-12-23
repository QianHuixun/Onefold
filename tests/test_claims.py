"""句级核查：召回、模型判定、证据落库与失效。"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlmodel import Session

from app.db import engine, init_db
from app.models import Article, ArticleEvent, Event, Source, Topic
from app.pipeline.claims import generate_claims, load_claims


def _seed(session: Session, slug: str = "claims-test") -> tuple[Event, Article]:
    now = datetime.now(UTC)
    topic = Topic(slug=slug, name="核查测试")
    session.add(topic)
    session.commit()
    source = Source(topic_id=topic.id, name="核查来源", feed_url="https://example.com/claims")
    session.add(source)
    session.commit()

    event = Event(
        topic_id=topic.id,
        title="英伟达调查",
        summary="英伟达启动调查。",
        first_seen_at=now,
        last_seen_at=now,
        article_count=1,
        source_count=1,
        story="英伟达宣布启动独立调查。股价两日下跌了 4%。",
        story_at=now,
    )
    session.add(event)
    session.commit()

    body = (
        "英伟达宣布启动独立调查。股价两日下跌了 4%。公司没有说明调查何时结束。"
        "报道称调查由董事会独立进行，涉及公司与一名前高管之间的往来，"
        "监管机构已经收到相关材料，但尚未公布是否立案，投资者仍在等待更多细节。"
        "分析人士认为调查时间可能拉长，公司股价短期仍会波动，供应链伙伴也在评估影响，"
        "目前没有任何一方给出明确的时间表或结论。"
        "公司发言人在一份简短声明中表示，会配合调查并在合适的时候对外说明进展，"
        "但没有回答记者关于调查范围和人员安排的问题。"
    )
    article = Article(
        topic_id=topic.id,
        source_id=source.id,
        title="英伟达回应",
        url=f"https://example.com/claims/{slug}",
        url_hash=f"{slug}-1",
        content=body,
        content_length=len(body),
        published_at=now,
    )
    session.add(article)
    session.commit()
    session.add(ArticleEvent(article_id=article.id, event_id=event.id, similarity=1.0))
    session.commit()
    return event, article


def test_generate_claims_persists_evidence(monkeypatch):
    from app import llm

    init_db()
    with Session(engine) as session:
        event, article = _seed(session, "claims-a")

        def fake_chat_json(messages, **kwargs):
            key = f"S{article.id}-A1"
            return (
                {
                    "claims": [
                        {"i": 1, "status": "supported", "evidence": [key], "note": ""},
                        {"i": 2, "status": "partial", "evidence": [f"S{article.id}-A2"]},
                    ]
                },
                {"in": 500, "out": 80},
            )

        monkeypatch.setattr(llm, "available", lambda: True)
        monkeypatch.setattr(llm, "chat_json", fake_chat_json)
        monkeypatch.setattr("app.pipeline.claims._key", lambda sentence: f"S{sentence.article_id}-A{sentence.ordinal}")

        result = generate_claims(session, event)
        assert result["status"] == "ok"
        assert result["claims"] == 2
        assert result["supported"] == 1
        assert result["partial"] == 1

        rows = load_claims(session, event)
        assert rows is not None
        assert [row.ordinal for row in rows] == [1, 2]
        assert rows[0].status == "supported"
        assert "英伟达宣布" in rows[0].evidence_json
        assert rows[1].status == "partial"


def test_claims_invalidate_when_story_changes(monkeypatch):
    from app import llm

    init_db()
    with Session(engine) as session:
        event, article = _seed(session, "claims-b")

        def fake_chat_json(messages, **kwargs):
            return (
                {"claims": [{"i": 1, "status": "supported", "evidence": [f"S{article.id}-A1"]}, {"i": 2, "status": "unsupported", "evidence": []}]},
                {"in": 100, "out": 20},
            )

        monkeypatch.setattr(llm, "available", lambda: True)
        monkeypatch.setattr(llm, "chat_json", fake_chat_json)
        monkeypatch.setattr("app.pipeline.claims._key", lambda sentence: f"S{sentence.article_id}-A{sentence.ordinal}")

        generate_claims(session, event)
        assert load_claims(session, event) is not None

        event.story = event.story + "\n\n后来又有一句新话。"
        event.story_at = datetime.now(UTC)
        session.add(event)
        session.commit()
        assert load_claims(session, event) is None
