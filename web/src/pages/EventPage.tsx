import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import {
  STATIC_MODE,
  annotateEventSources,
  askEvent,
  detachArticle,
  fetchClaims,
  fetchEvent,
  mergeEvent,
  requestClaims,
  requestStory,
  type AskTurn,
} from "../api";
import { useEventFlags, useEventNotes } from "../store";
import type { AskCitation, Claim, Claims, EventDetail as Detail } from "../types";
import { clock, dayLabel, shortTime } from "../time";
import MergeDialog from "../components/MergeDialog";

type View = "story" | "updates" | "sources" | "ask";
type StoryState = "idle" | "starting" | "writing" | "failed";
type AskMessage = {
  role: "user" | "assistant";
  content: string;
  citations?: AskCitation[];
  unanswered?: boolean;
};

function loadAskMessages(eventId: number): AskMessage[] {
  try {
    const raw = localStorage.getItem(`onefold_ask_${eventId}`);
    if (!raw) return [];
    const parsed: unknown = JSON.parse(raw);
    return Array.isArray(parsed)
      ? parsed.filter(
          (m): m is AskMessage =>
            typeof m === "object" &&
            m !== null &&
            "role" in m &&
            "content" in m &&
            typeof (m as AskMessage).content === "string",
        )
      : [];
  } catch {
    return [];
  }
}

const POLL_MS = 2400;
const MAX_POLLS = 40;

export default function EventPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const eventId = Number(id);
  const [data, setData] = useState<Detail | null>(null);
  const [error, setError] = useState("");
  const [view, setView] = useState<View>("story");
  const [storyState, setStoryState] = useState<StoryState>("idle");
  const [storyMessage, setStoryMessage] = useState("");
  const [claims, setClaims] = useState<Claims | null>(null);
  const [claimsOn, setClaimsOn] = useState(false);
  const [claimsState, setClaimsState] = useState<"idle" | "starting" | "writing" | "failed">("idle");
  const [claimsMessage, setClaimsMessage] = useState("");
  const [selectedClaim, setSelectedClaim] = useState<number | null>(null);
  const [askMessages, setAskMessages] = useState<AskMessage[]>([]);
  const [askInput, setAskInput] = useState("");
  const [askBusy, setAskBusy] = useState(false);
  const [askError, setAskError] = useState("");
  const { read, starred, markRead, toggleStar } = useEventFlags();
  const token = localStorage.getItem("onefold_admin_token") ?? "";
  const [correcting, setCorrecting] = useState(
    new URLSearchParams(location.search).get("fix") === "1",
  );
  const [merging, setMerging] = useState(false);
  const [flash, setFlash] = useState("");
  const [speaking, setSpeaking] = useState(false);
  const [copied, setCopied] = useState(false);
  const [fontScale, setFontScale] = useState(0);
  const [notesOpen, setNotesOpen] = useState(false);
  const [annotating, setAnnotating] = useState(false);
  const { note, setNote } = useEventNotes(Number.isFinite(eventId) ? eventId : 0);
  const autoTried = useRef<number | null>(null);
  const storyBaseline = useRef("");

  const reload = useCallback(() => {
    fetchEvent(eventId).then(setData).catch(() => undefined);
  }, [eventId]);

  const handleDetach = async (articleId: number) => {
    if (!token) return;
    if (!confirm("把这条报道拆成独立事件？原来的事件会少一家来源。")) return;
    try {
      const res = await detachArticle(token, eventId, articleId);
      setFlash(`已拆成新事件 #${res.event_id}`);
      reload();
    } catch (exc) {
      setFlash(exc instanceof Error ? exc.message : "拆分失败");
    }
  };

  const handleMerge = async (targetId: number) => {
    if (!token) return;
    try {
      await mergeEvent(token, eventId, targetId);
      setMerging(false);
      setFlash("已合并，正在跳转");
      setTimeout(() => navigate(`/e/${targetId}`), 600);
    } catch (exc) {
      setFlash(exc instanceof Error ? exc.message : "合并失败");
    }
  };

  const exportMarkdown = () => {
    if (!data) return;
    const lines: string[] = [
      `# ${data.title}`,
      "",
      `- 主题：${data.topic_name}`,
      `- 时间：${shortTime(data.first_seen_at)}`,
      `- 来源（${data.source_count} 家）：${data.sources.join("、")}`,
      "",
      "## 一句话摘要",
      data.summary || "暂无",
      "",
    ];
    if (data.story?.body) {
      lines.push("## AI 长文", "", data.story.body, "");
      if (data.story.points.length) {
        lines.push("## 核心要点", ...data.story.points.map((p) => `- ${p}`), "");
      }
      if (data.story.disagreements.length) {
        lines.push("## 各方分歧");
        for (const d of data.story.disagreements) {
          lines.push(`### ${d.topic}`, ...d.claims.map((c) => `- **${c.source}**：${c.claim}`), "");
        }
      }
    }
    if (note.trim()) {
      lines.push("## 我的阅读笔记", "", note.trim(), "");
    }
    lines.push(
      "## 原文链接",
      ...data.articles.map((a) => `- [${a.source_name}] [${a.title}](${a.url})`),
      "",
    );
    const blob = new Blob([lines.join("\n")], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `onefold-event-${data.id}.md`;
    link.click();
    URL.revokeObjectURL(url);
  };

  const handleAnnotateSources = async () => {
    setAnnotating(true);
    try {
      await annotateEventSources(eventId);
      reload();
      setFlash("已更新报道视角与双语对照");
    } catch (exc) {
      setFlash(exc instanceof Error ? exc.message : "标注失败");
    } finally {
      setAnnotating(false);
    }
  };

  const startStory = useCallback(async (force = false) => {
    setStoryState("starting");
    setStoryMessage("");
    storyBaseline.current = data?.story?.generated_at ?? "";
    try {
      const res = await requestStory(eventId, force);
      if (res.state === "ready") {
        reload();
        setStoryState("idle");
        return;
      }
      if (res.state === "static") {
        setStoryState("failed");
        setStoryMessage("这是静态快照，只有已经生成好的长文。");
        return;
      }
      setStoryState("writing");
    } catch (exc) {
      setStoryState("failed");
      setStoryMessage(exc instanceof Error ? exc.message : "生成失败");
    }
  }, [eventId, reload, data?.story?.generated_at]);

  useEffect(() => {
    let alive = true;
    const params = new URLSearchParams(location.search);
    const requested = params.get("view");
    const wantClaims = params.get("claims") === "1";
    setData(null);
    setError("");
    setView(
      requested === "updates" || requested === "sources" || requested === "ask"
        ? requested
        : "story",
    );
    setStoryState("idle");
    setStoryMessage("");
    setCopied(false);
    setClaims(null);
    setClaimsOn(false);
    setClaimsState("idle");
    setClaimsMessage("");
    setSelectedClaim(null);
    setAskMessages(Number.isFinite(eventId) ? loadAskMessages(eventId) : []);
    setAskInput("");
    setAskBusy(false);
    setAskError("");
    autoTried.current = null;
    if (!Number.isFinite(eventId)) {
      setError("事件编号不对");
      return;
    }
    fetchEvent(eventId)
      .then((d) => {
        if (!alive) return;
        setData(d);
        markRead(eventId);
        fetchClaims(eventId)
          .then((c) => {
            if (!alive) return;
            setClaims(c);
            if (wantClaims && c.state === "ready") setClaimsOn(true);
          })
          .catch(() => undefined);
      })
      .catch(() => alive && setError("这条事件没取到，可能已经被删除"));
    return () => {
      alive = false;
    };
  }, [eventId, markRead]);

  // 没有长文时自动让后端写一篇，同一事件只试一次，失败不反复烧钱
  useEffect(() => {
    if (!data || data.story || STATIC_MODE) return;
    if (autoTried.current === data.id) return;
    autoTried.current = data.id;
    void startStory();
  }, [data, startStory]);

  const startClaims = useCallback(async (force = false) => {
    setClaimsState("starting");
    setClaimsMessage("");
    try {
      const res = await requestClaims(eventId, force);
      if (res.state === "ready") {
        setClaims(await fetchClaims(eventId));
        setClaimsOn(true);
        setClaimsState("idle");
        return;
      }
      if (res.state === "static") {
        setClaimsState("failed");
        setClaimsMessage("静态快照只有已经生成好的核查结果。");
        return;
      }
      setClaimsState("writing");
    } catch (exc) {
      setClaimsState("failed");
      setClaimsMessage(exc instanceof Error ? exc.message : "核查失败");
    }
  }, [eventId]);

  const toggleClaims = () => {
    if (claimsOn) {
      setClaimsOn(false);
      setSelectedClaim(null);
      return;
    }
    if (claims?.state === "ready") {
      setClaimsOn(true);
      return;
    }
    void startClaims();
  };

  // 后台生成期间轮询事件详情，正文出现就停
  useEffect(() => {
    if (storyState !== "writing") return;
    let alive = true;
    let polls = 0;
    let timer = 0;
    const tick = async () => {
      if (!alive) return;
      polls += 1;
      try {
        const fresh = await fetchEvent(eventId);
        if (!alive) return;
        if (fresh.story && fresh.story.generated_at !== storyBaseline.current) {
          setData(fresh);
          setStoryState("idle");
          setClaims(null);
          setClaimsOn(false);
          setSelectedClaim(null);
          fetchClaims(eventId).then((c) => alive && setClaims(c)).catch(() => undefined);
          return;
        }
      } catch {
        // 网络抖一下就继续等
      }
      if (polls >= MAX_POLLS) {
        setStoryState("failed");
        setStoryMessage("等太久了，可能没写成。可以再试一次。");
        return;
      }
      timer = window.setTimeout(tick, POLL_MS);
    };
    timer = window.setTimeout(tick, 1600);
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, [storyState, eventId]);

  useEffect(() => {
    if (claimsState !== "writing") return;
    let alive = true;
    let polls = 0;
    let timer = 0;
    const tick = async () => {
      if (!alive) return;
      polls += 1;
      try {
        const fresh = await fetchClaims(eventId);
        if (!alive) return;
        if (fresh.state === "ready") {
          setClaims(fresh);
          setClaimsOn(true);
          setClaimsState("idle");
          return;
        }
      } catch {
        // 继续等
      }
      if (polls >= MAX_POLLS) {
        setClaimsState("failed");
        setClaimsMessage("核查等太久了，稍后再试。");
        return;
      }
      timer = window.setTimeout(tick, POLL_MS);
    };
    timer = window.setTimeout(tick, 1800);
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, [claimsState, eventId]);

  useEffect(() => {
    return () => {
      window.speechSynthesis?.cancel();
    };
  }, []);

  const story = data?.story ?? null;

  const storyParagraphs = useMemo(() => {
    const body = story?.body ?? "";
    const out: { text: string; start: number; end: number }[] = [];
    const gap = /\n+/g;
    let cursor = 0;
    let match: RegExpExecArray | null;
    const push = (from: number, to: number) => {
      const raw = body.slice(from, to);
      const left = raw.length - raw.trimStart().length;
      const text = raw.trim();
      if (text) out.push({ text, start: from + left, end: from + left + text.length });
    };
    while ((match = gap.exec(body)) !== null) {
      push(cursor, match.index);
      cursor = match.index + match[0].length;
    }
    push(cursor, body.length);
    return out;
  }, [story]);

  const selected = claims?.claims.find((c) => c.ordinal === selectedClaim) ?? null;

  const renderParagraph = (paragraph: { text: string; start: number; end: number }): ReactNode => {
    if (!claimsOn || claims?.state !== "ready" || !story) return paragraph.text;
    const inside = claims.claims.filter((c) => c.start >= paragraph.start && c.end <= paragraph.end);
    if (inside.length === 0) return paragraph.text;
    const pieces: ReactNode[] = [];
    let cursor = paragraph.start;
    for (const claim of inside) {
      if (claim.start > cursor) pieces.push(story.body.slice(cursor, claim.start));
      pieces.push(
        <span
          key={claim.ordinal}
          className={`claim ${claim.status} ${selectedClaim === claim.ordinal ? "on" : ""}`}
          onClick={() => setSelectedClaim(claim.ordinal)}
        >
          {story.body.slice(claim.start, claim.end)}
        </span>,
      );
      cursor = claim.end;
    }
    if (cursor < paragraph.end) pieces.push(story.body.slice(cursor, paragraph.end));
    return pieces;
  };

  const persistAsk = (messages: AskMessage[]) => {
    try {
      localStorage.setItem(`onefold_ask_${eventId}`, JSON.stringify(messages.slice(-20)));
    } catch {
      // 存不下就算了，不影响本次对话
    }
  };

  const sendQuestion = async (text: string) => {
    const question = text.trim();
    if (!question || askBusy || STATIC_MODE) return;
    setAskBusy(true);
    setAskError("");
    setAskInput("");
    const withUser: AskMessage[] = [...askMessages, { role: "user", content: question }];
    setAskMessages(withUser);
    persistAsk(withUser);
    const history: AskTurn[] = withUser
      .slice(0, -1)
      .slice(-4)
      .map((m) => ({ role: m.role, content: m.content }));
    try {
      const answer = await askEvent(eventId, question, history);
      const next: AskMessage[] = [
        ...withUser,
        {
          role: "assistant",
          content: answer.answer,
          citations: answer.citations,
          unanswered: answer.unanswered,
        },
      ];
      setAskMessages(next);
      persistAsk(next);
    } catch (exc) {
      setAskError(exc instanceof Error ? exc.message : "追问失败");
    } finally {
      setAskBusy(false);
    }
  };

  const renderAnswer = (message: AskMessage): ReactNode => {
    if (!message.citations?.length) return message.content;
    const byId = new Map(message.citations.map((c) => [c.id, c]));
    return message.content.split(/(\[S\d+\])/g).map((part, index) => {
      const match = part.match(/^\[(S\d+)\]$/);
      const citation = match ? byId.get(match[1]) : undefined;
      return citation ? (
        <a
          className="cite"
          key={index}
          href={citation.url}
          target="_blank"
          rel="noopener noreferrer"
        >
          {part}
        </a>
      ) : (
        part
      );
    });
  };

  const statusLabel: Record<Claim["status"], string> = {
    supported: "原文有直接依据",
    partial: "部分依据，需要拼起来",
    unsupported: "没有找到直接依据",
    conflict: "各家说法有冲突",
  };

  const toggleSpeak = () => {
    if (!story) return;
    const synth = window.speechSynthesis;
    if (!synth) {
      setFlash("这个浏览器不支持朗读");
      return;
    }
    if (speaking) {
      synth.cancel();
      setSpeaking(false);
      return;
    }
    const utter = new SpeechSynthesisUtterance(`${data?.title ?? ""}。${story.body}`);
    utter.lang = "zh-CN";
    utter.rate = 1.02;
    utter.onend = () => setSpeaking(false);
    utter.onerror = () => setSpeaking(false);
    synth.cancel();
    synth.speak(utter);
    setSpeaking(true);
  };

  const copyStory = async () => {
    if (!story || !data) return;
    try {
      await navigator.clipboard.writeText(`${data.title}\n\n${story.body}`);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      setFlash("复制失败，浏览器没给权限");
    }
  };

  const sims = data?.articles.map((a) => a.similarity) ?? [];

  return (
    <section className="event-page">
      <div className="crumb">
        <Link to="/">今日</Link>
        <span>/</span>
        <span className="now">{data ? data.topic_name : "事件"}</span>
      </div>

      {error && <p className="empty-note">{error}</p>}
      {!data && !error && <p className="empty-note">读取中…</p>}

      {data && (
        <>
          <header className="event-head">
            <div className="eyebrow">
              <span>{data.topic_name}</span>
              <span className="sep" />
              <span className="tag">
                {dayLabel(data.first_seen_at)} {clock(data.first_seen_at)}
              </span>
              {read.has(data.id) && <span className="tag">已读</span>}
              {data.tracking_state === "ongoing" && (
                <span className="tag track-tag">
                  进行中{data.update_count > 0 ? ` · 第 ${data.update_count} 次更新` : ""}
                </span>
              )}
            </div>
            <h1>{data.title}</h1>
            <div className="event-meta">
              <span>
                <b>{data.article_count}</b> 篇报道
              </span>
              <span className="dot" />
              <span>
                <b>{data.source_count}</b> 家来源
              </span>
              {sims.length > 1 && (
                <>
                  <span className="dot" />
                  <span>
                    相似度 {Math.min(...sims).toFixed(2)}–{Math.max(...sims).toFixed(2)}
                  </span>
                </>
              )}
              <button
                className={`event-star ${starred.has(data.id) ? "on" : ""}`}
                onClick={() => toggleStar(data.id)}
              >
                {starred.has(data.id) ? "★ 已收藏" : "☆ 收藏"}
              </button>
              {token && (
                <button
                  className={`event-star ${correcting ? "on" : ""}`}
                  onClick={() => {
                    setCorrecting(!correcting);
                    if (!correcting) setView("sources");
                  }}
                >
                  {correcting ? "退出纠错" : "纠错"}
                </button>
              )}
              {data.entities && data.entities.length > 0 && (
                <div className="entity-pills inline">
                  {data.entities.map((ent) => (
                    <Link key={ent.slug} to={`/entity/${ent.slug}`} className="entity-pill">
                      {ent.name}
                    </Link>
                  ))}
                </div>
              )}
            </div>
          </header>

          <div className="view-tabs">
            <button
              className={`view-tab ${view === "story" ? "on" : ""}`}
              onClick={() => setView("story")}
            >
              AI 长文
              {story && <span className="n">{story.reading_minutes} 分钟</span>}
            </button>
            {data.update_count > 0 && (
              <button
                className={`view-tab ${view === "updates" ? "on" : ""}`}
                onClick={() => setView("updates")}
              >
                事件进展 <span className="n">{data.update_count}</span>
              </button>
            )}
            <button
              className={`view-tab ${view === "sources" ? "on" : ""}`}
              onClick={() => setView("sources")}
            >
              来源对照 <span className="n">{data.article_count}</span>
            </button>
            <button
              className={`view-tab ${view === "ask" ? "on" : ""}`}
              onClick={() => setView("ask")}
            >
              追问
            </button>
            <span className="view-hint">
              {view === "story"
                ? "同一件事，读完这一篇就够了"
                : view === "updates"
                  ? "倒序，最新在上"
                  : view === "ask"
                    ? "答案只来自这几篇原文"
                    : "按与事件中心的相似度排序"}
            </span>
          </div>

          {view === "story" ? (
            <div className="event-body">
              {story && data.story_stale && (
                <div className={`stale-bar ${storyState === "writing" ? "busy" : ""}`}>
                  <span>
                    {storyState === "writing"
                      ? "正在根据新报道重写长文…"
                      : storyState === "failed"
                        ? storyMessage || "更新失败，稍后再试。"
                        : "这之后又有新报道，长文还没跟上。"}
                  </span>
                  {!STATIC_MODE && storyState !== "writing" && (
                    <button className="btn" onClick={() => void startStory(true)}>
                      更新长文
                    </button>
                  )}
                </div>
              )}
              {story ? (
                <article className="story">
                  <div className="story-top">
                    <div className="story-byline">
                      <span className="story-badge">AI 长文</span>
                      <span>{story.meta.sources?.length || data.source_count} 家来源整理</span>
                      <span className="dot" />
                      <span>约 {story.reading_minutes} 分钟</span>
                      <span className="dot" />
                      <span>{story.model || "大模型"}</span>
                    </div>
                    <div className="story-tools">
                      <button
                        className={claimsOn ? "on" : ""}
                        onClick={toggleClaims}
                        disabled={claimsState === "starting" || claimsState === "writing"}
                      >
                        {claimsState === "starting" || claimsState === "writing"
                          ? "核查中…"
                          : claimsOn
                            ? "退出核查"
                            : claims?.state === "ready"
                              ? "核查"
                              : "核查这篇"}
                      </button>
                      <button className={speaking ? "on" : ""} onClick={toggleSpeak}>
                        {speaking ? "■ 停止" : "▶ 朗读"}
                      </button>
                      <button className={copied ? "on" : ""} onClick={copyStory}>
                        {copied ? "已复制" : "复制"}
                      </button>
                      <button className={notesOpen || note.trim() ? "on" : ""} onClick={() => setNotesOpen((v) => !v)}>
                        笔记{note.trim() ? " · 已记" : ""}
                      </button>
                      <button onClick={exportMarkdown}>导出 MD</button>
                      <button
                        onClick={() => setFontScale((s) => Math.max(0, s - 1))}
                        aria-label="缩小字号"
                        disabled={fontScale === 0}
                      >
                        A−
                      </button>
                      <button
                        onClick={() => setFontScale((s) => Math.min(2, s + 1))}
                        aria-label="放大字号"
                        disabled={fontScale === 2}
                      >
                        A+
                      </button>
                    </div>
                  </div>

                  {claimsOn && claims?.state === "ready" && (
                    <div className="claims-summary">
                      <span>已核查 {claims.summary.total ?? claims.claims.length} 句</span>
                      <span className="ok">{claims.summary.supported ?? 0} 有直接依据</span>
                      <span className="warn">{claims.summary.partial ?? 0} 部分依据</span>
                      <span className="no">{claims.summary.unsupported ?? 0} 没找到依据</span>
                      <span className="hint">点句子看原文</span>
                    </div>
                  )}
                  {claimsState === "failed" && <p className="claims-failed">{claimsMessage}</p>}

                  {notesOpen && (
                    <div className="notes-box">
                      <div className="notes-head">
                        <span>个人阅读笔记（本地保存，随导出 MD 一起打包）</span>
                      </div>
                      <textarea
                        value={note}
                        onChange={(e) => setNote(e.target.value)}
                        placeholder="写下你的批注、疑问或跟进想法…"
                        rows={3}
                      />
                    </div>
                  )}

                  <div className="story-grid">
                    <div className={`story-text fs-${fontScale}`}>
                      {storyParagraphs.map((p, i) => (
                        <p key={i} className={i === 0 ? "lede" : ""}>
                          {renderParagraph(p)}
                        </p>
                      ))}
                    </div>

                    <aside className="story-aside">
                      {selected && (
                        <section className="aside-block claim-panel">
                          <h3>这句的依据</h3>
                          <div className={`claim-status ${selected.status}`}>
                            {statusLabel[selected.status]}
                          </div>
                          <blockquote className="claim-sentence">{selected.text}</blockquote>
                          {selected.evidence.map((item, index) => (
                            <a
                              className="evidence"
                              key={`${item.article_id}-${item.ordinal}-${index}`}
                              href={item.url}
                              target="_blank"
                              rel="noopener noreferrer"
                            >
                              <div className="evidence-src">
                                {item.source} · {item.title}
                              </div>
                              <div className="evidence-text">{item.sentence}</div>
                            </a>
                          ))}
                          {selected.status === "unsupported" && (
                            <p className="claim-note">
                              原文里没有直接对应，可能是模型综合出来的。请点开来源核对。
                            </p>
                          )}
                          <button className="link" onClick={() => setSelectedClaim(null)}>
                            返回要点
                          </button>
                        </section>
                      )}

                      {story.points.length > 0 && (
                        <section className="aside-block">
                          <h3>要点</h3>
                          <ol className="point-list">
                            {story.points.map((point, i) => (
                              <li key={i}>{point}</li>
                            ))}
                          </ol>
                        </section>
                      )}

                      {story.disagreements.length > 0 && (
                        <section className="aside-block">
                          <h3>各家说法的出入</h3>
                          {story.disagreements.map((item, i) => (
                            <div className="dis-item" key={i}>
                              <div className="dis-topic">{item.topic}</div>
                              {item.claims.map((claim, j) => (
                                <div className="dis-claim" key={j}>
                                  <span className="dis-source">{claim.source}</span>
                                  <span>{claim.claim}</span>
                                </div>
                              ))}
                            </div>
                          ))}
                        </section>
                      )}

                      <section className="aside-block">
                        <h3>来源</h3>
                        <ul className="aside-sources">
                          {data.sources.map((name) => (
                            <li key={name}>{name}</li>
                          ))}
                        </ul>
                      </section>
                    </aside>
                  </div>

                  <footer className="story-foot">
                    <p>
                      本文由 {story.model || "大模型"} 依据 {data.source_count} 家来源整理
                      {story.generated_at
                        ? `，${dayLabel(story.generated_at)} ${clock(story.generated_at)} 生成`
                        : ""}
                      。人名、数字和结论请点开原文核对，AI 写作会出错。
                    </p>
                    <button className="btn" onClick={() => setView("sources")}>
                      查看 {data.article_count} 篇原文
                    </button>
                  </footer>
                </article>
              ) : storyState === "starting" || storyState === "writing" ? (
                <div className="story-pending">
                  <div className="writing-dots" aria-hidden="true">
                    <span />
                    <span />
                    <span />
                  </div>
                  <h2>正在读 {data.source_count} 家来源，写这篇长文</h2>
                  <p>通常十几秒。写好后会留在这页，不用跳去原文。</p>
                </div>
              ) : (
                <div className="story-pending">
                  <h2>这篇还没有长文</h2>
                  <p>
                    {storyMessage ||
                      (STATIC_MODE
                        ? "这是静态快照，没有后端可以现场生成。切到「来源对照」看原文。"
                        : "可以让模型根据这几篇报道写一篇，读完再决定要不要看原文。")}
                  </p>
                  <div className="pending-actions">
                    {!STATIC_MODE && (
                      <button className="btn solid" onClick={() => void startStory()}>
                        现在写一篇
                      </button>
                    )}
                    <button className="btn" onClick={() => setView("sources")}>
                      先看来源
                    </button>
                  </div>
                </div>
              )}
            </div>
          ) : view === "updates" ? (
            <div className="event-body">
              <div className="tracking-intro">
                <div className="sum-label">事件起点 · {shortTime(data.first_seen_at)}</div>
                <h2>{data.update_count} 次更新</h2>
                <p>同一事件又并进新报道时记一条。长文不跟着每次重写，只在必要时更新。</p>
              </div>
              {data.updates.length === 0 ? (
                <p className="empty-note">还没有更新记录。</p>
              ) : (
                <ol className="tracking-list">
                  {data.updates.map((update) => (
                    <li className="track-item" key={update.seq}>
                      <div className="track-meta">
                        <span className="track-seq">第 {update.seq} 次更新</span>
                        <span className="dot" />
                        <time>{shortTime(update.at)}</time>
                        {update.kind === "correction" && <span className="track-kind">人工纠错</span>}
                      </div>
                      <h3>{update.headline}</h3>
                      {update.points.length > 0 && (
                        <ul className="track-points">
                          {update.points.map((point, index) => (
                            <li key={index}>
                              <span>{point.text}</span>
                              {point.sources.length > 0 && (
                                <span className="track-src">{point.sources.join(" · ")}</span>
                              )}
                            </li>
                          ))}
                        </ul>
                      )}
                      {update.article_ids.length > 0 && (
                        <div className="track-links">
                          {update.article_ids.flatMap((articleId) => {
                            const article = data.articles.find((a) => a.id === articleId);
                            if (!article) return [];
                            if (
                              update.points.some((point) =>
                                article.title.startsWith(point.text.slice(0, 20)),
                              )
                            ) {
                              return [];
                            }
                            return [
                              <a
                                key={articleId}
                                href={article.url}
                                target="_blank"
                                rel="noopener noreferrer"
                              >
                                {article.source_name} · {article.title}
                              </a>,
                            ];
                          })}
                        </div>
                      )}
                    </li>
                  ))}
                  <li className="track-start">
                    <div className="track-meta">
                      <span className="track-seq">事件起点</span>
                      <span className="dot" />
                      <time>{shortTime(data.first_seen_at)}</time>
                    </div>
                    <p>{data.summary}</p>
                  </li>
                </ol>
              )}
            </div>
          ) : view === "ask" ? (
            <div className="event-body ask-body">
              <div className="ask-head">
                <div className="sum-label">只读这 {data.article_count} 篇原文</div>
                <h2>追问这件事</h2>
                <p>答案只来自这几篇报道，句末的 [S1] 可以点回原文。材料里没有的，它会直说。</p>
              </div>

              {STATIC_MODE && (
                <p className="empty-note">静态快照不支持追问，请用线上版本。</p>
              )}

              {askMessages.length === 0 && !STATIC_MODE && (
                <div className="ask-suggestions">
                  {["谁最先报道的？", "各家数字有什么出入？", "关键原话是什么？", "还有哪些没确认的？"].map(
                    (question) => (
                      <button
                        key={question}
                        onClick={() => void sendQuestion(question)}
                        disabled={askBusy}
                      >
                        {question}
                      </button>
                    ),
                  )}
                </div>
              )}

              <div className="ask-messages">
                {askMessages.map((message, index) => (
                  <div className={`ask-msg ${message.role}`} key={index}>
                    <div className="ask-role">{message.role === "user" ? "你" : "AI 编辑"}</div>
                    <div className="ask-text">
                      {message.role === "assistant" ? renderAnswer(message) : message.content}
                    </div>
                    {message.role === "assistant" &&
                      message.unanswered &&
                      (!message.citations || message.citations.length === 0) && (
                        <span className="ask-none">材料里没有</span>
                      )}
                    {message.role === "assistant" &&
                      message.citations &&
                      message.citations.length > 0 && (
                        <div className="ask-citations">
                          {message.citations.map((citation) => (
                            <a
                              key={citation.id}
                              href={citation.url}
                              target="_blank"
                              rel="noopener noreferrer"
                            >
                              [{citation.id}] {citation.source} · {citation.title}
                            </a>
                          ))}
                        </div>
                      )}
                  </div>
                ))}
                {askBusy && (
                  <div className="ask-msg assistant">
                    <div className="ask-role">AI 编辑</div>
                    <div className="ask-text typing">正在翻这几篇原文…</div>
                  </div>
                )}
              </div>

              {askError && <p className="claims-failed">{askError}</p>}

              <div className="ask-input">
                <textarea
                  value={askInput}
                  onChange={(e) => setAskInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey) {
                      e.preventDefault();
                      void sendQuestion(askInput);
                    }
                  }}
                  placeholder="问点什么，比如「谁先报道的？」"
                  rows={2}
                  disabled={askBusy || STATIC_MODE}
                />
                <button
                  className="btn solid"
                  onClick={() => void sendQuestion(askInput)}
                  disabled={askBusy || !askInput.trim() || STATIC_MODE}
                >
                  发送
                </button>
              </div>
            </div>
          ) : (
            <div className="event-body">
              <div className="sum-label">
                {data.summary_source && data.summary_source !== "extractive"
                  ? `AI 摘要 · ${data.summary_source}`
                  : "抽取式摘要 · 取最接近事件中心那篇的首句"}
              </div>
              <blockquote className="sum-text">{data.summary}</blockquote>

              <div className="sec-head">
                <h2>
                  {data.source_count === data.article_count
                    ? `${data.source_count} 家媒体怎么说`
                    : `${data.article_count} 篇报道怎么说`}
                </h2>
                {correcting ? (
                  <button className="btn" onClick={() => setMerging(true)}>
                    整个事件合并到…
                  </button>
                ) : (
                  <button className="btn" onClick={handleAnnotateSources} disabled={annotating}>
                    {annotating ? "分析中…" : "分析视角与双语对照"}
                  </button>
                )}
              </div>

              {flash && <p className="admin-ok">{flash}</p>}

              {data.articles.map((a) => (
                <div className="src-row" key={a.id}>
                  <div className="src-name">
                    {a.source_name}
                    {a.angle && <span className="angle-tag">{a.angle}</span>}
                  </div>
                  <div>
                    <a
                      className="src-title"
                      href={a.url}
                      target="_blank"
                      rel="noopener noreferrer"
                    >
                      {a.title}
                    </a>
                    {a.title_zh && <div className="src-zh-title">译：{a.title_zh}</div>}
                    {a.lead_zh && <div className="src-zh-lead">{a.lead_zh}</div>}
                    <div className="src-meta">
                      {a.published_at
                        ? `${dayLabel(a.published_at)} ${clock(a.published_at)}`
                        : ""}
                      {a.content_length ? ` · 约 ${Math.round(a.content_length / 3)} 字` : ""}
                    </div>
                  </div>
                  <div className="src-sim">{a.similarity.toFixed(2)}</div>
                  <div className="src-actions">
                    <a
                      className="src-open"
                      href={a.url}
                      target="_blank"
                      rel="noopener noreferrer"
                    >
                      原文 ↗
                    </a>
                    {correcting && data.articles.length > 1 && (
                      <button className="link danger" onClick={() => handleDetach(a.id)}>
                        拆出
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </>
      )}

      {merging && data && (
        <MergeDialog currentId={data.id} onClose={() => setMerging(false)} onPick={handleMerge} />
      )}
    </section>
  );
}
