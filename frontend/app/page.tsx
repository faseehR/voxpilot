"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { BriefcaseBusiness, HeartPulse, LineChart, ArrowRight, Zap, Scissors, Database } from "lucide-react";
import { api, type Persona } from "@/lib/api";

const ICONS: Record<string, React.ReactNode> = {
  interview: <BriefcaseBusiness size={20} />,
  triage: <HeartPulse size={20} />,
  sales: <LineChart size={20} />,
};

export default function Home() {
  const router = useRouter();
  const [personas, setPersonas] = useState<Persona[]>([]);
  const [selected, setSelected] = useState("interview");
  const [context, setContext] = useState("");
  const [providers, setProviders] = useState<{ stt: string; llm: string; tts: string } | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    api.personas().then(setPersonas).catch((e) => setErr(String(e)));
    api.health().then((h) => setProviders(h.providers)).catch(() => {});
  }, []);

  const persona = personas.find((p) => p.id === selected);

  const start = () => {
    sessionStorage.setItem("voxpilot.context", context);
    router.push(`/call?persona=${selected}`);
  };

  return (
    <div className="space-y-10">
      <section className="grid gap-8 lg:grid-cols-[1.2fr_1fr] lg:items-end">
        <div>
          <p className="label mb-4">Real-time voice agent · streaming STT → LLM → TTS</p>
          <h1 className="text-4xl font-semibold leading-[1.05] tracking-tight md:text-6xl">
            Talk to an agent that
            <br />
            answers in <span className="text-accent">under a second</span>.
          </h1>
          <p className="mt-5 max-w-xl text-mute">
            Sentence-level streaming, instant barge-in, live structured state, and a post-call report with scoring,
            sentiment and action items.
          </p>
        </div>
        <div className="grid grid-cols-3 gap-3">
          {[
            { icon: <Zap size={16} />, k: "< 800 ms", v: "voice-to-voice target" },
            { icon: <Scissors size={16} />, k: "Barge-in", v: "TTS cut on user speech" },
            { icon: <Database size={16} />, k: "Postgres", v: "sessions & analytics" },
          ].map((f) => (
            <div key={f.k} className="card p-4">
              <div className="mb-3 text-accent">{f.icon}</div>
              <div className="text-sm font-semibold">{f.k}</div>
              <div className="text-xs text-mute">{f.v}</div>
            </div>
          ))}
        </div>
      </section>

      {err && (
        <div className="card border-bad/40 p-4 text-sm text-bad">
          Can&apos;t reach the backend ({err}). Start it with <code className="font-mono">docker compose up</code> or{" "}
          <code className="font-mono">uvicorn app.main:app</code>.
        </div>
      )}

      <section className="grid gap-4 md:grid-cols-3">
        {personas.map((p) => (
          <button
            key={p.id}
            onClick={() => setSelected(p.id)}
            className={`card group p-5 text-left transition ${
              selected === p.id ? "border-accent/70 ring-1 ring-accent/40" : "hover:border-white/20"
            }`}
          >
            <div className="mb-4 flex items-center justify-between">
              <span
                className={`flex h-10 w-10 items-center justify-center rounded-xl ${
                  selected === p.id ? "bg-accent text-ink" : "bg-white/5 text-accent"
                }`}
              >
                {ICONS[p.id]}
              </span>
              <span className="label">agent · {p.name}</span>
            </div>
            <h3 className="text-lg font-semibold">{p.title}</h3>
            <p className="mt-1.5 text-sm leading-relaxed text-mute">{p.description}</p>
            <div className="mt-4 flex flex-wrap gap-1.5">
              {p.state_fields.slice(0, 5).map((f) => (
                <span key={f} className="rounded-md bg-white/5 px-2 py-0.5 font-mono text-[10px] text-mute">
                  {f}
                </span>
              ))}
            </div>
          </button>
        ))}
      </section>

      {persona && (
        <section className="card grid gap-6 p-6 md:grid-cols-[1fr_auto] md:items-end">
          <div>
            <label className="label mb-2 block">Context injection (optional)</label>
            <textarea
              value={context}
              onChange={(e) => setContext(e.target.value)}
              placeholder={persona.context_hint}
              rows={4}
              className="w-full resize-none rounded-xl border border-line bg-ink/60 p-3 text-sm outline-none placeholder:text-mute/60 focus:border-accent/60"
            />
            {providers && (
              <p className="mt-2 font-mono text-[11px] text-mute">
                STT {providers.stt} · LLM {providers.llm} · TTS {providers.tts}
              </p>
            )}
          </div>
          <button onClick={start} className="btn-primary h-12 px-6 text-base">
            Start call with {persona.name} <ArrowRight size={18} />
          </button>
        </section>
      )}
    </div>
  );
}
