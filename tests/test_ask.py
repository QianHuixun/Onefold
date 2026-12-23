"""追问：只从原文取材、引用校验、日志。"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlmodel import Session, select

from app.db import engine, init_db
from app.models import Article, ArticleEvent, AskLog, Event, Source, Topic
from app.pipeline.ask import ask, daily_count


def _seed(session: Session, slug: str = "ask-a") -> Event:
    now = datetime.now(UTC)
    topic = Topic(slug=slug, name="追问测试")
    session.add(topic)
    session.commit()
    source = Source(topic_id=topic.id, name="量子位", feed_url=f"https://example.com/{slug}")
    session.add(source)
    session.commit()
    event = Event(
        topic_id=topic.id,
        title="Gemini 发布",
        summary="谷歌发布 Gemini。",
        first_seen_at=now,
        last_seen_at=now,
        article_count=2,
        source_count=1,
    )
    session.add(event)
    session.commit()

    for index, body in enumerate(
        [
            "量子位在十一月十二日首先报道了 Gemini 4 Carbon。价格是每月 20 美元。",
            "另一家媒体也提到了 Gemini 4 Carbon，但没有给出价格。",
        ]
    ):
        article = Article(
            topic_id=topic.id,
            source_id=source.id,
            title=f"报道 {index}",
            url=f"https://example.com/{slug}/{index}",
            url_hash=f"{slug}-{index}",
            content=body,
            content_length=len(body),
            published_at=now,
        )
        session.add(article)
        session.commit()
        session.add(ArticleEvent(article_id=article.id, event_id=event.id, similarity=1.0))
    session.commit()
    return event


def test_ask_returns_valid_citation_only(monkeypatch):
    from app import llm

    init_db()
    with Session(engine) as session:
        event = _seed(session, "ask-valid")

        def fake_chat_json(messages, **kwargs):
            return (
                {
                    "answer": "最早是量子位在十一月十二日报道的 [S1]。价格每月 20 美元 [S1]。",
                    "citations": ["S1", "S99"],
                    "unanswered": False,
                },
                {"in": 800, "out": 120},
            )

        monkeypatch.setattr(llm, "available", lambda: True)
        monkeypatch.setattr(llm, "chat_json", fake_chat_json)

        result = ask(session, event, "谁最先报道的？", [], "ip-hash")
        assert result["unanswered"] is False
        assert result["citations"]
        assert result["citations"][0]["id"] == "S1"
        assert all(item["id"] != "S99" for item in result["citations"])

        log = session.exec(select(AskLog).where(AskLog.event_id == event.id)).first()
        assert log is not None
        assert log.ip_hash == "ip-hash"
        assert log.tokens_in == 800
        assert daily_count(session) >= 1


def test_ask_without_material_is_unanswered(monkeypatch):
    from app import llm
    from app.pipeline import ask as ask_mod

    init_db()
    with Session(engine) as session:
        event = _seed(session, "ask-empty")
        monkeypatch.setattr(llm, "available", lambda: True)
        # 让上下文为空，确保不调用模型
        monkeypatch.setattr(ask_mod, "_context", lambda rows, question: ("", {}))
        result = ask(session, event, "这件事怎么样？", [], "")
        assert result["unanswered"] is True
        assert result["citations"] == []
        assert "没有" in result["answer"]
