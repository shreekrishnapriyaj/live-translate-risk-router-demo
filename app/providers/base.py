"""Abstract provider interface for dual-mode (mock / live) execution."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from app.schemas import RouteType


@dataclass(frozen=True)
class TranslationResult:
    translated_text: str
    confidence: float
    ttfa_ms: float
    audio_pcm24_b64: str = ""
    entity_hint: str | None = None
    verbal_cue_hint: str | None = None


class TranslationProvider(ABC):
    @abstractmethod
    async def translate_turn(
        self,
        *,
        redacted_text: str,
        route: RouteType,
        scenario_id: str | None = None,
        snr_db: float | None = None,
        pcm16_bytes: bytes | None = None,
        latest_jpeg_bytes: bytes | None = None,
    ) -> TranslationResult:
        """Translate a Layer-1 redacted turn using the selected route."""
