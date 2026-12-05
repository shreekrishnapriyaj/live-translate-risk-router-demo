"""FastAPI backend serving the Live Translate Risk Router WebSocket & demo UI."""

from __future__ import annotations

import base64
import json
import logging
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from app.config import Settings, get_settings
from app.pipeline.orchestrator import TranslationSessionOrchestrator
from app.pipeline.pii_scrubber import install_pii_log_filter
from app.schemas import (
    AudioChunkMessage,
    ErrorEvent,
    SessionConfigMessage,
    TextTurnMessage,
    VideoFrameMessage,
)

install_pii_log_filter()
logger = logging.getLogger("app.main")

REPO_ROOT = Path(__file__).resolve().parents[1]
FRONTEND_DIR = REPO_ROOT / "frontend"
GOLDEN_SET_PATH = REPO_ROOT / "evals" / "golden_set_tanglish_er.json"


def create_app(settings: Settings | None = None) -> FastAPI:
    app_settings = settings or get_settings()
    app = FastAPI(
        title="Live Translate Risk-Based Router & Selective Abstention Demo",
        version="0.1.0",
    )

    @app.get("/health")
    async def health() -> dict[str, object]:
        return {
            "status": "ok",
            "mode": app_settings.mode,
            "frame_diff_threshold": app_settings.frame_diff_threshold,
            "frame_max_fps": app_settings.frame_max_fps,
        }

    @app.get("/api/scenarios")
    async def list_scenarios() -> dict[str, object]:
        if not GOLDEN_SET_PATH.exists():
            return {"test_cases": []}
        data = json.loads(GOLDEN_SET_PATH.read_text(encoding="utf-8"))
        return {"test_cases": data.get("test_cases", [])}

    @app.websocket("/ws/session")
    async def ws_session(websocket: WebSocket) -> None:
        await websocket.accept()
        orchestrator = TranslationSessionOrchestrator(app_settings)
        try:
            while True:
                raw_payload = await websocket.receive_json()
                msg_type = raw_payload.get("type")

                if msg_type == "session_config":
                    cfg = SessionConfigMessage.model_validate(raw_payload)
                    if cfg.frame_diff_threshold is not None:
                        orchestrator.throttler.diff_threshold = cfg.frame_diff_threshold
                    if cfg.mode is not None and cfg.mode != orchestrator.mode:
                        updated = app_settings.model_copy(update={"mode": cfg.mode})
                        try:
                            orchestrator = TranslationSessionOrchestrator(updated)
                        except ValueError as exc:
                            await websocket.send_json(
                                ErrorEvent(detail=str(exc)).model_dump()
                            )
                    continue

                if msg_type == "video_frame":
                    frame_msg = VideoFrameMessage.model_validate(raw_payload)
                    decision = orchestrator.handle_video_frame(
                        base64.b64decode(frame_msg.jpeg_b64),
                        frame_msg.timestamp_ms,
                    )
                    await websocket.send_json(
                        {
                            "type": "FRAME_STATUS",
                            "turn_id": frame_msg.turn_id,
                            "forwarded": decision.forwarded,
                            "reason": decision.reason,
                            "pixel_diff": decision.pixel_diff,
                            "frames_received": decision.frames_received,
                            "frames_dropped": decision.frames_dropped,
                            "frame_drop_pct": decision.frame_drop_pct,
                        }
                    )
                    continue

                if msg_type == "text_turn":
                    turn_msg = TextTurnMessage.model_validate(raw_payload)
                    out = await orchestrator.process_turn(
                        turn_id=turn_msg.turn_id,
                        raw_text=turn_msg.text,
                        scenario_id=turn_msg.scenario_id,
                        snr_db=turn_msg.snr_db,
                    )
                    await websocket.send_json(out.pii_event.model_dump())
                    await websocket.send_json(out.telemetry_event.model_dump())
                    await websocket.send_json(out.ux_event.model_dump())
                    continue

                if msg_type == "audio_chunk":
                    audio_msg = AudioChunkMessage.model_validate(raw_payload)
                    pcm_bytes = base64.b64decode(audio_msg.pcm16_b64)
                    text_input = audio_msg.transcript_hint or "Live audio turn"
                    out = await orchestrator.process_turn(
                        turn_id=audio_msg.turn_id,
                        raw_text=text_input,
                        snr_db=audio_msg.snr_db,
                        pcm16_bytes=pcm_bytes,
                    )
                    await websocket.send_json(out.pii_event.model_dump())
                    await websocket.send_json(out.telemetry_event.model_dump())
                    await websocket.send_json(out.ux_event.model_dump())
                    continue

                await websocket.send_json(
                    ErrorEvent(detail=f"Unknown message type: {msg_type}").model_dump()
                )
        except WebSocketDisconnect:
            logger.info("WebSocket session closed")
        except ValidationError as exc:
            await websocket.send_json(ErrorEvent(detail=str(exc)).model_dump())

    if FRONTEND_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")

        @app.get("/")
        async def serve_index() -> FileResponse:
            return FileResponse(FRONTEND_DIR / "index.html")

    return app


app = create_app()
