"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { MicCapture, PcmPlayer, imageToDataUrl } from "./audio";
import { WS_URL } from "./api";

export type ChatMsg = {
  id: number;
  role: "user" | "assistant" | "system";
  text: string;
  heard?: string; // for interrupted assistant turns: the part the user actually heard
  interim?: boolean;
  streaming?: boolean; // turn still active (text and/or audio)
  typing?: boolean; // LLM still producing text
  interrupted?: boolean;
  modality?: "voice" | "text" | "image";
};

export type TurnMetric = { turn: number; latency_ms: number | null; llm_ttft_ms: number | null; tts_ttfb_ms: number | null };
export type CallStatus = "idle" | "connecting" | "live" | "ending" | "ended" | "error";
type Providers = { stt: string; llm: string; tts: string; voice_input: boolean };

let nextId = 1;

export function useVoiceCall() {
  const [status, setStatus] = useState<CallStatus>("idle");
  const [messages, setMessages] = useState<ChatMsg[]>([]);
  const [liveState, setLiveState] = useState<Record<string, unknown>>({});
  const [metrics, setMetrics] = useState<TurnMetric[]>([]);
  const [interruptions, setInterruptions] = useState(0);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [providers, setProviders] = useState<Providers | null>(null);
  const [statusText, setStatusText] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [micLevel, setMicLevel] = useState(0);
  const [agentLevel, setAgentLevel] = useState(0);
  const [agentSpeaking, setAgentSpeaking] = useState(false);
  const [muted, setMuted] = useState(false);

  const ws = useRef<WebSocket | null>(null);
  const player = useRef<PcmPlayer | null>(null);
  const mic = useRef<MicCapture | null>(null);
  const acceptAudio = useRef(true);
  const raf = useRef<number | null>(null);

  const patchLast = useCallback((role: ChatMsg["role"], fn: (m: ChatMsg) => ChatMsg, pred?: (m: ChatMsg) => boolean) => {
    setMessages((ms) => {
      for (let i = ms.length - 1; i >= 0; i--) {
        if (ms[i].role === role && (!pred || pred(ms[i]))) {
          const copy = ms.slice();
          copy[i] = fn(ms[i]);
          return copy;
        }
      }
      return ms;
    });
  }, []);

  const handleEvent = useCallback(
    (ev: any) => {
      switch (ev.type) {
        case "session":
          setSessionId(ev.session_id);
          setProviders(ev.providers);
          break;
        case "transcript":
          setMessages((ms) => {
            const last = ms[ms.length - 1];
            if (last && last.role === "user" && last.interim) {
              const copy = ms.slice();
              copy[copy.length - 1] = { ...last, text: ev.text, interim: !ev.final };
              return copy;
            }
            if (!ev.text) return ms;
            return [...ms, { id: nextId++, role: "user", text: ev.text, interim: !ev.final, modality: "voice" }];
          });
          break;
        case "agent_start":
          acceptAudio.current = true;
          setMessages((ms) => [...ms, { id: nextId++, role: "assistant", text: "", streaming: true, typing: true }]);
          break;
        case "agent_delta":
          patchLast("assistant", (m) => ({ ...m, text: m.text + ev.text }), (m) => !!m.streaming);
          break;
        case "agent_done":
          patchLast(
            "assistant",
            (m) => ({ ...m, streaming: false, typing: false, interrupted: ev.interrupted, heard: ev.interrupted ? ev.text : undefined, text: ev.interrupted ? m.text : ev.text }),
            (m) => !!m.streaming,
          );
          break;
        case "agent_text_complete":
          patchLast("assistant", (m) => ({ ...m, typing: false }), (m) => !!m.streaming);
          break;
        case "agent_truncated":
          patchLast("assistant", (m) => ({ ...m, interrupted: true, heard: ev.text }));
          break;
        case "interrupt":
          acceptAudio.current = false;
          player.current?.flush();
          setInterruptions((n) => n + 1);
          break;
        case "duck":
          player.current?.duck();
          break;
        case "metrics":
          if (!ev.greeting) setMetrics((ms) => [...ms, { turn: ms.length + 1, latency_ms: ev.latency_ms, llm_ttft_ms: ev.llm_ttft_ms, tts_ttfb_ms: ev.tts_ttfb_ms }]);
          break;
        case "state":
          setLiveState(ev.state || {});
          break;
        case "image_described":
          setMessages((ms) => [...ms, { id: nextId++, role: "system", text: `Vision: ${ev.description}` }]);
          setStatusText("");
          break;
        case "status":
          setStatusText(ev.text);
          break;
        case "error":
          setError(ev.text);
          break;
        case "ended":
          setStatus("ended");
          break;
      }
    },
    [patchLast],
  );

  const teardown = useCallback(async () => {
    if (raf.current) cancelAnimationFrame(raf.current);
    raf.current = null;
    await mic.current?.stop();
    mic.current = null;
    await player.current?.close();
    player.current = null;
    setMicLevel(0);
    setAgentLevel(0);
    setAgentSpeaking(false);
  }, []);

  const start = useCallback(
    async (persona: string, context: string) => {
      setStatus("connecting");
      setError(null);
      setMessages([]);
      setMetrics([]);
      setLiveState({});
      setInterruptions(0);
      // AudioContexts must be created inside the click handler (autoplay policy)
      player.current = new PcmPlayer(24000);
      await player.current.resume();

      const sock = new WebSocket(WS_URL);
      sock.binaryType = "arraybuffer";
      ws.current = sock;

      sock.onopen = () => sock.send(JSON.stringify({ type: "start", persona, context }));
      sock.onmessage = async (e) => {
        if (typeof e.data !== "string") {
          if (acceptAudio.current) player.current?.enqueue(e.data as ArrayBuffer);
          return;
        }
        const ev = JSON.parse(e.data);
        handleEvent(ev);
        if (ev.type === "session") {
          setStatus("live");
          if (ev.providers?.voice_input) {
            try {
              mic.current = new MicCapture(
                (pcm) => sock.readyState === WebSocket.OPEN && sock.send(pcm),
                (lvl) => setMicLevel(lvl),
                ev.input_sample_rate || 16000,
              );
              await mic.current.start();
            } catch (err) {
              setError(`Microphone unavailable: ${(err as Error).message}. You can still type.`);
            }
          }
        }
      };
      sock.onerror = () => setError("Connection error — is the backend running on " + WS_URL + "?");
      sock.onclose = () => {
        setStatus((s) => (s === "ending" || s === "ended" ? "ended" : s === "connecting" ? "error" : "ended"));
        teardown();
      };

      const tick = () => {
        if (player.current) {
          setAgentLevel(player.current.level());
          setAgentSpeaking(player.current.playing);
        }
        raf.current = requestAnimationFrame(tick);
      };
      raf.current = requestAnimationFrame(tick);
    },
    [handleEvent, teardown],
  );

  const send = (obj: object) => ws.current?.readyState === WebSocket.OPEN && ws.current.send(JSON.stringify(obj));

  const sendText = useCallback((text: string) => {
    if (!text.trim()) return;
    player.current?.flush(); // typing while the agent talks is also a barge-in
    send({ type: "text", text });
  }, []);

  const sendImage = useCallback(async (file: File, caption: string) => {
    const data_url = await imageToDataUrl(file);
    setMessages((ms) => [...ms, { id: nextId++, role: "user", text: caption || "Shared an image", modality: "image" }]);
    send({ type: "image", data_url, caption });
  }, []);

  const interrupt = useCallback(() => {
    player.current?.flush();
    send({ type: "interrupt" });
  }, []);

  const stop = useCallback(async () => {
    setStatus("ending");
    await mic.current?.stop();
    mic.current = null;
    player.current?.flush();
    send({ type: "stop" });
  }, []);

  const toggleMute = useCallback(() => {
    setMuted((m) => {
      if (mic.current) mic.current.muted = !m;
      return !m;
    });
  }, []);

  useEffect(() => () => {
    ws.current?.close();
    teardown();
  }, [teardown]);

  return {
    status, messages, liveState, metrics, interruptions, sessionId, providers, statusText, error,
    micLevel, agentLevel, agentSpeaking, muted,
    start, stop, sendText, sendImage, interrupt, toggleMute, clearError: () => setError(null),
  };
}
