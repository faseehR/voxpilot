"""Post-call evaluation: structured feedback, sentiment analysis and action items."""
from __future__ import annotations

import json
import logging

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from .db import Analysis, CallSession, session_factory
from .personas import get_persona

log = logging.getLogger(__name__)

_LABELS = {"positive", "neutral", "negative", "mixed"}


def _clamp(v, lo, hi):
    try:
        return max(lo, min(hi, float(v)))
    except (TypeError, ValueError):
        return None


def build_prompt(persona_id: str, turns: list[tuple[str, str]], live_state: dict) -> str:
    p = get_persona(persona_id)
    transcript = "\n".join(f"{'USER' if r == 'user' else 'ASSISTANT'}: {t}" for r, t in turns if r in ("user", "assistant"))
    fields = json.dumps(p.persona_fields, indent=1)
    return f"""POST_CALL_ANALYSIS
Call type: {p.title}. The ASSISTANT is the AI agent ({p.name}); the USER is the human.
Rubric: {p.rubric}

Live state captured during the call:
{json.dumps(live_state)}

Transcript:
{transcript}

Return ONLY a JSON object with these keys:
- "summary": 2-4 sentence summary of the call
- "overall_score": number 0-100 per the rubric
- "sentiment": overall USER sentiment, one of positive|neutral|negative|mixed
- "sentiment_score": number from -1 (very negative) to 1 (very positive)
- "sentiment_timeline": array with one entry per USER line in order: {{"turn": index starting at 0, "sentiment": label, "score": -1..1, "text": first 60 chars of that line}}
- "strengths": array of 2-5 short strings
- "improvements": array of 2-5 short, specific, actionable strings
- "action_items": array of 2-6 concrete next steps (strings)
- "persona_fields": object with these keys: {fields}
"""


def normalize(data: dict) -> dict:
    def str_list(v):
        return [str(x) for x in v][:8] if isinstance(v, list) else []

    timeline = []
    for i, e in enumerate(data.get("sentiment_timeline") or []):
        if not isinstance(e, dict):
            continue
        label = str(e.get("sentiment", "neutral")).lower()
        timeline.append({
            "turn": int(e.get("turn", i)) if str(e.get("turn", i)).isdigit() else i,
            "sentiment": label if label in _LABELS else "neutral",
            "score": _clamp(e.get("score", 0), -1, 1) or 0.0,
            "text": str(e.get("text", ""))[:80],
        })
    sentiment = str(data.get("sentiment", "neutral")).lower()
    return {
        "summary": str(data.get("summary", "")),
        "overall_score": _clamp(data.get("overall_score"), 0, 100),
        "sentiment": sentiment if sentiment in _LABELS else "neutral",
        "sentiment_score": _clamp(data.get("sentiment_score"), -1, 1),
        "sentiment_timeline": timeline,
        "strengths": str_list(data.get("strengths")),
        "improvements": str_list(data.get("improvements")),
        "action_items": str_list(data.get("action_items")),
        "persona_fields": data.get("persona_fields") if isinstance(data.get("persona_fields"), dict) else {},
    }


async def analyze_session(session_id: str, llm) -> dict | None:
    async with session_factory()() as db:
        row = (await db.execute(
            select(CallSession).where(CallSession.id == session_id)
            .options(selectinload(CallSession.turns), selectinload(CallSession.analysis))
        )).scalar_one_or_none()
        if row is None:
            return None
        turns = [(t.role, t.text) for t in row.turns]
        if not any(r == "user" for r, _ in turns):
            row.status = "completed"
            await db.commit()
            return None
        prompt = build_prompt(row.persona, turns, row.live_state or {})
        try:
            raw = await llm.complete_json([
                {"role": "system", "content": "You are an expert call reviewer. Output strict JSON only."},
                {"role": "user", "content": prompt},
            ])
        except Exception:
            log.exception("analysis failed")
            row.status = "failed"
            await db.commit()
            return None
        data = normalize(raw)
        if row.analysis is not None:
            await db.delete(row.analysis)
            await db.flush()
        db.add(Analysis(session_id=session_id, raw=raw, **data))
        row.status = "analyzed"
        await db.commit()
        return data
