import { Link, useLocation } from "react-router-dom";
import { fullDate } from "../time";

type Props = {
  topics: { slug: string; name: string }[];
  active: string;
  onTopic: (slug: string) => void;
  onOpenSearch: () => void;
};

export default function TopBar({ topics, active, onTopic, onOpenSearch }: Props) {
  const { pathname } = useLocation();
  return (
    <header className="topbar">
      <div className="topbar-in">
        <Link className="brand" to="/">
          <span className="brand-cn">归一</span>
          <span className="brand-en">Onefold</span>
        </Link>

        <nav className="nav">
          <a className={pathname === "/" && active === "" ? "on" : ""} onClick={() => onTopic("")} role="button">
            今日
          </a>
          {topics.map((t) => (
            <a
              key={t.slug}
              className={active === t.slug ? "on" : ""}
              onClick={() => onTopic(t.slug)}
              role="button"
            >
              {t.name}
            </a>
          ))}
          <Link to="/trends" className={pathname === "/trends" ? "on" : ""}>
            风向
          </Link>
          <Link to="/radar" className={pathname === "/radar" ? "on" : ""}>
            信源
          </Link>
          <Link to="/about" className={pathname === "/about" ? "on" : ""}>
            关于
          </Link>
          <a href="/feed.xml" target="_blank" rel="noopener noreferrer" title="RSS 订阅">
            RSS
          </a>
        </nav>

        <div className="top-right">
          <button className="search-trigger" onClick={onOpenSearch}>
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
              <circle cx="11" cy="11" r="7" />
              <path d="M16.5 16.5L21 21" />
            </svg>
            搜索
            <span className="kbd">⌘K</span>
          </button>
          <span className="topbar-date">{fullDate()}</span>
        </div>
      </div>
    </header>
  );
}
