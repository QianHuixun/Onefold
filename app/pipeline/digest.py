"""每日简报：把当天的事件再压成一篇短稿。

和事件长文共用提示词里的写作规则，输入换成当天的事件标题与一句话摘要。
一天一条，存 Digest 表；接口和静态导出都只读这一条。
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from sqlmodel import Session, func, select

from .. import llm, prompts
from ..config import LLM_MODEL, LLM_STORY_TIMEOUT
from ..models import Digest, Event
from .story import clean_prose

LOCAL_TZ = datetime.now().astimezone().tzinfo
MAX_EVENTS = 24


def _as_local(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(LOCAL_TZ)


def latest_day(session: Session) -> str | None:
    latest = session.exec(select(func.max(Event.first_seen_at))).one()
    return _as_local(latest).strftime("%Y-%m-%d") if latest else None


def _events_for_day(session: Session, day: str) -> list[Event]:
    start = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=LOCAL_TZ)
    end = start + timedelta(days=1)
    return list(
        session.exec(
            select(Event)
            .where(Event.first_seen_at >= start, Event.first_seen_at < end)
            .order_by(Event.article_count.desc(), Event.first_seen_at.desc())
            .limit(MAX_EVENTS)
        ).all()
    )


def _material(events: list[Event]) -> str:
    blocks = []
    for index, event in enumerate(events, start=1):
        blocks.append(
            f"{index}. {event.title}（{event.source_count} 家来源）\n   {event.summary or '暂无摘要'}"
        )
    return "\n".join(blocks)


def generate_digest(session: Session, day: str | None = None, *, force: bool = False) -> dict:
    target = day or latest_day(session)
    if not target:
        return {"status": "skipped", "reason": "还没有事件"}

    existing = session.exec(select(Digest).where(Digest.day == target)).first()
    if existing and not force:
        return {"status": "ready", "day": target, "chars": len(existing.text)}
    if not llm.available():
        return {"status": "unavailable", "reason": "没有配置模型密钥"}

    events = _events_for_day(session, target)
    if not events:
        return {"status": "skipped", "reason": f"{target} 没有事件"}

    prompt = prompts.load("digest_system")
    user = (
        f"这是 {target} 的事件材料，共 {len(events)} 条。"
        "写一篇简报，只输出正文。\n\n" + _material(events)
    )
    try:
        raw, usage = llm.chat(
            [{"role": "system", "content": prompt}, {"role": "user", "content": user}],
            temperature=0.5,
            max_tokens=1400,
            timeout=LLM_STORY_TIMEOUT,
        )
    except llm.LLMError as exc:
        return {"status": "failed", "day": target, "reason": str(exc)}

    body = clean_prose(raw)
    if len(body) < 100:
        return {"status": "failed", "day": target, "reason": f"正文过短，只有 {len(body)} 字"}

    digest = existing or Digest(day=target)
    digest.text = body
    digest.model = LLM_MODEL
    digest.event_count = len(events)
    digest.meta = json.dumps(
        {
            "tokens_in": usage["in"],
            "tokens_out": usage["out"],
            "cost": round(llm.estimate_cost(usage["in"], usage["out"]), 4),
        },
        ensure_ascii=False,
    )
    digest.created_at = datetime.now(UTC)
    session.add(digest)
    session.commit()
    return {
        "status": "ok",
        "day": target,
        "chars": len(body),
        "events": len(events),
        "cost": round(llm.estimate_cost(usage["in"], usage["out"]), 4),
    }


def latest_digest(session: Session) -> Digest | None:
    return session.exec(select(Digest).order_by(Digest.day.desc()).limit(1)).first()
