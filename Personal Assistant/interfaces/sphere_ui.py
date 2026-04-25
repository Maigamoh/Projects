import sys
import math
from enum import Enum
from PyQt6.QtWidgets import QApplication, QWidget
from PyQt6.QtCore import (
    Qt, QTimer, QPointF, QPropertyAnimation,
    QEasingCurve, pyqtProperty, pyqtSignal, QThread
)
from PyQt6.QtGui import (
    QPainter, QColor, QRadialGradient,
    QPen, QBrush, QPainterPath, QLinearGradient
)


class GideonState(Enum):
    SLEEPING  = "sleeping"
    LISTENING = "listening"
    THINKING  = "thinking"
    SPEAKING  = "speaking"


class SphereWidget(QWidget):
    """
    The animated sphere that represents Gideon.
    Drawn entirely with QPainter — no images needed.
    """

    def __init__(self):
        super().__init__()
        self._state      = GideonState.SLEEPING
        self._tick       = 0.0        # drives all animations
        self._audio_level = 0.0       # 0.0 – 1.0, drives mic waveform

        # ── window setup ──────────────────────────────────────────────
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool                          # no taskbar entry
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(260, 260)
        self._move_to_bottom_right()

        # ── animation timer (60 fps) ───────────────────────────────────
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._on_tick)
        self._timer.start(16)          # ~60 fps

        # ── drag support ───────────────────────────────────────────────
        self._drag_pos = None

    # ------------------------------------------------------------------ #
    #  Public API                                                          #
    # ------------------------------------------------------------------ #

    def set_state(self, state: GideonState):
        self._state = state
        if state == GideonState.SLEEPING:
            self.hide()
        else:
            self.show()
            self.raise_()

    def set_audio_level(self, level: float):
        """Feed microphone amplitude (0.0 – 1.0) for waveform animation."""
        self._audio_level = max(0.0, min(1.0, level))

    # ------------------------------------------------------------------ #
    #  Animation tick                                                      #
    # ------------------------------------------------------------------ #

    def _on_tick(self):
        self._tick += 0.04
        self.update()          # triggers paintEvent

    # ------------------------------------------------------------------ #
    #  Painting                                                            #
    # ------------------------------------------------------------------ #

    def paintEvent(self, event):
        if self._state == GideonState.SLEEPING:
            return

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        cx, cy = self.width() / 2, self.height() / 2
        r = 90      # base sphere radius

        if self._state == GideonState.LISTENING:
            self._draw_listening(p, cx, cy, r)
        elif self._state == GideonState.THINKING:
            self._draw_thinking(p, cx, cy, r)
        elif self._state == GideonState.SPEAKING:
            self._draw_speaking(p, cx, cy, r)

        p.end()

    # ── Listening: pulsing blue orb with mic rings ──────────────────────

    def _draw_listening(self, p, cx, cy, r):
        t = self._tick

        # outer glow rings
        for i in range(3):
            phase  = t - i * 0.6
            scale  = 1.0 + 0.18 * abs(math.sin(phase))
            alpha  = int(60 * (1 - i * 0.28) * abs(math.sin(phase)))
            grad   = QRadialGradient(cx, cy, r * scale)
            grad.setColorAt(0.6, QColor(80, 140, 255, alpha))
            grad.setColorAt(1.0, QColor(30,  80, 220, 0))
            p.setBrush(QBrush(grad))
            p.setPen(Qt.PenStyle.NoPen)
            rr = r * scale
            p.drawEllipse(QPointF(cx, cy), rr, rr)

        # core sphere
        self._draw_core(p, cx, cy, r,
                        QColor(60, 120, 255),
                        QColor(140, 190, 255))

        # mic waveform ring
        self._draw_waveform_ring(p, cx, cy, r + 12, QColor(160, 210, 255, 180))

        # label
        self._draw_label(p, "Listening…", QColor(180, 215, 255))

    # ── Thinking: rotating arc swirl ────────────────────────────────────

    def _draw_thinking(self, p, cx, cy, r):
        t = self._tick

        # pulsing core — purple/violet
        self._draw_core(p, cx, cy, r,
                        QColor(120, 60, 220),
                        QColor(200, 150, 255))

        # rotating arcs
        pen = QPen()
        pen.setWidth(4)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        arc_r = r + 16

        for i in range(4):
            angle_offset = (t * 120 + i * 90) % 360
            alpha = 220 - i * 40
            pen.setColor(QColor(180, 120, 255, alpha))
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            rect_x = cx - arc_r
            rect_y = cy - arc_r
            p.drawArc(
                int(rect_x), int(rect_y),
                int(arc_r * 2), int(arc_r * 2),
                int(angle_offset * 16),
                int(120 * 16),
            )

        self._draw_label(p, "Thinking…", QColor(210, 180, 255))

    # ── Speaking: ripple wave rings ──────────────────────────────────────

    def _draw_speaking(self, p, cx, cy, r):
        t = self._tick

        # ripple rings expanding outward
        for i in range(5):
            phase = (t * 1.8 - i * 0.5) % (2 * math.pi)
            expand = (phase / (2 * math.pi)) * 55
            alpha  = int(140 * (1 - expand / 55))
            pen = QPen(QColor(80, 220, 160, alpha))
            pen.setWidth(2)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            rr = r + expand
            p.drawEllipse(QPointF(cx, cy), rr, rr)

        # core — teal/green
        self._draw_core(p, cx, cy, r,
                        QColor(30, 180, 120),
                        QColor(100, 240, 190))

        self._draw_label(p, "Speaking…", QColor(140, 240, 200))

    # ── Shared helpers ───────────────────────────────────────────────────

    def _draw_core(self, p, cx, cy, r, color_inner, color_highlight):
        """Draw the main sphere with radial gradient."""
        grad = QRadialGradient(cx - r * 0.3, cy - r * 0.3, r * 1.2)
        grad.setColorAt(0.0, color_highlight)
        grad.setColorAt(0.5, color_inner)
        grad.setColorAt(1.0, color_inner.darker(160))
        p.setBrush(QBrush(grad))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(cx, cy), r, r)

        # glass specular highlight
        spec_grad = QRadialGradient(cx - r * 0.28, cy - r * 0.35, r * 0.55)
        spec_grad.setColorAt(0.0, QColor(255, 255, 255, 90))
        spec_grad.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.setBrush(QBrush(spec_grad))
        p.drawEllipse(QPointF(cx - r * 0.18, cy - r * 0.22),
                      r * 0.48, r * 0.38)

    def _draw_waveform_ring(self, p, cx, cy, ring_r, color):
        """Draw a waveform ring driven by mic audio level."""
        points  = 120
        pen = QPen(color)
        pen.setWidth(2)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)

        path = QPainterPath()
        for i in range(points + 1):
            angle   = 2 * math.pi * i / points
            # combine ambient noise with actual mic level
            noise   = math.sin(angle * 8 + self._tick * 3) * 4
            mic_bump = math.sin(angle * 6 + self._tick * 5) * (self._audio_level * 18)
            rr      = ring_r + noise + mic_bump
            x       = cx + rr * math.cos(angle)
            y       = cy + rr * math.sin(angle)
            if i == 0:
                path.moveTo(x, y)
            else:
                path.lineTo(x, y)
        path.closeSubpath()
        p.drawPath(path)

    def _draw_label(self, p, text, color):
        p.setPen(QPen(color))
        font = p.font()
        font.setPointSize(10)
        font.setFamily("Segoe UI")
        p.setFont(font)
        p.drawText(
            0, self.height() - 28, self.width(), 24,
            Qt.AlignmentFlag.AlignHCenter, text
        )

    # ------------------------------------------------------------------ #
    #  Drag to move                                                        #
    # ------------------------------------------------------------------ #

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, event):
        if self._drag_pos and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)

    def mouseReleaseEvent(self, event):
        self._drag_pos = None

    # ------------------------------------------------------------------ #
    #  Helpers                                                             #
    # ------------------------------------------------------------------ #

    def _move_to_bottom_right(self):
        screen = QApplication.primaryScreen().availableGeometry()
        # Use proper screen x/y offsets so it doesn't render off-screen cleanly
        self.move(screen.x() + screen.width() - 280, screen.y() + screen.height() - 300)


# ── Convenience: run the UI standalone for testing ──────────────────────

def run_demo():
    """
    Cycles through all 3 visible states so you can see the animations.
    Run with:  python -c "from interfaces.sphere_ui import run_demo; run_demo()"
    """
    app    = QApplication(sys.argv)
    sphere = SphereWidget()

    states = [GideonState.LISTENING, GideonState.THINKING, GideonState.SPEAKING]
    idx    = [0]

    def cycle():
        sphere.set_state(states[idx[0] % len(states)])
        idx[0] += 1

    sphere.set_state(GideonState.LISTENING)

    timer = QTimer()
    timer.timeout.connect(cycle)
    timer.start(3000)           # switch state every 3 seconds

    sys.exit(app.exec())


if __name__ == "__main__":
    run_demo()