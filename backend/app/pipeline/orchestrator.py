"""Real-time voice pipeline orchestrator.

    mic PCM ──► STT (streaming) ──► turn detection ──► LLM (token stream)
                                                          │
                     sentence chunker ◄───────────────────┘
                           │
                           ▼
            TTS per sentence (prefetched concurrently, forwarded in order)
                           │
                           ▼
                 PCM frames ──► client playback queue

Barge-in: while the agent is generating OR the client is still playing audio,
an interim transcript with enough words cancels the response task, tells the
client to flush its playback queue, and truncates the assistant's history to
what the user actually heard (estimated from the audio playhead).
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from typing import AsyncIterator, Awaitable, Callable

from ..config import Settings
from ..personas import Persona
from .base import STTEvent
from .chunker import SentenceChunker, clean_for_tts

log = logging.getLogger(__name__)

SendJson = Callable[[dict], Awaitable[None]]
SendBytes = Callable[[bytes], Awaitable[None]]


class NullStore:
    """Persistence hooks (no-op). See app.store.DbStore for the Postgres version."""

    async def add_turn(self, **kw) -> None: ...
    async def save_state(self, state: dict) -> None: ...


@dataclass
class SpokenSegment:
    text: str
    start: float  # estimated client playback start (monotonic seconds)
    end: float  # estimated playback end of the audio received so far
    complete: bool = False  # all audio for this sentence has been received


@dataclass
class ResponseState:
    full_text: str = ""
    segments: list[SpokenSegment] = field(default_factory=list)
    eos: float = 0.0
    first_token_at: float | None = None
    first_audio_at: float | None = None
    tts_request_at: float | None = None


async def _static_tokens(text: str) -> AsyncIterator[str]:
    yield text


class VoiceSession:
    def __init__(
        self,
        *,
        settings: Settings,
        persona: Persona,
        stt,
        llm,
        tts,
        send_json: SendJson,
        send_bytes: SendBytes,
        context: str = "",
        store=None,
    ):
        self.s = settings
        self.persona = persona
        self.stt = stt
        self.llm = llm
        self.tts = tts
        self._send_json_raw = send_json
        self._send_bytes_raw = send_bytes
        self._send_lock = asyncio.Lock()
        self.context = context
        self.store = store or NullStore()

        self.history: list[dict] = []
        self.state: dict = {}
        self.image_notes: list[str] = []
        self.turn_idx = 0
        self.interruptions = 0
        self.latencies: list[float] = []

        self._pending_final: list[str] = []
        self._agent_task: asyncio.Task | None = None
        self._resp: ResponseState | None = None
        self._play_cursor = 0.0  # estimated time when the client finishes playing queued audio
        self._stt_task: asyncio.Task | None = None
        self._state_task: asyncio.Task | None = None
        self._state_dirty = False
        self._bg: set[asyncio.Task] = set()
        self._closed = False
        # Ordered, barge-in-proof persistence: writes are queued and drained by one worker
        self._persist_q: asyncio.Queue = asyncio.Queue()
        self._persist_worker: asyncio.Task | None = None

    # ------------------------------------------------------------------ io
    async def send_json(self, msg: dict):
        if self._closed:
            return
        async with self._send_lock:
            try:
                await self._send_json_raw(msg)
            except Exception:
                pass

    async def send_audio(self, frame: bytes):
        if self._closed:
            return
        async with self._send_lock:
            await self._send_bytes_raw(frame)

    # ------------------------------------------------------------- lifecycle
    async def start(self, greet: bool = True):
        self._persist_worker = asyncio.create_task(self._persist_loop())
        await self.stt.connect()
        self._stt_task = asyncio.create_task(self._stt_loop())
        if greet:
            await self._start_response(_static_tokens(self.persona.greeting), eos=time.monotonic(), is_greeting=True)

    async def close(self):
        if self._closed:
            return
        # record whatever part of an in-flight answer the user actually heard
        await self._cancel_response(notify=self.agent_active())
        if self._state_task and not self._state_task.done():
            try:  # let the final live-state extraction land (it feeds post-call analysis)
                await asyncio.wait_for(asyncio.shield(self._state_task), timeout=4)
            except Exception:
                pass
        self._closed = True
        if self._persist_worker:
            try:
                await asyncio.wait_for(self._persist_q.join(), timeout=5)
            except asyncio.TimeoutError:
                log.warning("persistence queue did not drain")
        for t in list(self._bg) + [self._state_task, self._stt_task, self._persist_worker]:
            if t and not t.done():
                t.cancel()
        try:
            await self.stt.close()
        except Exception:
            pass
        try:
            await self.tts.aclose()
        except Exception:
            pass

    # ---------------------------------------------------------------- inputs
    async def on_audio(self, pcm16: bytes):
        await self.stt.send_audio(pcm16)

    async def on_text(self, text: str):
        text = text.strip()
        if not text:
            return
        eos = time.monotonic()
        await self.send_json({"type": "transcript", "role": "user", "text": text, "final": True})
        if self.agent_active():
            await self.interrupt()
        await self._user_turn(text, modality="text", eos=eos)

    async def on_image(self, data_url: str, caption: str = ""):
        eos = time.monotonic()
        if self.agent_active():
            await self.interrupt()
        await self.send_json({"type": "status", "text": "Analyzing image..."})
        try:
            desc = await self.llm.describe_image(
                data_url,
                f"You are assisting a '{self.persona.title}' call. Describe this image concisely and factually "
                f"(max 80 words), focusing on details relevant to the conversation. User caption: {caption!r}",
            )
        except Exception as e:
            log.exception("vision failed")
            desc = f"(image could not be analyzed: {e})"
        self.image_notes.append(f"{caption or 'image'}: {desc}")
        await self.send_json({"type": "image_described", "caption": caption, "description": desc})
        text = f"[I shared an image{': ' + caption if caption else ''}] {desc}"
        await self._user_turn(text, modality="image", eos=eos)

    # ------------------------------------------------------------------- STT
    async def _stt_loop(self):
        try:
            async for ev in self.stt.events():
                await self.on_stt_event(ev)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("stt loop crashed")

    async def on_stt_event(self, ev: STTEvent):
        if ev.type == "speech_started":
            if self.agent_active():
                # lower agent volume immediately; a real interruption is confirmed by words
                await self.send_json({"type": "duck"})
        elif ev.type == "interim":
            await self.send_json({"type": "transcript", "role": "user", "text": self._pending_text(ev.text), "final": False})
            if self.agent_active() and len(ev.text.split()) >= self.s.barge_in_min_words:
                await self.interrupt()
        elif ev.type == "final":
            if ev.text:
                self._pending_final.append(ev.text)
                if self.agent_active() and len(ev.text.split()) >= 1:
                    await self.interrupt()
                await self.send_json(
                    {"type": "transcript", "role": "user", "text": " ".join(self._pending_final), "final": False}
                )
            if ev.speech_final and self._pending_final:
                await self._commit_user_speech()
        elif ev.type == "utterance_end":
            if self._pending_final:
                await self._commit_user_speech()
        elif ev.type == "error":
            await self.send_json({"type": "error", "text": f"Speech recognition error: {ev.text}"})

    def _pending_text(self, interim: str) -> str:
        return " ".join(self._pending_final + [interim]).strip()

    async def _commit_user_speech(self):
        text = " ".join(self._pending_final).strip()
        self._pending_final = []
        eos = time.monotonic()
        await self.send_json({"type": "transcript", "role": "user", "text": text, "final": True})
        await self._user_turn(text, modality="voice", eos=eos)

    # ------------------------------------------------------------- turn mgmt
    def agent_active(self) -> bool:
        generating = self._agent_task is not None and not self._agent_task.done()
        return generating or time.monotonic() < self._play_cursor - 0.05

    async def _user_turn(self, text: str, modality: str, eos: float):
        if self.agent_active():
            await self.interrupt()
        self.history.append({"role": "user", "content": text})
        await self._persist_turn("user", text, modality=modality)
        self._schedule_state_update()  # extract state from the user's words right away
        messages = [
            {"role": "system", "content": self.persona.build_system_prompt(self.context, self.state, self.image_notes)},
            *self.history[-24:],
        ]
        await self._start_response(self.llm.stream_chat(messages), eos=eos)

    async def _start_response(self, tokens: AsyncIterator[str], eos: float, is_greeting: bool = False):
        await self._cancel_response(notify=False)
        self._resp = ResponseState(eos=eos)
        self._agent_task = asyncio.create_task(self._run_response(tokens, self._resp, is_greeting))

    async def interrupt(self):
        """Barge-in: stop generation + playback, keep only what the user heard."""
        if not self.agent_active():
            return
        self.interruptions += 1
        await self._cancel_response(notify=True)

    async def _cancel_response(self, notify: bool):
        task, resp = self._agent_task, self._resp
        now = time.monotonic()
        was_playing = now < self._play_cursor
        self._play_cursor = now
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        if not notify:
            return
        await self.send_json({"type": "interrupt"})
        if resp is None:
            return
        heard = self._heard_text(resp, now)
        generated_unfinished = task is not None and resp is self._resp and not resp_finalized(resp)
        if generated_unfinished:
            # response never completed -> record the heard portion as a new assistant message
            resp.full_text = resp.full_text or heard
            mark_finalized(resp)
            if heard:
                self.history.append({"role": "assistant", "content": heard + " —"})
            await self._persist_turn("assistant", heard or "(interrupted before speaking)", interrupted=True, resp=resp)
            await self.send_json({"type": "agent_done", "text": heard, "interrupted": True})
        elif was_playing and self.history and self.history[-1]["role"] == "assistant":
            # response finished generating but audio was still playing -> truncate history
            self.history[-1]["content"] = (heard + " —") if heard else "(interrupted)"
            await self.send_json({"type": "agent_truncated", "text": heard})
            await self._persist_turn("assistant_truncate", heard)

    @staticmethod
    def _heard_text(resp: ResponseState, now: float) -> str:
        heard: list[str] = []
        for seg in resp.segments:
            if seg.end <= now:
                heard.append(seg.text)
            elif seg.start < now:
                words = seg.text.split()
                if seg.complete:
                    frac = (now - seg.start) / max(seg.end - seg.start, 1e-3)
                else:  # total duration unknown yet: assume ~15 spoken chars per second
                    frac = min(1.0, (now - seg.start) * 15 / max(len(seg.text), 1))
                heard.append(" ".join(words[: max(0, int(len(words) * frac))]))
                break
            else:
                break
        return " ".join(h for h in heard if h).strip()

    # ---------------------------------------------------------- response run
    async def _run_response(self, tokens: AsyncIterator[str], resp: ResponseState, is_greeting: bool):
        await self.send_json({"type": "agent_start"})
        sentence_q: asyncio.Queue[str | None] = asyncio.Queue()
        ordered_q: asyncio.Queue[tuple[str, asyncio.Queue] | None] = asyncio.Queue()
        sem = asyncio.Semaphore(2)  # at most current + 1 prefetched TTS request
        subtasks: list[asyncio.Task] = []

        async def llm_producer():
            chunker = SentenceChunker()
            async for tok in tokens:
                if resp.first_token_at is None:
                    resp.first_token_at = time.monotonic()
                resp.full_text += tok
                await self.send_json({"type": "agent_delta", "text": tok})
                for sentence in chunker.push(tok):
                    await sentence_q.put(sentence)
            rest = chunker.flush()
            if rest:
                await sentence_q.put(rest)
            await sentence_q.put(None)
            await self.send_json({"type": "agent_text_complete"})

        async def tts_fetch(text: str, out: asyncio.Queue):
            async with sem:
                if resp.tts_request_at is None:
                    resp.tts_request_at = time.monotonic()
                try:
                    async for frame in self.tts.synthesize(text):
                        await out.put(frame)
                finally:
                    await out.put(None)

        async def tts_dispatcher():
            while True:
                sentence = await sentence_q.get()
                if sentence is None:
                    await ordered_q.put(None)
                    return
                spoken = clean_for_tts(sentence)
                if not spoken:
                    continue
                q: asyncio.Queue = asyncio.Queue()
                subtasks.append(asyncio.create_task(tts_fetch(spoken, q)))
                await ordered_q.put((spoken, q))

        async def audio_forwarder():
            bytes_per_sec = self.tts.sample_rate * 2
            while True:
                item = await ordered_q.get()
                if item is None:
                    return
                spoken, q = item
                seg: SpokenSegment | None = None
                await self.send_json({"type": "agent_sentence", "text": spoken})
                while True:
                    frame = await q.get()
                    if frame is None:
                        break
                    now = time.monotonic()
                    if resp.first_audio_at is None:
                        resp.first_audio_at = now
                        # report latency the moment the first audio frame leaves the server
                        metrics = self._metrics(resp)
                        if not is_greeting and metrics["latency_ms"] is not None:
                            self.latencies.append(metrics["latency_ms"])
                        await self.send_json({"type": "metrics", **metrics, "greeting": is_greeting})
                    self._play_cursor = max(self._play_cursor, now)
                    if seg is None:
                        seg = SpokenSegment(spoken, self._play_cursor, self._play_cursor)
                        resp.segments.append(seg)
                    self._play_cursor += len(frame) / bytes_per_sec
                    seg.end = self._play_cursor
                    await self.send_audio(frame)
                if seg is not None:
                    seg.complete = True

        try:
            subtasks += [
                asyncio.create_task(llm_producer()),
                asyncio.create_task(tts_dispatcher()),
            ]
            forwarder = asyncio.create_task(audio_forwarder())
            subtasks.append(forwarder)
            # propagate the first failure from any stage
            done, _ = await asyncio.wait(subtasks[:2] + [forwarder], return_when=asyncio.FIRST_EXCEPTION)
            for t in done:
                if t.exception():
                    raise t.exception()
            await forwarder
            for t in subtasks:
                if not t.done():
                    await t
        except asyncio.CancelledError:
            for t in subtasks:
                t.cancel()
            await asyncio.gather(*subtasks, return_exceptions=True)
            raise
        except Exception as e:
            log.exception("response pipeline failed")
            for t in subtasks:
                t.cancel()
            await asyncio.gather(*subtasks, return_exceptions=True)
            await self.send_json({"type": "error", "text": f"Agent pipeline error: {e}"})
            if not resp.full_text:
                mark_finalized(resp)
                return

        # ---- completed normally
        mark_finalized(resp)
        text = resp.full_text.strip()
        self.history.append({"role": "assistant", "content": text})
        await self.send_json({"type": "agent_done", "text": text, "interrupted": False})
        await self._persist_turn("assistant", text, resp=resp)
        if not is_greeting:
            self._schedule_state_update()

    def _metrics(self, resp: ResponseState) -> dict:
        def ms(a, b):
            return round((a - b) * 1000, 1) if a is not None and b is not None else None

        return {
            "latency_ms": ms(resp.first_audio_at, resp.eos),
            "llm_ttft_ms": ms(resp.first_token_at, resp.eos),
            "tts_ttfb_ms": ms(resp.first_audio_at, resp.tts_request_at),
        }

    async def _persist_turn(self, role: str, text: str, modality: str = "voice", interrupted=False, resp=None):
        if role == "assistant_truncate":
            self._persist_q.put_nowait(("truncate", {"heard": text}))
            return
        m = self._metrics(resp) if resp else {}
        self._persist_q.put_nowait(("turn", dict(
            idx=self.turn_idx, role=role, text=text,
            modality=modality if role == "user" else "voice", interrupted=interrupted, **m,
        )))
        self.turn_idx += 1

    async def _persist_loop(self):
        while True:
            kind, payload = await self._persist_q.get()
            try:
                if kind == "truncate":
                    await self.store.truncate_last_assistant(payload["heard"])
                else:
                    await self.store.add_turn(**payload)
            except Exception:
                log.exception("persist failed")
            finally:
                self._persist_q.task_done()

    # ------------------------------------------------------------ live state
    def _schedule_state_update(self):
        if self._state_task and not self._state_task.done():
            self._state_dirty = True
            return
        self._state_task = asyncio.create_task(self._state_loop())

    async def _state_loop(self):
        while True:
            self._state_dirty = False
            try:
                await self._update_state()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("state extraction failed")
            if not self._state_dirty:
                return

    async def _update_state(self):
        recent = "\n".join(f"{m['role'].upper()}: {m['content']}" for m in self.history[-12:])
        schema = json.dumps(self.persona.state_schema, indent=1)
        prompt = (
            f"You maintain structured live state for a '{self.persona.title}' voice call.\n"
            f"Schema (field: description):\n{schema}\n\n"
            f"Current state:\n{json.dumps(self.state)}\n\n"
            f"Recent transcript:\n{recent}\n\n"
            "Return ONLY a JSON object with the updated state using exactly the schema fields. "
            "Keep previously known values unless contradicted."
        )
        new_state = await self.llm.complete_json(
            [{"role": "system", "content": "You output strict JSON."}, {"role": "user", "content": prompt}]
        )
        if isinstance(new_state, dict) and new_state:
            self.state = {**self.state, **new_state}
            await self.send_json({"type": "state", "state": self.state})
            try:
                await self.store.save_state(self.state)
            except Exception:
                log.exception("save state failed")

    # -------------------------------------------------------------- summary
    def stats(self) -> dict:
        lat = sorted(self.latencies)

        def pct(p):
            if not lat:
                return None
            k = min(len(lat) - 1, max(0, round(p * (len(lat) - 1))))
            return round(lat[k], 1)

        return {
            "interruptions": self.interruptions,
            "avg_latency_ms": round(sum(lat) / len(lat), 1) if lat else None,
            "p50_latency_ms": pct(0.5),
            "p95_latency_ms": pct(0.95),
        }

    async def wait_idle(self, timeout: float = 10):
        """Test helper: wait for the current response to finish."""
        if self._agent_task:
            await asyncio.wait_for(asyncio.shield(self._agent_task), timeout)
        if self._state_task:
            await asyncio.wait_for(asyncio.shield(self._state_task), timeout)


def resp_finalized(resp: ResponseState) -> bool:
    return getattr(resp, "_finalized", False)


def mark_finalized(resp: ResponseState) -> None:
    resp._finalized = True  # type: ignore[attr-defined]
