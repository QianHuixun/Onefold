import { useEffect, useState } from "react";
import { fetchSourceRadar } from "../api";
import type { SourceRadar } from "../types";

export default function RadarPage() {
  const [rows, setRows] = useState<SourceRadar[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    fetchSourceRadar()
      .then(setRows)
      .catch(() => undefined)
      .finally(() => setLoading(false));
  }, []);

  if (loading) return <div className="state">正在统计信源画像…</div>;

  return (
    <section className="subpage">
      <header className="subpage-head">
        <div className="eyebrow">
          <span>信源画像</span>
          <span className="sep" />
          <span className="tag">Media Radar</span>
        </div>
        <h1>各家媒体速度与覆盖矩阵</h1>
        <p className="subpage-sub">
          基于已聚类的多源事件计算首发率、独家率与平均跟进延迟（小时）。
        </p>
      </header>

      <div className="radar-table-wrap">
        <table className="radar-table">
          <thead>
            <tr>
              <th>信源</th>
              <th>主题</th>
              <th>文章数</th>
              <th>参与事件</th>
              <th>首发率</th>
              <th>独家率</th>
              <th>平均延迟</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.name}>
                <td className="src-strong">
                  {r.name}
                  {!r.enabled && <span className="muted-tag">已停用</span>}
                </td>
                <td>{r.topic}</td>
                <td>{r.articles}</td>
                <td>{r.events}</td>
                <td>{Math.round(r.first_rate * 100)}%</td>
                <td>{Math.round(r.exclusive_rate * 100)}%</td>
                <td>{r.avg_lag_hours.toFixed(1)}h</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
