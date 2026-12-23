import { useNavigate } from "react-router-dom";
import type { EventItem } from "../types";
import { clock, dayLabel } from "../time";

type Props = {
  event: EventItem;
  read?: boolean;
  starred?: boolean;
  matchedKeywords?: string[];
  onOpen: (id: number) => void;
  onStar: (id: number) => void;
};

export default function EventRow({ event, read, starred, matchedKeywords = [], onOpen, onStar }: Props) {
  const navigate = useNavigate();
  return (
    <article className={`event ${read ? "is-read" : ""}`} onClick={() => onOpen(event.id)}>
      <button
        className={`star ${starred ? "on" : ""}`}
        onClick={(e) => {
          e.stopPropagation();
          onStar(event.id);
        }}
        aria-label={starred ? "取消收藏" : "收藏"}
      >
        {starred ? "★" : "☆"}
      </button>
      <div className="event-top">
        <span className="k">{event.topic_name}</span>
        <span>·</span>
        <time>
          {dayLabel(event.first_seen_at)} {clock(event.first_seen_at)}
        </time>
        {event.has_story && <span className="ai-tag">AI 长文</span>}
        {event.tracking_state === "ongoing" && (
          <span className="track-tag">
            进行中{event.update_count > 0 ? ` · ${event.update_count} 次更新` : ""}
          </span>
        )}
        {read && <span className="read-tag">已读</span>}
        {matchedKeywords.map((kw) => (
          <span key={kw} className="watch-tag">
            关注 · {kw}
          </span>
        ))}
      </div>
      <h2>{event.title}</h2>
      <p>{event.summary}</p>
      {event.entities && event.entities.length > 0 && (
        <div className="entity-pills">
          {event.entities.map((ent) => (
            <button
              key={ent.slug}
              className="entity-pill"
              onClick={(e) => {
                e.stopPropagation();
                navigate(`/entity/${ent.slug}`);
              }}
            >
              {ent.name}
            </button>
          ))}
        </div>
      )}
      <div className="event-foot">
        <span>{event.source_count} 家媒体</span>
        <span className="dot" />
        <span>{clock(event.first_seen_at)}</span>
        <span className="srcs">{event.sources.join(" · ")}</span>
      </div>
    </article>
  );
}
