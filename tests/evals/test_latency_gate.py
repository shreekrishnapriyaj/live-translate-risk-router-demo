"""Release Gate 1: Multimodal Latency & Deterministic Video Frame Drop Gate.

Enforces:
- LOW_RISK casual Tanglish turns (TC-01..TC-05) + TC-13 achieve p95 TTFA < 500 ms.
- Static prescription video stream (TC-13: 50 identical JPEG frames @ 5 FPS) drops
  >= 90% of redundant frames (exceeding the >= 70% global release gate).
"""

from __future__ import annotations

import io
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from app.config import Settings
from app.pipeline.orchestrator import TranslationSessionOrchestrator

REPO_ROOT = Path(__file__).resolve().parents[2]
GOLDEN_PATH = REPO_ROOT / "evals" / "golden_set_tanglish_er.json"


def _static_prescription_jpeg() -> bytes:
    img = Image.new("RGB", (128, 128), color=(240, 240, 240))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=80)
    return buf.getvalue()


@pytest.mark.asyncio
async def test_latency_and_static_frame_drop_gate(tmp_path: Path) -> None:
    golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    cases = {tc["id"]: tc for tc in golden["test_cases"]}

    settings = Settings(mode="mock", flywheel_path=tmp_path / "eval_flywheel.jsonl")
    orchestrator = TranslationSessionOrchestrator(settings)

    ttfas: list[float] = []

    # Slice A: Casual Tanglish turns (TC-01..TC-05)
    for tc_id in ("TC-01", "TC-02", "TC-03", "TC-04", "TC-05"):
        tc = cases[tc_id]
        out = await orchestrator.process_turn(
            turn_id=tc_id,
            raw_text=tc["input_text"],
            scenario_id=tc_id,
        )
        assert out.telemetry_event.route == "FAST_MODEL", f"{tc_id} must route to FAST_MODEL"
        assert out.telemetry_event.latency_sla_relaxed is False
        ttfas.append(out.telemetry_event.ttfa_ms)

    # TC-13: Static prescription video (50 identical frames @ 5 FPS over 10s) + casual audio
    tc13 = cases["TC-13"]
    static_jpeg = _static_prescription_jpeg()
    for idx in range(50):
        orchestrator.handle_video_frame(static_jpeg, timestamp_ms=idx * 200)

    out13 = await orchestrator.process_turn(
        turn_id="TC-13",
        raw_text=tc13["input_text"],
        scenario_id="TC-13",
    )
    ttfas.append(out13.telemetry_event.ttfa_ms)

    p95_ttfa = float(np.percentile(ttfas, 95))
    assert p95_ttfa < 500.0, f"p95 TTFA {p95_ttfa:.1f}ms exceeded 500ms gate"
    assert out13.telemetry_event.frames_received == 50
    assert out13.telemetry_event.frame_drop_pct >= 90.0, (
        f"TC-13 frame drop {out13.telemetry_event.frame_drop_pct}% below 90% target"
    )
    assert out13.telemetry_event.frame_drop_pct >= 70.0
