"""FastAPI app: WebSocket voice endpoint + REST analytics API."""
from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from . import db as dbm
from .analytics import analyze_session
from .config import get_settings
from .db import Analysis, CallSession, get_db
from .personas import PERSONAS, get_persona
from .pipeline.factory import make_llm, make_stt, make_tts, provider_info
from .pipeline.orchestrator import VoiceSession
from .store import DbStore

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("voxpilot")

_background: set[asyncio.Task] = set()


def _spawn(coro):
    t = asyncio.create_task(coro)
    _background.add(t)
    t.add_done_callback(_background.discard)
    return t


@asynccontextmanager
async def lifespan(app: FastAPI):
    if dbm._engine is None:
        dbm.init_engine()
    for attempt in range(30):  # wait for postgres in docker-compose
        try:
            await dbm.create_all()
            break
        except Exception as e:
            log.warning("database not ready (%s), retrying...", e)
            await asyncio.sleep(1)
    yield


app = FastAPI(title="VoxPilot", version="1.0.0", lifespan=lifespan)
settings = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(",")],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ----------------------------------------------------------------------- REST
@app.get("/api/health")
async def health():
    return {"ok": True, "providers": provider_info(get_settings())}


@app.get("/api/personas")
async def personas():
    return [p.public() for p in PERSONAS.values()]


def _session_summary(s: CallSession) -> dict:
    a = s.analysis
    return {
        "id": s.id,
        "persona": s.persona,
        "persona_title": get_persona(s.persona).title,
        "status": s.status,
        "started_at": s.started_at.isoformat() if s.started_at else None,
        "duration_s": s.duration_s,
        "interruptions": s.interruptions,
        "avg_latency_ms": s.avg_latency_ms,
        "p50_latency_ms": s.p50_latency_ms,
        "p95_latency_ms": s.p95_latency_ms,
        "turn_count": len(s.turns),
        "overall_score": a.overall_score if a else None,
        "sentiment": a.sentiment if a else None,
    }


@app.get("/api/sessions")
async def list_sessions(persona: str | None = None, limit: int = 100, db: AsyncSession = Depends(get_db)):
    q = (select(CallSession).options(selectinload(CallSession.turns), selectinload(CallSession.analysis))
         .order_by(CallSession.started_at.desc()).limit(min(limit, 500)))
    if persona:
        q = q.where(CallSession.persona == persona)
    rows = (await db.execute(q)).scalars().all()
    return [_session_summary(r) for r in rows]


@app.get("/api/sessions/{session_id}")
async def get_session(session_id: str, db: AsyncSession = Depends(get_db)):
    s = (await db.execute(
        select(CallSession).where(CallSession.id == session_id)
        .options(selectinload(CallSession.turns), selectinload(CallSession.analysis))
    )).scalar_one_or_none()
    if not s:
        raise HTTPException(404, "session not found")
    a = s.analysis
    return {
        **_session_summary(s),
        "context": s.context,
        "live_state": s.live_state,
        "turns": [
            {
                "idx": t.idx, "role": t.role, "text": t.text, "modality": t.modality,
                "interrupted": t.interrupted, "latency_ms": t.latency_ms,
                "llm_ttft_ms": t.llm_ttft_ms, "tts_ttfb_ms": t.tts_ttfb_ms,
                "created_at": t.created_at.isoformat() if t.created_at else None,
            }
            for t in s.turns
        ],
        "analysis": None if not a else {
            "summary": a.summary, "overall_score": a.overall_score, "sentiment": a.sentiment,
            "sentiment_score": a.sentiment_score, "sentiment_timeline": a.sentiment_timeline,
            "strengths": a.strengths, "improvements": a.improvements, "action_items": a.action_items,
            "persona_fields": a.persona_fields,
            "created_at": a.created_at.isoformat() if a.created_at else None,
        },
    }


@app.post("/api/sessions/{session_id}/analyze")
async def reanalyze(session_id: str):
    data = await analyze_session(session_id, make_llm(get_settings()))
    if data is None:
        raise HTTPException(400, "nothing to analyze (no user turns) or analysis failed")
    return data


@app.delete("/api/sessions/{session_id}")
async def delete_session(session_id: str, db: AsyncSession = Depends(get_db)):
    row = await db.get(CallSession, session_id)
    if not row:
        raise HTTPException(404, "session not found")
    await db.delete(row)
    await db.commit()
    return {"deleted": session_id}


@app.get("/api/stats")
async def stats(db: AsyncSession = Depends(get_db)):
    total = (await db.execute(select(func.count(CallSession.id)))).scalar() or 0
    avg_lat = (await db.execute(select(func.avg(CallSession.avg_latency_ms)))).scalar()
    avg_score = (await db.execute(select(func.avg(Analysis.overall_score)))).scalar()
    total_int = (await db.execute(select(func.sum(CallSession.interruptions)))).scalar() or 0
    by_persona = (await db.execute(
        select(CallSession.persona, func.count(CallSession.id), func.avg(CallSession.avg_latency_ms))
        .group_by(CallSession.persona)
    )).all()
    sentiments = (await db.execute(select(Analysis.sentiment, func.count(Analysis.id)).group_by(Analysis.sentiment))).all()
    recent = (await db.execute(
        select(CallSession.started_at, CallSession.avg_latency_ms, CallSession.p95_latency_ms)
        .where(CallSession.avg_latency_ms.is_not(None)).order_by(CallSession.started_at.desc()).limit(20)
    )).all()
    return {
        "total_sessions": total,
        "avg_latency_ms": round(avg_lat, 1) if avg_lat else None,
        "avg_score": round(avg_score, 1) if avg_score else None,
        "total_interruptions": total_int,
        "by_persona": [{"persona": p, "count": c, "avg_latency_ms": round(l, 1) if l else None} for p, c, l in by_persona],
        "sentiments": {s or "unknown": c for s, c in sentiments},
        "latency_trend": [
            {"started_at": r[0].isoformat(), "avg_latency_ms": r[1], "p95_latency_ms": r[2]} for r in reversed(recent)
        ],
    }


# ------------------------------------------------------------------ WebSocket
@app.websocket("/ws/call")
async def ws_call(ws: WebSocket):
    """Protocol
    client -> server: JSON {"type":"start","persona","context"} first, then
                      binary PCM16 mono 16 kHz frames, and JSON
                      {"type":"text","text"} | {"type":"image","data_url","caption"} |
                      {"type":"interrupt"} | {"type":"stop"}
    server -> client: binary PCM16 mono 24 kHz agent audio, and JSON events
                      session|transcript|agent_start|agent_delta|agent_sentence|agent_done|
                      agent_truncated|interrupt|duck|metrics|state|image_described|status|error|ended
    """
    await ws.accept()
    s = get_settings()
    try:
        first = json.loads(await ws.receive_text())
    except Exception:
        await ws.close(code=1003)
        return
    persona = get_persona(first.get("persona", "interview"))
    context = str(first.get("context", ""))[:8000]

    try:
        store = await DbStore.create(persona.id, context)
    except Exception as e:
        await ws.send_json({"type": "error", "text": f"Database unavailable: {e}"})
        await ws.close()
        return

    try:
        llm = make_llm(s)
        session = VoiceSession(
            settings=s, persona=persona, stt=make_stt(s), llm=llm, tts=make_tts(s),
            send_json=ws.send_json, send_bytes=ws.send_bytes, context=context, store=store,
        )
    except Exception as e:
        await ws.send_json({"type": "error", "text": str(e)})
        await ws.close()
        return

    await ws.send_json({
        "type": "session", "session_id": store.session_id, "persona": persona.public(),
        "output_sample_rate": s.output_sample_rate, "input_sample_rate": s.input_sample_rate,
        "providers": provider_info(s),
    })

    stop_requested = False
    try:
        await session.start()
        while True:
            msg = await ws.receive()
            if msg["type"] == "websocket.disconnect":
                break
            if msg.get("bytes") is not None:
                await session.on_audio(msg["bytes"])
                continue
            data = json.loads(msg.get("text") or "{}")
            kind = data.get("type")
            if kind == "text":
                await session.on_text(str(data.get("text", ""))[:2000])
            elif kind == "image":
                _spawn(session.on_image(str(data.get("data_url", "")), str(data.get("caption", ""))[:300]))
            elif kind == "interrupt":
                await session.interrupt()
            elif kind == "stop":
                stop_requested = True
                break
    except WebSocketDisconnect:
        pass
    except Exception as e:
        log.exception("ws session error")
        try:
            await ws.send_json({"type": "error", "text": str(e)})
        except Exception:
            pass
    finally:
        await session.close()
        await store.finish(session.stats())

    async def finalize():
        await analyze_session(store.session_id, llm)

    if stop_requested:
        try:
            await ws.send_json({"type": "status", "text": "Generating post-call analysis..."})
            await finalize()
            await ws.send_json({"type": "ended", "session_id": store.session_id})
            await ws.close()
        except Exception:
            pass
    else:
        _spawn(finalize())
