import asyncio
import time

import pytest

from app.config import Settings
from app.personas import get_persona
from app.pipeline.base import STTEvent
from app.pipeline.mock import MockLLM, MockSTT, MockTTS
from app.pipeline.orchestrator import VoiceSession


class Recorder:
    def __init__(self):
        self.events: list[dict] = []
        self.audio_bytes = 0

    async def send_json(self, m):
        self.events.append(m)

    async def send_bytes(self, b):
        self.audio_bytes += len(b)

    def types(self):
        return [e["type"] for e in self.events]

    def of(self, t):
        return [e for e in self.events if e["type"] == t]


class MemStore:
    def __init__(self):
        self.turns = []
        self.state = None

    async def add_turn(self, **kw):
        self.turns.append(kw)

    async def save_state(self, state):
        self.state = state

    async def truncate_last_assistant(self, heard):
        for t in reversed(self.turns):
            if t["role"] == "assistant":
                t["text"], t["interrupted"] = heard, True
                break


def make_session(tts=None, llm=None):
    rec, store = Recorder(), MemStore()
    stt = MockSTT()
    sess = VoiceSession(
        settings=Settings(stt_provider="mock", llm_provider="mock", tts_provider="mock"),
        persona=get_persona("interview"), stt=stt, llm=llm or MockLLM(token_delay=0.005),
        tts=tts or MockTTS(ms_per_char=5), send_json=rec.send_json, send_bytes=rec.send_bytes,
        context="Job: backend engineer", store=store,
    )
    return sess, stt, rec, store


async def test_greeting_then_voice_turn_full_pipeline():
    sess, stt, rec, store = make_session()
    await sess.start()
    await sess.wait_idle()
    assert rec.of("agent_done")[0]["text"].startswith("Hi, I'm Alex")
    sess._play_cursor = 0  # pretend client finished playing the greeting

    await stt.emit(STTEvent("interim", "I am a"))
    await stt.emit(STTEvent("final", "I am a backend engineer", speech_final=True))
    await asyncio.sleep(0.05)
    await sess.wait_idle()

    done = rec.of("agent_done")
    assert len(done) == 2 and "backend engineer" in done[1]["text"]
    assert len(rec.of("agent_sentence")) >= 2  # sentence-level chunking fed TTS
    m = [e for e in rec.of("metrics") if not e["greeting"]][0]
    assert m["latency_ms"] is not None and m["latency_ms"] < 800
    assert m["llm_ttft_ms"] <= m["latency_ms"]
    assert rec.audio_bytes > 0
    assert rec.of("state"), "live state should be extracted after the turn"
    assert store.state["turns_seen"] == 1
    roles = [t["role"] for t in store.turns]
    assert roles == ["assistant", "user", "assistant"]
    assert sess.stats()["avg_latency_ms"] is not None
    await sess.close()


async def test_barge_in_during_generation_cancels_and_records_heard_text():
    slow_tts = MockTTS(ms_per_char=60, realtime=True)
    sess, stt, rec, store = make_session(tts=slow_tts, llm=MockLLM(token_delay=0.05))
    await sess.start(greet=False)
    await sess.on_text("Tell me about the role")
    await asyncio.sleep(1.2)  # agent is mid-response, some words already heard
    assert sess.agent_active()

    t0 = time.monotonic()
    await stt.emit(STTEvent("speech_started"))
    await stt.emit(STTEvent("interim", "sorry wait"))
    await asyncio.sleep(0.05)
    elapsed = time.monotonic() - t0

    assert "duck" in rec.types()
    assert "interrupt" in rec.types()
    assert elapsed < 0.2, "barge-in must be near-instant"
    assert not sess.agent_active()
    interrupted = [e for e in rec.of("agent_done") if e["interrupted"]]
    assert len(interrupted) == 1
    assert sess.interruptions == 1
    assert store.turns[-1]["interrupted"] is True
    # history keeps only what was heard, marked as cut off
    assert sess.history[-1]["role"] == "assistant" and sess.history[-1]["content"].endswith("—")
    audio_at_interrupt = rec.audio_bytes
    await asyncio.sleep(0.3)
    assert rec.audio_bytes == audio_at_interrupt, "no audio may be sent after barge-in"
    await sess.close()


async def test_barge_in_while_client_still_playing_truncates_history():
    sess, stt, rec, store = make_session(tts=MockTTS(ms_per_char=60))  # generates instantly, long audio
    await sess.start(greet=False)
    await sess.on_text("hello")
    await sess.wait_idle()
    assert sess.agent_active(), "client should still be playing queued audio"
    full = sess.history[-1]["content"]
    await stt.emit(STTEvent("interim", "hold on please"))
    await asyncio.sleep(0.02)
    assert "interrupt" in rec.types() and "agent_truncated" in rec.types()
    assert len(sess.history[-1]["content"]) < len(full)
    assert store.turns[-1]["interrupted"] is True
    await sess.close()


async def test_single_word_backchannel_does_not_interrupt():
    sess, stt, rec, _ = make_session(tts=MockTTS(ms_per_char=60))
    await sess.start(greet=False)
    await sess.on_text("hello")
    await sess.wait_idle()
    await stt.emit(STTEvent("interim", "mm"))
    await asyncio.sleep(0.02)
    assert "interrupt" not in rec.types()
    await sess.close()


async def test_utterance_end_commits_turn_without_speech_final():
    sess, stt, rec, store = make_session()
    await sess.start(greet=False)
    await stt.emit(STTEvent("final", "first part"))
    await stt.emit(STTEvent("final", "second part"))
    await stt.emit(STTEvent("utterance_end"))
    await asyncio.sleep(0.05)
    await sess.wait_idle()
    assert store.turns[0] == {**store.turns[0], "role": "user", "text": "first part second part"}
    await sess.close()


async def test_image_is_described_and_injected_into_context():
    sess, stt, rec, store = make_session()
    await sess.start(greet=False)
    await sess.on_image("data:image/png;base64," + "A" * 4000, caption="my architecture diagram")
    await sess.wait_idle()
    assert rec.of("image_described")
    assert store.turns[0]["modality"] == "image"
    prompt = sess.persona.build_system_prompt(sess.context, sess.state, sess.image_notes)
    assert "my architecture diagram" in prompt and "backend engineer" in prompt
    await sess.close()


async def test_llm_failure_reports_error_and_session_survives():
    class BrokenLLM(MockLLM):
        async def stream_chat(self, messages, model=None):
            raise RuntimeError("rate limited")
            yield  # pragma: no cover

    sess, stt, rec, _ = make_session(llm=BrokenLLM())
    await sess.start(greet=False)
    await sess.on_text("hi")
    await asyncio.sleep(0.05)
    assert any("rate limited" in e["text"] for e in rec.of("error"))
    assert not sess.agent_active()
    await sess.close()
