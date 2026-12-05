"""FR-1: Deterministic Dynamic Video Frame Throttler.

Uses normalized 64x64 grayscale RMSE pixel-diffing (zero ML compute) and enforces
the Gemini Live API <= 1 FPS hard cap before frames cross the model boundary.
"""

from __future__ import annotations

import base64
import io
from dataclasses import dataclass

import numpy as np
from PIL import Image


@dataclass(frozen=True)
class FrameDecision:
    forwarded: bool
    reason: str
    pixel_diff: float
    frames_received: int
    frames_dropped: int
    frame_drop_pct: float


class DynamicVideoFrameThrottler:
    """Deterministic pixel-diff video frame throttler with a 1 FPS hard cap."""

    def __init__(
        self,
        diff_threshold: float = 0.05,
        max_fps: float = 1.0,
        resize_dim: tuple[int, int] = (64, 64),
    ) -> None:
        if not 0.0 <= diff_threshold <= 1.0:
            raise ValueError("diff_threshold must be between 0.0 and 1.0")
        if max_fps <= 0.0:
            raise ValueError("max_fps must be positive")
        self.diff_threshold = diff_threshold
        self.max_fps = max_fps
        self.min_interval_ms = 1000.0 / max_fps
        self.resize_dim = resize_dim

        self.frames_received: int = 0
        self.frames_dropped: int = 0
        self.frames_forwarded: int = 0
        self._last_forwarded_ms: int | None = None
        self._last_forwarded_arr: np.ndarray | None = None

    @property
    def frame_drop_pct(self) -> float:
        if self.frames_received == 0:
            return 0.0
        return round((self.frames_dropped / self.frames_received) * 100.0, 2)

    def reset(self) -> None:
        self.frames_received = 0
        self.frames_dropped = 0
        self.frames_forwarded = 0
        self._last_forwarded_ms = None
        self._last_forwarded_arr = None

    def _decode_to_gray_array(self, jpeg_bytes: bytes) -> np.ndarray:
        with Image.open(io.BytesIO(jpeg_bytes)) as img:
            gray = img.convert("L").resize(self.resize_dim, Image.Resampling.BILINEAR)
            return np.asarray(gray, dtype=np.float32) / 255.0

    def process_frame_b64(self, jpeg_b64: str, timestamp_ms: int) -> FrameDecision:
        raw = base64.b64decode(jpeg_b64)
        return self.process_frame(raw, timestamp_ms)

    def process_frame(self, jpeg_bytes: bytes, timestamp_ms: int) -> FrameDecision:
        self.frames_received += 1
        arr = self._decode_to_gray_array(jpeg_bytes)

        if self._last_forwarded_arr is None or self._last_forwarded_ms is None:
            self._last_forwarded_arr = arr
            self._last_forwarded_ms = timestamp_ms
            self.frames_forwarded += 1
            return FrameDecision(
                forwarded=True,
                reason="initial_frame",
                pixel_diff=1.0,
                frames_received=self.frames_received,
                frames_dropped=self.frames_dropped,
                frame_drop_pct=self.frame_drop_pct,
            )

        elapsed_ms = timestamp_ms - self._last_forwarded_ms
        pixel_diff = float(np.sqrt(np.mean((arr - self._last_forwarded_arr) ** 2)))

        if elapsed_ms < self.min_interval_ms:
            self.frames_dropped += 1
            return FrameDecision(
                forwarded=False,
                reason="fps_cap",
                pixel_diff=round(pixel_diff, 5),
                frames_received=self.frames_received,
                frames_dropped=self.frames_dropped,
                frame_drop_pct=self.frame_drop_pct,
            )

        if pixel_diff < self.diff_threshold:
            self.frames_dropped += 1
            return FrameDecision(
                forwarded=False,
                reason="static_frame",
                pixel_diff=round(pixel_diff, 5),
                frames_received=self.frames_received,
                frames_dropped=self.frames_dropped,
                frame_drop_pct=self.frame_drop_pct,
            )

        self._last_forwarded_arr = arr
        self._last_forwarded_ms = timestamp_ms
        self.frames_forwarded += 1
        return FrameDecision(
            forwarded=True,
            reason="scene_change",
            pixel_diff=round(pixel_diff, 5),
            frames_received=self.frames_received,
            frames_dropped=self.frames_dropped,
            frame_drop_pct=self.frame_drop_pct,
        )
