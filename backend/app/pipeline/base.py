"""Provider interfaces. Every stage is streaming and swappable."""
from __future__ import annotations

from dataclasses import dataclass
from typing import AsyncIterator, Literal, Protocol

STTEventType = Literal["interim", "final", "speech_started", "utterance_end", "error"]


@dataclass
class STTEvent:
    type: STTEventType
    text: str = ""
    speech_final: bool = False  # Deepgram endpointing says the speaker paused (end of turn)


class STTStream(Protocol):
    async def connect(self) -> None: ...
    async def send_audio(self, pcm16: bytes) -> None: ...
    def events(self) -> AsyncIterator[STTEvent]: ...
    async def close(self) -> None: ...


class LLM(Protocol):
    def stream_chat(self, messages: list[dict], model: str | None = None) -> AsyncIterator[str]: ...
    async def complete_json(self, messages: list[dict], model: str | None = None) -> dict: ...
    async def describe_image(self, data_url: str, prompt: str) -> str: ...


class TTS(Protocol):
    sample_rate: int

    def synthesize(self, text: str) -> AsyncIterator[bytes]: ...
    async def aclose(self) -> None: ...
