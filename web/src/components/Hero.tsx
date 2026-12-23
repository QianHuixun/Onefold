import type { EventItem } from "../types";
import { clock, dayLabel } from "../time";

export default function Hero({ event, onOpen }: { event: EventItem; onOpen: (id: number) => void }) {
  return (
    <section className="hero">
      <div className="eyebrow">
        <span>今日头条</span>
        <span className="sep" />
        <span className="tag">
          {dayLabel(event.first_seen_at)} {clock(event.first_seen_at)}
        </span>
        <span className="sep" />
        <span className="tag">{event.topic_name}</span>
        {event.has_story && <span className="ai-tag">AI 长文</span>}
        {event.tracking_state === "ongoing" && (
          <span className="track-tag">
            进行中{event.update_count > 0 ? ` · ${event.update_count} 次更新` : ""}
          </span>
        )}
      </div>
      <h1>{event.title}</h1>
      <p>{event.summary}</p>
      <div className="hero-meta">
        <span>
          <b>{event.source_count}</b> 家媒体报道
        </span>
        <span className="dot" />
        <span className="hero-srcs">{event.sources.join(" · ")}</span>
        <button className="hero-go" onClick={() => onOpen(event.id)}>
          {event.has_story ? "读长文" : "阅读事件"} <span>→</span>
        </button>
      </div>
    </section>
  );
}
