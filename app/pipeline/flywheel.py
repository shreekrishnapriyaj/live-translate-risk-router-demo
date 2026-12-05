"""Layer-2 Redacted Eval Flywheel Writer (data/eval_flywheel.jsonl)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from app.pipeline.pii_scrubber import TwoLayerPIIScrubber
from app.schemas import DomainType, RiskLevel, RouteType, UXActionType


class EvalFlywheelWriter:
    """Writes strictly Layer-2 redacted records to an isolated JSONL dataset."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._scrubber = TwoLayerPIIScrubber()

    def record_turn(
        self,
        *,
        turn_id: str,
        layer2_source_text: str,
        translated_text: str | None,
        route: RouteType,
        risk_level: RiskLevel,
        domain: DomainType,
        ux_action: UXActionType,
        confidence: float,
        ttfa_ms: float,
        latency_sla_relaxed: bool,
        frames_dropped: int = 0,
    ) -> dict[str, object]:
        # Defense-in-depth: re-scrub both source and translated text before disk write
        safe_source = self._scrubber.scrub_both(layer2_source_text).layer2_text
        safe_translated = (
            self._scrubber.scrub_both(translated_text).layer2_text
            if translated_text is not None
            else None
        )

        entry: dict[str, object] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "turn_id": turn_id,
            "source_text_redacted": safe_source,
            "translated_text_redacted": safe_translated,
            "route": route,
            "risk_level": risk_level,
            "domain": domain,
            "ux_action": ux_action,
            "confidence": round(confidence, 4),
            "ttfa_ms": round(ttfa_ms, 2),
            "latency_sla_relaxed": latency_sla_relaxed,
            "frames_dropped": frames_dropped,
        }

        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry
