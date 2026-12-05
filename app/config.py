"""Application configuration loaded from environment variables (.env)."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    mode: Literal["mock", "live"] = "mock"
    gemini_api_key: str = ""
    gemini_fast_model: str = "gemini-2.0-flash-live-001"
    gemini_heavy_model: str = "gemini-2.5-flash-preview-native-audio-dialog"

    frame_diff_threshold: float = 0.05
    frame_max_fps: float = 1.0

    casual_confidence_threshold: float = 0.80
    high_stakes_confidence_threshold: float = 0.98
    visual_verify_min_confidence: float = 0.85
    low_snr_db_threshold: float = 10.0

    flywheel_path: Path = Path("data/eval_flywheel.jsonl")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
