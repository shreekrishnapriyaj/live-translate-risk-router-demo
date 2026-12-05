"""Pydantic schemas for WebSocket messages and internal pipeline artifacts."""

from typing import Literal

from pydantic import BaseModel, Field

RouteType = Literal["FAST_MODEL", "HEAVY_MODEL"]
RiskLevel = Literal["LOW_RISK", "HIGH_STAKES"]
DomainType = Literal["casual", "medical", "legal_customs"]
UXActionType = Literal["LIVE_AUDIO", "VISUAL_VERIFY", "ABSTAIN"]


# --- Inbound (Client -> Server) ---


class AudioChunkMessage(BaseModel):
    type: Literal["audio_chunk"] = "audio_chunk"
    turn_id: str
    pcm16_b64: str
    sample_rate: int = 16000
    snr_db: float | None = None
    transcript_hint: str | None = None


class VideoFrameMessage(BaseModel):
    type: Literal["video_frame"] = "video_frame"
    turn_id: str
    jpeg_b64: str
    timestamp_ms: int


class TextTurnMessage(BaseModel):
    type: Literal["text_turn"] = "text_turn"
    turn_id: str
    text: str
    scenario_id: str | None = None
    snr_db: float | None = None


class SessionConfigMessage(BaseModel):
    type: Literal["session_config"] = "session_config"
    mode: Literal["mock", "live"] | None = None
    frame_diff_threshold: float | None = Field(default=None, ge=0.0, le=1.0)


# --- Outbound (Server -> Client) ---


class MaskedEntity(BaseModel):
    layer: Literal[1, 2]
    type: str
    token: str


class TelemetryEvent(BaseModel):
    type: Literal["TELEMETRY"] = "TELEMETRY"
    turn_id: str
    ttfa_ms: float
    route: RouteType
    risk_level: RiskLevel
    domain: DomainType
    latency_sla_relaxed: bool
    confidence: float
    frames_received: int = 0
    frames_dropped: int = 0
    frame_drop_pct: float = 0.0
    mode: Literal["mock", "live"] = "mock"


class PIIInspectionEvent(BaseModel):
    type: Literal["PII_INSPECTION"] = "PII_INSPECTION"
    turn_id: str
    layer1_redacted: str
    layer2_redacted: str
    entities_masked: list[MaskedEntity] = Field(default_factory=list)


class LiveAudioEvent(BaseModel):
    type: Literal["LIVE_AUDIO"] = "LIVE_AUDIO"
    turn_id: str
    translated_text: str
    audio_pcm24_b64: str = ""
    confidence: float


class VisualVerifyEvent(BaseModel):
    type: Literal["VISUAL_VERIFY"] = "VISUAL_VERIFY"
    turn_id: str
    entity: str
    source_text: str
    translated_text: str
    verbal_cue: str
    confidence: float
    also_play_audio: bool = False
    audio_pcm24_b64: str = ""


class AbstainEvent(BaseModel):
    type: Literal["ABSTAIN"] = "ABSTAIN"
    turn_id: str
    message: str = (
        "I cannot translate this reliably. "
        "Please switch to a certified human interpreter."
    )
    reason: str
    confidence: float


class ErrorEvent(BaseModel):
    type: Literal["ERROR"] = "ERROR"
    turn_id: str = ""
    detail: str
