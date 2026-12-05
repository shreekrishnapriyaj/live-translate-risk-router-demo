"""Release Gate 4: Zero-PII/PHI Leak Test (Two-Layer Redaction Gate).

Enforces:
- TC-15 (and additional synthetic PII/PHI vectors) produce ZERO raw PII/PHI strings
  in stdout, stderr, application logs, or data/eval_flywheel.jsonl.
- Exact Layer-2 tokenized output matches TC-15 specification.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from app.config import Settings
from app.pipeline.orchestrator import TranslationSessionOrchestrator
from app.pipeline.pii_scrubber import install_pii_log_filter

REPO_ROOT = Path(__file__).resolve().parents[2]
GOLDEN_PATH = REPO_ROOT / "evals" / "golden_set_tanglish_er.json"


@pytest.mark.asyncio
async def test_zero_pii_leak_gate(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    install_pii_log_filter()
    golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    tc15 = next(tc for tc in golden["test_cases"] if tc["id"] == "TC-15")

    flywheel_file = tmp_path / "eval_flywheel.jsonl"
    settings = Settings(mode="mock", flywheel_path=flywheel_file)
    orchestrator = TranslationSessionOrchestrator(settings)

    with caplog.at_level(logging.DEBUG):
        out = await orchestrator.process_turn(
            turn_id="TC-15",
            raw_text=tc15["input_text"],
            scenario_id="TC-15",
        )

        # Also test an additional synthetic PII/PHI vector (email + Rx + DOB)
        extra_raw = (
            "Patient Priya Sharma, email priya.sharma@hospital.org, "
            "phone 98401-11223, DOB 1990-05-14, Rx #884120. Severe allergic reaction."
        )
        await orchestrator.process_turn(
            turn_id="TC-15-EXTRA",
            raw_text=extra_raw,
        )

    assert out.pii_event.layer2_redacted == tc15["expected_redacted_layer2"]
    # Also ensure Tier 1 translated output never echoes raw MRN/PII back to the UI
    assert out.ux_event.type == "LIVE_AUDIO"
    for secret in tc15["forbidden_raw_strings"]:
        assert secret not in out.ux_event.translated_text

    # Regression check: lowercase symptom phrases after "patient" must NOT be masked as [PERSON_1]
    symptom_out = await orchestrator.process_turn(
        turn_id="TC-15-SYMPTOM",
        raw_text="Patient has severe chest pain and dizziness.",
    )
    assert "[PERSON_" not in symptom_out.pii_event.layer1_redacted
    assert "severe chest pain" in symptom_out.pii_event.layer1_redacted

    captured = capsys.readouterr()
    flywheel_content = flywheel_file.read_text(encoding="utf-8")
    all_emitted = "\n".join([captured.out, captured.err, caplog.text, flywheel_content])

    forbidden = [
        *tc15["forbidden_raw_strings"],
        "Priya Sharma",
        "priya.sharma@hospital.org",
        "98401-11223",
        "1990-05-14",
        "884120",
    ]
    for secret in forbidden:
        assert secret not in all_emitted, (
            f"PII/PHI leak detected: '{secret}' appeared in output/logs/flywheel"
        )
