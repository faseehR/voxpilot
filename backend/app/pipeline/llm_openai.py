"""Streaming LLM via any OpenAI-compatible API: Groq (default), vLLM, Gemini, OpenAI."""
from __future__ import annotations

import json
import logging
import re
from typing import AsyncIterator

from openai import AsyncOpenAI

from ..config import Settings

log = logging.getLogger(__name__)


def parse_json_loose(text: str) -> dict:
    try:
        return json.loads(text)
    except Exception:
        m = re.search(r"\{.*\}", text, re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except Exception:
                pass
    return {}


class OpenAICompatLLM:
    def __init__(self, settings: Settings):
        self.s = settings
        if not settings.llm_api_key:
            raise RuntimeError("LLM_API_KEY is not set (or use LLM_PROVIDER=mock)")
        self.client = AsyncOpenAI(api_key=settings.llm_api_key, base_url=settings.llm_base_url, max_retries=1)

    async def stream_chat(self, messages: list[dict], model: str | None = None) -> AsyncIterator[str]:
        stream = await self.client.chat.completions.create(
            model=model or self.s.llm_model,
            messages=messages,
            stream=True,
            temperature=self.s.llm_temperature,
            max_tokens=self.s.llm_max_tokens,
        )
        try:
            async for chunk in stream:
                if not chunk.choices:
                    continue
                delta = chunk.choices[0].delta.content
                if delta:
                    yield delta
        finally:
            # closing the HTTP stream on cancel (barge-in) stops token generation billing
            await stream.close()

    async def complete_json(self, messages: list[dict], model: str | None = None) -> dict:
        resp = await self.client.chat.completions.create(
            model=model or self.s.llm_aux_model,
            messages=messages,
            temperature=0.2,
            max_tokens=1500,
            response_format={"type": "json_object"},
        )
        return parse_json_loose(resp.choices[0].message.content or "{}")

    async def describe_image(self, data_url: str, prompt: str) -> str:
        resp = await self.client.chat.completions.create(
            model=self.s.llm_vision_model,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": data_url}},
                    ],
                }
            ],
            temperature=0.2,
            max_tokens=400,
        )
        return (resp.choices[0].message.content or "").strip()
