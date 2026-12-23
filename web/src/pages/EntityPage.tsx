import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { fetchEntity } from "../api";
import { shortTime } from "../time";
import type { EntityDetail } from "../types";

const KIND_LABELS: Record<string, string> = {
  company: "公司 / 机构",
  model: "模型 / 产品",
  tech: "技术 / 标准",
  person: "关键人物",
  other: "实体",
};

export default function EntityPage() {
  const { slug } = useParams();
  const [data, setData] = useState<EntityDetail | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!slug) return;
    setData(null);
    setError("");
    fetchEntity(slug)
      .then(setData)
      .catch(() => setError("没有找到这个实体"));
  }, [slug]);

  if (error) return <div className="state">{error}</div>;
  if (!data) return <div className="state">正在拉取实体脉络…</div>;

  return (
    <section className="subpage">
      <header className="subpage-head">
        <div className="eyebrow">
          <span>实体脉络</span>
          <span className="sep" />
          <span className="tag">{KIND_LABELS[data.kind] ?? "实体"}</span>
        </div>
        <h1>{data.name}</h1>
        <p className="subpage-sub">共关联 {data.event_count} 个事件，按时间倒序排列</p>
      </header>

      <ol className="tracking-list">
        {data.events.map((event) => (
          <li className="track-item" key={event.id}>
            <div className="track-meta">
              <span className="track-seq">{event.topic_name}</span>
              <span className="dot" />
              <time>{shortTime(event.first_seen_at)}</time>
              <span className="dot" />
              <span>{event.source_count} 家来源</span>
              {event.tracking_state === "ongoing" && <span className="track-tag">进行中</span>}
            </div>
            <h3>
              <Link to={`/e/${event.id}`} className="timeline-link">
                {event.title}
              </Link>
            </h3>
            <p className="timeline-sum">{event.summary}</p>
          </li>
        ))}
      </ol>
    </section>
  );
}
