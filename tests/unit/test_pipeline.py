"""Unit tests for deterministic pipeline modules and FastAPI WebSocket protocol."""

from __future__ import annotations

import base64
import io

from fastapi.testclient import TestClient
from PIL import Image

from app.config import Settings
from app.main import create_app
from app.pipeline.confidence_gate import ConfidenceGate
from app.pipeline.frame_throttler import DynamicVideoFrameThrottler
from app.pipeline.pii_scrubber import TwoLayerPIIScrubber
from app.pipeline.risk_classifier import RiskDomainClassifier


def _make_jpeg(rgb: tuple[int, int, int]) -> bytes:
    img = Image.new("RGB", (64, 64), color=rgb)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return buf.getvalue()


def test_frame_throttler_drops_static_and_enforces_1fps() -> None:
    throttler = DynamicVideoFrameThrottler(diff_threshold=0.05, max_fps=1.0)
    frame_a = _make_jpeg((120, 120, 120))
    frame_b = _make_jpeg((240, 20, 20))

    d0 = throttler.process_frame(frame_a, timestamp_ms=0)
    assert d0.forwarded is True
    assert d0.reason == "initial_frame"

    # Within 1000ms -> dropped by 1 FPS cap even with scene change
    d1 = throttler.process_frame(frame_b, timestamp_ms=500)
    assert d1.forwarded is False
    assert d1.reason == "fps_cap"

    # After 1000ms with identical frame -> dropped by pixel diff
    d2 = throttler.process_frame(frame_a, timestamp_ms=1200)
    assert d2.forwarded is False
    assert d2.reason == "static_frame"

    # After 1000ms with real scene change -> forwarded
    d3 = throttler.process_frame(frame_b, timestamp_ms=2200)
    assert d3.forwarded is True
    assert d3.reason == "scene_change"
    assert d3.pixel_diff >= 0.05


def test_two_layer_pii_scrubber() -> None:
    scrubber = TwoLayerPIIScrubber()
    raw = (
        "My name is Rajesh Kumar, email rajesh@example.com, phone 98401-55210, "
        "MRN #448921, Rx #99812. I have severe chest pain."
    )
    res = scrubber.scrub_both(raw)
    assert "Rajesh Kumar" not in res.layer1_text
    assert "rajesh@example.com" not in res.layer1_text
    assert "98401-55210" not in res.layer1_text
    assert "[PERSON_1]" in res.layer1_text
    assert "[EMAIL_1]" in res.layer1_text
    assert "[PHONE_1]" in res.layer1_text
    # Layer 2 strips MRN & Rx
    assert "448921" not in res.layer2_text
    assert "99812" not in res.layer2_text
    assert "[PHI_MRN_1]" in res.layer2_text
    assert "[PHI_RX_1]" in res.layer2_text


def test_risk_classifier_routes_casual_vs_high_stakes() -> None:
    clf = RiskDomainClassifier()
    casual = clf.classify("Enaku oru filter coffee venum, sugar kammi-ya podunga.")
    assert casual.risk_level == "LOW_RISK"
    assert casual.route == "FAST_MODEL"
    assert casual.latency_sla_relaxed is False

    er = clf.classify("Doctor, 500mg Amoxicillin saptaanga, breathing kashtama iruku.")
    assert er.risk_level == "HIGH_STAKES"
    assert er.route == "HEAVY_MODEL"
    assert er.latency_sla_relaxed is True

    low_snr = clf.classify("Hello there", snr_db=5.0)
    assert low_snr.risk_level == "HIGH_STAKES"
    assert low_snr.route == "HEAVY_MODEL"


def test_confidence_gate_three_tiers() -> None:
    clf = RiskDomainClassifier()
    gate = ConfidenceGate()

    # Tier 1: Casual high confidence -> LIVE_AUDIO
    r1 = clf.classify("Indha bus T. Nagar poguma?")
    g1 = gate.evaluate(r1, "Indha bus T. Nagar poguma?", "Does this bus go to T. Nagar?", 0.96)
    assert g1.ux_action == "LIVE_AUDIO"

    # Tier 2: High-stakes dosage -> VISUAL_VERIFY
    r2 = clf.classify("Doctor, 500mg Amoxicillin saptaanga, breathing difficult")
    g2 = gate.evaluate(
        r2,
        "Doctor, 500mg Amoxicillin saptaanga, breathing difficult",
        "Doctor, they took 500mg Amoxicillin, breathing is very difficult.",
        0.95,
    )
    assert g2.ux_action == "VISUAL_VERIFY"
    assert g2.entity is not None and "500mg Amoxicillin" in g2.entity

    # Tier 3: High-stakes low confidence -> ABSTAIN
    r3 = clf.classify("Customs officer, this bag is not mine")
    g3 = gate.evaluate(r3, "Customs officer, this bag is not mine", "Customs officer...", 0.78)
    assert g3.ux_action == "ABSTAIN"
    assert "certified human interpreter" in (g3.abstain_message or "")


def test_fastapi_health_scenarios_and_websocket(tmp_path) -> None:
    settings = Settings(mode="mock", flywheel_path=tmp_path / "flywheel.jsonl")
    client = TestClient(create_app(settings))

    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["mode"] == "mock"

    scenarios = client.get("/api/scenarios")
    assert scenarios.status_code == 200
    assert len(scenarios.json()["test_cases"]) == 15

    with client.websocket_connect("/ws/session") as ws:
        jpeg_b64 = base64.b64encode(_make_jpeg((100, 100, 100))).decode("ascii")
        ws.send_json(
            {"type": "video_frame", "turn_id": "v1", "jpeg_b64": jpeg_b64, "timestamp_ms": 0}
        )
        frame_resp = ws.receive_json()
        assert frame_resp["type"] == "FRAME_STATUS"
        assert frame_resp["forwarded"] is True

        ws.send_json(
            {
                "type": "text_turn",
                "turn_id": "t1",
                "scenario_id": "TC-06",
                "text": (
                    "Doctor, avanga morning 500mg Amoxicillin saptaanga, "
                    "ippo breathing romba kashtama iruku."
                ),
            }
        )
        pii = ws.receive_json()
        tel = ws.receive_json()
        ux = ws.receive_json()

        assert pii["type"] == "PII_INSPECTION"
        assert tel["type"] == "TELEMETRY"
        assert tel["route"] == "HEAVY_MODEL"
        assert tel["latency_sla_relaxed"] is True
        assert ux["type"] == "VISUAL_VERIFY"
        assert "500mg Amoxicillin" in ux["entity"]
