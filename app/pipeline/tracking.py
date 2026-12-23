"""事件追踪：同一事件又并进新报道时，记一次更新。

一次管道运行算一次更新，同一批并进三篇也只写「新增 3 篇」。
增量事实由模型总结，失败就退回文章标题，不冒充模型判断。
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from sqlmodel import Session, func, select

from .. import llm, prompts
from ..config import LLM_MODEL, LLM_STORY_TIMEOUT, TRACKING_CLOSE_DAYS, TRACKING_HOURS
from ..models import Article, ArticleEvent, Event, EventUpdate, Source


def _naive(moment: datetime | None) -> datetime | None:
    if moment is None:
        return None
    return moment.replace(tzinfo=None) if moment.tzinfo else moment


def _when(article: Article) -> datetime:
    return article.published_at or article.fetched_at


def _local_tz():
    return datetime.now().astimezone().tzinfo


def _as_local(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(_local_tz())


def _source_names(session: Session, articles: list[Article]) -> dict[int, str]:
    ids = [a.source_id for a in articles]
    if not ids:
        return {}
    rows = session.exec(select(Source.id, Source.name).where(Source.id.in_(ids))).all()
    return {int(source_id): name for source_id, name in rows}


def _fallback(articles: list[Article], sources: dict[int, str]) -> dict:
    return {
        "headline": f"新增 {len(articles)} 篇报道",
        "points": [
            {"text": article.title[:100], "sources": [sources.get(article.source_id, "")]}
            for article in articles[:3]
        ],
    }


def _clean_points(raw: object, allowed: set[str]) -> list[dict]:
    if not isinstance(raw, list):
        return []
    out: list[dict] = []
    for item in raw[:3]:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text", "")).strip()[:80]
        if not text:
            continue
        sources = [
            str(name).strip()
            for name in (item.get("sources") or [])
            if str(name).strip() in allowed
        ]
        out.append({"text": text, "sources": sources})
    return out


def _delta(
    event: Event,
    articles: list[Article],
    sources: dict[int, str],
    stats: dict,
) -> dict:
    """让模型说清这次新增了什么；失败退回标题。"""
    if not llm.available():
        return {**_fallback(articles, sources), "used_llm": False}

    allowed = {name for name in sources.values() if name}
    material = "\n\n".join(
        f"【{sources.get(a.source_id, '未知来源')}】{a.title}\n{(a.content or '')[:700]}"
        for a in articles[:3]
    )
    previous = (event.story or event.summary or "")[:500]
    user = (
        f"事件标题：{event.title}\n"
        f"已有摘要：{previous or '无'}\n"
        f"这次新增 {len(articles)} 篇：\n\n{material}"
    )
    try:
        payload, usage = llm.chat_json(
            [
                {"role": "system", "content": prompts.load("update_delta")},
                {"role": "user", "content": user},
            ],
            temperature=0.2,
            max_tokens=600,
            timeout=LLM_STORY_TIMEOUT,
        )
    except llm.LLMError as exc:
        print(f"  事件 {event.id} 增量摘要失败：{exc}")
        return {**_fallback(articles, sources), "used_llm": False}

    stats["llm"] += 1
    stats["tokens_in"] += usage["in"]
    stats["tokens_out"] += usage["out"]
    headline = str(payload.get("headline", "")).strip()[:60]
    points = _clean_points(payload.get("points"), allowed)
    if not headline and not points:
        return {**_fallback(articles, sources), "used_llm": False}
    return {
        "headline": headline or f"新增 {len(articles)} 篇报道",
        "points": points,
        "used_llm": True,
    }


def _next_seq(session: Session, event_id: int) -> int:
    current = session.exec(
        select(func.max(EventUpdate.seq)).where(EventUpdate.event_id == event_id)
    ).one()
    return int(current or 0) + 1


def _write_update(
    session: Session,
    event: Event,
    articles: list[Article],
    sources: dict[int, str],
    stats: dict,
) -> EventUpdate:
    seq = _next_seq(session, event.id)
    occurred = max(_when(a) for a in articles)
    delta = _delta(event, articles, sources, stats)
    update = EventUpdate(
        event_id=event.id,
        seq=seq,
        kind="new_articles",
        occurred_at=occurred,
        article_ids_json=json.dumps([a.id for a in articles]),
        headline=delta["headline"],
        points_json=json.dumps(delta["points"], ensure_ascii=False),
        meta_json=json.dumps(
            {
                "model": LLM_MODEL if delta.get("used_llm") else "",
                "sources": sorted({name for name in sources.values() if name}),
            },
            ensure_ascii=False,
        ),
    )
    session.add(update)

    event.update_count = seq
    event.last_update_at = occurred
    if event.story:
        event.story_stale = True
    gap = _naive(occurred) - _naive(event.first_seen_at)
    if gap >= timedelta(hours=TRACKING_HOURS) or event.tracking_state == "ended":
        event.tracking_state = "ongoing"
    session.add(event)
    return update


def record_updates(session: Session, joins: dict[int, list[int]]) -> dict:
    """cluster_pending 跑完后调用，joins 是 event_id -> 本次并进来的 article_id。"""
    stats = {
        "events": 0,
        "updates": 0,
        "llm": 0,
        "tokens_in": 0,
        "tokens_out": 0,
        "cost": 0.0,
    }
    for event_id, article_ids in joins.items():
        event = session.get(Event, event_id)
        if event is None or not article_ids:
            continue
        articles = list(
            session.exec(select(Article).where(Article.id.in_(article_ids))).all()
        )
        if not articles:
            continue
        sources = _source_names(session, articles)
        _write_update(session, event, articles, sources, stats)
        stats["events"] += 1
        stats["updates"] += 1
        session.commit()

    stats["cost"] = round(
        llm.estimate_cost(int(stats["tokens_in"]), int(stats["tokens_out"])), 4
    )
    return stats


def record_correction(session: Session, event_id: int, headline: str) -> None:
    """人工合并 / 拆分留一条审计记录，不调模型。"""
    event = session.get(Event, event_id)
    if event is None:
        return
    seq = _next_seq(session, event_id)
    now = datetime.now(UTC)
    session.add(
        EventUpdate(
            event_id=event_id,
            seq=seq,
            kind="correction",
            occurred_at=now,
            headline=headline[:60],
            points_json="[]",
            meta_json="{}",
        )
    )
    event.update_count = seq
    event.last_update_at = now
    if event.story:
        event.story_stale = True
    session.add(event)
    session.commit()


def close_stale(session: Session, days: int | None = None) -> int:
    """连续 N 天没有新报道的事件，把进行中改成已结束。"""
    span = days if days is not None else TRACKING_CLOSE_DAYS
    cutoff = datetime.now(UTC) - timedelta(days=span)
    events = session.exec(
        select(Event).where(
            Event.tracking_state == "ongoing",
            Event.last_seen_at < cutoff,
        )
    ).all()
    for event in events:
        event.tracking_state = "ended"
        session.add(event)
    if events:
        session.commit()
    return len(events)


def _date_key(moment: datetime) -> str:
    return _as_local(moment).strftime("%Y-%m-%d")


def backfill(session: Session) -> dict:
    """用历史文章补更新记录：按自然日分组，第一天算起点，之后每天一条。"""
    stats = {"events": 0, "updates": 0, "skipped": 0}
    events = session.exec(select(Event).where(Event.update_count == 0)).all()

    for event in events:
        rows = session.exec(
            select(Article)
            .join(ArticleEvent, ArticleEvent.article_id == Article.id)
            .where(ArticleEvent.event_id == event.id)
        ).all()
        if len(rows) < 2:
            continue

        groups: dict[str, list[Article]] = {}
        for article in sorted(rows, key=_when):
            groups.setdefault(_date_key(_when(article)), []).append(article)
        keys = sorted(groups)
        if len(keys) < 2:
            continue

        sources: dict[int, str] = {}
        seq = 0
        for key in keys[1:]:
            articles = groups[key]
            sources.update(_source_names(session, articles))
            seq += 1
            occurred = max(_when(a) for a in articles)
            fallback = _fallback(articles, sources)
            session.add(
                EventUpdate(
                    event_id=event.id,
                    seq=seq,
                    kind="new_articles",
                    occurred_at=occurred,
                    article_ids_json=json.dumps([a.id for a in articles]),
                    headline=fallback["headline"],
                    points_json=json.dumps(fallback["points"], ensure_ascii=False),
                    meta_json=json.dumps({"backfill": True}, ensure_ascii=False),
                )
            )
        event.update_count = seq
        event.last_update_at = max(_when(a) for a in rows)
        event.story_stale = False
        gap = _naive(event.last_seen_at) - _naive(event.first_seen_at)
        if gap >= timedelta(hours=TRACKING_HOURS):
            old = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=TRACKING_CLOSE_DAYS)
            event.tracking_state = "ongoing" if _naive(event.last_seen_at) >= old else "ended"
        else:
            event.tracking_state = "closed"
        session.add(event)
        stats["events"] += 1
        stats["updates"] += seq

    stats["skipped"] = len(events) - stats["events"]
    session.commit()
    return stats


def updates_for(session: Session, event_id: int, limit: int = 20) -> list[EventUpdate]:
    return list(
        session.exec(
            select(EventUpdate)
            .where(EventUpdate.event_id == event_id)
            .order_by(EventUpdate.seq.desc())
            .limit(limit)
        ).all()
    )
