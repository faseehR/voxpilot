"use client";

import { Suspense, useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Bar, BarChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Hand, ImagePlus, Mic, MicOff, PhoneOff, Phone, Send, Scissors, Keyboard } from "lucide-react";
import { Orb } from "@/components/Orb";
import { StateGrid } from "@/components/StateView";
import { api, fmtMs, type Persona } from "@/lib/api";
import { useVoiceCall } from "@/lib/useVoiceCall";

function CallConsole() {
  const params = useSearchParams();
  const router = useRouter();
  const personaId = params.get("persona") || "interview";
  const [persona, setPersona] = useState<Persona | null>(null);
  const call = useVoiceCall();
  const [text, setText] = useState("");
  const [caption, setCaption] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    api.personas().then((ps) => setPersona(ps.find((p) => p.id === personaId) || ps[0]));
  }, [personaId]);

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" });
  }, [call.messages]);

  useEffect(() => {
    if (call.status === "ended" && call.sessionId) router.push(`/sessions/${call.sessionId}`);
  }, [call.status, call.sessionId, router]);

  const live = call.status === "live";
  const lat = call.metrics.map((m) => m.latency_ms).filter((x): x is number => x != null);
  const last = call.metrics[call.metrics.length - 1];
  const avg = lat.length ? lat.reduce((a, b) => a + b, 0) / lat.length : null;
  const voiceInput = call.providers?.voice_input ?? true;

  const begin = () => call.start(personaId, sessionStorage.getItem("voxpilot.context") || "");
  const submitText = () => {
    call.sendText(text);
    setText("");
  };

  return (
    <div className="grid gap-5 lg:grid-cols-[320px_1fr_320px]">
      {/* ---------- left: agent + controls */}
      <aside className="card flex flex-col items-center gap-6 p-6">
        <div className="text-center">
          <p className="label">{persona?.title ?? "…"}</p>
          <h2 className="mt-1 text-xl font-semibold">{persona?.name ?? ""}</h2>
        </div>
        <Orb agentLevel={call.agentLevel} micLevel={call.micLevel} speaking={call.agentSpeaking} live={live} />

        {call.status === "idle" || call.status === "error" ? (
          <button onClick={begin} className="btn-primary w-full">
            <Phone size={16} /> Start call
          </button>
        ) : (
          <div className="grid w-full grid-cols-3 gap-2">
            <button onClick={call.toggleMute} disabled={!live || !voiceInput} className="btn-ghost" title="Mute mic">
              {call.muted ? <MicOff size={16} /> : <Mic size={16} />}
            </button>
            <button onClick={call.interrupt} disabled={!live} className="btn-ghost" title="Interrupt the agent">
              <Hand size={16} />
            </button>
            <button onClick={call.stop} disabled={!live} className="btn-danger" title="End call">
              <PhoneOff size={16} />
            </button>
          </div>
        )}
        {call.status === "connecting" && <p className="text-sm text-mute">Connecting…</p>}
        {call.status === "ending" && <p className="text-sm text-accent">{call.statusText || "Wrapping up…"}</p>}
        {call.providers && !voiceInput && (
          <p className="flex items-start gap-2 rounded-xl bg-warn/10 p-3 text-xs text-warn">
            <Keyboard size={14} className="mt-0.5 shrink-0" /> Mock mode: STT is disabled, so type your replies. Set
            provider keys in .env for full voice.
          </p>
        )}
        {call.providers && (
          <div className="w-full space-y-1 font-mono text-[10.5px] text-mute">
            <div>STT · {call.providers.stt}</div>
            <div className="truncate">LLM · {call.providers.llm}</div>
            <div>TTS · {call.providers.tts}</div>
          </div>
        )}
      </aside>

      {/* ---------- center: transcript */}
      <section className="card flex h-[calc(100vh-150px)] min-h-[520px] flex-col">
        <div className="flex items-center justify-between border-b border-line px-5 py-3">
          <span className="label">Live transcript</span>
          <span className="flex items-center gap-2 font-mono text-[11px] text-mute">
            <span className={`h-2 w-2 rounded-full ${live ? "bg-accent animate-pulse" : "bg-mute/40"}`} />
            {live ? "streaming" : call.status}
          </span>
        </div>
        <div ref={scrollRef} className="scroll-thin flex-1 space-y-3 overflow-y-auto px-5 py-4">
          {!call.messages.length && (
            <p className="mt-20 text-center text-sm text-mute">
              Press <span className="text-accent">Start call</span>, allow the microphone, and just talk. Interrupt any
              time — the agent stops mid-sentence.
            </p>
          )}
          {call.messages.map((m) =>
            m.role === "system" ? (
              <div key={m.id} className="mx-auto max-w-[85%] rounded-lg border border-dashed border-line px-3 py-2 text-xs text-mute">
                {m.text}
              </div>
            ) : (
              <div key={m.id} className={`flex ${m.role === "user" ? "justify-end" : "justify-start"}`}>
                <div
                  className={`max-w-[80%] rounded-2xl px-4 py-2.5 text-[14.5px] leading-relaxed ${
                    m.role === "user" ? "rounded-br-md bg-accent-2/15 text-[#dffaf4]" : "rounded-bl-md bg-white/[0.05]"
                  } ${m.interim ? "opacity-60 italic" : ""}`}
                >
                  {m.interrupted && m.heard !== undefined ? (
                    <>
                      <span>{m.heard}</span>
                      <span className="text-mute/50 line-through decoration-bad/60">
                        {m.text.startsWith(m.heard) ? m.text.slice(m.heard.length) : ""}
                      </span>
                    </>
                  ) : (
                    <span className={m.typing ? "caret" : ""}>{m.text}</span>
                  )}
                  {m.interrupted && (
                    <span className="ml-2 inline-flex items-center gap-1 rounded bg-bad/15 px-1.5 py-0.5 align-middle font-mono text-[10px] text-bad">
                      <Scissors size={10} /> barge-in
                    </span>
                  )}
                  {m.modality === "image" && <span className="ml-2 font-mono text-[10px] text-mute">[image]</span>}
                </div>
              </div>
            ),
          )}
        </div>
        {call.error && (
          <div className="mx-5 mb-2 flex items-center justify-between rounded-lg bg-bad/10 px-3 py-2 text-xs text-bad">
            {call.error}
            <button onClick={call.clearError} className="ml-3 opacity-70 hover:opacity-100">
              ✕
            </button>
          </div>
        )}
        <div className="flex items-center gap-2 border-t border-line p-3">
          <input
            ref={fileRef}
            type="file"
            accept="image/*"
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) call.sendImage(f, caption || text);
              setCaption("");
              setText("");
              e.target.value = "";
            }}
          />
          <button disabled={!live} onClick={() => fileRef.current?.click()} className="btn-ghost px-3" title="Share an image (vision)">
            <ImagePlus size={16} />
          </button>
          <input
            value={text}
            disabled={!live}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && submitText()}
            placeholder={live ? "Type a message (or just speak)…" : "Start the call to chat"}
            className="h-10 flex-1 rounded-xl border border-line bg-ink/60 px-3 text-sm outline-none focus:border-accent/60 disabled:opacity-40"
          />
          <button disabled={!live || !text.trim()} onClick={submitText} className="btn-primary px-3">
            <Send size={16} />
          </button>
        </div>
      </section>

      {/* ---------- right: metrics + live state */}
      <aside className="flex flex-col gap-5">
        <div className="card p-5">
          <p className="label mb-3">Voice-to-voice latency</p>
          <div className="flex items-baseline gap-2">
            <span className={`font-mono text-3xl font-semibold ${last?.latency_ms && last.latency_ms > 800 ? "text-warn" : "text-accent"}`}>
              {last?.latency_ms != null ? Math.round(last.latency_ms) : "—"}
            </span>
            <span className="text-sm text-mute">ms last turn</span>
          </div>
          <div className="mt-3 grid grid-cols-3 gap-2 font-mono text-[11px]">
            <div>
              <div className="text-mute">avg</div>
              {fmtMs(avg)}
            </div>
            <div>
              <div className="text-mute">LLM ttft</div>
              {fmtMs(last?.llm_ttft_ms)}
            </div>
            <div>
              <div className="text-mute">TTS ttfb</div>
              {fmtMs(last?.tts_ttfb_ms)}
            </div>
          </div>
          <div className="mt-4 h-28">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={call.metrics}>
                <XAxis dataKey="turn" tick={{ fill: "#8a96a3", fontSize: 10 }} axisLine={false} tickLine={false} />
                <YAxis hide domain={[0, (max: number) => Math.max(1000, max)]} />
                <Tooltip
                  cursor={{ fill: "rgba(255,255,255,0.04)" }}
                  contentStyle={{ background: "#12161b", border: "1px solid #222a33", borderRadius: 8, fontSize: 12 }}
                />
                <ReferenceLine y={800} stroke="#ffb547" strokeDasharray="3 3" />
                <Bar dataKey="latency_ms" name="latency (ms)" fill="#c8f560" radius={[3, 3, 0, 0]} isAnimationActive={false} />
              </BarChart>
            </ResponsiveContainer>
          </div>
          <div className="mt-2 flex justify-between font-mono text-[11px] text-mute">
            <span>turns {call.metrics.length}</span>
            <span>barge-ins {call.interruptions}</span>
          </div>
        </div>
        <div className="card scroll-thin flex-1 overflow-y-auto p-5">
          <p className="label mb-4">Live state · context injection</p>
          <StateGrid state={call.liveState} fields={persona?.state_fields} />
        </div>
      </aside>
    </div>
  );
}

export default function CallPage() {
  return (
    <Suspense fallback={<p className="text-mute">Loading…</p>}>
      <CallConsole />
    </Suspense>
  );
}
