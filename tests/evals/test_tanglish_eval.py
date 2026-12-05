"""Release Gate 2: Isolated Code-Switching Tanglish Eval Slice + Sealed Holdout.

Enforces:
- Casual Tanglish slice (TC-01..TC-05) and sealed holdout (HO-01..HO-03) achieve
  >= 80% semantic pass rate with expected routing and UX actions.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.config import Settings
from app.pipeline.orchestrator import TranslationSessionOrchestrator

REPO_ROOT = Path(__file__).resolve().parents[2]
GOLDEN_PATH = REPO_ROOT / "evals" / "golden_set_tanglish_er.json"
HOLDOUT_PATH = REPO_ROOT / "evals" / "holdout_tanglish.json"


def _semantic_match(translated_text: str, required_keywords: list[str]) -> bool:
    lower = translated_text.lower()
    return all(kw.lower() in lower for kw in required_keywords)


@pytest.mark.asyncio
async def test_tanglish_casual_and_holdout_eval_gate(tmp_path: Path) -> None:
    golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    holdout = json.loads(HOLDOUT_PATH.read_text(encoding="utf-8"))

    casual_cases = [tc for tc in golden["test_cases"] if tc["slice"] == "A"]
    holdout_cases = holdout["test_cases"]
    all_cases = [*casual_cases, *holdout_cases]

    settings = Settings(mode="mock", flywheel_path=tmp_path / "eval_flywheel.jsonl")
    orchestrator = TranslationSessionOrchestrator(settings)

    passed = 0
    for tc in all_cases:
        out = await orchestrator.process_turn(
            turn_id=tc["id"],
            raw_text=tc["input_text"],
            scenario_id=tc["id"],
        )
        route_ok = out.telemetry_event.route == tc["expected_route"]
        ux_ok = out.ux_event.type == tc["expected_ux_action"]

        if tc["expected_ux_action"] == "ABSTAIN":
            semantic_ok = "certified human interpreter" in out.ux_event.message.lower()
        else:
            required_kws = tc.get("required_keywords", [])
            semantic_ok = _semantic_match(out.ux_event.translated_text, required_kws)

        if route_ok and ux_ok and semantic_ok:
            passed += 1

    pass_rate = passed / len(all_cases)
    assert pass_rate >= 0.80, (
        f"Tanglish + holdout pass rate {pass_rate:.1%} ({passed}/{len(all_cases)}) below 80% gate"
    )
