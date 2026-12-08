from __future__ import annotations

from ..config import Settings
from .mock import MockLLM, MockSTT, MockTTS


def make_stt(s: Settings):
    if s.stt_provider == "mock":
        return MockSTT()
    from .stt_deepgram import DeepgramSTT

    return DeepgramSTT(s)


def make_llm(s: Settings):
    if s.llm_provider == "mock":
        return MockLLM()
    from .llm_openai import OpenAICompatLLM

    return OpenAICompatLLM(s)


def make_tts(s: Settings):
    if s.tts_provider == "mock":
        return MockTTS(sample_rate=s.output_sample_rate, realtime=True)
    from .tts import CartesiaTTS, ElevenLabsTTS

    if s.tts_provider == "elevenlabs":
        return ElevenLabsTTS(s)
    return CartesiaTTS(s)


def provider_info(s: Settings) -> dict:
    return {
        "stt": s.stt_provider,
        "llm": s.llm_provider if s.llm_provider == "mock" else f"{s.llm_model} @ {s.llm_base_url}",
        "tts": s.tts_provider,
        "voice_input": s.stt_provider != "mock",
    }
