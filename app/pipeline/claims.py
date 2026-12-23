"""句级核查：把长文逐句对回原文。

两步：

1. 本地召回：每句长文在原文句库里取最像的 8 句；
2. 模型判定：每 8 句一批，只让模型选编号和状态，不写引文。

证据句子由后端按编号从原文取，所以不会出现「引文是编的」。
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlmodel import Session, delete, select

from .. import llm, prompts
from ..config import LLM_STORY_TIMEOUT
from ..evidence import Hit, Sentence, SentenceIndex, SourceSentence, index_articles, split_sentences
from ..models import Article, ArticleEvent, Event, Source, StoryClaim

BATCH = 8
TOP_K = 8
STATUSES = {"supported", "partial", "unsupported", "conflict"}


@dataclass
class _Job:
    event_id: int
    story_at: datetime
    sentences: list[Sentence]
    candidates: list[list[Hit]]


def _article_rows(session: Session, event_id: int) -> list[tuple[Article, str]]:
    rows = session.exec(
        select(Article, Source.name)
        .join(ArticleEvent, ArticleEvent.article_id == Article.id)
        .join(Source, Source.id == Article.source_id)
        .where(ArticleEvent.event_id == event_id)
        .order_by(ArticleEvent.similarity.desc())
    ).all()
    return [(a, name) for a, name in rows]


def _key(sentence: SourceSentence) -> str:
    return f"S{sentence.article_id}-{sentence.ordinal}"


def _source_sentences(session: Session, event: Event):
    return index_articles(_article_rows(session, event.id))


def has_material(session: Session, event: Event) -> bool:
    """原文太少或全是站点模板时，不硬核，避免把整篇标成没依据。"""
    sentences = _source_sentences(session, event)
    return len(sentences) >= 3 and sum(len(s.text) for s in sentences) >= 200


def _prepare(session: Session, event: Event) -> _Job | None:
    if not event.story or event.story_at is None:
        return None
    sentences = split_sentences(event.story)
    if not sentences:
        return None
    source_sentences = _source_sentences(session, event)
    if len(source_sentences) < 3 or sum(len(s.text) for s in source_sentences) < 200:
        return None
    index = SentenceIndex(source_sentences)
    candidates = [index.search(s.text, top_k=TOP_K, per_article=4) for s in sentences]
    return _Job(event.id, event.story_at, sentences, candidates)


def _material(job: _Job, start: int, end: int) -> tuple[str, dict[int, list[Hit]]]:
    lines: list[str] = []
    allowed: dict[int, list[Hit]] = {}
    for offset in range(start, end):
        number = offset + 1
        lines.append(f"C{number}. {job.sentences[offset].text}")
        hits = job.candidates[offset]
        if hits:
            parts = [f"{_key(hit.sentence)} ｜ {hit.sentence.source} ｜ {hit.sentence.title}：{hit.sentence.text}" for hit in hits]
            lines.append("候选：" + "；".join(parts))
        else:
            lines.append("候选：无")
        lines.append("")
        allowed[number] = hits
    return "\n".join(lines), allowed


def _compose(job: _Job, stats: dict) -> list[dict]:
    claims: list[dict] = []
    for start in range(0, len(job.sentences), BATCH):
        end = min(start + BATCH, len(job.sentences))
        material, allowed = _material(job, start, end)
        payload, usage = llm.chat_json(
            [
                {"role": "system", "content": prompts.load("claims_system")},
                {"role": "user", "content": material},
            ],
            temperature=0.0,
            max_tokens=1200,
            timeout=LLM_STORY_TIMEOUT,
        )
        stats["calls"] += 1
        stats["tokens_in"] += usage["in"]
        stats["tokens_out"] += usage["out"]

        by_index: dict[int, dict] = {}
        rows = payload.get("claims")
        if isinstance(rows, list):
            for row in rows:
                if not isinstance(row, dict):
                    continue
                try:
                    index = int(row.get("i"))
                except (TypeError, ValueError):
                    continue
                by_index[index] = row

        for offset in range(start, end):
            number = offset + 1
            sentence = job.sentences[offset]
            row = by_index.get(number, {})
            status = str(row.get("status", "unsupported"))
            if status not in STATUSES:
                status = "unsupported"
            allowed_hits = {_key(hit.sentence): hit for hit in allowed.get(number, [])}
            evidence = []
            raw_ids = row.get("evidence")
            if isinstance(raw_ids, list):
                for key in raw_ids[:3]:
                    hit = allowed_hits.get(str(key))
                    if hit is None:
                        continue
                    source = hit.sentence
                    evidence.append(
                        {
                            "article_id": source.article_id,
                            "source": source.source,
                            "title": source.title,
                            "url": source.url,
                            "ordinal": source.ordinal,
                            "sentence": source.text,
                        }
                    )
            if not evidence:
                status = "unsupported"
            claims.append(
                {
                    "ordinal": number,
                    "start": sentence.start,
                    "end": sentence.end,
                    "text": sentence.text,
                    "status": status,
                    "evidence": evidence,
                    "note": str(row.get("note", ""))[:60],
                }
            )
    return claims


def _save(session: Session, event: Event, claims: list[dict]) -> None:
    session.exec(delete(StoryClaim).where(StoryClaim.event_id == event.id))
    for claim in claims:
        session.add(
            StoryClaim(
                event_id=event.id,
                ordinal=int(claim["ordinal"]),
                start=int(claim["start"]),
                end=int(claim["end"]),
                text=claim["text"],
                status=claim["status"],
                evidence_json=json.dumps(claim["evidence"], ensure_ascii=False),
                method="retrieval+llm",
                story_at=event.story_at,
            )
        )
    session.commit()


def _result_stats(event_id: int, claims: list[dict], stats: dict) -> dict:
    counts = {"supported": 0, "partial": 0, "unsupported": 0, "conflict": 0}
    for claim in claims:
        counts[claim["status"]] = counts.get(claim["status"], 0) + 1
    return {
        "status": "ok",
        "event_id": event_id,
        "claims": len(claims),
        **counts,
        "tokens_in": stats.get("tokens_in", 0),
        "tokens_out": stats.get("tokens_out", 0),
        "cost": round(llm.estimate_cost(stats.get("tokens_in", 0), stats.get("tokens_out", 0)), 4),
    }


def generate_claims(session: Session, event: Event, *, force: bool = False) -> dict:
    if not event.story or event.story_at is None:
        return {"status": "skipped", "event_id": event.id, "reason": "还没有长文"}
    if not llm.available():
        return {"status": "unavailable", "event_id": event.id, "reason": "没有配置模型密钥"}
    if not force and load_claims(session, event) is not None:
        return {"status": "ready", "event_id": event.id}

    job = _prepare(session, event)
    if job is None:
        return {"status": "skipped", "event_id": event.id, "reason": "材料不足"}

    stats = {"calls": 0, "tokens_in": 0, "tokens_out": 0}
    try:
        claims = _compose(job, stats)
    except llm.LLMError as exc:
        return {"status": "failed", "event_id": event.id, "reason": str(exc)}

    _save(session, event, claims)
    return _result_stats(event.id, claims, stats)


def generate_pending(
    session: Session,
    *,
    limit: int = 5,
    force: bool = False,
    workers: int = 2,
) -> dict:
    events = session.exec(
        select(Event).where(Event.story != "").order_by(Event.first_seen_at.desc())
    ).all()
    stats = {"events": 0, "ok": 0, "failed": 0, "skipped": 0, "cost": 0.0}

    jobs: list[tuple[Event, _Job]] = []
    for event in events:
        if len(jobs) >= limit:
            break
        if not force and load_claims(session, event) is not None:
            stats["skipped"] += 1
            continue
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

    def run(job: _Job) -> tuple[list[dict], dict]:
        local = {"calls": 0, "tokens_in": 0, "tokens_out": 0}
        return _compose(job, local), local

    results: list[tuple[list[dict], dict] | None] = [None] * len(jobs)
    if workers <= 1:
        for index, (_event, job) in enumerate(jobs):
            try:
                results[index] = run(job)
            except Exception as exc:  # noqa: BLE001
                print(f"  事件 {job.event_id} 核查失败：{type(exc).__name__} {exc}")
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(run, job): index for index, (_e, job) in enumerate(jobs)}
            for future, index in futures.items():
                try:
                    results[index] = future.result()
                except Exception as exc:  # noqa: BLE001
                    print(f"  事件 {jobs[index][1].event_id} 核查失败：{type(exc).__name__} {exc}")

    for index, (event, _job) in enumerate(jobs):
        result = results[index]
        if result is None:
            stats["failed"] += 1
            continue
        claims, local = result
        _save(session, event, claims)
        stats["ok"] += 1
        stats["cost"] += llm.estimate_cost(local["tokens_in"], local["tokens_out"])

    stats["cost"] = round(stats["cost"], 4)
    return stats


def load_claims(session: Session, event: Event) -> list[StoryClaim] | None:
    rows = list(
        session.exec(
            select(StoryClaim)
            .where(StoryClaim.event_id == event.id)
            .order_by(StoryClaim.ordinal)
        ).all()
    )
    if not rows:
        return None
    if event.story_at is None:
        return None
    if rows[0].story_at != event.story_at:
        return None
    return rows


def claim_summary(rows: list[StoryClaim]) -> dict:
    counts = {"supported": 0, "partial": 0, "unsupported": 0, "conflict": 0}
    for row in rows:
        counts[row.status] = counts.get(row.status, 0) + 1
    return {"total": len(rows), **counts}


def generated_today(session: Session) -> int:
    local_tz = datetime.now().astimezone().tzinfo
    start = datetime.now(local_tz).replace(hour=0, minute=0, second=0, microsecond=0)
    rows = session.exec(
        select(StoryClaim.event_id).where(StoryClaim.created_at >= start.astimezone(UTC))
    ).all()
    return len(set(rows))
