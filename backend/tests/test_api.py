"""End-to-end: WebSocket call -> Postgres-compatible storage -> analytics REST API (mock providers, SQLite)."""
import os
import time

os.environ.update(STT_PROVIDER="mock", LLM_PROVIDER="mock", TTS_PROVIDER="mock")

import pytest
from fastapi.testclient import TestClient

from app import db as dbm
from app.analytics import normalize


@pytest.fixture()
def client(tmp_path):
    from app.config import get_settings

    get_settings.cache_clear()
    dbm.init_engine(f"sqlite+aiosqlite:///{tmp_path}/test.db")
    from app.main import app

    with TestClient(app) as c:
        yield c


def run_call(client, persona="sales"):
    with client.websocket_connect("/ws/call") as ws:
        ws.send_json({"type": "start", "persona": persona, "context": "Lead from webinar"})
        hello = ws.receive_json()
        assert hello["type"] == "session" and hello["persona"]["id"] == persona
        sid = hello["session_id"]

        def drain_until(kind, limit=2000):
            got_audio = 0
            for _ in range(limit):
                m = ws.receive()
                if m.get("bytes"):
                    got_audio += 1
                    continue
                import json
                ev = json.loads(m["text"])
                if ev["type"] == kind:
                    return ev, got_audio
            raise AssertionError(f"never got {kind}")

        _, audio = drain_until("agent_done")  # greeting
        assert audio > 0
        ws.send_json({"type": "text", "text": "We are a 50 person startup looking for analytics"})
        metrics, _ = drain_until("metrics")  # emitted as soon as the first audio frame is sent
        assert metrics["latency_ms"] is not None and not metrics["greeting"]
        done, _ = drain_until("agent_done")
        assert "startup" in done["text"]
        ws.send_bytes(b"\x00\x00" * 320)  # audio frames are accepted in mock mode
        ws.send_json({"type": "stop"})
        drain_until("ended")
    return sid


def test_full_call_persists_and_is_analyzed(client):
    sid = run_call(client)
    sessions = client.get("/api/sessions").json()
    assert sessions[0]["id"] == sid and sessions[0]["status"] == "analyzed"

    detail = client.get(f"/api/sessions/{sid}").json()
    roles = [t["role"] for t in detail["turns"]]
    assert roles[:3] == ["assistant", "user", "assistant"]
    assert detail["turns"][2]["latency_ms"] is not None
    assert detail["analysis"]["overall_score"] == 72
    assert detail["analysis"]["action_items"]
    assert detail["avg_latency_ms"] is not None
    assert detail["live_state"]

    stats = client.get("/api/stats").json()
    assert stats["total_sessions"] == 1 and stats["avg_score"] == 72
    assert stats["latency_trend"]

    assert client.post(f"/api/sessions/{sid}/analyze").status_code == 200
    assert client.delete(f"/api/sessions/{sid}").status_code == 200
    assert client.get(f"/api/sessions/{sid}").status_code == 404


def test_personas_and_health(client):
    ids = {p["id"] for p in client.get("/api/personas").json()}
    assert ids == {"interview", "triage", "sales"}
    assert client.get("/api/health").json()["providers"]["stt"] == "mock"


def test_normalize_clamps_bad_llm_output():
    out = normalize({"overall_score": 140, "sentiment": "ecstatic", "sentiment_timeline": [{"score": 9}, "junk"],
                     "strengths": "not a list"})
    assert out["overall_score"] == 100 and out["sentiment"] == "neutral"
    assert out["sentiment_timeline"][0]["score"] == 1 and out["strengths"] == []
