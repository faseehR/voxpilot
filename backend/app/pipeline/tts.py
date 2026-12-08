"""Streaming TTS providers returning raw PCM16 mono audio."""
from __future__ import annotations

from typing import AsyncIterator

import httpx

from ..config import Settings

# ~20ms of 24kHz PCM16 per websocket frame keeps the client queue smooth
FRAME_BYTES = 960


async def _reframe(chunks: AsyncIterator[bytes]) -> AsyncIterator[bytes]:
    """Re-slice arbitrary HTTP chunks into even, sample-aligned frames."""
    buf = b""
    async for c in chunks:
        buf += c
        while len(buf) >= FRAME_BYTES:
            yield buf[:FRAME_BYTES]
            buf = buf[FRAME_BYTES:]
    if buf:
        if len(buf) % 2:
            buf = buf[:-1]
        if buf:
            yield buf


class CartesiaTTS:
    def __init__(self, settings: Settings):
        if not settings.cartesia_api_key:
            raise RuntimeError("CARTESIA_API_KEY is not set (or use TTS_PROVIDER=mock)")
        self.s = settings
        self.sample_rate = settings.output_sample_rate
        self.client = httpx.AsyncClient(
            base_url="https://api.cartesia.ai",
            headers={"X-API-Key": settings.cartesia_api_key, "Cartesia-Version": settings.cartesia_version},
            timeout=httpx.Timeout(15.0, connect=5.0),
            http2=False,
        )

    async def synthesize(self, text: str) -> AsyncIterator[bytes]:
        body = {
            "model_id": self.s.cartesia_model,
            "transcript": text,
            "voice": {"mode": "id", "id": self.s.cartesia_voice_id},
            "output_format": {"container": "raw", "encoding": "pcm_s16le", "sample_rate": self.sample_rate},
            "language": "en",
        }
        async with self.client.stream("POST", "/tts/bytes", json=body) as r:
            if r.status_code >= 400:
                detail = (await r.aread()).decode(errors="ignore")[:300]
                raise RuntimeError(f"Cartesia TTS {r.status_code}: {detail}")
            async for frame in _reframe(r.aiter_bytes()):
                yield frame

    async def aclose(self):
        await self.client.aclose()


class ElevenLabsTTS:
    def __init__(self, settings: Settings):
        if not settings.elevenlabs_api_key:
            raise RuntimeError("ELEVENLABS_API_KEY is not set (or use TTS_PROVIDER=mock)")
        self.s = settings
        self.sample_rate = settings.output_sample_rate  # elevenlabs pcm_24000
        self.client = httpx.AsyncClient(
            base_url="https://api.elevenlabs.io",
            headers={"xi-api-key": settings.elevenlabs_api_key},
            timeout=httpx.Timeout(15.0, connect=5.0),
        )

    async def synthesize(self, text: str) -> AsyncIterator[bytes]:
        url = f"/v1/text-to-speech/{self.s.elevenlabs_voice_id}/stream"
        params = {"output_format": f"pcm_{self.sample_rate}", "optimize_streaming_latency": 3}
        body = {"text": text, "model_id": self.s.elevenlabs_model}
        async with self.client.stream("POST", url, params=params, json=body) as r:
            if r.status_code >= 400:
                detail = (await r.aread()).decode(errors="ignore")[:300]
                raise RuntimeError(f"ElevenLabs TTS {r.status_code}: {detail}")
            async for frame in _reframe(r.aiter_bytes()):
                yield frame

    async def aclose(self):
        await self.client.aclose()
