import hashlib
import io
import struct
from dataclasses import dataclass
from typing import Optional, Tuple

import mss
from PIL import Image


@dataclass(frozen=True)
class QualityProfile:
    name: str
    jpeg_quality: int
    scale: float
    target_fps: int


QUALITY_PROFILES = {
    "high": QualityProfile("Alta", jpeg_quality=88, scale=1.0, target_fps=30),
    "balanced": QualityProfile("Balanceada", jpeg_quality=72, scale=0.85, target_fps=24),
    "eco": QualityProfile("Econômica", jpeg_quality=48, scale=0.65, target_fps=15),
    "auto": QualityProfile("Auto", jpeg_quality=72, scale=0.85, target_fps=24),
}

FRAME_HEADER = struct.Struct("!HH")  # width (uint16), height (uint16)


class ScreenCapturer:
    """Captura de tela de baixa latência com detecção de quadros idênticos."""

    def __init__(self, monitor_index: int = 1) -> None:
        self._sct = mss.mss()
        self._monitor_index = monitor_index
        self._last_hash: Optional[bytes] = None
        self._profile = QUALITY_PROFILES["balanced"]

    @property
    def profile(self) -> QualityProfile:
        return self._profile

    def set_quality(self, mode: str) -> None:
        if mode in QUALITY_PROFILES:
            self._profile = QUALITY_PROFILES[mode]

    def get_monitor_bounds(self) -> Tuple[int, int, int, int]:
        monitors = self._sct.monitors
        idx = self._monitor_index if self._monitor_index < len(monitors) else 1
        m = monitors[idx]
        return m["left"], m["top"], m["width"], m["height"]

    def capture_frame(self, force: bool = False) -> Optional[bytes]:
        """Retorna payload binário (width, height + JPEG) ou None se a tela não mudou."""
        monitors = self._sct.monitors
        idx = self._monitor_index if self._monitor_index < len(monitors) else 1
        mon = monitors[idx]
        raw = self._sct.grab(mon)

        digest = hashlib.blake2b(raw.rgb, digest_size=16).digest()
        if not force and digest == self._last_hash:
            return None
        self._last_hash = digest

        img = Image.frombytes("RGB", raw.size, raw.rgb)
        if self._profile.scale < 0.99:
            new_w = max(320, int(img.width * self._profile.scale))
            new_h = max(180, int(img.height * self._profile.scale))
            img = img.resize((new_w, new_h), Image.Resampling.BILINEAR)

        buf = io.BytesIO()
        img.save(
            buf,
            format="JPEG",
            quality=self._profile.jpeg_quality,
            optimize=False,
        )
        return FRAME_HEADER.pack(raw.width, raw.height) + buf.getvalue()

    def close(self) -> None:
        self._sct.close()
