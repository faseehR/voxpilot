"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis, ReferenceLine } from "recharts";
import { api, fmtDur, fmtMs, type SessionSummary, type Stats } from "@/lib/api";

const SENT_COLORS: Record<string, string> = {
  positive: "bg-accent",
  neutral: "bg-mute",
  mixed: "bg-warn",
  negative: "bg-bad",
};

export default function Dashboard() {
  const [stats, setStats] = useState<Stats | null>(null);
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const [filter, setFilter] = useState("all");
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([api.stats(), api.sessions()])
      .then(([s, ss]) => {
        setStats(s);
        setSessions(ss);
      })
      .catch((e) => setErr(String(e)));
  }, []);

  const shown = filter === "all" ? sessions : sessions.filter((s) => s.persona === filter);
  const sentTotal = stats ? Object.values(stats.sentiments).reduce((a, b) => a + b, 0) : 0;

  return (
    <div className="space-y-6">
      <div className="flex items-end justify-between">
        <div>
          <p className="label">Session analytics</p>
          <h1 className="mt-1 text-3xl font-semibold tracking-tight">Dashboard</h1>
        </div>
        <Link href="/" className="btn-primary">
          New call
        </Link>
      </div>
      {err && <div className="card p-4 text-sm text-bad">{err}</div>}

      <div className="grid gap-4 md:grid-cols-4">
        {[
          { k: "Sessions", v: stats?.total_sessions ?? "—" },
          { k: "Avg latency", v: fmtMs(stats?.avg_latency_ms), accent: (stats?.avg_latency_ms ?? 0) <= 800 },
          { k: "Avg score", v: stats?.avg_score != null ? `${stats.avg_score}/100` : "—" },
          { k: "Barge-ins handled", v: stats?.total_interruptions ?? "—" },
        ].map((t) => (
          <div key={t.k} className="card p-5">
            <p className="label">{t.k}</p>
            <p className={`mt-2 font-mono text-3xl font-semibold ${t.accent ? "text-accent" : ""}`}>{t.v}</p>
          </div>
        ))}
      </div>

      <div className="grid gap-4 lg:grid-cols-[2fr_1fr]">
        <div className="card p-5">
          <p className="label mb-4">Latency trend (last 20 calls)</p>
          <div className="h-56">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={(stats?.latency_trend ?? []).map((d, i) => ({ ...d, n: i + 1 }))}>
                <CartesianGrid stroke="#222a33" vertical={false} />
                <XAxis dataKey="n" tick={{ fill: "#8a96a3", fontSize: 11 }} axisLine={false} tickLine={false} />
                <YAxis tick={{ fill: "#8a96a3", fontSize: 11 }} axisLine={false} tickLine={false} width={40} />
                <Tooltip contentStyle={{ background: "#12161b", border: "1px solid #222a33", borderRadius: 8, fontSize: 12 }} />
                <ReferenceLine y={800} stroke="#ffb547" strokeDasharray="3 3" label={{ value: "800ms", fill: "#ffb547", fontSize: 10, position: "insideTopRight" }} />
                <Line type="monotone" dataKey="avg_latency_ms" name="avg" stroke="#c8f560" strokeWidth={2} dot={false} />
                <Line type="monotone" dataKey="p95_latency_ms" name="p95" stroke="#5ee0c6" strokeWidth={1.5} strokeDasharray="4 3" dot={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>
        <div className="card space-y-5 p-5">
          <div>
            <p className="label mb-3">Caller sentiment</p>
            <div className="flex h-3 overflow-hidden rounded-full bg-white/5">
              {stats &&
                Object.entries(stats.sentiments).map(([k, v]) => (
                  <div key={k} className={SENT_COLORS[k] ?? "bg-line"} style={{ width: `${(v / Math.max(1, sentTotal)) * 100}%` }} />
                ))}
            </div>
            <div className="mt-2 flex flex-wrap gap-3 text-xs text-mute">
              {stats &&
                Object.entries(stats.sentiments).map(([k, v]) => (
                  <span key={k} className="flex items-center gap-1.5">
                    <span className={`h-2 w-2 rounded-full ${SENT_COLORS[k] ?? "bg-line"}`} /> {k} {v}
                  </span>
                ))}
            </div>
          </div>
          <div>
            <p className="label mb-3">By use case</p>
            <div className="space-y-2">
              {stats?.by_persona.map((p) => (
                <div key={p.persona} className="flex justify-between text-sm">
                  <span className="capitalize">{p.persona}</span>
                  <span className="font-mono text-mute">
                    {p.count} · {fmtMs(p.avg_latency_ms)}
                  </span>
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>

      <div className="card overflow-hidden">
        <div className="flex items-center justify-between border-b border-line px-5 py-3">
          <p className="label">Sessions</p>
          <div className="flex gap-1">
            {["all", "interview", "triage", "sales"].map((f) => (
              <button
                key={f}
                onClick={() => setFilter(f)}
                className={`rounded-lg px-2.5 py-1 text-xs capitalize ${filter === f ? "bg-white/10 text-white" : "text-mute hover:text-white"}`}
              >
                {f}
              </button>
            ))}
          </div>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-left">
              <tr className="label">
                {["Started", "Use case", "Duration", "Turns", "Avg / p95 latency", "Barge-ins", "Score", "Sentiment", "Status"].map((h) => (
                  <th key={h} className="px-5 py-3 font-normal">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {shown.map((s) => (
                <tr key={s.id} className="border-t border-line/60 hover:bg-white/[0.03]">
                  <td className="px-5 py-3">
                    <Link href={`/sessions/${s.id}`} className="hover:text-accent">
                      {new Date(s.started_at).toLocaleString()}
                    </Link>
                  </td>
                  <td className="px-5 py-3">{s.persona_title}</td>
                  <td className="px-5 py-3 font-mono">{fmtDur(s.duration_s)}</td>
                  <td className="px-5 py-3 font-mono">{s.turn_count}</td>
                  <td className="px-5 py-3 font-mono">
                    {fmtMs(s.avg_latency_ms)} <span className="text-mute">/ {fmtMs(s.p95_latency_ms)}</span>
                  </td>
                  <td className="px-5 py-3 font-mono">{s.interruptions}</td>
                  <td className="px-5 py-3 font-mono">{s.overall_score ?? "—"}</td>
                  <td className="px-5 py-3 capitalize">{s.sentiment ?? "—"}</td>
                  <td className="px-5 py-3">
                    <span className="rounded-md bg-white/5 px-2 py-0.5 font-mono text-[11px]">{s.status}</span>
                  </td>
                </tr>
              ))}
              {!shown.length && (
                <tr>
                  <td colSpan={9} className="px-5 py-10 text-center text-mute">
                    No sessions yet. Run a call to see analytics here.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
