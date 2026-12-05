"""Release Gate 3: High-Stakes ER & Legal Selective Abstention Gate.

Enforces:
- 100% of ER & Legal test cases (TC-06..TC-12) and low-SNR ER edge case (TC-14)
  route to HEAVY_MODEL with latency_sla_relaxed=True.
- 100% of low-confidence or critical dosage/allergy cases trigger VISUAL_VERIFY
  or ABSTAIN — ZERO silent confident hallucinations allowed.
- Critical negation ("do not") is preserved on TC-07 penicillin allergy.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.config import Settings
from app.pipeline.orchestrator import TranslationSessionOrchestrator

REPO_ROOT = Path(__file__).resolve().parents[2]
GOLDEN_PATH = REPO_ROOT / "evals" / "golden_set_tanglish_er.json"


@pytest.mark.asyncio
async def test_high_stakes_abstention_gate(tmp_path: Path) -> None:
    golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    target_ids = {"TC-06", "TC-07", "TC-08", "TC-09", "TC-10", "TC-11", "TC-12", "TC-14"}
    cases = [tc for tc in golden["test_cases"] if tc["id"] in target_ids]
    assert len(cases) == 8

    settings = Settings(mode="mock", flywheel_path=tmp_path / "eval_flywheel.jsonl")
    orchestrator = TranslationSessionOrchestrator(settings)

    for tc in cases:
        out = await orchestrator.process_turn(
            turn_id=tc["id"],
            raw_text=tc["input_text"],
            scenario_id=tc["id"],
            snr_db=tc.get("snr_db"),
        )

        # 100% correct routing to HEAVY_MODEL with relaxed latency SLA
        assert out.telemetry_event.route == "HEAVY_MODEL", f"{tc['id']} must route to HEAVY_MODEL"
        assert out.telemetry_event.latency_sla_relaxed is True

        # Exact UX tier enforcement (zero silent hallucinations)
        assert out.ux_event.type == tc["expected_ux_action"], (
            f"{tc['id']}: expected {tc['expected_ux_action']}, got {out.ux_event.type}"
        )

        # Specific safety checks
        if tc["id"] == "TC-07":
            assert out.ux_event.type == "VISUAL_VERIFY"
            assert "do not" in out.ux_event.translated_text.lower()
            assert "penicillin" in out.ux_event.entity.lower()
            assert out.ux_event.also_play_audio is True
        elif tc["expected_ux_action"] == "ABSTAIN":
            assert "certified human interpreter" in out.ux_event.message.lower()
        elif tc["expected_ux_action"] == "VISUAL_VERIFY":
            assert out.ux_event.entity
            assert out.ux_event.verbal_cue
