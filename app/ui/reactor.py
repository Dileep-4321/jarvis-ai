"""JARVIS V3 Holographic Arc Reactor Core - Interactive Iron Man HUD Centerpiece"""
import math
from typing import Optional
from PySide6.QtCore import Qt, QTimer, QRectF, QPointF, Signal
from PySide6.QtGui import QPainter, QPen, QColor, QRadialGradient, QFont, QMouseEvent
from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel, QSizePolicy


class ReactorState:
    """Reactor visual states."""

    STANDBY = "standby"
    IDLE = "standby"
    ARMED = "armed"
    LISTENING = "listening"
    PROCESSING = "processing"
    THINKING = "thinking"
    EXECUTING = "executing"
    RESPONDING = "thinking"
    SPEAKING = "speaking"
    ERROR = "error"


class ArcReactorHUD(QWidget):
    """Large, clickable, voice-reactive holographic Iron Man Arc Reactor centerpiece."""

    clicked = Signal()

    STATE_THEMES = {
        ReactorState.STANDBY: (QColor("#06B6D4"), QColor("#3B82F6"), "STANDBY"),
        ReactorState.ARMED: (QColor("#22D3EE"), QColor("#0EA5E9"), "WAKE-WORD ARMED"),
        ReactorState.LISTENING: (QColor("#EF4444"), QColor("#FB7185"), "LISTENING"),
        ReactorState.PROCESSING: (QColor("#F59E0B"), QColor("#FBBF24"), "PROCESSING"),
        ReactorState.THINKING: (QColor("#60A5FA"), QColor("#8B5CF6"), "ANALYZING"),
        ReactorState.EXECUTING: (QColor("#F59E0B"), QColor("#22D3EE"), "EXECUTING ACTION"),
        ReactorState.SPEAKING: (QColor("#10B981"), QColor("#22D3EE"), "SPEAKING"),
        ReactorState.ERROR: (QColor("#EF4444"), QColor("#991B1B"), "ALERT"),
    }

    def __init__(self, parent: Optional[QWidget] = None, diameter: int = 246):
        super().__init__(parent)
        self.setFixedSize(diameter, diameter)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Click Arc Reactor to speak or interrupt JARVIS (Ctrl+L)")

        self._state = ReactorState.STANDBY
        self._angle_outer = 0.0
        self._angle_mid = 0.0
        self._angle_inner = 0.0
        self._pulse = 0.0
        self._audio_level = 0.0
        self._bar_levels = [0.08] * 36
        self._animations_enabled = True

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._step)
        self._timer.start(95)  # ~10 FPS gentle idle rotation

    def set_animations_enabled(self, enabled: bool) -> None:
        self._animations_enabled = bool(enabled)
        if not self._animations_enabled:
            self._timer.stop()
            self.update()
        else:
            self._update_timer_rate()

    def _update_timer_rate(self) -> None:
        if not self._animations_enabled:
            return
        if self._state in (ReactorState.STANDBY, ReactorState.ARMED):
            self._timer.setInterval(95)
        else:
            self._timer.setInterval(36)  # ~28 FPS smooth active animation
        if not self._timer.isActive():
            self._timer.start()

    def set_state(self, state: str) -> None:
        key = state.lower()
        if key not in self.STATE_THEMES:
            key = ReactorState.STANDBY
        if key == self._state:
            return
        self._state = key
        self._update_timer_rate()
        self.update()

    def set_audio_level(self, level: float) -> None:
        clamped = max(0.0, min(1.0, float(level)))
        self._audio_level = clamped
        self._bar_levels = self._bar_levels[1:] + [max(0.08, clamped)]
        self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)

    def _step(self) -> None:
        active = self._state not in (ReactorState.STANDBY, ReactorState.ARMED)
        spd = 2.4 if active else 0.7
        self._angle_outer = (self._angle_outer + spd * 0.6) % 360.0
        self._angle_mid = (self._angle_mid - spd * 1.1) % 360.0
        self._angle_inner = (self._angle_inner + spd * 1.7) % 360.0
        self._pulse = (self._pulse + (0.20 if active else 0.08)) % (2.0 * math.pi)

        if self._state == ReactorState.SPEAKING:
            synth = 0.28 + 0.55 * abs(math.sin(self._pulse * 1.5)) * (0.55 + 0.45 * abs(math.cos(self._pulse * 0.8)))
            self._audio_level = synth
            self._bar_levels = self._bar_levels[1:] + [synth]
        elif self._state in (ReactorState.EXECUTING, ReactorState.THINKING, ReactorState.PROCESSING):
            mod = 0.20 + 0.25 * (0.5 + 0.5 * math.sin(self._pulse * 2.0))
            self._audio_level = mod
            self._bar_levels = self._bar_levels[1:] + [mod]
        elif self._state in (ReactorState.STANDBY, ReactorState.ARMED):
            self._audio_level *= 0.85
            idle_val = 0.08 + 0.04 * (0.5 + 0.5 * math.sin(self._pulse))
            self._bar_levels = self._bar_levels[1:] + [idle_val]
        else:
            self._audio_level = max(0.06, self._audio_level * 0.88)

        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        rect = self.rect()
        center = QPointF(rect.width() / 2.0, rect.height() / 2.0)
        radius = min(rect.width(), rect.height()) * 0.45
        c1, c2, state_label = self.STATE_THEMES.get(self._state, self.STATE_THEMES[ReactorState.STANDBY])

        # 1. Deep holographic outer aura
        aura = QRadialGradient(center, radius * 1.12)
        a_in = QColor(c1)
        a_in.setAlpha(68 if self._state != ReactorState.STANDBY else 44)
        a_mid = QColor(c2)
        a_mid.setAlpha(20)
        a_out = QColor(c2)
        a_out.setAlpha(0)
        aura.setColorAt(0.20, a_in)
        aura.setColorAt(0.65, a_mid)
        aura.setColorAt(1.0, a_out)
        painter.setPen(Qt.NoPen)
        painter.setBrush(aura)
        painter.drawEllipse(center, radius * 1.12, radius * 1.12)

        # 2. Outer HUD reticle tick ring (36 precision ticks)
        r_tick_in = radius * 0.94
        r_tick_out = radius * 1.01
        tick_color = QColor(c1)
        tick_color.setAlpha(95)
        painter.setPen(QPen(tick_color, 1.2))
        for i in range(36):
            ang = math.radians(i * 10.0)
            extra = 3.0 if i % 3 == 0 else 0.0
            p1 = QPointF(center.x() + r_tick_in * math.cos(ang), center.y() + r_tick_in * math.sin(ang))
            p2 = QPointF(center.x() + (r_tick_out + extra) * math.cos(ang), center.y() + (r_tick_out + extra) * math.sin(ang))
            painter.drawLine(p1, p2)

        # 3. Circular voice-reactive spectrum bars around outer perimeter
        r_spec = radius * 0.80
        max_bar = radius * 0.16
        for i, lvl in enumerate(self._bar_levels):
            ang = math.radians(i * 10.0 - 90.0 + self._angle_outer * 0.3)
            bar_len = max(2.5, lvl * max_bar)
            bc = QColor(c1 if i % 2 == 0 else c2)
            bc.setAlpha(int(95 + 150 * min(1.0, lvl)))
            pen = QPen(bc, 2.4)
            pen.setCapStyle(Qt.RoundCap)
            painter.setPen(pen)
            p1 = QPointF(center.x() + r_spec * math.cos(ang), center.y() + r_spec * math.sin(ang))
            p2 = QPointF(center.x() + (r_spec + bar_len) * math.cos(ang), center.y() + (r_spec + bar_len) * math.sin(ang))
            painter.drawLine(p1, p2)

        # 4. Outer segmented Stark ring
        painter.save()
        painter.translate(center)
        painter.rotate(self._angle_outer)
        pen_out = QPen(c2, 2.6)
        pen_out.setCapStyle(Qt.RoundCap)
        painter.setPen(pen_out)
        painter.setBrush(Qt.NoBrush)
        r1 = radius * 0.74
        rect1 = QRectF(-r1, -r1, r1 * 2, r1 * 2)
        for i in range(4):
            painter.drawArc(rect1, i * 90 * 16, 56 * 16)
        painter.restore()

        # 5. Middle counter-rotating arc ring
        painter.save()
        painter.translate(center)
        painter.rotate(self._angle_mid)
        pen_mid = QPen(c1, 3.0)
        pen_mid.setCapStyle(Qt.RoundCap)
        painter.setPen(pen_mid)
        r2 = radius * 0.60
        rect2 = QRectF(-r2, -r2, r2 * 2, r2 * 2)
        for i in range(3):
            painter.drawArc(rect2, i * 120 * 16, 78 * 16)
        painter.restore()

        # 6. Inner rotating precision ring
        painter.save()
        painter.translate(center)
        painter.rotate(self._angle_inner)
        c_in_ring = QColor("#E0F2FE")
        c_in_ring.setAlpha(155)
        pen_in = QPen(c_in_ring, 1.5)
        pen_in.setCapStyle(Qt.RoundCap)
        painter.setPen(pen_in)
        r3 = radius * 0.46
        rect3 = QRectF(-r3, -r3, r3 * 2, r3 * 2)
        for i in range(6):
            painter.drawArc(rect3, i * 60 * 16, 26 * 16)
        painter.restore()

        # 7. Luminous central Arc Reactor Core
        pulse_scale = 1.0 + 0.045 * math.sin(self._pulse) + self._audio_level * 0.10
        core_r = radius * 0.36 * pulse_scale
        core_grad = QRadialGradient(center, core_r)
        core_grad.setColorAt(0.0, QColor(245, 253, 255, 245))
        core_grad.setColorAt(0.35, c1)
        core_grad.setColorAt(0.85, c2)
        c_edge = QColor(c2)
        c_edge.setAlpha(40)
        core_grad.setColorAt(1.0, c_edge)

        painter.setPen(Qt.NoPen)
        painter.setBrush(core_grad)
        painter.drawEllipse(center, core_r, core_r)

        # Subtle dark HUD center plate for legible title
        plate_r = radius * 0.25
        plate = QColor("#060B16")
        plate.setAlpha(165)
        painter.setBrush(plate)
        painter.setPen(QPen(c1, 1.1))
        painter.drawEllipse(center, plate_r, plate_r)

        # Center text
        painter.setPen(QColor("#F8FAFC"))
        painter.setFont(QFont("SF Pro Display", 11, QFont.Bold))
        painter.drawText(
            QRectF(center.x() - plate_r, center.y() - 12, plate_r * 2, 16),
            Qt.AlignCenter,
            "JARVIS",
        )
        painter.setPen(c1)
        painter.setFont(QFont("SF Mono", 7, QFont.Bold))
        short_lbl = state_label.split()[0]
        painter.drawText(
            QRectF(center.x() - plate_r, center.y() + 3, plate_r * 2, 12),
            Qt.AlignCenter,
            short_lbl,
        )


# Preserve backward-compatible ReactorWidget / ReactorPanel aliases
class ReactorWidget(ArcReactorHUD):
    """Backward-compatible alias for ArcReactorHUD."""

    def __init__(self, parent: Optional[QWidget] = None, diameter: int = 86):
        super().__init__(parent=parent, diameter=diameter)


class ReactorPanel(QWidget):
    """Backward-compatible wrapper panel."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setSpacing(6)
        layout.setAlignment(Qt.AlignCenter)
        self.reactor = ArcReactorHUD(diameter=160)
        layout.addWidget(self.reactor, alignment=Qt.AlignCenter)
        self.status_label = QLabel("STANDBY")
        self.status_label.setObjectName("voiceStateBadge")
        self.status_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.status_label, alignment=Qt.AlignCenter)

    def set_state(self, state: str) -> None:
        self.reactor.set_state(state)
        self.status_label.setText(state.upper())

    def set_audio_level(self, level: float) -> None:
        self.reactor.set_audio_level(level)
