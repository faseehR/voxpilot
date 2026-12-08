"""Sentence-level chunking of a streaming LLM token stream.

Sending each sentence to TTS as soon as it is complete (instead of waiting for
the whole response) is the single biggest win for voice latency. For the very
first chunk we are more aggressive and also split on clause boundaries, so the
agent starts speaking after ~1 clause instead of a full sentence.
"""
from __future__ import annotations

import re

_ABBREVIATIONS = {
    "mr", "mrs", "ms", "dr", "prof", "sr", "jr", "st", "vs", "etc", "e.g", "i.e",
    "approx", "inc", "ltd", "co", "no", "fig", "u.s", "a.m", "p.m",
}
_SENTENCE_END = re.compile(r"[.!?]+[\"')\]]*\s")
_CLAUSE_END = re.compile(r"[,;:—]\s")


class SentenceChunker:
    def __init__(self, first_chunk_min_chars: int = 24, min_chars: int = 12, max_chars: int = 220):
        self.buf = ""
        self.first = True
        self.first_chunk_min_chars = first_chunk_min_chars
        self.min_chars = min_chars
        self.max_chars = max_chars

    def _is_abbrev(self, text_before: str) -> bool:
        m = re.search(r"([A-Za-z.]+)$", text_before)
        if not m:
            return False
        word = m.group(1).lower().rstrip(".")
        return word in _ABBREVIATIONS or (len(word) == 1 and word.isalpha())

    def push(self, token: str) -> list[str]:
        """Feed a token; return zero or more completed chunks."""
        self.buf += token
        out: list[str] = []
        while True:
            chunk = self._extract()
            if chunk is None:
                break
            out.append(chunk)
        return out

    def _extract(self) -> str | None:
        search_from = 0
        while True:
            m = _SENTENCE_END.search(self.buf, search_from)
            if not m:
                break
            end = m.end()
            punct_idx = m.start()
            candidate = self.buf[:end].strip()
            before = self.buf[:punct_idx]
            # decimals like 3.5 are never matched (no whitespace after '.'), abbreviations are skipped
            if self.buf[punct_idx] == "." and self._is_abbrev(before):
                search_from = end
                continue
            if len(candidate) < self.min_chars:
                search_from = end
                continue
            self.buf = self.buf[end:]
            self.first = False
            return candidate

        if self.first and len(self.buf) >= self.first_chunk_min_chars:
            for m in _CLAUSE_END.finditer(self.buf):
                if m.end() >= self.first_chunk_min_chars:
                    candidate = self.buf[: m.end()].strip()
                    self.buf = self.buf[m.end():]
                    self.first = False
                    return candidate

        if len(self.buf) > self.max_chars:
            cut = self.buf.rfind(" ", 0, self.max_chars)
            cut = cut if cut > 0 else self.max_chars
            candidate = self.buf[:cut].strip()
            self.buf = self.buf[cut:]
            self.first = False
            return candidate
        return None

    def flush(self) -> str | None:
        rest = self.buf.strip()
        self.buf = ""
        return rest or None


def clean_for_tts(text: str) -> str:
    """Strip markdown artifacts the LLM may emit despite instructions."""
    text = re.sub(r"[*_`#>]+", "", text)
    text = re.sub(r"\[(.*?)\]\(.*?\)", r"\1", text)
    text = re.sub(r"^\s*[-•]\s+", "", text, flags=re.M)
    return re.sub(r"\s+", " ", text).strip()
