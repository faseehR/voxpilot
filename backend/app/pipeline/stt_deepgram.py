"""Deepgram live streaming STT over WebSocket (nova-3, interim results, VAD events)."""
from __future__ import annotations

import asyncio
import json
import logging
from typing import AsyncIterator
from urllib.parse import urlencode

from websockets.asyncio.client import ClientConnection, connect

from ..config import Settings
from .base import STTEvent

log = logging.getLogger(__name__)


class DeepgramSTT:
    def __init__(self, settings: Settings):
        self.s = settings
        self.ws: ClientConnection | None = None
        self._queue: asyncio.Queue[STTEvent | None] = asyncio.Queue()
        self._reader: asyncio.Task | None = None
        self._keepalive: asyncio.Task | None = None

    def _url(self) -> str:
        params = {
            "model": self.s.deepgram_model,
            "encoding": "linear16",
            "sample_rate": self.s.input_sample_rate,
            "channels": 1,
            "interim_results": "true",
            "smart_format": "true",
            "punctuate": "true",
            "endpointing": self.s.deepgram_endpointing_ms,
            "utterance_end_ms": self.s.deepgram_utterance_end_ms,
            "vad_events": "true",
        }
        return "wss://api.deepgram.com/v1/listen?" + urlencode(params)

    async def connect(self) -> None:
        if not self.s.deepgram_api_key:
            raise RuntimeError("DEEPGRAM_API_KEY is not set (or use STT_PROVIDER=mock)")
        self.ws = await connect(
            self._url(),
            additional_headers={"Authorization": f"Token {self.s.deepgram_api_key}"},
            max_size=None,
            ping_interval=10,
        )
        self._reader = asyncio.create_task(self._read_loop())
        self._keepalive = asyncio.create_task(self._keepalive_loop())

    async def _keepalive_loop(self):
        try:
            while self.ws is not None:
                await asyncio.sleep(5)
                await self.ws.send(json.dumps({"type": "KeepAlive"}))
        except Exception:
            pass

    async def _read_loop(self):
        assert self.ws is not None
        try:
            async for raw in self.ws:
                if isinstance(raw, bytes):
                    continue
                msg = json.loads(raw)
                mtype = msg.get("type")
                if mtype == "Results":
                    alt = (msg.get("channel", {}).get("alternatives") or [{}])[0]
                    text = (alt.get("transcript") or "").strip()
                    is_final = bool(msg.get("is_final"))
                    speech_final = bool(msg.get("speech_final"))
                    if is_final:
                        await self._queue.put(STTEvent("final", text, speech_final=speech_final))
                    elif text:
                        await self._queue.put(STTEvent("interim", text))
                elif mtype == "SpeechStarted":
                    await self._queue.put(STTEvent("speech_started"))
                elif mtype == "UtteranceEnd":
                    await self._queue.put(STTEvent("utterance_end"))
        except Exception as e:  # connection dropped
            log.warning("deepgram reader stopped: %s", e)
            await self._queue.put(STTEvent("error", str(e)))
        finally:
            await self._queue.put(None)

    async def send_audio(self, pcm16: bytes) -> None:
        if self.ws is not None:
            await self.ws.send(pcm16)

    async def events(self) -> AsyncIterator[STTEvent]:
        while True:
            ev = await self._queue.get()
            if ev is None:
                return
            yield ev

    async def close(self) -> None:
        ws, self.ws = self.ws, None
        if self._keepalive:
            self._keepalive.cancel()
        if ws is not None:
            try:
                await ws.send(json.dumps({"type": "CloseStream"}))
                await asyncio.wait_for(ws.close(), timeout=2)
            except Exception:
                pass
        if self._reader:
            self._reader.cancel()
        await self._queue.put(None)
