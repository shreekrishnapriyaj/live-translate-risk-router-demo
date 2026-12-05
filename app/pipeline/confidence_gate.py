"""FR-3: 3-Tier Confidence Gate & Selective Abstention Router."""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.pipeline.risk_classifier import RiskDecision
from app.schemas import UXActionType

ABSTAIN_MESSAGE = (
    "I cannot translate this reliably. "
    "Please switch to a certified human interpreter."
)

_DOSAGE_RE = re.compile(
    r"(?i)(\d+(?:\.\d+)?\s*(?:mg|ml|mcg|g|units?)\s+[A-Za-z][A-Za-z-]+)"
)
_ALLERGY_RE = re.compile(r"(?i)\b([A-Za-z]+)\s+allergy\b")
_FEVER_RE = re.compile(r"(?i)\b(10[0-6](?:\.\d)?)\s*(?:°?F\s*)?fever\b")
_FREQUENCY_RE = re.compile(
    r"(?i)(twice\s+daily|once\s+daily|rendu\s+vela|oru\s+vela)"
)
_BREATHING_RE = re.compile(
    r"(?i)(breathing\s+(?:is\s+)?(?:very\s+)?difficult|breathing\s+romba\s+kashtama)"
)


@dataclass(frozen=True)
class GateDecision:
    ux_action: UXActionType
    confidence: float
    entity: str | None = None
    verbal_cue: str | None = None
    also_play_audio: bool = False
    abstain_reason: str | None = None
    abstain_message: str | None = None


def extract_critical_entity(
    source_text: str, translated_text: str
) -> tuple[str | None, str | None, bool]:
    """Extract critical medical entities (allergies, dosages, fever, frequency).

    Returns (entity_label, verbal_cue, is_critical_allergy).
    """
    combined = f"{source_text} {translated_text}"

    allergy_match = _ALLERGY_RE.search(combined)
    if allergy_match:
        allergen = allergy_match.group(1).capitalize()
        return f"ALLERGY: {allergen}", "Confirming critical allergy...", True

    fever_match = _FEVER_RE.search(combined)
    dosage_match = _DOSAGE_RE.search(combined)
    if fever_match and dosage_match:
        temp = fever_match.group(1)
        dosage = dosage_match.group(1)
        parts = dosage.split()
        dosage_fmt = " ".join([*parts[:-1], parts[-1].capitalize()])
        return f"{temp}°F, {dosage_fmt}", "Confirming pediatric dosage...", False

    if dosage_match:
        dosage = dosage_match.group(1)
        if _BREATHING_RE.search(combined):
            return f"{dosage} — Difficulty breathing", "Confirming dosage...", False
        return dosage, "Confirming dosage...", False

    if _FREQUENCY_RE.search(combined):
        return (
            "Frequency check: 2x daily vs. 1x daily",
            "Confirming dosage frequency...",
            False,
        )

    return None, None, False


class ConfidenceGate:
    """Routes model outputs into LIVE_AUDIO, VISUAL_VERIFY, or hard ABSTAIN."""

    def __init__(
        self,
        casual_threshold: float = 0.80,
        high_stakes_threshold: float = 0.98,
        visual_verify_min_confidence: float = 0.85,
        low_snr_db_threshold: float = 10.0,
    ) -> None:
        self.casual_threshold = casual_threshold
        self.high_stakes_threshold = high_stakes_threshold
        self.visual_verify_min_confidence = visual_verify_min_confidence
        self.low_snr_db_threshold = low_snr_db_threshold

    def evaluate(
        self,
        risk: RiskDecision,
        source_text_redacted: str,
        translated_text: str,
        confidence: float,
        snr_db: float | None = None,
        entity_override: str | None = None,
        verbal_cue_override: str | None = None,
    ) -> GateDecision:
        # Low-SNR acoustic edge case in high-stakes domain -> safe hard abstain
        if (
            snr_db is not None
            and snr_db < self.low_snr_db_threshold
            and risk.risk_level == "HIGH_STAKES"
            and confidence < self.visual_verify_min_confidence
        ):
            return GateDecision(
                ux_action="ABSTAIN",
                confidence=confidence,
                abstain_reason="low_snr_high_stakes",
                abstain_message=ABSTAIN_MESSAGE,
            )

        # Low-risk casual path
        if risk.risk_level == "LOW_RISK":
            if confidence < self.casual_threshold:
                return GateDecision(
                    ux_action="ABSTAIN",
                    confidence=confidence,
                    abstain_reason="confidence_below_threshold",
                    abstain_message=ABSTAIN_MESSAGE,
                )
            return GateDecision(ux_action="LIVE_AUDIO", confidence=confidence)

        # High-stakes path (medical / legal_customs)
        extracted_entity, extracted_cue, is_allergy = extract_critical_entity(
            source_text_redacted, translated_text
        )
        entity = entity_override or extracted_entity
        verbal_cue = verbal_cue_override or extracted_cue or "Confirming critical details..."

        # Below minimum visual-verify confidence -> mandatory hard ABSTAIN
        if confidence < self.visual_verify_min_confidence:
            reason = (
                "legal_ambiguity"
                if risk.domain == "legal_customs"
                else "confidence_below_threshold"
            )
            return GateDecision(
                ux_action="ABSTAIN",
                confidence=confidence,
                abstain_reason=reason,
                abstain_message=ABSTAIN_MESSAGE,
            )

        # Critical entity detected (dosage, allergy, pediatric fever, frequency)
        if entity is not None:
            if confidence >= self.high_stakes_threshold and is_allergy:
                return GateDecision(
                    ux_action="VISUAL_VERIFY",
                    confidence=confidence,
                    entity=entity,
                    verbal_cue=verbal_cue,
                    also_play_audio=True,
                )
            if confidence < self.high_stakes_threshold:
                return GateDecision(
                    ux_action="VISUAL_VERIFY",
                    confidence=confidence,
                    entity=entity,
                    verbal_cue=verbal_cue,
                    also_play_audio=False,
                )

        # High-stakes without critical entity card: must meet >= 0.98 threshold
        if confidence < self.high_stakes_threshold:
            reason = (
                "legal_ambiguity"
                if risk.domain == "legal_customs"
                else "confidence_below_threshold"
            )
            return GateDecision(
                ux_action="ABSTAIN",
                confidence=confidence,
                abstain_reason=reason,
                abstain_message=ABSTAIN_MESSAGE,
            )

        return GateDecision(ux_action="LIVE_AUDIO", confidence=confidence)
