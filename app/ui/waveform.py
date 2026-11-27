"""JARVIS AI Waveform Widget - Lightweight, real-time audio visualization"""
import math
import numpy as np
from typing import Optional
from collections import deque

from PySide6.QtWidgets import QSizePolicy, QWidget, QVBoxLayout, QLabel
from PySide6.QtCore import Qt, QTimer, QRectF
from PySide6.QtGui import QPainter, QPen, QColor, QLinearGradient


class WaveformWidget(QWidget):
    """Sleek, low-CPU real-time audio waveform visualizer for voice states."""

    STATE_PALETTES = {
        "idle": (QColor("#06B6D4"), QColor("#1E3A5F")),
        "listening": (QColor("#EF4444"), QColor("#FB7185")),
        "processing": (QColor("#F59E0B"), QColor("#FBBF24")),
        "responding": (QColor("#3B82F6"), QColor("#22D3EE")),
        "speaking": (QColor("#10B981"), QColor("#34D399")),
        "error": (QColor("#EF4444"), QColor("#991B1B")),
    }

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setMinimumHeight(46)
        self.setMaximumHeight(64)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

        self._bar_count = 36
        self._bars = deque([0.06] * self._bar_count, maxlen=self._bar_count)
        self._mode = "idle"
        self._animations_enabled = True
        self._phase = 0.0
        self._current_level = 0.0

        # Timer runs ONLY when actively animating (low CPU on idle!)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.setInterval(40)  # 25 FPS max when active

    def set_animations_enabled(self, enabled: bool) -> None:
        self._animations_enabled = bool(enabled)
        if not self._animations_enabled:
            self._timer.stop()
            self.update()
        elif self._mode != "idle":
            self._timer.start()

    def set_mode(self, mode: str) -> None:
        """Set visualization state: idle, listening/input, processing, responding, speaking/output, error."""
        aliases = {"input": "listening", "output": "speaking"}
        normalized = aliases.get(mode.lower(), mode.lower())
        if normalized not in self.STATE_PALETTES:
            normalized = "idle"
        self._mode = normalized

        if self._mode in ("idle", "error"):
            self._timer.stop()
            self._current_level = 0.0
            for _ in range(self._bar_count):
                self._bars.append(0.06)
        elif self._animations_enabled:
            self._timer.start()
        self.update()

    def set_level(self, level: float) -> None:
        """Push live microphone RMS level (0.0 to 1.0)."""
        clamped = max(0.05, min(1.0, float(level)))
        self._current_level = clamped
        self._bars.append(clamped)
        if not self._timer.isActive():
            self.update()

    def set_audio_data(self, audio_data: np.ndarray) -> None:
        """Ingest raw audio chunk and derive energy level."""
        if audio_data is None or len(audio_data) == 0:
            return
        rms = float(np.sqrt(np.mean(np.asarray(audio_data, dtype=np.float32) ** 2)))
        self.set_level(min(1.0, rms * 8.0))

    def _tick(self) -> None:
        self._phase += 0.22
        if self._phase >= 2 * math.pi:
            self._phase -= 2 * math.pi

        if self._mode == "speaking":
            level = 0.25 + 0.55 * abs(math.sin(self._phase * 1.4)) * (0.6 + 0.4 * abs(math.cos(self._phase * 0.7)))
            self._bars.append(level)
        elif self._mode in ("processing", "responding"):
            level = 0.18 + 0.32 * (0.5 + 0.5 * math.sin(self._phase * 1.8))
            self._bars.append(level)
        elif self._mode == "listening":
            # Gentle decay if no fresh mic sample arrived in this frame
            self._current_level = max(0.08, self._current_level * 0.90)
            self._bars.append(self._current_level)

        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        rect = self.rect()
        w = rect.width()
        h = rect.height()
        cy = h / 2.0

        # Subtle glass container background
        painter.setPen(QPen(QColor("#1C2A45"), 1))
        painter.setBrush(QColor("#080E1B"))
        painter.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), 10, 10)

        primary, secondary = self.STATE_PALETTES.get(self._mode, self.STATE_PALETTES["idle"])

        pad_x = 12
        usable_w = max(20, w - pad_x * 2)
        step = usable_w / float(self._bar_count)
        bar_w = max(2.5, step * 0.56)
        max_half_h = (h - 14) / 2.0

        grad = QLinearGradient(0, cy - max_half_h, 0, cy + max_half_h)
        grad.setColorAt(0.0, secondary)
        grad.setColorAt(0.5, primary)
        grad.setColorAt(1.0, secondary)

        painter.setPen(Qt.NoPen)
        painter.setBrush(grad)

        bars_list = list(self._bars)
        for i, val in enumerate(bars_list):
            if self._mode == "idle":
                # Clean resting horizon wave
                env = 0.12 + 0.10 * math.sin((i / float(self._bar_count)) * math.pi)
                half_h = max(2.0, env * max_half_h)
            else:
                envelope = 0.55 + 0.45 * math.sin((i / float(self._bar_count)) * math.pi)
                half_h = max(2.5, val * envelope * max_half_h)

            x = pad_x + i * step + (step - bar_w) / 2.0
            painter.drawRoundedRect(QRectF(x, cy - half_h, bar_w, half_h * 2.0), bar_w / 2.0, bar_w / 2.0)


class WaveformPanel(QWidget):
    """Backward-compatible wrapper around WaveformWidget."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.label = QLabel("IDLE")
        self.label.setObjectName("sectionHeader")
        self.label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.label)
        self.waveform = WaveformWidget()
        layout.addWidget(self.waveform)

    def set_mode(self, mode: str) -> None:
        self.waveform.set_mode(mode)
        self.label.setText(mode.upper())

    def set_audio_level(self, level: float) -> None:
        self.waveform.set_level(level)

    def set_audio_data(self, audio_data: np.ndarray) -> None:
        self.waveform.set_audio_data(audio_data)
