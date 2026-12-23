export type Topic = { slug: string; name: string };

export type EntityBrief = { slug: string; name: string; kind: string };

export type EventItem = {
  id: number;
  title: string;
  summary: string;
  summary_source: string;
  topic_slug: string;
  topic_name: string;
  first_seen_at: string;
  last_seen_at: string;
  article_count: number;
  source_count: number;
  sources: string[];
  entities?: EntityBrief[];
  has_story: boolean;
  tracking_state: string;
  update_count: number;
  last_update_at: string | null;
  story_stale: boolean;
};

export type EventPage = {
  items: EventItem[];
  total: number;
  offset: number;
  limit: number;
};

export type Stats = {
  events: number;
  sources: number;
  articles: number;
  updated_at: string | null;
};

export type ArticleItem = {
  id: number;
  title: string;
  url: string;
  source_name: string;
  published_at: string | null;
  content_length: number;
  similarity: number;
  angle?: string;
  title_zh?: string;
  lead_zh?: string;
};

export type StoryClaim = { source: string; claim: string };

export type StoryDisagreement = { topic: string; claims: StoryClaim[] };

export type StoryMeta = {
  tokens_in?: number;
  tokens_out?: number;
  cost?: number;
  sources?: string[];
};

export type Story = {
  body: string;
  model: string;
  points: string[];
  disagreements: StoryDisagreement[];
  generated_at: string | null;
  reading_minutes: number;
  meta: StoryMeta;
};

export type UpdatePoint = { text: string; sources: string[] };

export type EventUpdate = {
  seq: number;
  at: string;
  kind: string;
  headline: string;
  points: UpdatePoint[];
  article_ids: number[];
  created_at: string | null;
};

export type ClaimEvidence = {
  article_id: number;
  source: string;
  title: string;
  url: string;
  ordinal: number;
  sentence: string;
};

export type Claim = {
  ordinal: number;
  start: number;
  end: number;
  text: string;
  status: "supported" | "partial" | "unsupported" | "conflict";
  evidence: ClaimEvidence[];
};

export type Claims = {
  state: "ready" | "missing";
  story_at: string | null;
  summary: Record<string, number>;
  claims: Claim[];
};

export type EventDetail = EventItem & {
  articles: ArticleItem[];
  story: Story | null;
  updates: EventUpdate[];
  claims?: Claims;
};

export type Digest = {
  day: string;
  text: string;
  model: string;
  event_count: number;
  created_at: string;
};


export type AskCitation = {
  id: string;
  article_id: number;
  source: string;
  title: string;
  url: string;
};

export type AskAnswer = {
  answer: string;
  citations: AskCitation[];
  unanswered: boolean;
  remaining: number;
};

export type EntityDetail = EntityBrief & {
  event_count: number;
  events: EventItem[];
};

export type WeeklyDigest = {
  week: string;
  start_day: string;
  end_day: string;
  text: string;
  highlights: string[];
  top_entities: (EntityBrief & { count: number })[];
  model: string;
  event_count: number;
  created_at: string;
};

export type TrendsData = {
  days: { day: string; events: number; articles: number }[];
  top_entities: (EntityBrief & { count: number })[];
  top_events: EventItem[];
};

export type SourceRadar = {
  name: string;
  topic: string;
  enabled: boolean;
  articles: number;
  events: number;
  first_count: number;
  first_rate: number;
  exclusive_count: number;
  exclusive_rate: number;
  avg_lag_hours: number;
};

export type ObservabilityData = {
  llm_cost: {
    total: number;
    breakdown: { module: string; tokens_in: number; tokens_out: number; cost: number }[];
  };
  ask: {
    total: number;
    unanswered: number;
    unanswered_rate: number;
    recent_unanswered: { event_id: number; question: string; created_at: string }[];
  };
  claims: {
    total: number;
    distribution: Record<string, number>;
  };
};
