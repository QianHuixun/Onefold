"""八张表：Topic / Source / Article / Event / ArticleEvent / FetchLog / EvalPair / Digest。

字段与 docs/PRD.md 第 8 节一一对应，新增字段请同步改 PRD。
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(UTC)


class Topic(SQLModel, table=True):
    __tablename__ = "topic"

    id: int | None = Field(default=None, primary_key=True)
    slug: str = Field(index=True, unique=True, max_length=40)
    name: str = Field(max_length=80)
    description: str = ""
    # {simhash_threshold, cosine_threshold, time_window_hours, summary_prompt}
    config_json: str = "{}"
    created_at: datetime = Field(default_factory=utcnow)


class Source(SQLModel, table=True):
    __tablename__ = "source"

    id: int | None = Field(default=None, primary_key=True)
    topic_id: int = Field(foreign_key="topic.id", index=True)
    name: str = Field(max_length=80)
    feed_url: str
    type: str = Field(default="rss", max_length=20)
    enabled: bool = True
    last_fetch_at: datetime | None = None
    fail_count: int = 0


class Article(SQLModel, table=True):
    __tablename__ = "article"

    id: int | None = Field(default=None, primary_key=True)
    topic_id: int = Field(foreign_key="topic.id", index=True)
    source_id: int = Field(foreign_key="source.id", index=True)
    title: str
    url: str
    # URL 归一化后的哈希，幂等键
    url_hash: str = Field(index=True, unique=True, max_length=40)
    author: str = ""
    content: str = ""
    content_length: int = 0
    published_at: datetime | None = None
    fetched_at: datetime = Field(default_factory=utcnow)
    simhash: int | None = None
    # jieba 预分词结果，供 FTS5 索引
    search_text: str = ""
    status: str = Field(default="ok", max_length=20)
    # 信源视角与外媒双语对照（Media Radar）
    angle: str = Field(default="", max_length=30)
    title_zh: str = ""
    lead_zh: str = ""


class Event(SQLModel, table=True):
    __tablename__ = "event"

    id: int | None = Field(default=None, primary_key=True)
    topic_id: int = Field(foreign_key="topic.id", index=True)
    title: str
    summary: str = ""
    # 摘要来源：deepseek-chat / extractive / ""
    summary_source: str = Field(default="", max_length=40)
    first_seen_at: datetime = Field(default_factory=utcnow, index=True)
    last_seen_at: datetime = Field(default_factory=utcnow)
    article_count: int = 0
    source_count: int = 0
    status: str = Field(default="ok", max_length=20)

    # 事件追踪：有新报道并回时记一次更新
    tracking_state: str = Field(default="closed", max_length=20)
    update_count: int = 0
    last_update_at: datetime | None = None
    story_stale: bool = False

    # AI 长文：多源报道写成的正文，段落之间空行
    story: str = ""
    # 写作模型；空串表示还没生成
    story_source: str = Field(default="", max_length=40)
    # 正文之外的阅读辅助，都是 JSON 文本，前端解析
    story_points: str = ""
    story_disagreements: str = ""
    story_meta: str = "{}"
    story_at: datetime | None = None


class ArticleEvent(SQLModel, table=True):
    __tablename__ = "article_event"

    article_id: int = Field(foreign_key="article.id", primary_key=True)
    event_id: int = Field(foreign_key="event.id", primary_key=True, index=True)
    similarity: float = 0.0


class FetchLog(SQLModel, table=True):
    __tablename__ = "fetch_log"

    id: int | None = Field(default=None, primary_key=True)
    source_id: int = Field(foreign_key="source.id", index=True)
    started_at: datetime = Field(default_factory=utcnow)
    finished_at: datetime | None = None
    new_count: int = 0
    dup_count: int = 0
    error: str = ""


class EvalPair(SQLModel, table=True):
    """人工标注对：两篇文章是否同一事件。阈值实验台用。"""

    __tablename__ = "eval_pair"

    id: int | None = Field(default=None, primary_key=True)
    topic_id: int = Field(foreign_key="topic.id", index=True)
    article_a: int = Field(foreign_key="article.id", index=True)
    article_b: int = Field(foreign_key="article.id", index=True)
    similarity: float = 0.0
    # None 未标注；1 同一事件；0 不是
    label: int | None = None
    # 自动预标注的对，需要人工复核
    auto: bool = False
    created_at: datetime = Field(default_factory=utcnow)


class EventUpdate(SQLModel, table=True):
    """事件的一次更新。一次管道运行只记一条，seq 从 1 开始。"""

    __tablename__ = "event_update"
    __table_args__ = (UniqueConstraint("event_id", "seq", name="uq_event_update_seq"),)

    id: int | None = Field(default=None, primary_key=True)
    event_id: int = Field(foreign_key="event.id", index=True)
    seq: int = 0
    kind: str = Field(default="new_articles", max_length=20)
    occurred_at: datetime = Field(default_factory=utcnow)
    article_ids_json: str = ""
    headline: str = ""
    points_json: str = ""
    meta_json: str = "{}"
    created_at: datetime = Field(default_factory=utcnow)


class StoryClaim(SQLModel, table=True):
    """长文逐句核查：一句一行，证据是原文里的真实句子。"""

    __tablename__ = "story_claim"
    __table_args__ = (UniqueConstraint("event_id", "ordinal", name="uq_story_claim"),)

    id: int | None = Field(default=None, primary_key=True)
    event_id: int = Field(foreign_key="event.id", index=True)
    ordinal: int = 0
    start: int = 0
    end: int = 0
    text: str = ""
    status: str = Field(default="unsupported", max_length=20)
    evidence_json: str = ""
    method: str = Field(default="retrieval+llm", max_length=40)
    story_at: datetime | None = None
    created_at: datetime = Field(default_factory=utcnow)


class AskLog(SQLModel, table=True):
    """追问日志：记成本、做评测，不对外。"""

    __tablename__ = "ask_log"

    id: int | None = Field(default=None, primary_key=True)
    event_id: int = Field(foreign_key="event.id", index=True)
    question: str = ""
    answer: str = ""
    citations_json: str = ""
    unanswered: bool = False
    tokens_in: int = 0
    tokens_out: int = 0
    ip_hash: str = Field(default="", max_length=64)
    created_at: datetime = Field(default_factory=utcnow)


class Digest(SQLModel, table=True):
    """每日简报：把当天的事件再压成一篇短稿，一天一条。"""

    __tablename__ = "digest"

    id: int | None = Field(default=None, primary_key=True)
    # 本地日期，形如 2026-12-01
    day: str = Field(index=True, unique=True, max_length=10)
    text: str = ""
    model: str = Field(default="", max_length=40)
    event_count: int = 0
    meta: str = "{}"
    created_at: datetime = Field(default_factory=utcnow)


class Entity(SQLModel, table=True):
    """核心实体（公司 / 模型 / 技术 / 人物），用于串联跨事件时间线。"""

    __tablename__ = "entity"

    id: int | None = Field(default=None, primary_key=True)
    slug: str = Field(index=True, unique=True, max_length=80)
    name: str = Field(max_length=80)
    kind: str = Field(default="other", max_length=20)
    event_count: int = 0
    created_at: datetime = Field(default_factory=utcnow)


class EventEntity(SQLModel, table=True):
    """事件与实体的多对多关联。"""

    __tablename__ = "event_entity"

    event_id: int = Field(foreign_key="event.id", primary_key=True)
    entity_id: int = Field(foreign_key="entity.id", primary_key=True, index=True)


class WeeklyDigest(SQLModel, table=True):
    """每周风向简报：按周汇总热点事件与实体趋势。"""

    __tablename__ = "weekly_digest"

    id: int | None = Field(default=None, primary_key=True)
    week: str = Field(index=True, unique=True, max_length=12)
    start_day: str = Field(default="", max_length=10)
    end_day: str = Field(default="", max_length=10)
    text: str = ""
    highlights_json: str = "[]"
    top_entities_json: str = "[]"
    model: str = Field(default="", max_length=40)
    event_count: int = 0
    meta: str = "{}"
    created_at: datetime = Field(default_factory=utcnow)
