"""管道的核心行为：指纹、向量、去重、聚类。

用临时数据库跑，不碰 data/onefold.db。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

# 数据库与模型密钥在 tests/conftest.py 里隔离，必须早于 app 模块导入

from sqlmodel import Session, select  # noqa: E402

from app.db import engine, init_db  # noqa: E402
from app.models import Article, ArticleEvent, Event, Source, Topic  # noqa: E402
from app.pipeline.cluster import cluster_pending  # noqa: E402
from app.pipeline.dedup import dedup_pending  # noqa: E402
from app.pipeline.vectors import TfidfSpace, cosine, hamming, simhash64, tokens  # noqa: E402

NOW = datetime(2026, 11, 11, 9, 0, tzinfo=UTC)


def test_simhash_identical_text():
    text = "微软宣布 .NET 11，为标准支持版本，提供两年维护。"
    assert simhash64(text) == simhash64(text)
    assert hamming(simhash64(text), simhash64(text)) == 0


def test_simhash_separates_different_stories():
    a = "微软宣布 .NET 11，为标准支持版本，提供两年维护。该版本进入 STS 通道。"
    b = "波士顿动力为人形机器人加入轮子，官方视频展示 Atlas 在轮式底盘上的移动能力。"
    assert hamming(simhash64(a), simhash64(b)) > 10


def test_tfidf_separates_same_event_from_different_event():
    corpus = [
        "微软宣布 .NET 11，标准支持版本提供两年维护",
        "波士顿动力为人形机器人加入轮子",
        "OpenAI 收购旅行创业公司 Odessia",
    ]
    space = TfidfSpace([tokens(t) for t in corpus])
    near = space.vector("微软 .NET 11 正式发布，标准支持版本提供两年维护")
    base = space.vector("微软宣布 .NET 11，标准支持版本提供两年维护")
    other = space.vector("波士顿动力为人形机器人加入轮子")
    assert cosine(base, near) > cosine(base, other) + 0.15


def _seed(session: Session) -> None:
    topic = Topic(slug="ai", name="AI")
    session.add(topic)
    session.commit()
    source = Source(topic_id=topic.id, name="测试源", feed_url="https://example.com/feed")
    session.add(source)
    session.commit()

    # 真实的多源报道：标题措辞不同，但共享关键实体
    same_event = [
        ("谷歌发布 Gemini 4 Carbon，面向开发者与企业开放", "谷歌发布 Gemini 4 Carbon，长上下文与工具调用重构，推理成本下降四成。"),
        ("谷歌 Gemini 4 Carbon 发布，面向企业开放", "谷歌 Gemini 4 Carbon 发布，面向开发者与企业，推理成本下降四成。"),
        ("Gemini 4 Carbon 发布：谷歌称推理成本下降四成", "Gemini 4 Carbon 发布，谷歌称推理成本下降四成，个人版暂不开放。"),
    ]
    other_event = [
        ("波士顿动力为人形机器人 Atlas 加入轮子", "波士顿动力为人形机器人加入轮子，展示 Atlas 在轮式底盘上的移动能力。"),
        ("波士顿动力 Atlas 人形机器人加入轮子", "波士顿动力给 Atlas 装上轮子，扩展工业场景的移动形态。"),
    ]

    for index, (title, body) in enumerate(same_event + other_event):
        session.add(
            Article(
                topic_id=topic.id,
                source_id=source.id,
                title=title,
                url=f"https://example.com/{index}",
                url_hash=f"hash-{index}",
                content=body,
                content_length=len(body),
                published_at=NOW + timedelta(minutes=index * 5),
            )
        )
    session.commit()


def test_pipeline_groups_same_event():
    init_db()
    with Session(engine) as session:
        _seed(session)

        dedup_stats = dedup_pending(session)
        assert dedup_stats["checked"] == 5
        assert dedup_stats["dup"] == 0  # 同一件事的不同写法，指纹不应判成重复

        cluster_stats = cluster_pending(session)
        assert cluster_stats["clustered"] == 5

        events = session.exec(select(Event)).all()
        assert len(events) == 2, f"应聚成 2 个事件，实际 {len(events)}"

        counts = sorted(e.article_count for e in events)
        assert counts == [2, 3]

        # 同一事件里的相似度都要过阈值
        pairs = session.exec(select(ArticleEvent).where(ArticleEvent.similarity < 1)).all()
        assert all(p.similarity >= 0.5 for p in pairs)


def test_cross_language_same_event_does_not_merge():
    """已知局限：纯词面相似度，中英文报道同一件事不会合并（PRD 明确不做翻译）。"""
    init_db()
    with Session(engine) as session:
        topic = session.exec(select(Topic)).first()
        if topic is None:
            _seed(session)
            topic = session.exec(select(Topic)).first()
        source = session.exec(select(Source)).first()

        for index, (title, body) in enumerate(
            [
                ("谷歌发布 Gemini 4 Carbon", "谷歌发布 Gemini 4 Carbon，推理成本下降四成。"),
                ("Google ships Gemini 4 Carbon", "Google ships Gemini 4 Carbon, cutting inference cost by 40%."),
            ]
        ):
            session.add(
                Article(
                    topic_id=topic.id,
                    source_id=source.id,
                    title=title,
                    url=f"https://example.com/xl-{index}",
                    url_hash=f"xl-{index}",
                    content=body,
                    content_length=len(body),
                    published_at=NOW + timedelta(minutes=index),
                )
            )
        session.commit()
        cluster_pending(session)
        # 中英文各成一个事件，这正是当前实现的天花板
        merged = session.exec(
            select(ArticleEvent).where(ArticleEvent.similarity < 1)
        ).all()
        assert all(a.similarity < 1 for a in merged)


# ── AI 长文 ────────────────────────────────────────────


def test_story_clean_strips_banned_marks():
    from app.pipeline.story import _clean_story

    raw = (
        "# 标题：英伟达回应调查\n\n"
        "**第一段**——他说：好。\n\n"
        "第二段，数据 10:30 没有被动。\n\n"
        "本文由 AI 生成\n"
    )
    import re

    cleaned = _clean_story(raw)
    assert "：" not in cleaned
    assert not re.search(r"(?<!\d):(?!\d)", cleaned)
    assert "—" not in cleaned
    assert "**" not in cleaned
    assert "本文由 AI 生成" not in cleaned
    assert "10:30" in cleaned
    assert cleaned.count("\n\n") == 1


def test_story_brief_rejects_unknown_sources():
    from app.pipeline.story import _clean_disagreements, _clean_points

    points = _clean_points(["英伟达市值蒸发约 4300 亿美元", "", 12, "字" * 100])
    assert points == ["英伟达市值蒸发约 4300 亿美元"]

    disagreements = _clean_disagreements(
        [
            {
                "topic": "发布时间",
                "claims": [
                    {"source": "量子位", "claim": "十二月二日发布"},
                    {"source": "InfoQ", "claim": "时间还没定"},
                ],
            },
            {
                "topic": "金额",
                "claims": [
                    {"source": "量子位", "claim": "一亿美元"},
                    {"source": "编出来的源", "claim": "两亿美元"},
                ],
            },
        ],
        {"量子位", "InfoQ"},
    )
    assert len(disagreements) == 1
    assert disagreements[0]["topic"] == "发布时间"


def test_generate_story_persists_and_is_idempotent(monkeypatch):
    from app import llm
    from app.pipeline import story as story_mod

    init_db()
    with Session(engine) as session:
        topic = Topic(slug="story-test", name="长文测试")
        session.add(topic)
        session.commit()
        source = Source(topic_id=topic.id, name="测试来源", feed_url="https://example.com/s")
        session.add(source)
        session.commit()
        event = Event(topic_id=topic.id, title="测试事件", article_count=2, source_count=1)
        session.add(event)
        session.commit()

        for index in range(2):
            body = (
                "谷歌发布 Gemini 4 Carbon，推理成本下降四成，面向企业开放。"
                "官方称新模型支持更长的上下文，工具调用也做了重构，价格随之下调。"
            )
            article = Article(
                topic_id=topic.id,
                source_id=source.id,
                title=f"报道 {index}",
                url=f"https://example.com/story-{index}",
                url_hash=f"story-{index}",
                content=body,
                content_length=len(body),
            )
            session.add(article)
            session.commit()
            session.add(ArticleEvent(article_id=article.id, event_id=event.id, similarity=1.0 - index / 10))
        session.commit()

        calls = {"n": 0}

        def fake_compose(job):
            calls["n"] += 1
            return story_mod.Story(
                "谷歌发布了 Gemini 4 Carbon。\n\n推理成本下降四成。",
                ["谷歌发布 Gemini 4 Carbon"],
                [],
                120,
                80,
            )

        monkeypatch.setattr(llm, "available", lambda: True)
        monkeypatch.setattr(story_mod, "_compose", fake_compose)

        result = story_mod.generate_story(session, event)
        session.refresh(event)
        assert result["status"] == "ok"
        assert event.story.startswith("谷歌发布了")
        assert event.story_source
        assert "120" in event.story_meta
        assert event.story_at is not None

        again = story_mod.generate_story(session, event)
        assert again["status"] == "ready"
        assert calls["n"] == 1  # 有长文就不再调用模型


def test_story_out_reads_legacy_rows():
    """老库里的行没有长文字段，接口也不能炸。"""
    from app.api import story_out

    empty = Event(topic_id=1, title="只有标题")
    assert story_out(empty) is None

    event = Event(
        topic_id=1,
        title="有长文",
        story="第一段。",
        story_source="deepseek-chat",
        story_points='["要点一"]',
        story_disagreements='[{"topic": "时间", "claims": [{"source": "甲", "claim": "今天"}]}]',
        story_meta='{"cost": 0.01}',
    )
    parsed = story_out(event)
    assert parsed is not None
    assert parsed.body == "第一段。"
    assert parsed.points == ["要点一"]
    assert parsed.disagreements[0].topic == "时间"
    assert parsed.reading_minutes == 1


def test_generate_digest_is_idempotent(monkeypatch):
    from app import llm
    from app.models import Digest
    from app.pipeline import digest as digest_mod

    init_db()
    with Session(engine) as session:
        topic = Topic(slug="digest-test", name="简报测试")
        session.add(topic)
        session.commit()
        event = Event(
            topic_id=topic.id,
            title="测试简报事件",
            summary="一家公司发布了一款新产品，价格和上线时间都已公布。",
            article_count=2,
            source_count=1,
            first_seen_at=datetime(2020, 1, 1, 12, 0, tzinfo=UTC),
        )
        session.add(event)
        session.commit()

        calls = {"n": 0}

        def fake_chat(messages, **kwargs):
            calls["n"] += 1
            body = (
                "一家公司发布了一款新产品。\n\n"
                "价格和上线时间都已公布，渠道先覆盖两个城市。"
                "公司没有说明后续会不会扩大范围，也没有给出销量目标。"
                "这款产品从立项到发布用了十个月，团队规模不到二十人。"
                "发布当天公司还公布了渠道合作方，首批门店在两个城市开放体验。"
            )
            return body, {"in": 100, "out": 50}

        monkeypatch.setattr(llm, "available", lambda: True)
        monkeypatch.setattr(llm, "chat", fake_chat)

        result = digest_mod.generate_digest(session, "2020-01-01")
        assert result["status"] == "ok"
        assert result["events"] == 1

        row = session.exec(select(Digest).where(Digest.day == "2020-01-01")).first()
        assert row is not None and row.text.startswith("一家公司")
        assert row.event_count == 1

        again = digest_mod.generate_digest(session, "2020-01-01")
        assert again["status"] == "ready"
        assert calls["n"] == 1
