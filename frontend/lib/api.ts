export const API_URL = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").replace(/\/$/, "");
export const WS_URL = API_URL.replace(/^http/, "ws") + "/ws/call";

export type Persona = {
  id: string;
  name: string;
  title: string;
  description: string;
  context_hint: string;
  state_fields: string[];
};

export type SessionSummary = {
  id: string;
  persona: string;
  persona_title: string;
  status: string;
  started_at: string;
  duration_s: number | null;
  interruptions: number;
  avg_latency_ms: number | null;
  p50_latency_ms: number | null;
  p95_latency_ms: number | null;
  turn_count: number;
  overall_score: number | null;
  sentiment: string | null;
};

export type TurnRow = {
  idx: number;
  role: "user" | "assistant";
  text: string;
  modality: string;
  interrupted: boolean;
  latency_ms: number | null;
  llm_ttft_ms: number | null;
  tts_ttfb_ms: number | null;
  created_at: string;
};

export type AnalysisData = {
  summary: string;
  overall_score: number | null;
  sentiment: string;
  sentiment_score: number | null;
  sentiment_timeline: { turn: number; sentiment: string; score: number; text: string }[];
  strengths: string[];
  improvements: string[];
  action_items: string[];
  persona_fields: Record<string, unknown>;
};

export type SessionDetail = SessionSummary & {
  context: string;
  live_state: Record<string, unknown>;
  turns: TurnRow[];
  analysis: AnalysisData | null;
};

export type Stats = {
  total_sessions: number;
  avg_latency_ms: number | null;
  avg_score: number | null;
  total_interruptions: number;
  by_persona: { persona: string; count: number; avg_latency_ms: number | null }[];
  sentiments: Record<string, number>;
  latency_trend: { started_at: string; avg_latency_ms: number; p95_latency_ms: number }[];
};

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(API_URL + path, { cache: "no-store", ...init });
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
  return r.json();
}

export const api = {
  health: () => req<{ ok: boolean; providers: { stt: string; llm: string; tts: string; voice_input: boolean } }>("/api/health"),
  personas: () => req<Persona[]>("/api/personas"),
  sessions: () => req<SessionSummary[]>("/api/sessions"),
  session: (id: string) => req<SessionDetail>(`/api/sessions/${id}`),
  stats: () => req<Stats>("/api/stats"),
  reanalyze: (id: string) => req<AnalysisData>(`/api/sessions/${id}/analyze`, { method: "POST" }),
  remove: (id: string) => req<{ deleted: string }>(`/api/sessions/${id}`, { method: "DELETE" }),
};

export const fmtMs = (v: number | null | undefined) => (v == null ? "—" : `${Math.round(v)} ms`);
export const fmtDur = (s: number | null | undefined) =>
  s == null ? "—" : `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, "0")}`;
export const prettyKey = (k: string) => k.replace(/_/g, " ").replace(/\b1 10\b/, "(1–10)");
