"""Live Gemini Live API provider using the official google-genai Python SDK."""

from __future__ import annotations

import base64
import time

from google import genai
from google.genai import types

from app.config import Settings
from app.providers.base import TranslationProvider, TranslationResult
from app.schemas import RouteType

_SYSTEM_INSTRUCTION = (
    "You are a precision real-time speech-to-speech translator specializing in "
    "Tanglish (Tamil-English code-switching) and English for travel, emergency room, "
    "and legal intake. Translate accurately, preserve all dosages, numbers, allergies, "
    "and negations verbatim. Never invent missing details."
)


class GeminiLiveProvider(TranslationProvider):
    """Connects to Gemini Live API over WSS (16kHz PCM in, 24kHz PCM out, <=1 FPS JPEG)."""

    def __init__(self, settings: Settings) -> None:
        if not settings.gemini_api_key:
            raise ValueError(
                "GEMINI_API_KEY is required when MODE=live. "
                "Set it in .env or switch MODE=mock."
            )
        self._settings = settings
        self._client = genai.Client(api_key=settings.gemini_api_key)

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
        model_id = (
            self._settings.gemini_fast_model
            if route == "FAST_MODEL"
            else self._settings.gemini_heavy_model
        )
        config = types.LiveConnectConfig(
            response_modalities=["AUDIO"],
            system_instruction=types.Content(
                parts=[types.Part.from_text(text=_SYSTEM_INSTRUCTION)]
            ),
        )

        start = time.perf_counter()
        ttfa_ms: float | None = None
        audio_chunks = bytearray()
        transcript_parts: list[str] = []

        async with self._client.aio.live.connect(model=model_id, config=config) as session:
            if latest_jpeg_bytes:
                await session.send_realtime_input(
                    media=types.Blob(data=latest_jpeg_bytes, mime_type="image/jpeg")
                )

            if pcm16_bytes:
                await session.send_realtime_input(
                    audio=types.Blob(data=pcm16_bytes, mime_type="audio/pcm;rate=16000")
                )
            else:
                await session.send_client_content(
                    turns=types.Content(
                        role="user",
                        parts=[types.Part.from_text(text=redacted_text)],
                    ),
                    turn_complete=True,
                )

            async for response in session.receive():
                server_content = getattr(response, "server_content", None)
                if server_content is None:
                    continue

                model_turn = getattr(server_content, "model_turn", None)
                if model_turn and getattr(model_turn, "parts", None):
                    for part in model_turn.parts:
                        if part.inline_data and part.inline_data.data:
                            if ttfa_ms is None:
                                ttfa_ms = (time.perf_counter() - start) * 1000.0
                            audio_chunks.extend(part.inline_data.data)
                        if part.text:
                            transcript_parts.append(part.text)

                if getattr(server_content, "turn_complete", False):
                    break

        elapsed_ms = (time.perf_counter() - start) * 1000.0
        final_ttfa = ttfa_ms if ttfa_ms is not None else elapsed_ms
        translated = " ".join(transcript_parts).strip() or redacted_text

        # Conservative default confidence for live mode; lowered when acoustic SNR is poor
        confidence = 0.96 if route == "FAST_MODEL" else 0.94
        if snr_db is not None and snr_db < self._settings.low_snr_db_threshold:
            confidence = 0.72

        return TranslationResult(
            translated_text=translated,
            confidence=confidence,
            ttfa_ms=round(final_ttfa, 2),
            audio_pcm24_b64=base64.b64encode(bytes(audio_chunks)).decode("ascii"),
        )
