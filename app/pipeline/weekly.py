"""每周风向简报：汇总过去 7 天的热点事件与实体趋势。"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from sqlmodel import Session, select

from .. import llm, prompts
from ..config import LLM_MODEL, LLM_STORY_TIMEOUT
from ..models import Entity, Event, EventEntity, WeeklyDigest
from .story import clean_prose

LOCAL_TZ = datetime.now().astimezone().tzinfo
MAX_WEEKLY_EVENTS = 25


def current_week_key(ref: datetime | None = None) -> tuple[str, str, str]:
    now = (ref or datetime.now(LOCAL_TZ)).astimezone(LOCAL_TZ)
    iso = now.isocalendar()
    week = f"{iso.year}-W{iso.week:02d}"
    start = (now - timedelta(days=6)).strftime("%Y-%m-%d")
    end = now.strftime("%Y-%m-%d")
    return week, start, end


def _window_events(session: Session, days: int = 7) -> list[Event]:
    cutoff = datetime.now(UTC) - timedelta(days=days)
    return list(
        session.exec(
            select(Event)
            .where(Event.first_seen_at >= cutoff)
            .order_by(Event.source_count.desc(), Event.article_count.desc(), Event.first_seen_at.desc())
            .limit(MAX_WEEKLY_EVENTS)
        ).all()
    )


def _top_entities(session: Session, event_ids: list[int], limit: int = 8) -> list[dict]:
    if not event_ids:
        return []
    rows = session.exec(
        select(Entity.slug, Entity.name, Entity.kind)
        .join(EventEntity, EventEntity.entity_id == Entity.id)
        .where(EventEntity.event_id.in_(event_ids))
    ).all()
    counts: dict[str, dict] = {}
    for slug, name, kind in rows:
        item = counts.setdefault(slug, {"slug": slug, "name": name, "kind": kind, "count": 0})
        item["count"] += 1
    return sorted(counts.values(), key=lambda x: -x["count"])[:limit]


def _fallback_weekly(events: list[Event], entities: list[dict], start_day: str, end_day: str) -> tuple[str, list[str]]:
    lines = [
        f"过去一周（{start_day} 至 {end_day}）共收录 {len(events)} 个重点事件。",
    ]
    if entities:
        names = "、".join(e["name"] for e in entities[:5])
        lines.append(f"本周讨论度最高的实体集中在 {names}。")
    top_titles = [f"{e.title}（{e.source_count} 家来源）" for e in events[:5]]
    if top_titles:
        lines.append("多源集中报道的事件包括：" + "；".join(top_titles) + "。")
    highlights = [e.title for e in events[:4]]
    return "\n\n".join(lines), highlights


def generate_weekly(session: Session, *, week: str | None = None, force: bool = False) -> dict:
    auto_week, start_day, end_day = current_week_key()
    target_week = week or auto_week

    existing = session.exec(select(WeeklyDigest).where(WeeklyDigest.week == target_week)).first()
    if existing and not force:
        return {"status": "ready", "week": target_week, "chars": len(existing.text)}

    events = _window_events(session, days=7)
    if not events:
        return {"status": "skipped", "reason": "近 7 天没有事件"}

    entities = _top_entities(session, [e.id for e in events if e.id is not None])
    highlights = [f"{e.title}（{e.source_count} 家报道）" for e in events[:5]]
    tokens_in = 0
    tokens_out = 0
    model_used = ""

    if llm.available():
        material = "\n".join(
            f"{i}. {e.title}（{e.source_count} 家来源，{e.article_count} 篇）\n   {e.summary or '暂无摘要'}"
            for i, e in enumerate(events, start=1)
        )
        user = f"周期：{start_day} 至 {end_day}，共 {len(events)} 个重点事件。\n\n{material}"
        try:
            raw, usage = llm.chat(
                [
                    {"role": "system", "content": prompts.load("weekly_system")},
                    {"role": "user", "content": user},
                ],
                temperature=0.45,
                max_tokens=1500,
                timeout=LLM_STORY_TIMEOUT,
            )
            body = clean_prose(raw)
            tokens_in, tokens_out = usage["in"], usage["out"]
            model_used = LLM_MODEL
        except llm.LLMError:
            body, highlights = _fallback_weekly(events, entities, start_day, end_day)
    else:
        body, highlights = _fallback_weekly(events, entities, start_day, end_day)

    row = existing or WeeklyDigest(week=target_week)
    row.start_day = start_day
    row.end_day = end_day
    row.text = body
    row.highlights_json = json.dumps(highlights, ensure_ascii=False)
    row.top_entities_json = json.dumps(entities, ensure_ascii=False)
    row.model = model_used
    row.event_count = len(events)
    row.meta = json.dumps(
        {
            "tokens_in": tokens_in,
            "tokens_out": tokens_out,
            "cost": round(llm.estimate_cost(tokens_in, tokens_out), 4),
        },
        ensure_ascii=False,
    )
    row.created_at = datetime.now(UTC)
    session.add(row)
    session.commit()
    return {
        "status": "ok",
        "week": target_week,
        "events": len(events),
        "chars": len(body),
        "cost": round(llm.estimate_cost(tokens_in, tokens_out), 4),
    }


def latest_weekly(session: Session) -> WeeklyDigest | None:
    return session.exec(select(WeeklyDigest).order_by(WeeklyDigest.week.desc()).limit(1)).first()
