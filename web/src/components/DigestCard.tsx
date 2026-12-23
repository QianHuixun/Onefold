import { useMemo, useState } from "react";
import type { Digest } from "../types";

function dayText(day: string): string {
  const [y, m, d] = day.split("-");
  if (!y || !m || !d) return day;
  return `${y} 年 ${Number(m)} 月 ${Number(d)} 日`;
}

export default function DigestCard({ digest }: { digest: Digest }) {
  const [open, setOpen] = useState(false);
  const paragraphs = useMemo(
    () =>
      digest.text
        .split(/\n+/)
        .map((p) => p.trim())
        .filter(Boolean),
    [digest.text],
  );
  const collapsible = paragraphs.length > 2;
  const shown = open || !collapsible ? paragraphs : paragraphs.slice(0, 2);

  return (
    <section className={`digest ${open ? "open" : ""}`}>
      <div className="digest-head">
        <span className="digest-label">每日简报</span>
        <span className="digest-day">{dayText(digest.day)}</span>
        <span className="digest-meta">
          AI 编辑 · {digest.event_count} 个事件
        </span>
      </div>
      <div className="digest-text">
        {shown.map((p, i) => (
          <p key={i}>{p}</p>
        ))}
      </div>
      {collapsible && (
        <button className="digest-more" onClick={() => setOpen(!open)}>
          {open ? "收起" : "展开全文"}
        </button>
      )}
    </section>
  );
}
