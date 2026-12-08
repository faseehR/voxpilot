"""Smoke-test your real provider keys and measure each stage's latency.

    cd backend && python -m scripts.check_providers

Runs: LLM time-to-first-token, TTS time-to-first-byte (synthesizes a WAV you
can listen to), and an STT round trip (feeds the TTS audio back into Deepgram).
"""
from __future__ import annotations

import asyncio
import struct
import sys
import time
import wave

from app.config import get_settings
from app.pipeline.factory import make_llm, make_stt, make_tts


def resample_24k_to_16k(pcm: bytes) -> bytes:
    samples = struct.unpack(f"<{len(pcm) // 2}h", pcm)
    out = [samples[int(i * 1.5)] for i in range(int(len(samples) / 1.5))]
    return struct.pack(f"<{len(out)}h", *out)


async def main() -> int:
    s = get_settings()
    ok = True
    print(f"providers: stt={s.stt_provider} llm={s.llm_provider} ({s.llm_model}) tts={s.tts_provider}\n")

    # ---- LLM
    try:
        llm = make_llm(s)
        t0 = time.perf_counter()
        first, text = None, ""
        async for tok in llm.stream_chat([{"role": "user", "content": "Say hello in one short sentence."}]):
            first = first or time.perf_counter()
            text += tok
        print(f"[LLM]  ttft {1000 * (first - t0):.0f} ms  total {1000 * (time.perf_counter() - t0):.0f} ms  -> {text!r}")
        js = await llm.complete_json([{"role": "user", "content": 'Return JSON {"ok": true}'}])
        print(f"[LLM]  json mode -> {js}")
    except Exception as e:
        ok = False
        print(f"[LLM]  FAILED: {e}")

    # ---- TTS
    pcm = b""
    try:
        tts = make_tts(s)
        t0 = time.perf_counter()
        first = None
        async for frame in tts.synthesize("Hello! This is a latency test of the voice pipeline."):
            first = first or time.perf_counter()
            pcm += frame
        await tts.aclose()
        with wave.open("tts_check.wav", "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(tts.sample_rate), w.writeframes(pcm)
        print(f"[TTS]  ttfb {1000 * (first - t0):.0f} ms  audio {len(pcm) / 2 / tts.sample_rate:.1f}s -> tts_check.wav")
    except Exception as e:
        ok = False
        print(f"[TTS]  FAILED: {e}")

    # ---- STT (feed the synthesized speech back in, at real-time pace)
    if pcm and s.stt_provider != "mock":
        try:
            stt = make_stt(s)
            await stt.connect()
            audio16 = resample_24k_to_16k(pcm) + b"\x00\x00" * 16000  # + 1s silence for endpointing

            async def feed():
                for i in range(0, len(audio16), 640):
                    await stt.send_audio(audio16[i:i + 640])
                    await asyncio.sleep(0.02)

            feeder = asyncio.create_task(feed())
            finals = []
            async def collect():
                async for ev in stt.events():
                    if ev.type == "final" and ev.text:
                        finals.append(ev.text)
                    if (ev.type == "final" and ev.speech_final) or ev.type == "utterance_end":
                        return
            await asyncio.wait_for(collect(), timeout=20)
            feeder.cancel()
            await stt.close()
            print(f"[STT]  transcript -> {' '.join(finals)!r}")
        except Exception as e:
            ok = False
            print(f"[STT]  FAILED: {e!r}")

    print("\nALL GOOD" if ok else "\nSome providers failed - check keys in .env")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
