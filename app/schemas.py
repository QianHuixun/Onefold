"""接口出参。只暴露前端需要的字段，正文不进列表。"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


class TopicOut(BaseModel):
    slug: str
    name: str


class EntityBrief(BaseModel):
    slug: str
    name: str
    kind: str = "other"


class EventOut(BaseModel):
    id: int
    title: str
    summary: str
    summary_source: str = ""
    topic_slug: str
    topic_name: str
    first_seen_at: datetime
    last_seen_at: datetime
    article_count: int
    source_count: int
    sources: list[str] = []
    entities: list[EntityBrief] = []
    # 已经有 AI 长文，列表里可以给个标记
    has_story: bool = False
    # 事件追踪
    tracking_state: str = "closed"
    update_count: int = 0
    last_update_at: datetime | None = None
    story_stale: bool = False


class EventPage(BaseModel):
    items: list[EventOut]
    total: int
    offset: int
    limit: int


class ArticleOut(BaseModel):
    id: int
    title: str
    url: str
    source_name: str
    published_at: datetime | None
    content_length: int
    similarity: float = 0.0
    angle: str = ""
    title_zh: str = ""
    lead_zh: str = ""


class DisagreementClaim(BaseModel):
    source: str
    claim: str


class Disagreement(BaseModel):
    topic: str
    claims: list[DisagreementClaim] = []


class StoryOut(BaseModel):
    body: str
    model: str = ""
    points: list[str] = []
    disagreements: list[Disagreement] = []
    generated_at: datetime | None = None
    reading_minutes: int = 0
    meta: dict = {}


class UpdatePoint(BaseModel):
    text: str
    sources: list[str] = []


class UpdateOut(BaseModel):
    seq: int
    at: datetime
    kind: str = "new_articles"
    headline: str = ""
    points: list[UpdatePoint] = []
    article_ids: list[int] = []
    created_at: datetime | None = None


class EventDetail(EventOut):
    articles: list[ArticleOut] = []
    story: StoryOut | None = None
    updates: list[UpdateOut] = []


class StatsOut(BaseModel):
    events: int
    sources: int
    articles: int
    updated_at: datetime | None


class SearchHit(BaseModel):
    kind: str  # event | article
    id: int
    title: str
    snippet: str
    source_name: str = ""
    url: str = ""
    published_at: datetime | None = None


class SearchOut(BaseModel):
    q: str
    hits: list[SearchHit]
    total: int


class SourcePublic(BaseModel):
    name: str
    topic: str
    articles: int


class DigestOut(BaseModel):
    day: str
    text: str
    model: str = ""
    event_count: int = 0
    created_at: datetime


class ClaimEvidenceOut(BaseModel):
    article_id: int
    source: str
    title: str = ""
    url: str = ""
    ordinal: int = 0
    sentence: str = ""


class ClaimOut(BaseModel):
    ordinal: int
    start: int
    end: int
    text: str
    status: str
    evidence: list[ClaimEvidenceOut] = []


class ClaimsOut(BaseModel):
    state: str  # ready / missing
    story_at: datetime | None = None
    summary: dict = {}
    claims: list[ClaimOut] = []


class AskCitation(BaseModel):
    id: str
    article_id: int
    source: str
    title: str = ""
    url: str = ""


class AskOut(BaseModel):
    answer: str
    citations: list[AskCitation] = []
    unanswered: bool = False
    remaining: int = 0


class EntityOut(EntityBrief):
    event_count: int = 0


class EntityDetailOut(EntityOut):
    events: list[EventOut] = []


class WeeklyDigestOut(BaseModel):
    week: str
    start_day: str
    end_day: str
    text: str
    highlights: list[str] = []
    top_entities: list[dict] = []
    model: str = ""
    event_count: int = 0
    created_at: datetime


class TrendsOut(BaseModel):
    days: list[dict] = []
    top_entities: list[dict] = []
    top_events: list[EventOut] = []


class SourceRadarOut(BaseModel):
    name: str
    topic: str
    enabled: bool = True
    articles: int = 0
    events: int = 0
    first_count: int = 0
    first_rate: float = 0.0
    exclusive_count: int = 0
    exclusive_rate: float = 0.0
    avg_lag_hours: float = 0.0
