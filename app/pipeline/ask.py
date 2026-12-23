"""追问：只依据本事件原文回答，答案带来源编号。

不建向量库。一个问题先召回 12 句原文，再把它们按来源分组交给模型；
模型只负责组织答案和挑编号，引用元数据由后端补，避免编造来源。
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime

from sqlmodel import Session, select

from .. import llm, prompts
from ..config import ASK_DAILY_LIMIT, ASK_TIMEOUT
from ..evidence import SentenceIndex, SourceSentence, index_articles
from ..models import Article, ArticleEvent, AskLog, Event, Source, utcnow

TOP_K = 12
PER_ARTICLE = 4
MAX_CONTEXT_CHARS = 6000


def _article_rows(session: Session, event_id: int) -> list[tuple[Article, str]]:
    rows = session.exec(
        select(Article, Source.name)
        .join(ArticleEvent, ArticleEvent.article_id == Article.id)
        .join(Source, Source.id == Article.source_id)
        .where(ArticleEvent.event_id == event_id)
        .order_by(ArticleEvent.similarity.desc())
    ).all()
    return [(a, name) for a, name in rows]


def _wants(question: str) -> dict[str, bool]:
    return {
        "numbers": any(w in question for w in ("数字", "多少", "金额", "价格", "数据", "涨", "跌", "亿")),
        "quotes": any(w in question for w in ("原话", "怎么说", "引语", "说了什么")),
        "first": any(w in question for w in ("谁先", "最先", "最早", "第一个", "哪家先")),
        "uncertain": any(w in question for w in ("没确认", "未确认", "不确定", "还没", "未知", "否认")),
    }


def _grouped_sentences(
    rows: list[tuple[Article, str]], question: str
) -> tuple[dict[int, list[SourceSentence]], dict[int, tuple[str, str, str, str]]]:
    index = SentenceIndex(index_articles(rows))
    hits = index.search(question, top_k=TOP_K, per_article=PER_ARTICLE)

    grouped: dict[int, list[SourceSentence]] = {}
    for hit in hits:
        grouped.setdefault(hit.sentence.article_id, []).append(hit.sentence)

    named = [(a, name) for a, name in rows if name and name in question]
    for article, _name in named:
        if article.id in grouped:
            continue
        grouped[article.id] = [s for s in index.sentences if s.article_id == article.id][:2]

    if not grouped:
        for article, _name in rows[:3]:
            grouped[article.id] = [s for s in index.sentences if s.article_id == article.id][:2]

    # 按问题意图补召回：数字、原话、时间先后、未确认信息
    wants = _wants(question)
    if any(wants.values()):
        for article, _name in rows[:4]:
            pool = [s for s in index.sentences if s.article_id == article.id]
            picked = list(grouped.get(article.id, []))
            if wants["first"]:
                picked += pool[:1]
            if wants["numbers"]:
                picked += [s for s in pool if re.search(r"\d", s.text)][:2]
            if wants["quotes"]:
                picked += [s for s in pool if "「" in s.text or "“" in s.text][:1]
            if wants["uncertain"]:
                picked += [
                    s
                    for s in pool
                    if any(w in s.text for w in ("没有", "尚未", "未", "拒绝", "不清楚"))
                ][:2]
            seen: set[tuple[int, int]] = set()
            unique: list[SourceSentence] = []
            for sentence in picked:
                marker = (sentence.article_id, sentence.ordinal)
                if marker in seen:
                    continue
                seen.add(marker)
                unique.append(sentence)
            if unique:
                grouped[article.id] = unique

    def stamp(article: Article) -> str:
        moment = article.published_at or article.fetched_at
        if moment is None:
            return "时间未知"
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=UTC)
        return moment.astimezone(datetime.now().astimezone().tzinfo).strftime("%Y-%m-%d %H:%M")

    meta: dict[int, tuple[str, str, str, str]] = {
        article.id: (name, article.title, article.url, stamp(article))
        for article, name in rows
    }
    return grouped, meta


def _context(
    rows: list[tuple[Article, str]], question: str
) -> tuple[str, dict[str, dict]]:
    grouped, meta = _grouped_sentences(rows, question)
    order = [article.id for article, _ in rows if article.id in grouped]

    blocks: list[str] = []
    sources: dict[str, dict] = {}
    used = 0
    for number, article_id in enumerate(order, start=1):
        name, title, url, published = meta[article_id]
        key = f"S{number}"
        sources[key] = {
            "id": key,
            "article_id": article_id,
            "source": name,
            "title": title,
            "url": url,
        }
        lines: list[str] = []
        for sentence in grouped[article_id]:
            if used + len(sentence.text) > MAX_CONTEXT_CHARS:
                break
            lines.append(f"- {sentence.text}")
            used += len(sentence.text)
        if lines:
            blocks.append(f"【{key}】{name} · {title} · {published}\n" + "\n".join(lines))
    return "\n\n".join(blocks), sources


def daily_count(session: Session) -> int:
    local_tz = datetime.now().astimezone().tzinfo
    start = datetime.now(local_tz).replace(hour=0, minute=0, second=0, microsecond=0)
    rows = session.exec(
        select(AskLog.id).where(AskLog.created_at >= start.astimezone(UTC))
    ).all()
    return len(rows)


def ask(
    session: Session,
    event: Event,
    question: str,
    history: list[dict[str, str]],
    ip_hash: str = "",
) -> dict:
    if not llm.available():
        raise llm.LLMError("没有配置模型密钥")

    rows = _article_rows(session, event.id)
    if not rows:
        return {
            "answer": "这件事还没有可用的原文。",
            "citations": [],
            "unanswered": True,
            "remaining": max(0, ASK_DAILY_LIMIT - daily_count(session)),
        }

    context, sources = _context(rows, question)
    if not context:
        return {
            "answer": "这几篇报道里没有可用的原文。",
            "citations": [],
            "unanswered": True,
            "remaining": max(0, ASK_DAILY_LIMIT - daily_count(session)),
        }

    messages: list[dict[str, str]] = [{"role": "system", "content": prompts.load("ask_system")}]
    for turn in history[-4:]:
        role = turn.get("role")
        content = (turn.get("content") or "").strip()
        if role in ("user", "assistant") and content:
            messages.append({"role": role, "content": content[:500]})
    messages.append(
        {
            "role": "user",
            "content": f"材料：\n{context}\n\n问题：{question}",
        }
    )

    payload, usage = llm.chat_json(
        messages,
        temperature=0.1,
        max_tokens=900,
        timeout=ASK_TIMEOUT,
    )
    answer = str(payload.get("answer", "")).strip()
    if not answer:
        raise llm.LLMError("模型返回了空答案")

    unanswered = bool(payload.get("unanswered"))
    cited: list[dict] = []
    raw_ids = payload.get("citations")
    if isinstance(raw_ids, list):
        for key in raw_ids[:6]:
            item = sources.get(str(key))
            if item and item not in cited:
                cited.append(item)
    # 只保留答案里真的用到的编号，避免侧栏出现没用上的来源
    cited = [item for item in cited if f"[{item['id']}]" in answer]

    session.add(
        AskLog(
            event_id=event.id,
            question=question[:200],
            answer=answer[:4000],
            citations_json=json.dumps(cited, ensure_ascii=False),
            unanswered=unanswered,
            tokens_in=usage["in"],
            tokens_out=usage["out"],
            ip_hash=ip_hash,
            created_at=utcnow(),
        )
    )
    session.commit()

    return {
        "answer": answer,
        "citations": cited,
        "unanswered": unanswered,
        "remaining": max(0, ASK_DAILY_LIMIT - daily_count(session)),
    }
