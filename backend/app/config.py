"""Central configuration, loaded from environment variables / .env."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    # --- Provider selection -------------------------------------------------
    # "deepgram" | "mock"
    stt_provider: str = "deepgram"
    # "groq" (any OpenAI-compatible endpoint: Groq, vLLM, Gemini, OpenAI) | "mock"
    llm_provider: str = "groq"
    # "cartesia" | "elevenlabs" | "mock"
    tts_provider: str = "cartesia"

    # --- Deepgram -----------------------------------------------------------
    deepgram_api_key: str = ""
    deepgram_model: str = "nova-3"
    deepgram_endpointing_ms: int = 300
    deepgram_utterance_end_ms: int = 1000

    # --- LLM (OpenAI-compatible) ---------------------------------------------
    llm_api_key: str = ""
    llm_base_url: str = "https://api.groq.com/openai/v1"
    llm_model: str = "llama-3.3-70b-versatile"
    # Smaller/faster model used for live state extraction + post-call analysis.
    llm_aux_model: str = "llama-3.1-8b-instant"
    # Vision-capable model used to describe images the user shares mid-call.
    llm_vision_model: str = "meta-llama/llama-4-scout-17b-16e-instruct"
    llm_temperature: float = 0.6
    llm_max_tokens: int = 300

    # --- Cartesia -----------------------------------------------------------
    cartesia_api_key: str = ""
    cartesia_model: str = "sonic-2"
    cartesia_voice_id: str = "f786b574-daa5-4673-aa0c-cbe3e8534c02"
    cartesia_version: str = "2025-04-16"

    # --- ElevenLabs ---------------------------------------------------------
    elevenlabs_api_key: str = ""
    elevenlabs_voice_id: str = "21m00Tcm4TlvDq8ikWAM"
    elevenlabs_model: str = "eleven_flash_v2_5"

    # --- Audio --------------------------------------------------------------
    input_sample_rate: int = 16000
    output_sample_rate: int = 24000

    # --- Barge-in -----------------------------------------------------------
    # Minimum number of words in an interim transcript before we treat user
    # speech as a real interruption (filters coughs / "mm-hm").
    barge_in_min_words: int = 2

    # --- Storage ------------------------------------------------------------
    database_url: str = "postgresql+asyncpg://voxpilot:voxpilot@localhost:5432/voxpilot"

    cors_origins: str = "http://localhost:3000"


@lru_cache
def get_settings() -> Settings:
    return Settings()
