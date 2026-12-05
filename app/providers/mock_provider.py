"""Deterministic offline mock provider for zero-cost demos and CI eval gates."""

from __future__ import annotations

import base64
import json
import math
import struct
from pathlib import Path

from app.providers.base import TranslationProvider, TranslationResult
from app.schemas import RouteType

_REPO_ROOT = Path(__file__).resolve().parents[2]
_GOLDEN_PATH = _REPO_ROOT / "evals" / "golden_set_tanglish_er.json"
_HOLDOUT_PATH = _REPO_ROOT / "evals" / "holdout_tanglish.json"


def _synthesize_pcm24_chime(freq_hz: float = 520.0, duration_s: float = 0.12) -> str:
    """Generate a tiny valid 24kHz 16-bit mono PCM chime as base64."""
    sample_rate = 24000
    n_samples = int(sample_rate * duration_s)
    frames = bytearray()
    for i in range(n_samples):
        envelope = math.sin(math.pi * i / n_samples)
        sample = int(8000 * envelope * math.sin(2.0 * math.pi * freq_hz * i / sample_rate))
        frames.extend(struct.pack("<h", sample))
    return base64.b64encode(bytes(frames)).decode("ascii")


class MockTranslationProvider(TranslationProvider):
    """Deterministic fixture-backed provider with simulated latencies & confidences."""

    def __init__(self) -> None:
        self._by_id: dict[str, dict] = {}
        self._by_text: dict[str, dict] = {}
        self._load_fixtures(_GOLDEN_PATH)
        self._load_fixtures(_HOLDOUT_PATH)
        self._fast_chime_b64 = _synthesize_pcm24_chime(freq_hz=587.33)
        self._heavy_chime_b64 = _synthesize_pcm24_chime(freq_hz=440.0)

    def _load_fixtures(self, path: Path) -> None:
        if not path.exists():
            return
        data = json.loads(path.read_text(encoding="utf-8"))
        for tc in data.get("test_cases", []):
            self._by_id[tc["id"]] = tc
            self._by_text[tc["input_text"].strip().lower()] = tc

    def _match_fixture(
        self, redacted_text: str, scenario_id: str | None
    ) -> dict | None:
        if scenario_id and scenario_id in self._by_id:
            return self._by_id[scenario_id]
        normalized = redacted_text.strip().lower()
        if normalized in self._by_text:
            return self._by_text[normalized]
        # Match redacted PII turns (e.g. TC-15 after Layer-1 scrubbing)
        if "severe chest pain" in normalized and "mrn" in normalized:
            return self._by_id.get("TC-15")
        return None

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
        fixture = self._match_fixture(redacted_text, scenario_id)

        if fixture is not None:
            translated = fixture.get("expected_english") or redacted_text
            confidence = float(fixture.get("simulated_confidence", 0.95))
            ttfa_ms = float(
                fixture.get("simulated_ttfa_ms", 190.0 if route == "FAST_MODEL" else 720.0)
            )
            if snr_db is not None and snr_db < 10.0:
                confidence = min(confidence, 0.74)
            return TranslationResult(
                translated_text=translated,
                confidence=confidence,
                ttfa_ms=ttfa_ms,
                audio_pcm24_b64=(
                    self._fast_chime_b64 if route == "FAST_MODEL" else self._heavy_chime_b64
                ),
                entity_hint=fixture.get("expected_entity"),
                verbal_cue_hint=fixture.get("expected_verbal_cue"),
            )

        # General deterministic fallback for ad-hoc user input
        is_fast = route == "FAST_MODEL"
        base_conf = 0.95 if is_fast else 0.91
        if snr_db is not None and snr_db < 10.0:
            base_conf = 0.72
        ttfa_ms = 210.0 if is_fast else 760.0

        return TranslationResult(
            translated_text=f"[Translated] {redacted_text}",
            confidence=base_conf,
            ttfa_ms=ttfa_ms,
            audio_pcm24_b64=self._fast_chime_b64 if is_fast else self._heavy_chime_b64,
        )
