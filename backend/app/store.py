"""Postgres persistence for live sessions."""
from __future__ import annotations

from sqlalchemy import select

from .db import CallSession, Turn, session_factory, utcnow


class DbStore:
    def __init__(self, session_id: str):
        self.session_id = session_id

    @classmethod
    async def create(cls, persona: str, context: str) -> "DbStore":
        async with session_factory()() as db:
            row = CallSession(persona=persona, context=context, live_state={})
            db.add(row)
            await db.commit()
            return cls(row.id)

    async def add_turn(self, *, idx, role, text, modality="voice", interrupted=False,
                       latency_ms=None, llm_ttft_ms=None, tts_ttfb_ms=None):
        async with session_factory()() as db:
            db.add(Turn(
                session_id=self.session_id, idx=idx, role=role, text=text, modality=modality,
                interrupted=interrupted, latency_ms=latency_ms, llm_ttft_ms=llm_ttft_ms, tts_ttfb_ms=tts_ttfb_ms,
            ))
            await db.commit()

    async def truncate_last_assistant(self, heard: str):
        async with session_factory()() as db:
            row = (await db.execute(
                select(Turn).where(Turn.session_id == self.session_id, Turn.role == "assistant")
                .order_by(Turn.idx.desc()).limit(1)
            )).scalar_one_or_none()
            if row:
                row.text = heard or row.text
                row.interrupted = True
                await db.commit()

    async def save_state(self, state: dict):
        async with session_factory()() as db:
            row = await db.get(CallSession, self.session_id)
            if row:
                row.live_state = dict(state)
                await db.commit()

    async def finish(self, stats: dict):
        async with session_factory()() as db:
            row = await db.get(CallSession, self.session_id)
            if row:
                row.ended_at = utcnow()
                started = row.started_at if row.started_at.tzinfo else row.started_at.replace(tzinfo=row.ended_at.tzinfo)
                row.duration_s = round((row.ended_at - started).total_seconds(), 1)
                row.status = "completed"
                for k, v in stats.items():
                    setattr(row, k, v)
                await db.commit()
