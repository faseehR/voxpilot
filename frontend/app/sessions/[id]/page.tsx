"use client";

import { useCallback, useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { Area, AreaChart, CartesianGrid, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { CheckCircle2, ListTodo, RefreshCw, Scissors, Trash2, TrendingUp } from "lucide-react";
import { StateGrid, StateValue } from "@/components/StateView";
import { api, fmtDur, fmtMs, prettyKey, type SessionDetail } from "@/lib/api";

function ScoreRing({ score }: { score: number | null }) {
  const v = score ?? 0;
  const r = 44;
  const c = 2 * Math.PI * r;
  const color = v >= 75 ? "#c8f560" : v >= 50 ? "#ffb547" : "#ff6b6b";
  return (
    <svg width="112" height="112" viewBox="0 0 112 112">
      <circle cx="56" cy="56" r={r} stroke="#222a33" strokeWidth="9" fill="none" />
      <circle
        cx="56" cy="56" r={r} stroke={color} strokeWidth="9" fill="none" strokeLinecap="round"
        strokeDasharray={c} strokeDashoffset={c * (1 - v / 100)} transform="rotate(-90 56 56)"
      />
      <text x="56" y="62" textAnchor="middle" fill="#e8edf2" fontSize="26" fontWeight="600" fontFamily="ui-monospace, monospace">
        {score == null ? "—" : Math.round(v)}
      </text>
    </svg>
  );
}

export default function SessionPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const [s, setS] = useState<SessionDetail | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const load = useCallback(() => api.session(id).then(setS).catch((e) => setErr(String(e))), [id]);
  useEffect(() => {
    load();
  }, [load]);

  // poll while analysis is still being generated in the background
  useEffect(() => {
    if (!s || s.analysis || s.status === "failed") return;
    const t = setTimeout(load, 2500);
    return () => clearTimeout(t);
  }, [s, load]);

  if (err) return <div className="card p-6 text-bad">{err}</div>;
  if (!s) return <p className="text-mute">Loading…</p>;
  const a = s.analysis;

  const reanalyze = async () => {
    setBusy(true);
    try {
      await api.reanalyze(id);
      await load();
    } catch (e) {
      setErr(String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="label">Post-call report · {new Date(s.started_at).toLocaleString()}</p>
          <h1 className="mt-1 text-3xl font-semibold tracking-tight">{s.persona_title}</h1>
        </div>
        <div className="flex gap-2">
          <button onClick={reanalyze} disabled={busy} className="btn-ghost">
            <RefreshCw size={15} className={busy ? "animate-spin" : ""} /> Re-run analysis
          </button>
          <button
            onClick={async () => {
              if (confirm("Delete this session?")) {
                await api.remove(id);
                router.push("/dashboard");
              }
            }}
            className="btn-ghost text-bad"
          >
            <Trash2 size={15} />
          </button>
        </div>
      </div>

      <div className="grid gap-4 md:grid-cols-5">
        {[
          ["Duration", fmtDur(s.duration_s)],
          ["Turns", String(s.turn_count)],
          ["Avg latency", fmtMs(s.avg_latency_ms)],
          ["p95 latency", fmtMs(s.p95_latency_ms)],
          ["Barge-ins", String(s.interruptions)],
        ].map(([k, v]) => (
          <div key={k} className="card p-4">
            <p className="label">{k}</p>
            <p className="mt-1.5 font-mono text-2xl font-semibold">{v}</p>
          </div>
        ))}
      </div>

      {!a ? (
        <div className="card p-8 text-center text-mute">
          {s.status === "failed" ? "Analysis failed — try re-running it." : s.turn_count < 2 ? "Not enough conversation to analyze." : "Generating analysis…"}
        </div>
      ) : (
        <>
          <div className="grid gap-4 lg:grid-cols-[auto_1fr]">
            <div className="card flex flex-col items-center gap-2 p-6">
              <ScoreRing score={a.overall_score} />
              <p className="label">overall score</p>
              <span className="mt-2 rounded-full bg-white/5 px-3 py-1 text-xs capitalize">
                {a.sentiment} {a.sentiment_score != null && `(${a.sentiment_score.toFixed(2)})`}
              </span>
            </div>
            <div className="card p-6">
              <p className="label mb-2">Summary</p>
              <p className="leading-relaxed">{a.summary}</p>
              {Object.keys(a.persona_fields || {}).length > 0 && (
                <dl className="mt-5 grid gap-x-6 gap-y-3 border-t border-line pt-5 sm:grid-cols-2">
                  {Object.entries(a.persona_fields).map(([k, v]) => (
                    <div key={k}>
                      <dt className="label">{prettyKey(k)}</dt>
                      <dd className="mt-1 text-sm">
                        <StateValue v={v} />
                      </dd>
                    </div>
                  ))}
                </dl>
              )}
            </div>
          </div>

          <div className="grid gap-4 md:grid-cols-3">
            {[
              { t: "Strengths", icon: <CheckCircle2 size={15} className="text-accent" />, items: a.strengths },
              { t: "Improvements", icon: <TrendingUp size={15} className="text-warn" />, items: a.improvements },
              { t: "Action items", icon: <ListTodo size={15} className="text-accent-2" />, items: a.action_items },
            ].map((b) => (
              <div key={b.t} className="card p-5">
                <p className="label mb-3 flex items-center gap-2">
                  {b.icon} {b.t}
                </p>
                <ul className="space-y-2 text-sm">
                  {b.items.map((x, i) => (
                    <li key={i} className="flex gap-2">
                      <span className="text-mute">{b.t === "Action items" ? "☐" : "•"}</span>
                      {x}
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>

          <div className="card p-5">
            <p className="label mb-4">Sentiment timeline (per caller turn)</p>
            <div className="h-48">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={a.sentiment_timeline}>
                  <defs>
                    <linearGradient id="sent" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="0%" stopColor="#c8f560" stopOpacity={0.5} />
                      <stop offset="100%" stopColor="#c8f560" stopOpacity={0} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid stroke="#222a33" vertical={false} />
                  <XAxis dataKey="turn" tick={{ fill: "#8a96a3", fontSize: 11 }} axisLine={false} tickLine={false} />
                  <YAxis domain={[-1, 1]} tick={{ fill: "#8a96a3", fontSize: 11 }} axisLine={false} tickLine={false} width={30} />
                  <ReferenceLine y={0} stroke="#3a434d" />
                  <Tooltip
                    contentStyle={{ background: "#12161b", border: "1px solid #222a33", borderRadius: 8, fontSize: 12, maxWidth: 320, whiteSpace: "normal" }}
                    formatter={(v, _n, p) => [`${Number(v).toFixed(2)} · ${(p as { payload: { text: string } }).payload.text}`, "sentiment"]}
                  />
                  <Area type="monotone" dataKey="score" stroke="#c8f560" strokeWidth={2} fill="url(#sent)" />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          </div>
        </>
      )}

      <div className="grid gap-4 lg:grid-cols-[1fr_340px]">
        <div className="card p-5">
          <p className="label mb-4">Transcript</p>
          <div className="space-y-3">
            {s.turns.map((t) => (
              <div key={t.idx} className="grid grid-cols-[86px_1fr] gap-3 text-sm">
                <div className="pt-0.5">
                  <span className={`font-mono text-[11px] uppercase ${t.role === "user" ? "text-accent-2" : "text-accent"}`}>
                    {t.role === "user" ? "caller" : "agent"}
                  </span>
                  {t.latency_ms != null && <div className="font-mono text-[10px] text-mute">{Math.round(t.latency_ms)} ms</div>}
                </div>
                <p className="leading-relaxed">
                  {t.text}
                  {t.interrupted && (
                    <span className="ml-2 inline-flex items-center gap-1 rounded bg-bad/15 px-1.5 py-0.5 font-mono text-[10px] text-bad">
                      <Scissors size={10} /> cut off
                    </span>
                  )}
                  {t.modality !== "voice" && <span className="ml-2 font-mono text-[10px] text-mute">[{t.modality}]</span>}
                </p>
              </div>
            ))}
          </div>
        </div>
        <div className="space-y-4">
          <div className="card p-5">
            <p className="label mb-4">Final live state</p>
            <StateGrid state={s.live_state || {}} />
          </div>
          {s.context && (
            <div className="card p-5">
              <p className="label mb-2">Injected context</p>
              <p className="whitespace-pre-wrap text-sm text-mute">{s.context}</p>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
