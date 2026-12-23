"""命令行入口：初始化、灌示例数据、抓取。

    python -m app.cli init
    python -m app.cli seed [--force]
    python -m app.cli fetch [--limit 10]
"""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import time
from datetime import UTC, datetime, timedelta

import feedparser
import httpx
from sqlalchemy import delete, func
from sqlmodel import Session, select

from .config import FETCH_TIMEOUT, USER_AGENT
from .db import engine, init_db
from .models import Article, ArticleEvent, Event, FetchLog, Source, Topic, utcnow

LOCAL_TZ = datetime.now().astimezone().tzinfo

TOPICS = [
    ("ai", "AI", "模型、产品、政策与算力"),
    ("tech", "综合科技", "芯片、硬件、机器人与互联网"),
]

SOURCES = [
    # AI
    ("量子位", "https://www.qbitai.com/feed", "ai"),
    ("InfoQ 中文", "https://www.infoq.cn/feed", "ai"),
    ("TechCrunch", "https://techcrunch.com/feed/", "ai"),
    ("雷锋网", "https://www.leiphone.com/feed", "ai"),
    # 综合科技
    ("爱范儿", "https://www.ifanr.com/feed", "tech"),
    ("Solidot", "https://www.solidot.org/index.rss", "tech"),
    ("IT之家", "https://www.ithome.com/rss/", "tech"),
    ("极客公园", "https://www.geekpark.net/rss", "tech"),
    ("钛媒体", "https://www.tmtpost.com/rss", "tech"),
    ("少数派", "https://sspai.com/feed", "tech"),
    ("开源中国", "https://www.oschina.net/news/rss", "tech"),
    ("cnBeta", "https://www.cnbeta.com.tw/backend.php", "tech"),
]

# (来源, 原标题, 与事件中心的相似度)
DEMO_EVENTS = [
    {
        "topic": "ai",
        "when": (0, 8, 20),
        "title": "谷歌发布 Gemini 4 Carbon，面向开发者与企业开放",
        "summary": "谷歌发布 Gemini 4 Carbon，该模型在长上下文与工具调用上做了重构，"
                   "官方称推理成本下降四成，本轮面向开发者与企业开放，个人版暂不包含在内。",
        "articles": [
            ("爱范儿", "Gemini 4 Carbon 上线：上下文翻倍，价格砍四成", 0.94),
            ("量子位", "谷歌深夜放模型，Gemini 4 Carbon 主打工具调用", 0.91),
            ("The Information", "Google ships Gemini 4 Carbon to developers, not consumers", 0.88),
            ("路透社", "Alphabet 推出新一代模型，瞄准企业市场", 0.86),
            ("9to5Google", "Gemini 4 Carbon is here, but not for everyone", 0.83),
            ("InfoQ 中文", "Gemini 4 Carbon 发布：面向企业，个人版缺席", 0.79),
        ],
    },
    {
        "topic": "ai",
        "when": (0, 8, 47),
        "title": "OpenAI 收购旅行创业公司 Odessia",
        "summary": "交易未披露金额。Odessia 创始人称团队将并入 ChatGPT 的产品线，继续做行程规划能力。",
        "articles": [
            ("TechCrunch", "OpenAI acquires Odessia, a travel startup", 0.92),
            ("The Verge", "OpenAI buys its way into trip planning", 0.87),
            ("36氪", "OpenAI 收购 Odessia，补齐行程规划", 0.84),
            ("彭博", "OpenAI 继续并购，目标指向 Agent 场景", 0.80),
        ],
    },
    {
        "topic": "ai",
        "when": (0, 9, 12),
        "title": "微软宣布 .NET 11，为标准支持版本，提供两年维护",
        "summary": "该版本随 .NET 10 之后进入 STS 通道，主要变化集中在 AOT 编译与最小 API 的默认行为。",
        "articles": [
            ("InfoQ 中文", "微软宣布 .NET 11，为标准支持版本", 0.95),
            ("Solidot", "微软宣布 .NET 11", 0.90),
            ("微软开发者博客", ".NET 11 is now generally available", 0.86),
        ],
    },
    {
        "topic": "tech",
        "when": (0, 7, 58),
        "title": "超导量子计算从芯片走向千比特整机",
        "summary": "国内团队公布近亿元融资，并给出千比特整机的路线图，量产时间表仍未公开。",
        "articles": [
            ("量子位", "从芯片到千比特整机，超导量子计算还有一场硬仗", 0.93),
            ("Nature News", "China's superconducting quantum push moves to full machines", 0.81),
        ],
    },
    {
        "topic": "ai",
        "when": (1, 22, 31),
        "title": "纽约州启动 AI 安全法注册制度",
        "summary": "达到算力门槛的模型提供方须在州内登记，并披露训练数据来源与风险评估报告。",
        "articles": [
            ("TechCrunch", "New York opens AI safety registration", 0.91),
            ("纽约时报", "纽约州要求 AI 公司登记", 0.85),
            ("Ars Technica", "New York's AI law gets its first filings", 0.82),
        ],
    },
    {
        "topic": "tech",
        "when": (1, 21, 5),
        "title": "波士顿动力为人形机器人加入轮子",
        "summary": "官方视频展示了 Atlas 在轮式底盘上的移动能力，厂方称这是为工业场景做的形态扩展。",
        "articles": [
            ("Solidot", "波士顿动力为其人形机器人加入了轮子", 0.92),
            ("The Verge", "Boston Dynamics puts wheels on Atlas", 0.84),
        ],
    },
    {
        "topic": "ai",
        "when": (1, 18, 20),
        "title": "欧盟 AI 法案实施细则公布首批合规清单",
        "summary": "通用模型提供方需在明年二季度前提交系统性风险评估，训练数据摘要将首次对外公开。",
        "articles": [
            ("路透社", "EU publishes first compliance list under AI Act", 0.90),
            ("Politico", "Brussels details AI Act paperwork", 0.86),
            ("财新", "欧盟 AI 法案实施细则落地", 0.83),
            ("Euractiv", "AI Act implementation enters phase two", 0.79),
        ],
    },
    {
        "topic": "tech",
        "when": (1, 16, 2),
        "title": "三星宣布 HBM4 进入量产，良率仍未披露",
        "summary": "公司称首批产品将供应两家北美客户，业界关注其与 SK 海力士的份额变化。",
        "articles": [
            ("彭博", "Samsung starts HBM4 mass production", 0.89),
            ("日经", "三星 HBM4 进入量产", 0.85),
            ("The Elec", "Samsung's HBM4 yield still unclear", 0.81),
        ],
    },
]


def _local_dt(days_ago: int, hour: int, minute: int) -> datetime:
    day = datetime.now(LOCAL_TZ).date() - timedelta(days=days_ago)
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=LOCAL_TZ).astimezone(UTC)


def _hash(url: str) -> str:
    return hashlib.sha1(url.strip().split("#")[0].encode("utf-8")).hexdigest()


def tokenize(text: str) -> str:
    """jieba 分词，供 FTS5 与向量化共用；没装就原样返回。"""
    from .pipeline.vectors import tokens

    return " ".join(tokens(text))


def cmd_init(_: argparse.Namespace) -> None:
    init_db()
    print("建表完成")


def cmd_bootstrap(_: argparse.Namespace) -> None:
    """生产环境初始化：只建主题和数据源，不灌演示数据。"""
    init_db()
    with Session(engine) as session:
        for slug, name, desc in TOPICS:
            if not session.exec(select(Topic).where(Topic.slug == slug)).first():
                session.add(Topic(slug=slug, name=name, description=desc, config_json="{}"))
        session.commit()

        topics = {t.slug: t for t in session.exec(select(Topic)).all()}
        added = 0
        for name, feed, slug in SOURCES:
            if session.exec(select(Source).where(Source.name == name)).first():
                continue
            session.add(Source(topic_id=topics[slug].id, name=name, feed_url=feed))
            added += 1
        session.commit()

        total = len(session.exec(select(Source)).all())
        print(f"主题 {len(topics)} 个，数据源 {total} 个（本次新增 {added}）")


def cmd_seed(args: argparse.Namespace) -> None:
    init_db()
    with Session(engine) as session:
        existing = session.exec(select(Event)).first()
        if existing and not args.force:
            print("库里已有事件，跳过。需要重灌请加 --force")
            return
        if args.force:
            for model in (ArticleEvent, Article, Event, FetchLog, Source, Topic):
                session.exec(delete(model))
            session.commit()

        topics: dict[str, Topic] = {}
        for slug, name, desc in TOPICS:
            t = Topic(slug=slug, name=name, description=desc, config_json="{}")
            session.add(t)
            topics[slug] = t
        session.commit()

        sources: dict[str, Source] = {}
        for name, feed, slug in SOURCES:
            s = Source(topic_id=topics[slug].id, name=name, feed_url=feed)
            session.add(s)
            sources[name] = s
        session.commit()

        for spec in DEMO_EVENTS:
            topic = topics[spec["topic"]]
            seen = _local_dt(*spec["when"])
            event = Event(
                topic_id=topic.id,
                title=spec["title"],
                summary=spec["summary"],
                first_seen_at=seen,
                last_seen_at=seen,
                article_count=len(spec["articles"]),
                source_count=len({a[0] for a in spec["articles"]}),
            )
            session.add(event)
            session.commit()

            for i, (src_name, title, sim) in enumerate(spec["articles"]):
                if src_name not in sources:
                    placeholder = Source(
                        topic_id=topic.id,
                        name=src_name,
                        feed_url="",
                        enabled=False,
                    )
                    session.add(placeholder)
                    session.commit()
                    sources[src_name] = placeholder

                url = f"demo://{topic.slug}/{event.id}/{i}"
                article = Article(
                    topic_id=topic.id,
                    source_id=sources[src_name].id,
                    title=title,
                    url=url,
                    url_hash=_hash(url),
                    content=spec["summary"] * 3,
                    content_length=len(spec["summary"]) * 3,
                    published_at=seen + timedelta(minutes=i * 6),
                    search_text=tokenize(title + " " + spec["summary"]),
                    status="demo",
                )
                session.add(article)
                session.commit()
                session.add(ArticleEvent(article_id=article.id, event_id=event.id, similarity=sim))

            event.last_seen_at = seen + timedelta(minutes=(len(spec["articles"]) - 1) * 6)
            session.add(event)
            session.commit()

        print(f"灌入 {len(DEMO_EVENTS)} 个事件、{len(sources)} 个来源")


def _get_feed(url: str) -> "httpx.Response":
    """带一次重试的 GET：新闻站的超时和 5xx 大多是瞬时的。"""
    last: Exception | None = None
    for attempt in range(2):
        try:
            return httpx.get(
                url,
                headers={"User-Agent": USER_AGENT, "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8"},
                timeout=FETCH_TIMEOUT,
                follow_redirects=True,
            )
        except httpx.HTTPError as exc:
            last = exc
            time.sleep(1.5 * (attempt + 1))
    assert last is not None
    raise last


def _fetch_source(session: Session, src: Source, limit: int) -> tuple[int, int]:
    """抓一个源，返回 (新增, 重复)。失败会抛异常，由调用方记账。"""
    resp = _get_feed(src.feed_url)
    resp.raise_for_status()
    feed = feedparser.parse(resp.content)

    new = dup = 0
    for entry in feed.entries[:limit]:
        url = entry.get("link", "")
        if not url:
            continue
        url_hash = _hash(url)
        if session.exec(select(Article).where(Article.url_hash == url_hash)).first():
            dup += 1
            continue
        summary = entry.get("summary", "") or ""
        published = None
        if entry.get("published_parsed"):
            published = datetime(*entry.published_parsed[:6], tzinfo=UTC)
        session.add(
            Article(
                topic_id=src.topic_id,
                source_id=src.id,
                title=entry.get("title", "").strip(),
                url=url,
                url_hash=url_hash,
                content=summary,
                content_length=len(summary),
                published_at=published,
                search_text=tokenize(entry.get("title", "") + " " + summary),
            )
        )
        new += 1
    session.commit()
    return new, dup


def _run_fetch(session: Session, limit: int) -> dict[str, int]:
    sources = session.exec(select(Source).where(Source.enabled == True)).all()  # noqa: E712
    stats = {"sources": len(sources), "new": 0, "dup": 0, "failed": 0}
    if not sources:
        print("没有启用的源")
        return stats

    for src in sources:
        log = FetchLog(source_id=src.id)
        session.add(log)
        session.commit()
        try:
            new, dup = _fetch_source(session, src, limit)
            log.new_count, log.dup_count = new, dup
            src.last_fetch_at = utcnow()
            src.fail_count = 0
            stats["new"] += new
            stats["dup"] += dup
            print(f"  {src.name}: 新增 {new}，重复 {dup}")
        except Exception as exc:  # noqa: BLE001
            log.error = str(exc)[:200]
            src.fail_count += 1
            stats["failed"] += 1
            print(f"  {src.name}: 失败 {type(exc).__name__} {str(exc)[:80]}")
        finally:
            log.finished_at = utcnow()
            session.add(log)
            session.add(src)
            session.commit()
    return stats


def cmd_eval_build(args: argparse.Namespace) -> None:
    from .eval import build_pairs

    init_db()
    with Session(engine) as session:
        stats = build_pairs(session, args.max_pairs, args.min_similarity)
        print(f"候选对 {stats['candidates']} 组，新建 {stats['created']} 组")


def cmd_eval_autolabel(args: argparse.Namespace) -> None:
    from .eval import autolabel

    init_db()
    with Session(engine) as session:
        n = autolabel(session, args.overlap)
        print(f"自动预标注 {n} 组（按标题词重叠度，需人工复核）")


def cmd_eval_fixture(args: argparse.Namespace) -> None:
    from .eval import make_fixture

    init_db()
    with Session(engine) as session:
        stats = make_fixture(session, args.count)
        print(f"夹具：新建重复稿 {stats['created']} 篇（status=eval，不进首页）")


def cmd_eval_export(args: argparse.Namespace) -> None:
    from .eval import export_metrics

    init_db()
    with Session(engine) as session:
        text = export_metrics(session)
    Path(args.out).write_text(text, encoding="utf-8")
    print(f"已导出到 {args.out}")


def cmd_export(args: argparse.Namespace) -> None:
    """把数据库导出成静态 JSON，供 GitHub Pages 这类纯静态托管使用。"""
    import json

    from .models import ArticleEvent, EventUpdate, StoryClaim
    from .pipeline.digest import latest_digest

    out = Path(args.out)
    (out / "events").mkdir(parents=True, exist_ok=True)

    def dump(name: str, payload: object) -> None:
        (out / name).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    init_db()
    with Session(engine) as session:
        topics = session.exec(select(Topic).order_by(Topic.id)).all()
        topic_by_id = {t.id: t for t in topics}

        events = session.exec(select(Event).order_by(Event.first_seen_at.desc())).all()
        sources = {s.id: s.name for s in session.exec(select(Source)).all()}

        article_rows = session.exec(
            select(ArticleEvent, Article, ArticleEvent.similarity)
            .join(Article, Article.id == ArticleEvent.article_id)
            .order_by(ArticleEvent.similarity.desc())
        ).all()

        by_event: dict[int, list[tuple]] = {}
        for link, article, sim in article_rows:
            by_event.setdefault(link.event_id, []).append((article, sim))

        def safe_json(raw: str, fallback: object) -> object:
            try:
                return json.loads(raw) if raw else fallback
            except ValueError:
                return fallback


        claims_by_event: dict[int, list[StoryClaim]] = {}
        for row in session.exec(select(StoryClaim).order_by(StoryClaim.event_id, StoryClaim.ordinal)).all():
            claims_by_event.setdefault(row.event_id, []).append(row)

        updates_by_event: dict[int, list[dict]] = {}
        for row in session.exec(
            select(EventUpdate).order_by(EventUpdate.event_id, EventUpdate.seq.desc())
        ).all():
            updates_by_event.setdefault(row.event_id, []).append(
                {
                    "seq": row.seq,
                    "at": row.occurred_at.isoformat(),
                    "kind": row.kind,
                    "headline": row.headline,
                    "points": safe_json(row.points_json, []),
                    "article_ids": safe_json(row.article_ids_json, []),
                    "created_at": row.created_at.isoformat(),
                }
            )

        def event_out(e: Event) -> dict:
            topic = topic_by_id.get(e.topic_id)
            articles = by_event.get(e.id, [])
            names: list[str] = []
            for a, _ in articles:
                n = sources.get(a.source_id, "")
                if n and n not in names:
                    names.append(n)
            return {
                "id": e.id,
                "title": e.title,
                "summary": e.summary,
                "summary_source": e.summary_source,
                "topic_slug": topic.slug if topic else "",
                "topic_name": topic.name if topic else "",
                "first_seen_at": e.first_seen_at.isoformat(),
                "last_seen_at": e.last_seen_at.isoformat(),
                "article_count": e.article_count,
                "source_count": e.source_count,
                "sources": names,
                "has_story": bool(e.story),
                "tracking_state": e.tracking_state,
                "update_count": e.update_count,
                "last_update_at": e.last_update_at.isoformat() if e.last_update_at else None,
                "story_stale": e.story_stale,
            }

        items = [event_out(e) for e in events]
        dump("events.json", {"items": items, "total": len(items), "offset": 0, "limit": len(items)})

        for e in events:
            detail = event_out(e)
            detail["articles"] = [
                {
                    "id": a.id,
                    "title": a.title,
                    "url": a.url,
                    "source_name": sources.get(a.source_id, ""),
                    "published_at": a.published_at.isoformat() if a.published_at else None,
                    "content_length": a.content_length,
                    "similarity": round(float(sim), 2),
                }
                for a, sim in by_event.get(e.id, [])
            ]
            detail["story"] = (
                {
                    "body": e.story,
                    "model": e.story_source,
                    "points": safe_json(e.story_points, []),
                    "disagreements": safe_json(e.story_disagreements, []),
                    "generated_at": e.story_at.isoformat() if e.story_at else None,
                    "reading_minutes": max(1, round(len(e.story) / 400)),
                    "meta": safe_json(e.story_meta, {}),
                }
                if e.story
                else None
            )
            detail["updates"] = updates_by_event.get(e.id, [])

            claim_rows = claims_by_event.get(e.id, [])
            if claim_rows and e.story_at and claim_rows[0].story_at == e.story_at:
                summary = {"total": len(claim_rows)}
                for row in claim_rows:
                    summary[row.status] = summary.get(row.status, 0) + 1
                detail["claims"] = {
                    "state": "ready",
                    "story_at": e.story_at.isoformat(),
                    "summary": summary,
                    "claims": [
                        {
                            "ordinal": row.ordinal,
                            "start": row.start,
                            "end": row.end,
                            "text": row.text,
                            "status": row.status,
                            "evidence": safe_json(row.evidence_json, []),
                        }
                        for row in claim_rows
                    ],
                }
            else:
                detail["claims"] = None
            dump(f"events/{e.id}.json", detail)

        dump("topics.json", [{"slug": t.slug, "name": t.name} for t in topics])

        total_events = len(events)
        total_articles = int(session.exec(select(func.count()).select_from(Article)).one())
        enabled_sources = len([1 for s in session.exec(select(Source)).all() if s.enabled])
        updated = session.exec(select(func.max(Event.last_seen_at))).one()

        digest = latest_digest(session)
        dump(
            "digest.json",
            {
                "day": digest.day,
                "text": digest.text,
                "model": digest.model,
                "event_count": digest.event_count,
                "created_at": digest.created_at.isoformat(),
            }
            if digest
            else None,
        )

        dump(
            "stats.json",
            {
                "events": total_events,
                "sources": enabled_sources,
                "articles": total_articles,
                "updated_at": updated.isoformat() if updated else None,
            },
        )

        src_rows = session.exec(
            select(Source, func.count(Article.id))
            .join(Article, Article.source_id == Source.id, isouter=True)
            .where(Source.enabled == True)  # noqa: E712
            .group_by(Source.id)
        ).all()
        dump(
            "sources.json",
            [
                {
                    "name": s.name,
                    "topic": topic_by_id[s.topic_id].name if s.topic_id in topic_by_id else "",
                    "articles": int(n),
                }
                for s, n in src_rows
            ],
        )

        index: list[dict] = []
        for e in events:
            index.append(
                {
                    "kind": "event",
                    "id": e.id,
                    "title": e.title,
                    "snippet": e.summary,
                    "source_name": "",
                    "url": "",
                    "published_at": e.first_seen_at.isoformat(),
                }
            )
        for link, article, _sim in article_rows:
            if article.status != "ok":
                continue
            index.append(
                {
                    "kind": "article",
                    "id": article.id,
                    "title": article.title,
                    "snippet": (article.content or "")[:160],
                    "source_name": sources.get(article.source_id, ""),
                    "url": article.url,
                    "published_at": article.published_at.isoformat() if article.published_at else None,
                }
            )
        dump("search.json", index)

    print(f"已导出到 {out}：{len(items)} 个事件、{len(index)} 条搜索记录")


def cmd_reindex(_: argparse.Namespace) -> None:
    """重算分词列并重建索引。改了分词口径之后必须跑一次。"""
    from .search import reindex

    init_db()
    with Session(engine) as session:
        articles = session.exec(select(Article)).all()
        changed = 0
        for article in articles:
            fresh = tokenize(f"{article.title} {article.content[:2000]}")
            if fresh != article.search_text:
                article.search_text = fresh
                session.add(article)
                changed += 1
        session.commit()
        total = reindex(session)
        print(f"重算分词 {changed} 篇，索引 {total} 条")


def cmd_purge_demo(_: argparse.Namespace) -> None:
    """清掉演示残留：demo 文章、只含 demo 文章的事件、没有 Feed 的空源。"""
    init_db()
    with Session(engine) as session:
        demo_articles = session.exec(select(Article).where(Article.status == "demo")).all()
        demo_ids = [a.id for a in demo_articles]
        if demo_ids:
            session.exec(delete(ArticleEvent).where(ArticleEvent.article_id.in_(demo_ids)))
            session.exec(delete(Article).where(Article.id.in_(demo_ids)))
            session.commit()

        removed_events = 0
        for event in session.exec(select(Event)).all():
            left = session.exec(
                select(ArticleEvent).where(ArticleEvent.event_id == event.id).limit(1)
            ).first()
            if left is None:
                session.delete(event)
                removed_events += 1
        session.commit()

        removed_sources = 0
        for source in session.exec(select(Source)).all():
            if source.feed_url:
                continue
            used = session.exec(
                select(Article).where(Article.source_id == source.id).limit(1)
            ).first()
            if used is None:
                session.delete(source)
                removed_sources += 1
        session.commit()

        print(
            f"删除 demo 文章 {len(demo_ids)} 篇、空事件 {removed_events} 个、无 Feed 的源 {removed_sources} 个"
        )


def cmd_fetch(args: argparse.Namespace) -> None:
    init_db()
    with Session(engine) as session:
        print("抓取：")
        _run_fetch(session, args.limit)


def cmd_story(args: argparse.Namespace) -> None:
    from .pipeline.story import generate_pending

    init_db()
    with Session(engine) as session:
        stats = generate_pending(
            session,
            limit=args.limit,
            force=args.force,
            workers=args.workers,
            stale_only=args.stale,
        )
        print(
            f"长文 {int(stats['events'])} 条：成功 {int(stats['ok'])}，失败 {int(stats['failed'])}，"
            f"跳过 {int(stats['skipped'])}；tokens 入 {int(stats['tokens_in'])} / "
            f"出 {int(stats['tokens_out'])}，估算花费 ¥{stats['cost']}"
        )


def cmd_digest(args: argparse.Namespace) -> None:
    from .pipeline.digest import generate_digest

    init_db()
    with Session(engine) as session:
        result = generate_digest(session, args.day, force=args.force)
        print(f"简报：{result}")


def cmd_claims(args: argparse.Namespace) -> None:
    from .pipeline.claims import generate_pending

    init_db()
    with Session(engine) as session:
        stats = generate_pending(session, limit=args.limit, force=args.force, workers=args.workers)
        print(
            f"核查 {int(stats['events'])} 条：成功 {int(stats['ok'])}，失败 {int(stats['failed'])}，"
            f"跳过 {int(stats['skipped'])}，估算花费 ¥{stats['cost']}"
        )


def cmd_tracking_backfill(_: argparse.Namespace) -> None:
    from .pipeline.tracking import backfill

    init_db()
    with Session(engine) as session:
        print(f"事件追踪回填：{backfill(session)}")


def cmd_tracking_close(_: argparse.Namespace) -> None:
    from .pipeline.tracking import close_stale

    init_db()
    with Session(engine) as session:
        print(f"结束 {close_stale(session)} 个长期没有新报道的事件")


def cmd_daily(args: argparse.Namespace) -> None:
    """定时任务入口：抓取 → 抽取 → 去重 → 聚类 → 摘要 → 长文 → 简报，一次跑完。"""
    from .pipeline import cluster_pending, dedup_pending, extract_pending, summarize_pending
    from .pipeline.digest import generate_digest
    from .pipeline.story import generate_pending as story_pending
    from .pipeline.tracking import close_stale

    started = time.time()
    init_db()
    print(f"[{datetime.now(LOCAL_TZ):%Y-%m-%d %H:%M}] 每日运行开始")

    with Session(engine) as session:
        fetch_stats = _run_fetch(session, args.limit)
        extract_stats = extract_pending(session, args.extract_limit)
        dedup_stats = dedup_pending(session)
        cluster_stats = cluster_pending(session)
        summary_stats = summarize_pending(session)
        story_stats = (
            story_pending(session, limit=args.story_limit, workers=args.story_workers)
            if args.story_limit
            else None
        )
        digest_result = generate_digest(session)
        stale_stats = story_pending(session, limit=5, workers=2, stale_only=True)
        closed_count = close_stale(session)

    elapsed = time.time() - started
    print(
        f"抓取 {fetch_stats['sources']} 个源：新增 {fetch_stats['new']}，重复 {fetch_stats['dup']}，"
        f"失败 {fetch_stats['failed']}"
    )
    print(f"抽取 {extract_stats['ok']}/{extract_stats['tried']} 篇")
    print(f"去重：检查 {dedup_stats['checked']}，判重 {dedup_stats['dup']}")
    print(f"聚类：新事件 {cluster_stats['new_events']}，并入 {cluster_stats['joined']}")
    print(
        f"摘要 {int(summary_stats['events'])} 条：模型 {int(summary_stats['llm'])}，"
        f"抽取 {int(summary_stats['extractive'])}，花费 ¥{summary_stats['cost']}"
    )
    if story_stats:
        print(
            f"长文 {int(story_stats['events'])} 条：成功 {int(story_stats['ok'])}，"
            f"失败 {int(story_stats['failed'])}，花费 ¥{story_stats['cost']}"
        )
    print(f"简报：{digest_result}")
    if stale_stats["events"]:
        print(f"长文补更新：{stale_stats['events']} 条，花费 ¥{stale_stats['cost']}")
    print(f"结束追踪：{closed_count} 个事件")
    print(f"完成，用时 {elapsed:.1f}s")


def cmd_report(args: argparse.Namespace) -> None:
    """看最近几次抓取的情况，排查坏源用。"""
    init_db()
    with Session(engine) as session:
        rows = session.exec(
            select(FetchLog, Source.name)
            .join(Source, Source.id == FetchLog.source_id)
            .order_by(FetchLog.started_at.desc())
            .limit(args.limit)
        ).all()
        if not rows:
            print("还没有抓取记录")
            return
        print(f"{'时间':<17}{'来源':<12}{'新增':>4}{'重复':>4}  状态")
        for log, name in rows:
            status = "OK" if not log.error else f"FAIL {log.error[:40]}"
            print(
                f"{log.started_at.astimezone(LOCAL_TZ):%m-%d %H:%M}    "
                f"{name:<12}{log.new_count:>4}{log.dup_count:>4}  {status}"
            )


def cmd_summarize(args: argparse.Namespace) -> None:
    from .pipeline.summarize import summarize_pending

    init_db()
    with Session(engine) as session:
        stats = summarize_pending(session, force=args.force)
        print(
            f"摘要 {int(stats['events'])} 条：模型 {int(stats['llm'])}，抽取式 {int(stats['extractive'])}；"
            f"tokens 入 {int(stats['tokens_in'])} / 出 {int(stats['tokens_out'])}，"
            f"估算花费 ¥{stats['cost']}"
        )


def cmd_pipeline(args: argparse.Namespace) -> None:
    from .pipeline import cluster_pending, dedup_pending, extract_pending, summarize_pending

    init_db()
    with Session(engine) as session:
        if args.rebuild:
            # 清掉真实数据聚出来的事件，保留种子（demo）事件
            demo_ids = set(
                session.exec(select(ArticleEvent.event_id).join(Article, Article.id == ArticleEvent.article_id)
                             .where(Article.status == "demo")).all()
            )
            for event in session.exec(select(Event)).all():
                if event.id in demo_ids:
                    continue
                session.exec(delete(ArticleEvent).where(ArticleEvent.event_id == event.id))
                session.delete(event)
            session.commit()
            print("已清空自动聚出来的事件")
        if not args.skip_extract:
            print("抽取正文:", extract_pending(session, args.limit))
        print("文章去重:", dedup_pending(session))
        print("事件聚类:", cluster_pending(session))
        print("生成摘要:", summarize_pending(session))
        from .pipeline.entities import extract_pending

        print("抽取实体:", extract_pending(session, limit=args.limit))


def cmd_entities(args: argparse.Namespace) -> None:
    from .pipeline.entities import extract_pending

    init_db()
    with Session(engine) as session:
        print("实体抽取:", extract_pending(session, limit=args.limit, force=args.force))


def cmd_weekly(args: argparse.Namespace) -> None:
    from .pipeline.weekly import generate_weekly

    init_db()
    with Session(engine) as session:
        print("每周风向:", generate_weekly(session, week=args.week, force=args.force))


def main() -> None:
    parser = argparse.ArgumentParser(prog="onefold")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init", help="建表").set_defaults(func=cmd_init)

    sub.add_parser("bootstrap", help="建主题与数据源（不灌演示数据）").set_defaults(func=cmd_bootstrap)

    seed = sub.add_parser("seed", help="灌示例数据")
    seed.add_argument("--force", action="store_true", help="清空后重灌")
    seed.set_defaults(func=cmd_seed)

    summ = sub.add_parser("summarize", help="给事件生成一句话摘要")
    summ.add_argument("--force", action="store_true", help="重写全部事件的摘要")
    summ.set_defaults(func=cmd_summarize)

    story = sub.add_parser("story", help="给事件写 AI 长文（多源综述 + 要点 + 分歧）")
    story.add_argument("--limit", type=int, default=10, help="这轮最多写多少篇")
    story.add_argument("--force", action="store_true", help="已有长文也重写")
    story.add_argument("--workers", type=int, default=3, help="并发调用模型的数量")
    story.add_argument("--stale", action="store_true", help="只重写有新报道、长文待更新的事件")
    story.set_defaults(func=cmd_story)

    digest = sub.add_parser("digest", help="生成每日简报")
    digest.add_argument("--day", default=None, help="YYYY-MM-DD，默认取最近有事件的一天")
    digest.add_argument("--force", action="store_true", help="已有简报也重写")
    digest.set_defaults(func=cmd_digest)

    ent = sub.add_parser("entities", help="为事件抽取核心实体（Storylines）")
    ent.add_argument("--limit", type=int, default=30)
    ent.add_argument("--force", action="store_true")
    ent.set_defaults(func=cmd_entities)

    wk = sub.add_parser("weekly", help="生成每周风向简报")
    wk.add_argument("--week", default=None, help="YYYY-Www，默认本周")
    wk.add_argument("--force", action="store_true")
    wk.set_defaults(func=cmd_weekly)

    claims = sub.add_parser("claims", help="给已有长文做句级核查")
    claims.add_argument("--limit", type=int, default=5)
    claims.add_argument("--force", action="store_true", help="已有核查也重做")
    claims.add_argument("--workers", type=int, default=2)
    claims.set_defaults(func=cmd_claims)

    tb = sub.add_parser("tracking-backfill", help="用历史文章补事件更新记录")
    tb.set_defaults(func=cmd_tracking_backfill)

    tc = sub.add_parser("tracking-close", help="结束长期没有新报道的进行中事件")
    tc.set_defaults(func=cmd_tracking_close)

    pipe = sub.add_parser("pipeline", help="抽取 → 去重 → 聚类 → 摘要")
    pipe.add_argument("--limit", type=int, default=60, help="每轮最多处理多少篇")
    pipe.add_argument("--skip-extract", action="store_true", help="跳过正文抽取")
    pipe.add_argument("--rebuild", action="store_true", help="先清空自动聚出来的事件再重跑")
    pipe.set_defaults(func=cmd_pipeline)

    sub.add_parser("purge-demo", help="清掉演示数据残留").set_defaults(func=cmd_purge_demo)
    sub.add_parser("reindex", help="重建全文索引").set_defaults(func=cmd_reindex)

    exp = sub.add_parser("export", help="导出静态 JSON（给 GitHub Pages 用）")
    exp.add_argument("--out", default="web/public/data")
    exp.set_defaults(func=cmd_export)

    eb = sub.add_parser("eval-build", help="生成待标注的文章对")
    eb.add_argument("--max-pairs", type=int, default=300)
    eb.add_argument("--min-similarity", type=float, default=0.08)
    eb.set_defaults(func=cmd_eval_build)

    ea = sub.add_parser("eval-autolabel", help="按标题重叠做自动预标注（需复核）")
    ea.add_argument("--overlap", type=float, default=0.55)
    ea.set_defaults(func=cmd_eval_autolabel)

    ef = sub.add_parser("eval-fixture", help="生成已知答案的评测夹具（status=eval，不上首页）")
    ef.add_argument("--count", type=int, default=12)
    ef.set_defaults(func=cmd_eval_fixture)

    ee = sub.add_parser("eval-export", help="导出阈值曲线 JSON")
    ee.add_argument("--out", default="docs/eval-metrics.json")
    ee.set_defaults(func=cmd_eval_export)

    fetch = sub.add_parser("fetch", help="抓取所有启用的源")
    fetch.add_argument("--limit", type=int, default=10, help="每个源最多取几条")
    fetch.set_defaults(func=cmd_fetch)

    daily = sub.add_parser("daily", help="每日任务：抓取 → 抽取 → 去重 → 聚类 → 摘要 → 长文")
    daily.add_argument("--limit", type=int, default=10, help="每个源最多取几条")
    daily.add_argument("--extract-limit", type=int, default=60, help="本轮最多抽取多少篇正文")
    daily.add_argument("--story-limit", type=int, default=8, help="本轮最多写几篇长文，0 表示不写")
    daily.add_argument("--story-workers", type=int, default=2, help="长文并发数")
    daily.set_defaults(func=cmd_daily)

    report = sub.add_parser("report", help="查看最近的抓取记录")
    report.add_argument("--limit", type=int, default=20)
    report.set_defaults(func=cmd_report)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
