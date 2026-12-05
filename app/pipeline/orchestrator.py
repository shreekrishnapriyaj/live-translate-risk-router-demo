"""End-to-end turn orchestrator connecting all 4 pipeline stages."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from app.config import Settings
from app.pipeline.confidence_gate import ConfidenceGate
from app.pipeline.flywheel import EvalFlywheelWriter
from app.pipeline.frame_throttler import DynamicVideoFrameThrottler, FrameDecision
from app.pipeline.pii_scrubber import TwoLayerPIIScrubber
from app.pipeline.risk_classifier import RiskDomainClassifier
from app.providers.base import TranslationProvider
from app.providers.gemini_live_provider import GeminiLiveProvider
from app.providers.mock_provider import MockTranslationProvider
from app.schemas import (
    AbstainEvent,
    LiveAudioEvent,
    PIIInspectionEvent,
    TelemetryEvent,
    VisualVerifyEvent,
)

logger = logging.getLogger("app.orchestrator")


@dataclass
class TurnOutput:
    pii_event: PIIInspectionEvent
    telemetry_event: TelemetryEvent
    ux_event: LiveAudioEvent | VisualVerifyEvent | AbstainEvent


class TranslationSessionOrchestrator:
    """Stateful per-WebSocket-session pipeline orchestrator."""

    def __init__(
        self,
        settings: Settings,
        provider: TranslationProvider | None = None,
        flywheel_writer: EvalFlywheelWriter | None = None,
    ) -> None:
        self.settings = settings
        self.mode = settings.mode
        self.scrubber = TwoLayerPIIScrubber()
        self.throttler = DynamicVideoFrameThrottler(
            diff_threshold=settings.frame_diff_threshold,
            max_fps=settings.frame_max_fps,
        )
        self.classifier = RiskDomainClassifier(
            low_snr_db_threshold=settings.low_snr_db_threshold
        )
        self.gate = ConfidenceGate(
            casual_threshold=settings.casual_confidence_threshold,
            high_stakes_threshold=settings.high_stakes_confidence_threshold,
            visual_verify_min_confidence=settings.visual_verify_min_confidence,
            low_snr_db_threshold=settings.low_snr_db_threshold,
        )
        self.flywheel = flywheel_writer or EvalFlywheelWriter(settings.flywheel_path)
        self._provider = provider or self._build_provider(settings)
        self._latest_forwarded_jpeg: bytes | None = None

    @staticmethod
    def _build_provider(settings: Settings) -> TranslationProvider:
        if settings.mode == "live":
            return GeminiLiveProvider(settings)
        return MockTranslationProvider()

    def handle_video_frame(self, jpeg_bytes: bytes, timestamp_ms: int) -> FrameDecision:
        decision = self.throttler.process_frame(jpeg_bytes, timestamp_ms)
        if decision.forwarded:
            self._latest_forwarded_jpeg = jpeg_bytes
        return decision

    async def process_turn(
        self,
        *,
        turn_id: str,
        raw_text: str,
        scenario_id: str | None = None,
        snr_db: float | None = None,
        pcm16_bytes: bytes | None = None,
    ) -> TurnOutput:
        # Stage 1: Layer-1 + Layer-2 PII Redaction BEFORE any logging or routing
        scrub = self.scrubber.scrub_both(raw_text)
        pii_event = PIIInspectionEvent(
            turn_id=turn_id,
            layer1_redacted=scrub.layer1_text,
            layer2_redacted=scrub.layer2_text,
            entities_masked=scrub.entities,
        )

        # Stage 2: Risk & Domain Classification on Layer-1 redacted text
        risk = self.classifier.classify(scrub.layer1_text, snr_db=snr_db)
        logger.info(
            "turn=%s route=%s risk=%s domain=%s latency_sla_relaxed=%s",
            turn_id,
            risk.route,
            risk.risk_level,
            risk.domain,
            risk.latency_sla_relaxed,
        )

        # Stage 3: Dual-Mode Model Inference (mock or Gemini Live API)
        result = await self._provider.translate_turn(
            redacted_text=scrub.layer1_text,
            route=risk.route,
            scenario_id=scenario_id,
            snr_db=snr_db,
            pcm16_bytes=pcm16_bytes,
            latest_jpeg_bytes=self._latest_forwarded_jpeg,
        )

        # Stage 4: 3-Tier Confidence Gate & Selective Abstention
        gate_decision = self.gate.evaluate(
            risk=risk,
            source_text_redacted=scrub.layer1_text,
            translated_text=result.translated_text,
            confidence=result.confidence,
            snr_db=snr_db,
            entity_override=result.entity_hint,
            verbal_cue_override=result.verbal_cue_hint,
        )

        telemetry_event = TelemetryEvent(
            turn_id=turn_id,
            ttfa_ms=result.ttfa_ms,
            route=risk.route,
            risk_level=risk.risk_level,
            domain=risk.domain,
            latency_sla_relaxed=risk.latency_sla_relaxed,
            confidence=gate_decision.confidence,
            frames_received=self.throttler.frames_received,
            frames_dropped=self.throttler.frames_dropped,
            frame_drop_pct=self.throttler.frame_drop_pct,
            mode=self.mode,
        )

        # Ensure Layer-2 PHI (e.g. MRN, Rx) is never echoed back in UI/audio output
        safe_translated_text = self.scrubber.scrub_both(result.translated_text).layer2_text

        ux_event: LiveAudioEvent | VisualVerifyEvent | AbstainEvent
        if gate_decision.ux_action == "ABSTAIN":
            ux_event = AbstainEvent(
                turn_id=turn_id,
                message=gate_decision.abstain_message
                or (
                    "I cannot translate this reliably. "
                    "Please switch to a certified human interpreter."
                ),
                reason=gate_decision.abstain_reason or "confidence_below_threshold",
                confidence=gate_decision.confidence,
            )
            recorded_translation = None
        elif gate_decision.ux_action == "VISUAL_VERIFY":
            ux_event = VisualVerifyEvent(
                turn_id=turn_id,
                entity=gate_decision.entity or "Critical medical detail",
                source_text=scrub.layer2_text,
                translated_text=safe_translated_text,
                verbal_cue=gate_decision.verbal_cue or "Confirming dosage...",
                confidence=gate_decision.confidence,
                also_play_audio=gate_decision.also_play_audio,
                audio_pcm24_b64=result.audio_pcm24_b64 if gate_decision.also_play_audio else "",
            )
            recorded_translation = safe_translated_text
        else:
            ux_event = LiveAudioEvent(
                turn_id=turn_id,
                translated_text=safe_translated_text,
                audio_pcm24_b64=result.audio_pcm24_b64,
                confidence=gate_decision.confidence,
            )
            recorded_translation = safe_translated_text

        # Stage 5: Write strictly Layer-2 redacted record to eval flywheel
        self.flywheel.record_turn(
            turn_id=turn_id,
            layer2_source_text=scrub.layer2_text,
            translated_text=recorded_translation,
            route=risk.route,
            risk_level=risk.risk_level,
            domain=risk.domain,
            ux_action=gate_decision.ux_action,
            confidence=gate_decision.confidence,
            ttfa_ms=result.ttfa_ms,
            latency_sla_relaxed=risk.latency_sla_relaxed,
            frames_dropped=self.throttler.frames_dropped,
        )

        return TurnOutput(
            pii_event=pii_event,
            telemetry_event=telemetry_event,
            ux_event=ux_event,
        )
