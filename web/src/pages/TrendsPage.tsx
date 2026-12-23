import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { fetchTrends, fetchWeekly } from "../api";
import type { TrendsData, WeeklyDigest } from "../types";

export default function TrendsPage() {
  const [weekly, setWeekly] = useState<WeeklyDigest | null>(null);
  const [trends, setTrends] = useState<TrendsData | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    Promise.all([fetchWeekly().catch(() => null), fetchTrends(7).catch(() => null)]).then(
      ([w, t]) => {
        setWeekly(w);
        setTrends(t);
        setLoading(false);
      },
    );
  }, []);

  if (loading) return <div className="state">正在整理本周风向…</div>;

  const maxEvents = Math.max(1, ...(trends?.days.map((d) => d.events) ?? [1]));

  return (
    <section className="subpage">
      <header className="subpage-head">
        <div className="eyebrow">
          <span>每周风向</span>
          {weekly && (
            <>
              <span className="sep" />
              <span className="tag">{weekly.week}</span>
            </>
          )}
        </div>
        <h1>过去 7 天的科技主线</h1>
        <p className="subpage-sub">
          {weekly
            ? `${weekly.start_day} 至 ${weekly.end_day} · 综合 ${weekly.event_count} 个重点事件`
            : "近 7 天事件热度与高频实体"}
        </p>
      </header>

      {weekly ? (
        <article className="weekly-card">
          <div className="weekly-prose">
            {weekly.text.split(/\n\s*\n/).map((p, i) => (
              <p key={i}>{p}</p>
            ))}
          </div>
          {weekly.highlights.length > 0 && (
            <div className="weekly-highlights">
              <div className="sum-label">本周焦点事件</div>
              <ul>
                {weekly.highlights.map((h, i) => (
                  <li key={i}>{h}</li>
                ))}
              </ul>
            </div>
          )}
        </article>
      ) : (
        <div className="empty-card">还没有生成本周风向简报，可在管理后台或 CLI 运行 weekly 命令生成。</div>
      )}

      {trends && (
        <div className="trends-grid">
          <section className="panel-card">
            <div className="sum-label">近 7 天事件活跃度</div>
            <div className="bar-chart">
              {trends.days.map((d) => (
                <div className="bar-col" key={d.day} title={`${d.day}: ${d.events} 事件 / ${d.articles} 篇`}>
                  <div className="bar-val">{d.events}</div>
                  <div className="bar-track">
                    <div
                      className="bar-fill"
                      style={{ height: `${Math.max(8, (d.events / maxEvents) * 100)}%` }}
                    />
                  </div>
                  <div className="bar-label">{d.day.slice(5)}</div>
                </div>
              ))}
            </div>
          </section>

          <section className="panel-card">
            <div className="sum-label">本周高频实体</div>
            {trends.top_entities.length === 0 ? (
              <p className="empty-note">暂无实体数据，可在后台执行「抽取实体」。</p>
            ) : (
              <div className="entity-pills">
                {trends.top_entities.map((ent) => (
                  <Link key={ent.slug} to={`/entity/${ent.slug}`} className="entity-pill">
                    {ent.name} <span className="c">{ent.count}</span>
                  </Link>
                ))}
              </div>
            )}
          </section>
        </div>
      )}

      {trends && trends.top_events.length > 0 && (
        <section className="panel-card">
          <div className="sum-label">报道最集中的事件</div>
          <ol className="rank">
            {trends.top_events.map((e, i) => (
              <li key={e.id}>
                <span className="n">{String(i + 1).padStart(2, "0")}</span>
                <Link to={`/e/${e.id}`} className="timeline-link">
                  {e.title}
                </Link>
                <span className="c">{e.source_count} 家</span>
              </li>
            ))}
          </ol>
        </section>
      )}
    </section>
  );
}
