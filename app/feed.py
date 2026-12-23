"""对外 RSS 2.0 订阅源：输出去重聚类后的高质量事件。"""

from __future__ import annotations

from datetime import UTC, datetime
from email.utils import format_datetime
from xml.etree import ElementTree as ET

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlmodel import Session, select

from .db import get_session
from .models import Article, ArticleEvent, Event, Source, Topic

router = APIRouter()


def _rfc822(moment: datetime) -> str:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return format_datetime(moment)


def build_rss(
    session: Session,
    *,
    base_url: str,
    topic_slug: str | None = None,
    limit: int = 30,
) -> str:
    topic_obj: Topic | None = None
    stmt = select(Event, Topic).join(Topic, Topic.id == Event.topic_id)
    if topic_slug:
        topic_obj = session.exec(select(Topic).where(Topic.slug == topic_slug)).first()
        if topic_obj is None:
            raise HTTPException(status_code=404, detail="topic not found")
        stmt = stmt.where(Topic.slug == topic_slug)

    rows = session.exec(stmt.order_by(Event.first_seen_at.desc()).limit(limit)).all()
    event_ids = [e.id for e, _ in rows]

    sources_by_event: dict[int, list[str]] = {}
    if event_ids:
        src_rows = session.exec(
            select(ArticleEvent.event_id, Source.name)
            .join(Article, Article.id == ArticleEvent.article_id)
            .join(Source, Source.id == Article.source_id)
            .where(ArticleEvent.event_id.in_(event_ids))
        ).all()
        for eid, sname in src_rows:
            names = sources_by_event.setdefault(int(eid), [])
            if sname not in names:
                names.append(sname)

    rss = ET.Element("rss", version="2.0")
    channel = ET.SubElement(rss, "channel")
    title = f"Onefold · 归一（{topic_obj.name}）" if topic_obj else "Onefold · 归一"
    ET.SubElement(channel, "title").text = title
    ET.SubElement(channel, "link").text = base_url.rstrip("/")
    ET.SubElement(channel, "description").text = "多源报道归并后的科技与 AI 事件流"
    ET.SubElement(channel, "language").text = "zh-cn"

    for event, topic in rows:
        item = ET.SubElement(channel, "item")
        ET.SubElement(item, "title").text = event.title
        link = f"{base_url.rstrip('/')}/e/{event.id}"
        ET.SubElement(item, "link").text = link
        ET.SubElement(item, "guid", isPermaLink="true").text = link
        ET.SubElement(item, "category").text = topic.name
        ET.SubElement(item, "pubDate").text = _rfc822(event.first_seen_at)

        src_list = "、".join(sources_by_event.get(event.id, []))
        desc = event.summary or (event.story[:240] + "…" if event.story else event.title)
        if src_list:
            desc = f"{desc}\n\n来源（{event.source_count} 家）：{src_list}"
        ET.SubElement(item, "description").text = desc

    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(rss, encoding="unicode")


@router.get("/feed.xml")
def feed_all(request: Request, session: Session = Depends(get_session)):
    xml = build_rss(session, base_url=str(request.base_url))
    return Response(content=xml, media_type="application/rss+xml; charset=utf-8")


@router.get("/topic/{slug}/feed.xml")
def feed_topic(slug: str, request: Request, session: Session = Depends(get_session)):
    xml = build_rss(session, base_url=str(request.base_url), topic_slug=slug)
    return Response(content=xml, media_type="application/rss+xml; charset=utf-8")
