# VoxPilot: Real-Time Voice & Multimodal AI Agent

A voice agent built for sub-second responses. It runs **mock technical interviews**, **medical triage intake** and **sales qualification (BANT)** calls. It streams audio both ways, handles **barge-in** (you can cut the agent off mid-sentence), keeps a **structured live state** of the call that it feeds back into its own prompt, and writes a **post-call analytics report** to PostgreSQL.

```
Browser (Next.js)                          FastAPI backend                                  Providers
┌──────────────────────┐   WebSocket   ┌─────────────────────────────────────────────┐
│ AudioWorklet mic     │──PCM16 16k──►│ STT stream ──────────────────────────────────┼──► Deepgram nova-3 (WS)
│  (AEC, 20ms frames)  │              │   │ interim / final / SpeechStarted / UttEnd │
│                      │◄─JSON events─│   ▼                                          │
│ Live transcript      │              │ Turn detector + Barge-in controller          │
│ Live state panel     │              │   │                                          │
│ Latency chart        │              │   ▼                                          │
│                      │              │ LLM token stream ────────────────────────────┼──► Groq / vLLM / Gemini (OpenAI API)
│ Gapless PCM player   │◄─PCM16 24k───│   ▼  sentence chunker (clause-split 1st chunk)│
│  flush() on barge-in │              │ TTS per sentence, 1-ahead prefetch ──────────┼──► Cartesia Sonic / ElevenLabs Flash
└──────────────────────┘              │ Live-state extractor (JSON, aux model)       │
                                      │ Post-call analyzer → PostgreSQL              │
                                      └─────────────────────────────────────────────┘
```

## Features

| Feature | How it works |
|---|---|
| **Streaming pipeline** | Deepgram live WS → Groq streaming tokens → sentence chunker → Cartesia/ElevenLabs streaming PCM → WebSocket → Web Audio. Every stage streams; nothing waits for a full response. |
| **Sentence-level chunking** | `SentenceChunker` sends each sentence to TTS as soon as it's complete. For the *first* chunk it also splits on a clause boundary (`,` `;` `:`), so the agent starts talking after about 5 words. It handles abbreviations (`Dr.`, `e.g.`) and decimals. |
| **TTS prefetch** | Sentence *n+1* is synthesized while sentence *n* plays (semaphore of 2), and audio is still forwarded in order, so there are no gaps between sentences. |
| **Barge-in** | While the agent is generating **or** the client is still playing audio, an interim transcript of at least `BARGE_IN_MIN_WORDS` words cancels the LLM and TTS tasks (which closes the HTTP streams), and tells the client to `flush()` its playback queue. Deepgram `SpeechStarted` *ducks* the agent's volume right away, before the interruption is confirmed. A one-word "mm-hm" doesn't interrupt. |
| **Truthful history after interruption** | The server tracks an estimated client playhead per sentence. When you interrupt, the assistant's message in history is cut down to **what you actually heard** (`"...so the first thing I'd —"`), so the LLM doesn't assume you heard the rest. |
| **Dynamic context injection** | Each turn rebuilds the system prompt from: persona + voice rules + **pre-call context** (job description, CRM notes, patient info) + **live extracted state** + **image descriptions**. |
| **Live structured state** | After each user turn and each agent turn, a small fast model extracts persona-specific JSON (interview stage and score; triage OPQRST and urgency; BANT fields). It streams to the UI and is fed back into the prompt. |
| **Multimodal** | Share an image mid-call (a diagram, a rash photo, a pricing screenshot). A vision model (Llama 4 Scout on Groq) describes it, the description goes into the context, and the agent responds by voice. You can also type at any time. |
| **Latency metrics** | Per turn: **voice-to-voice** (end of user speech → first agent audio byte leaves the server), LLM TTFT and TTS TTFB. Reported live, stored per turn, with p50/p95 per session. |
| **Post-call analytics** | Summary, 0–100 score against a persona rubric, overall and **per-turn sentiment timeline**, strengths, improvements, **action items**, and persona fields (hire recommendation / urgency + clinician summary / BANT + deal size). Stored in PostgreSQL. |
| **Dashboard** | Aggregate stats, latency trend vs the 800 ms target, sentiment mix, filterable session table, full session report with transcript (latency and barge-in markers), re-run analysis, delete. |
| **Mock mode** | `*_PROVIDER=mock` runs the entire stack without API keys (typed input, synthesized tones). Used by the test suite and for UI demos. |

## Quick start

### Option A: Docker (everything)
```bash
cp .env.example .env        # add your DEEPGRAM_API_KEY, LLM_API_KEY (Groq), CARTESIA_API_KEY
docker compose up --build
```
Open http://localhost:3000. No keys yet? Set `STT_PROVIDER=mock LLM_PROVIDER=mock TTS_PROVIDER=mock` in `.env`.

### Option B: Local dev
```bash
# 1. Postgres
docker compose up -d postgres

# 2. Backend
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp ../.env.example ../.env   # fill in keys
uvicorn app.main:app --reload --port 8000

# 3. Frontend
cd ../frontend
npm install
npm run dev                  # http://localhost:3000
```

### Verify your keys and measure each stage
```bash
cd backend && python -m scripts.check_providers
# [LLM]  ttft 180 ms ...   [TTS]  ttfb 95 ms -> tts_check.wav   [STT] transcript -> '...'
```

### Tests
```bash
cd backend && pytest -q
```
15 tests cover: sentence chunking edge cases; the full voice turn (greeting → STT → LLM → TTS → metrics → state → persistence); barge-in during generation (it must cancel in under 200 ms, send no audio afterwards, and keep only the heard text); barge-in during playback (history gets truncated); one-word backchannels that must not interrupt; UtteranceEnd turn commit; image → vision → context injection; LLM failure recovery; and an end-to-end WebSocket call → DB → analysis → REST API test.

## Where the latency goes (typical, with Groq + Cartesia + Deepgram)

| Stage | Typical |
|---|---|
| Deepgram endpointing (silence before the turn ends) | `DEEPGRAM_ENDPOINTING_MS` = 300 ms (not counted in the metric) |
| Groq TTFT (llama-3.3-70b) | ~150–300 ms |
| First chunk ready (clause split) | +~50–100 ms |
| Cartesia Sonic TTFB | ~90–150 ms |
| Network + 40 ms client jitter buffer | ~50–100 ms |
| **Voice-to-voice** | **~400–700 ms** |

Tuning knobs: `LLM_MODEL=llama-3.1-8b-instant` (faster TTFT), lower `DEEPGRAM_ENDPOINTING_MS` (snappier, but it may cut slow speakers off), and running the backend in a region close to the provider APIs.

## WebSocket protocol (`/ws/call`)

**Client → server:** first `{"type":"start","persona":"interview|triage|sales","context":"..."}`; then binary PCM16 mono 16 kHz frames; and `{"type":"text","text"}`, `{"type":"image","data_url","caption"}`, `{"type":"interrupt"}`, `{"type":"stop"}`.

**Server → client:** binary PCM16 mono 24 kHz agent audio; JSON `session`, `transcript` (interim and final), `agent_start`, `agent_delta`, `agent_sentence`, `agent_text_complete`, `agent_done` (with `interrupted` and the heard text), `agent_truncated`, `interrupt` (flush playback), `duck`, `metrics`, `state`, `image_described`, `status`, `error`, `ended`.

## REST API
`GET /api/health` · `GET /api/personas` · `GET /api/sessions` · `GET /api/sessions/{id}` · `POST /api/sessions/{id}/analyze` · `DELETE /api/sessions/{id}` · `GET /api/stats`

## Project layout
```
backend/app/
  main.py                 FastAPI app: WebSocket endpoint + REST analytics API
  personas.py             prompts, live-state schemas, evaluation rubrics, context injection
  analytics.py            post-call evaluation + output normalization
  store.py / db.py        SQLAlchemy async models (sessions, turns, analyses)
  pipeline/orchestrator.py  turn-taking, barge-in, sentence streaming, prefetch, metrics, live state
  pipeline/chunker.py     sentence/clause chunker for streaming TTS
  pipeline/stt_deepgram.py, llm_openai.py, tts.py, mock.py, factory.py
backend/tests/            pytest suite (mock providers + SQLite)
backend/scripts/check_providers.py   real-key smoke test with per-stage latency
frontend/
  app/page.tsx            persona picker + context injection
  app/call/page.tsx       live call console (orb, transcript, latency chart, live state)
  app/dashboard/page.tsx  aggregate analytics
  app/sessions/[id]/page.tsx  post-call report
  lib/useVoiceCall.ts     WebSocket + audio state machine
  lib/audio.ts            mic capture (AudioWorklet) + gapless flushable PCM player
  public/mic-processor.js AudioWorklet: resample to 16 kHz PCM16, 20 ms frames
```

## Notes
- **Use headphones** for the best barge-in experience. The browser's echo cancellation is on, but speakers that leak the agent's voice into the mic can still trigger interruptions on some devices. Raise `BARGE_IN_MIN_WORDS` if that happens.
- Swapping the transport to **LiveKit/WebRTC** only means replacing the WebSocket edge: `VoiceSession` takes `send_json`/`send_bytes` callables and `on_audio()` input, so a LiveKit agent worker can drive the same orchestrator.
- The triage persona is a demo and is **not medical advice**. It tells callers to contact emergency services when red flags come up.
