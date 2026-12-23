"""信源画像与报道视角（Media Radar）。

1. compute_source_radar：统计每个信源的总文章数、参与事件数、首发率、独家率与平均跟进延迟。
2. annotate_event_articles：为单个事件的文章标注报道视角（angle），并为英文报道补充中文标题与导语。
"""

from __future__ import annotations

import re
from datetime import UTC, datetime

from sqlmodel import Session, select

from .. import llm
from ..models import Article, ArticleEvent, Event, Source, Topic

_CJK = re.compile(r"[\u4e00-\u9fff]")


def _naive(moment: datetime | None) -> datetime | None:
    if moment is None:
        return None
    return moment.replace(tzinfo=None) if moment.tzinfo else moment


def _when(article: Article) -> datetime:
    return _naive(article.published_at or article.fetched_at) or datetime.now(UTC).replace(tzinfo=None)


def is_english(text: str) -> bool:
    if not text:
        return False
    cjk = len(_CJK.findall(text))
    return cjk < max(2, len(text) * 0.08)


def compute_source_radar(session: Session) -> list[dict]:
    """计算各信源的首发率、独家率、覆盖事件数与平均跟进延迟。"""
    sources = session.exec(
        select(Source, Topic.name)
        .join(Topic, Topic.id == Source.topic_id)
        .order_by(Source.id)
    ).all()
    if not sources:
        return []

    links = session.exec(
        select(ArticleEvent.event_id, Article.source_id, Article.published_at, Article.fetched_at)
        .join(Article, Article.id == ArticleEvent.article_id)
    ).all()

    by_event: dict[int, list[tuple[int, datetime]]] = {}
    article_counts: dict[int, int] = {}
    for sid, cnt in session.exec(
        select(Article.source_id, Article.id)
    ).all():
        article_counts[int(sid)] = article_counts.get(int(sid), 0) + 1

    for event_id, source_id, pub_at, fetch_at in links:
        moment = _naive(pub_at or fetch_at) or datetime.now(UTC).replace(tzinfo=None)
        by_event.setdefault(int(event_id), []).append((int(source_id), moment))

    stats: dict[int, dict] = {
        s.id: {
            "id": s.id,
            "name": s.name,
            "topic": topic_name,
            "enabled": s.enabled,
            "articles": article_counts.get(s.id, 0),
            "events": 0,
            "multi_events": 0,
            "first_count": 0,
            "exclusive_count": 0,
            "lag_hours": [],
        }
        for s, topic_name in sources
    }

    for _event_id, rows in by_event.items():
        distinct_sources = {sid for sid, _ in rows}
        earliest_by_source: dict[int, datetime] = {}
        for sid, moment in rows:
            if sid not in earliest_by_source or moment < earliest_by_source[sid]:
                earliest_by_source[sid] = moment

        global_first = min(earliest_by_source.values())
        is_multi = len(distinct_sources) >= 2

        for sid, first_time in earliest_by_source.items():
            entry = stats.get(sid)
            if entry is None:
                continue
            entry["events"] += 1
            if not is_multi:
                entry["exclusive_count"] += 1
                continue
            entry["multi_events"] += 1
            lag = max(0.0, (first_time - global_first).total_seconds() / 3600.0)
            entry["lag_hours"].append(lag)
            if lag <= 0.01:
                entry["first_count"] += 1

    out: list[dict] = []
    for entry in stats.values():
        ev = entry["events"]
        multi = entry["multi_events"]
        lags = entry["lag_hours"]
        out.append(
            {
                "name": entry["name"],
                "topic": entry["topic"],
                "enabled": entry["enabled"],
                "articles": entry["articles"],
                "events": ev,
                "first_count": entry["first_count"],
                "first_rate": round(entry["first_count"] / multi, 3) if multi else 0.0,
                "exclusive_count": entry["exclusive_count"],
                "exclusive_rate": round(entry["exclusive_count"] / ev, 3) if ev else 0.0,
                "avg_lag_hours": round(sum(lags) / len(lags), 1) if lags else 0.0,
            }
        )
    out.sort(key=lambda x: (-x["events"], -x["articles"]))
    return out


def _heuristic_angle(article: Article) -> str:
    text = f"{article.title} {(article.content or '')[:300]}"
    if any(w in text for w in ("监管", "法案", "起诉", "合规", "安全法", "争议", "调查")):
        return "监管争议"
    if any(w in text for w in ("融资", "收购", "营收", "定价", "市场", "份额", "财报")):
        return "商业分析"
    if any(w in text for w in ("架构", "开源", "基准", "参数", "芯片", "量子", "编译", "API")):
        return "技术细节"
    if len(article.content or "") > 1600:
        return "深度综述"
    return "快讯"


def annotate_event_articles(session: Session, event_id: int, *, force: bool = False) -> dict:
    """为事件下的文章标注报道视角，并为外媒文章生成中文标题与导语。"""
    event = session.get(Event, event_id)
    if event is None:
        return {"status": "missing", "updated": 0}

    articles = list(
        session.exec(
            select(Article)
            .join(ArticleEvent, ArticleEvent.article_id == Article.id)
            .where(ArticleEvent.event_id == event_id)
        ).all()
    )
    pending = [a for a in articles if force or not a.angle]
    if not pending:
        return {"status": "ready", "updated": 0}

    if not llm.available():
        for a in pending:
            a.angle = _heuristic_angle(a)
            session.add(a)
        session.commit()
        return {"status": "ok", "updated": len(pending), "mode": "heuristic"}

    lines = []
    for a in pending[:10]:
        en_flag = "英文" if is_english(a.title) else "中文"
        lines.append(
            f"ID={a.id} ({en_flag}) 标题：{a.title}\n导语：{(a.content or '')[:220]}"
        )
    system = (
        "你是一个新闻编辑助手。请对每篇文章输出：\n"
        "1. angle：从「快讯」「技术细节」「商业分析」「监管争议」「深度综述」中选一个。\n"
        "2. 如果是英文文章，补充中文 title_zh 和简短 中文导语 lead_zh（60字以内）；中文文章留空字符串。\n"
        '严格返回 JSON：{"items": [{"id": 1, "angle": "技术细节", "title_zh": "", "lead_zh": ""}]}'
    )
    try:
        payload, _usage = llm.chat_json(
            [{"role": "system", "content": system}, {"role": "user", "content": "\n\n".join(lines)}],
            temperature=0.1,
            max_tokens=1000,
        )
        by_id = {
            int(row["id"]): row
            for row in (payload.get("items") or [])
            if isinstance(row, dict) and str(row.get("id", "")).isdigit()
        }
    except llm.LLMError:
        by_id = {}

    updated = 0
    for a in pending:
        row = by_id.get(a.id, {})
        angle = str(row.get("angle", "")).strip()[:20]
        a.angle = angle or _heuristic_angle(a)
        if is_english(a.title):
            a.title_zh = str(row.get("title_zh", "")).strip()[:160]
            a.lead_zh = str(row.get("lead_zh", "")).strip()[:240]
        session.add(a)
        updated += 1

    session.commit()
    return {"status": "ok", "updated": updated, "mode": "llm" if by_id else "heuristic"}
