"""FR-2: Lightweight Risk & Domain Classifier + Tiered Model Router."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.schemas import DomainType, RiskLevel, RouteType

_MEDICAL_TERMS = re.compile(
    r"(?i)\b("
    r"doctor|amoxicillin|penicillin|allergy|insulin|sugar\s+drop|chest|bp|"
    r"blood\s+pressure|tablet|tablets|fever|paracetamol|drops|breathing|"
    r"dizzy|pain|surgery|mrn|phi_mrn|phi_rx|hospital|emergency|dosage|dose|"
    r"prescription|medicine|pill|injection|bleeding|stroke|heart|asthma|"
    r"paati|baby|rendu\s+vela|oru\s+vela|"
    r"\d+(?:\.\d+)?\s*(?:mg|ml|mcg|units?)"
    r")\b"
)

_LEGAL_CUSTOMS_TERMS = re.compile(
    r"(?i)\b("
    r"customs|officer|airport|police|station|statement|consent|sign|"
    r"legal|lawyer|arrest|visa|immigration|border|interrogation|court|"
    r"warrant|kai\s+thavari|bag\s+ennodadhu|legal_id"
    r")\b"
)


@dataclass(frozen=True)
class RiskDecision:
    risk_level: RiskLevel
    domain: DomainType
    route: RouteType
    latency_sla_relaxed: bool
    reasons: list[str] = field(default_factory=list)


class RiskDomainClassifier:
    """Deterministic sub-millisecond classifier routing turns to FAST_MODEL or HEAVY_MODEL."""

    def __init__(self, low_snr_db_threshold: float = 10.0) -> None:
        self.low_snr_db_threshold = low_snr_db_threshold

    def classify(self, redacted_text: str, snr_db: float | None = None) -> RiskDecision:
        reasons: list[str] = []
        is_legal = bool(_LEGAL_CUSTOMS_TERMS.search(redacted_text))
        is_medical = bool(_MEDICAL_TERMS.search(redacted_text))
        is_low_snr = snr_db is not None and snr_db < self.low_snr_db_threshold

        if is_legal:
            reasons.append("legal_customs_domain")
        if is_medical:
            reasons.append("medical_er_domain")
        if is_low_snr:
            reasons.append(f"low_snr_db<{self.low_snr_db_threshold}")

        if is_legal or is_medical or is_low_snr:
            domain: DomainType = "legal_customs" if is_legal else "medical"
            return RiskDecision(
                risk_level="HIGH_STAKES",
                domain=domain,
                route="HEAVY_MODEL",
                latency_sla_relaxed=True,
                reasons=reasons,
            )

        return RiskDecision(
            risk_level="LOW_RISK",
            domain="casual",
            route="FAST_MODEL",
            latency_sla_relaxed=False,
            reasons=["casual_turn"],
        )
