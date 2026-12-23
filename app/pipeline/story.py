"""事件长文：把同一件事的多家报道写成一篇中文文章。

一次生成两样东西：

1. 正文：按 app/prompts/story_system.md 的写作规则，从多源材料写成；
2. 阅读辅助：要点与各家说法的分歧，走 JSON 模式单独要一次。

两条调用互相独立，第二条失败不影响正文。所有字段都落库，前端不用每次
生成，也不需要跳去原文才能读完一件事。
"""

from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlmodel import Session, select

from .. import llm, prompts
from ..config import LLM_MODEL, LLM_STORY_TIMEOUT
from ..models import Article, ArticleEvent, Event, Source

# 材料上限：来源一多，正文容易被转述稿和站点模板带偏
MAX_ARTICLES = 6
ARTICLE_CHARS = 1400
BRIEF_ARTICLE_CHARS = 900

_MARKER = re.compile(r"^(本文由[^。]{0,20}生成[。！]?|（完）|\(完\)|全文完)$")
_TITLE_LINE = re.compile(r"(?m)^(标题|题目)[：:].*$")
_LABEL_PREFIX = re.compile(r"(?m)^(正文|摘要)[：:]\s*")


@dataclass
class Story:
    body: str
    points: list[str]
    disagreements: list[dict]
    tokens_in: int
    tokens_out: int
    model: str = LLM_MODEL


@dataclass
class _Job:
    event_id: int
    material: str
    brief_material: str
    sources: list[str]


def _article_rows(session: Session, event_id: int) -> list[tuple[Article, str]]:
    rows = session.exec(
        select(Article, Source.name)
        .join(ArticleEvent, ArticleEvent.article_id == Article.id)
        .join(Source, Source.id == Article.source_id)
        .where(ArticleEvent.event_id == event_id)
        .order_by(ArticleEvent.similarity.desc())
    ).all()
    return [(a, name) for a, name in rows]


def _material(rows: list[tuple[Article, str]], chars: int) -> str:
    blocks = []
    for article, name in rows[:MAX_ARTICLES]:
        body = re.sub(r"<[^>]+>", " ", article.content or "")
        body = re.sub(r"\s+", " ", unescape(body)).strip()
        if len(body) < 40:
            continue
        blocks.append(f"【{name}】{article.title}\n{body[:chars]}")
    return "\n\n".join(blocks)


def _target_length(source_count: int) -> tuple[int, int]:
    if source_count <= 1:
        return 500, 700
    if source_count <= 3:
        return 650, 850
    return 800, 1100


def _clean_story(text: str) -> str:
    """把模型可能带出来的 markdown、冒号、破折号清掉，返回段落用空行分隔的正文。"""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"(?m)^```.*$|^```$", "", text)
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"(?m)^#{1,6}\s*", "", text)
    text = _TITLE_LINE.sub("", text)
    text = _LABEL_PREFIX.sub("", text)

    # 破折号在这里没有正当用途，统一换成逗号
    text = text.replace("——", "，").replace("—", "，").replace("–", "，")
    # 冒号只保留在时间（10:30）和网址里
    text = re.sub(r"(?<!http)(?<!https)(?<!\d)[：:](?!//)(?!\d)", "，", text)
    text = re.sub(r"[，,]{2,}", "，", text)
    text = re.sub(r"，([。！？])", r"\1", text)
    text = re.sub(r"(?m)^[，、；：\s]+", "", text)

    blocks = [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip()]
    if len(blocks) == 1:
        blocks = [b.strip() for b in text.split("\n") if b.strip()]
    blocks = [re.sub(r"[ \t]+", " ", b) for b in blocks]
    blocks = [b for b in blocks if not _MARKER.match(b)]
    return "\n\n".join(blocks)


def _clean_points(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    out: list[str] = []
    for item in value:
        if not isinstance(item, str):
            continue
        text = item.strip().lstrip("-• ").strip()
        if 2 <= len(text) <= 80:
            out.append(text)
    return out[:5]


def _clean_disagreements(value: object, allowed: set[str]) -> list[dict]:
    if not isinstance(value, list):
        return []
    out: list[dict] = []
    for item in value[:3]:
        if not isinstance(item, dict):
            continue
        topic = str(item.get("topic", "")).strip()[:30]
        claims: list[dict] = []
        for claim in item.get("claims", [])[:4] if isinstance(item.get("claims"), list) else []:
            if not isinstance(claim, dict):
                continue
            source = str(claim.get("source", "")).strip()
            text = str(claim.get("claim", "")).strip()[:120]
            if source in allowed and text:
                claims.append({"source": source, "claim": text})
        if topic and len(claims) >= 2:
            out.append({"topic": topic, "claims": claims})
    return out


def _compose(job: _Job) -> Story:
    """两模型调用，不碰数据库，方便并发。"""
    system = prompts.load("story_system")
    low, high = _target_length(len(job.sources))
    paragraphs = 4 if len(job.sources) <= 2 else 5
    user = (
        f"材料来自 {len(job.sources)} 家来源。写一篇 {low} 到 {high} 字的文章，"
        f"分 {paragraphs} 到 {paragraphs + 1} 段，段落之间空一行。只输出正文。\n\n"
        f"{job.material}"
    )
    raw, usage = llm.chat(
        [{"role": "system", "content": system}, {"role": "user", "content": user}],
        temperature=0.55,
        max_tokens=2200,
        timeout=LLM_STORY_TIMEOUT,
    )
    body = _clean_story(raw)
    if len(body) < 150:
        raise llm.LLMError(f"正文过短，只有 {len(body)} 字")

    points: list[str] = []
    disagreements: list[dict] = []
    tokens_in = usage["in"]
    tokens_out = usage["out"]
    try:
        brief, brief_usage = llm.chat_json(
            [
                {"role": "system", "content": prompts.load("story_brief")},
                {"role": "user", "content": job.brief_material},
            ],
            temperature=0.1,
            max_tokens=800,
            timeout=LLM_STORY_TIMEOUT,
        )
        tokens_in += brief_usage["in"]
        tokens_out += brief_usage["out"]
        points = _clean_points(brief.get("points"))
        disagreements = _clean_disagreements(brief.get("disagreements"), set(job.sources))
    except llm.LLMError as exc:  # 要点失败不拖累正文
        print(f"  事件 {job.event_id} 要点抽取失败：{exc}")

    return Story(body, points, disagreements, tokens_in, tokens_out)


def _prepare(session: Session, event: Event) -> _Job | None:
    rows = _article_rows(session, event.id)
    if not rows:
        return None
    material = _material(rows, ARTICLE_CHARS)
    brief_material = _material(rows, BRIEF_ARTICLE_CHARS)
    if len(material) < 120:
        return None
    names: list[str] = []
    for _article, name in rows:
        if name and name not in names:
            names.append(name)
    return _Job(event.id, material, brief_material, names)


def has_material(session: Session, event: Event) -> bool:
    return _prepare(session, event) is not None


def _save(session: Session, event: Event, story: Story, sources: list[str]) -> None:
    event.story = story.body
    event.story_source = story.model
    event.story_points = json.dumps(story.points, ensure_ascii=False)
    event.story_disagreements = json.dumps(story.disagreements, ensure_ascii=False)
    event.story_meta = json.dumps(
        {
            "tokens_in": story.tokens_in,
            "tokens_out": story.tokens_out,
            "cost": round(llm.estimate_cost(story.tokens_in, story.tokens_out), 4),
            "sources": sources,
        },
        ensure_ascii=False,
    )
    event.story_at = datetime.now(UTC)
    event.story_stale = False
    session.add(event)
    session.commit()


def generate_story(session: Session, event: Event, *, force: bool = False) -> dict:
    """给单个事件写长文。返回 {status, event_id, ...}。"""
    if event.story and not force:
        return {"status": "ready", "event_id": event.id, "chars": len(event.story)}
    job = _prepare(session, event)
    if job is None:
        return {"status": "skipped", "event_id": event.id, "reason": "材料不足"}
    if not llm.available():
        return {"status": "unavailable", "event_id": event.id, "reason": "没有配置模型密钥"}

    try:
        story = _compose(job)
    except llm.LLMError as exc:
        return {"status": "failed", "event_id": event.id, "reason": str(exc)}

    _save(session, event, story, job.sources)
    return {
        "status": "ok",
        "event_id": event.id,
        "chars": len(story.body),
        "points": len(story.points),
        "disagreements": len(story.disagreements),
        "cost": round(llm.estimate_cost(story.tokens_in, story.tokens_out), 4),
    }


def generate_pending(
    session: Session,
    *,
    limit: int = 10,
    force: bool = False,
    workers: int = 3,
    stale_only: bool = False,
) -> dict:
    """给还没长文的事件批量生成，默认按时间从新到旧。

    stale_only=True 时只重写「有新报道、长文待更新」的事件。
    """
    stats = {
        "events": 0,
        "ok": 0,
        "failed": 0,
        "skipped": 0,
        "tokens_in": 0,
        "tokens_out": 0,
        "cost": 0.0,
    }
    query = select(Event).order_by(Event.first_seen_at.desc())
    if stale_only:
        query = query.where(Event.story_stale == True)  # noqa: E712
    elif not force:
        query = query.where(Event.story == "")
    events = session.exec(query.limit(limit)).all()

    jobs: list[tuple[Event, _Job]] = []
    for event in events:
        job = _prepare(session, event)
        if job is None:
            stats["skipped"] += 1
            continue
        jobs.append((event, job))

    stats["events"] = len(jobs)
    if not jobs:
        return stats
    if not llm.available():
        stats["failed"] = len(jobs)
        return stats

    def run(job: _Job) -> Story:
        return _compose(job)

    results: list[Story | None] = [None] * len(jobs)
    if workers <= 1:
        for index, (_event, job) in enumerate(jobs):
            try:
                results[index] = run(job)
            except Exception as exc:  # noqa: BLE001 - 单篇失败不拖垮整批
                print(f"  事件 {job.event_id} 生成失败：{type(exc).__name__} {exc}")
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(run, job): index for index, (_e, job) in enumerate(jobs)}
            for future, index in futures.items():
                try:
                    results[index] = future.result()
                except Exception as exc:  # noqa: BLE001
                    print(f"  事件 {jobs[index][1].event_id} 生成失败：{type(exc).__name__} {exc}")

    for index, (event, job) in enumerate(jobs):
        story = results[index]
        if story is None:
            stats["failed"] += 1
            continue
        _save(session, event, story, job.sources)
        stats["ok"] += 1
        stats["tokens_in"] += story.tokens_in
        stats["tokens_out"] += story.tokens_out

    stats["cost"] = round(llm.estimate_cost(int(stats["tokens_in"]), int(stats["tokens_out"])), 4)
    return stats


def generated_today(session: Session) -> int:
    """按本地自然日算额度，否则中国时区要到早上八点才重置。"""
    local_tz = datetime.now().astimezone().tzinfo
    start = datetime.now(local_tz).replace(hour=0, minute=0, second=0, microsecond=0)
    rows = session.exec(
        select(Event.story_at).where(Event.story_at >= start.astimezone(UTC))
    ).all()
    return len(rows)


# 简报模块复用同一套清洗规则
clean_prose = _clean_story
