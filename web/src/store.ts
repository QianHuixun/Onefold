import { useCallback, useEffect, useState } from "react";

const READ_KEY = "onefold_read";
const STAR_KEY = "onefold_starred";

function load(key: string): number[] {
  try {
    const raw = localStorage.getItem(key);
    const parsed: unknown = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed.filter((x): x is number => typeof x === "number") : [];
  } catch {
    return [];
  }
}

function save(key: string, ids: Set<number>) {
  try {
    localStorage.setItem(key, JSON.stringify([...ids]));
  } catch {
    // 隐私模式下写不进去，静默失败，不影响阅读
  }
}

/**
 * 收藏与已读都存 localStorage（PRD 4.1：无账号，换来零注册）。
 * 代价是换设备不同步、清缓存会丢。
 */
export function useEventFlags() {
  const [read, setRead] = useState<Set<number>>(() => new Set(load(READ_KEY)));
  const [starred, setStarred] = useState<Set<number>>(() => new Set(load(STAR_KEY)));

  useEffect(() => save(READ_KEY, read), [read]);
  useEffect(() => save(STAR_KEY, starred), [starred]);

  const markRead = useCallback((id: number) => {
    setRead((prev) => (prev.has(id) ? prev : new Set(prev).add(id)));
  }, []);

  const toggleStar = useCallback((id: number) => {
    setStarred((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }, []);

  const exportStarred = useCallback(() => {
    const payload = JSON.stringify({ exported_at: new Date().toISOString(), starred: [...starred] }, null, 2);
    const url = URL.createObjectURL(new Blob([payload], { type: "application/json" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = "onefold-starred.json";
    link.click();
    URL.revokeObjectURL(url);
  }, [starred]);

  return { read, starred, markRead, toggleStar, exportStarred };
}

const WATCH_KEY = "onefold_watchlist";

function loadStrings(key: string): string[] {
  try {
    const raw = localStorage.getItem(key);
    const parsed: unknown = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed.filter((x): x is string => typeof x === "string" && x.trim().length > 0) : [];
  } catch {
    return [];
  }
}

/** 本地关注词雷达：匹配事件标题、摘要和实体名。 */
export function useWatchlist() {
  const [keywords, setKeywords] = useState<string[]>(() => loadStrings(WATCH_KEY));

  useEffect(() => {
    try {
      localStorage.setItem(WATCH_KEY, JSON.stringify(keywords));
    } catch {
      // ignore
    }
  }, [keywords]);

  const addKeyword = useCallback((kw: string) => {
    const cleaned = kw.trim();
    if (!cleaned) return;
    setKeywords((prev) =>
      prev.some((x) => x.toLowerCase() === cleaned.toLowerCase()) ? prev : [...prev, cleaned],
    );
  }, []);

  const removeKeyword = useCallback((kw: string) => {
    setKeywords((prev) => prev.filter((x) => x !== kw));
  }, []);

  return { keywords, addKeyword, removeKeyword };
}

export function useEventNotes(eventId: number) {
  const key = `onefold_notes_${eventId}`;
  const [note, setNote] = useState<string>(() => {
    try {
      return localStorage.getItem(key) ?? "";
    } catch {
      return "";
    }
  });

  useEffect(() => {
    try {
      if (note.trim()) localStorage.setItem(key, note);
      else localStorage.removeItem(key);
    } catch {
      // ignore
    }
  }, [key, note]);

  return { note, setNote };
}
