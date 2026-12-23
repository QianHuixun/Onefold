"""实体抽取：为事件提取核心实体，串联跨事件时间线（Storylines）。"""

from __future__ import annotations

import hashlib
import re
from collections import Counter

from sqlmodel import Session, delete, func, select

from .. import llm, prompts
from ..models import Article, ArticleEvent, Entity, Event, EventEntity

KINDS = {"company", "model", "tech", "person", "other"}
_ASCII_TOKEN = re.compile(r"\b[A-Za-z][A-Za-z0-9.+-]{1,24}\b")
_STOP_ASCII = {
    "AI", "API", "RSS", "URL", "HTTP", "HTTPS", "JSON", "HTML", "XML",
    "The", "This", "That", "With", "From", "Into", "For", "And", "Are",
    "Not", "New", "Now", "Has", "Have", "Will", "More", "Than",
}
_KNOWN_ZH = (
    ("谷歌", "company"),
    ("微软", "company"),
    ("苹果", "company"),
    ("亚马逊", "company"),
    ("英伟达", "company"),
    ("特斯拉", "company"),
    ("三星", "company"),
    ("华为", "company"),
    ("阿里", "company"),
    ("腾讯", "company"),
    ("字节跳动", "company"),
    ("百度", "company"),
    ("波士顿动力", "company"),
    ("量子计算", "tech"),
    ("人形机器人", "tech"),
)


def make_slug(name: str) -> str:
    """生成稳定可读的 URL slug；纯中文用短哈希后缀避免碰撞。"""
    cleaned = name.strip()
    ascii_only = re.sub(r"[^a-z0-9]+", "-", cleaned.lower()).strip("-")
    if ascii_only and len(ascii_only) >= 2 and re.fullmatch(r"[A-Za-z0-9 ._+/\-]+", cleaned):
        return ascii_only[:60]
    digest = hashlib.sha1(cleaned.lower().encode("utf-8")).hexdigest()[:8]
    prefix = ascii_only[:24] if ascii_only else "e"
    return f"{prefix}-{digest}"


def _fallback_extract(event: Event, articles: list[Article]) -> list[dict[str, str]]:
    """无 LLM 密钥时的轻量兜底：抽取高频英文专有名词与常见中文主体。"""
    text = f"{event.title} {event.summary} " + " ".join(a.title for a in articles[:4])
    found: list[dict[str, str]] = []
    seen: set[str] = set()

    for name, kind in _KNOWN_ZH:
        if name in text and name.lower() not in seen:
            seen.add(name.lower())
            found.append({"name": name, "kind": kind})

    counts = Counter(m.group(0) for m in _ASCII_TOKEN.finditer(text) if m.group(0) not in _STOP_ASCII)
    for token, _ in counts.most_common(6):
        low = token.lower()
        if low in seen or len(token) < 2:
            continue
        seen.add(low)
        found.append({"name": token, "kind": "tech" if any(c.isdigit() for c in token) else "company"})
        if len(found) >= 4:
            break

    return found[:4]


def _llm_extract(event: Event, articles: list[Article]) -> list[dict[str, str]]:
    snippets = "\n".join(f"- {a.title}：{(a.content or '')[:200]}" for a in articles[:4])
    user = f"事件标题：{event.title}\n事件摘要：{event.summary or '无'}\n相关报道：\n{snippets}"
    payload, _usage = llm.chat_json(
        [
            {"role": "system", "content": prompts.load("entities_extract")},
            {"role": "user", "content": user},
        ],
        temperature=0.1,
        max_tokens=300,
    )
    raw = payload.get("entities")
    if not isinstance(raw, list):
        return []
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in raw[:4]:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "")).strip()[:40]
        kind = str(item.get("kind", "other")).strip().lower()
        if not name or name.lower() in seen:
            continue
        if kind not in KINDS:
            kind = "other"
        seen.add(name.lower())
        out.append({"name": name, "kind": kind})
    return out


def _upsert_event_entities(session: Session, event_id: int, items: list[dict[str, str]]) -> int:
    session.exec(delete(EventEntity).where(EventEntity.event_id == event_id))
    linked = 0
    for item in items:
        slug = make_slug(item["name"])
        entity = session.exec(select(Entity).where(Entity.slug == slug)).first()
        if entity is None:
            entity = Entity(slug=slug, name=item["name"], kind=item["kind"], event_count=0)
            session.add(entity)
            session.flush()
        session.add(EventEntity(event_id=event_id, entity_id=entity.id))
        linked += 1
    session.commit()
    return linked


def refresh_entity_counts(session: Session) -> None:
    counts = dict(
        session.exec(
            select(EventEntity.entity_id, func.count()).group_by(EventEntity.entity_id)
        ).all()
    )
    for entity in session.exec(select(Entity)).all():
        entity.event_count = int(counts.get(entity.id, 0))
        session.add(entity)
    session.commit()


def extract_pending(session: Session, *, limit: int = 30, force: bool = False) -> dict:
    """为尚未抽取实体的事件补充实体标签；无密钥时自动走本地兜底。"""
    existing_ids = set(session.exec(select(EventEntity.event_id)).all())
    events = session.exec(select(Event).order_by(Event.first_seen_at.desc())).all()

    targets = [e for e in events if force or e.id not in existing_ids][:limit]
    stats = {"processed": 0, "linked": 0, "llm": 0, "fallback": 0}
    use_llm = llm.available()

    for event in targets:
        articles = list(
            session.exec(
                select(Article)
                .join(ArticleEvent, ArticleEvent.article_id == Article.id)
                .where(ArticleEvent.event_id == event.id)
            ).all()
        )
        items: list[dict[str, str]] = []
        if use_llm:
            try:
                items = _llm_extract(event, articles)
                stats["llm"] += 1
            except llm.LLMError:
                items = []
        if not items:
            items = _fallback_extract(event, articles)
            stats["fallback"] += 1

        stats["linked"] += _upsert_event_entities(session, event.id, items)
        stats["processed"] += 1

    if stats["processed"]:
        refresh_entity_counts(session)
    return stats
