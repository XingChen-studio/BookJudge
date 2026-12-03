"""Spatial transitions for the window theme and the AI settings footer."""
from math import hypot

from PySide6.QtCore import QPointF, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QPainter, QPainterPath
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QGraphicsOpacityEffect, QSizePolicy, QWidget

from .springs import progress


def phase(ms, delay, duration, shape="out"):
    return progress((ms - delay) / duration, shape, velocity=0 if shape == "inout" else 2)


class ThemeSweep(QWidget):
    DURATION = 440

    def __init__(self, parent, center, light, dark, groups, commit, toggle):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.setGeometry(parent.rect())
        self.center = QPointF(center)
        self.light, self.dark = light, dark
        self.groups = groups
        self.commit = commit
        self.toggle = toggle
        self.origin = toggle.mapTo(parent, QPoint())
        self.anim = QVariantAnimation(self)
        self.anim.valueChanged.connect(lambda _: self.update())
        self.anim.finished.connect(self.finish)

    def play(self, dark, initial=False):
        start = self.fraction() if not initial else float(not dark)
        self.anim.stop()
        self.target = dark
        self.anim.setStartValue(float(start))
        self.anim.setEndValue(float(dark))
        self.anim.setDuration(max(90, round(self.DURATION * abs(float(dark) - start))))
        self.anim.start()
        self.show()
        self.raise_()

    def fraction(self):
        return self.anim.startValue() + (self.anim.endValue() - self.anim.startValue()) * phase(
            self.anim.currentTime(), 0, self.anim.duration(), "inout")

    def finish(self):
        self.anim.stop()
        self.commit(self.target)
        self.hide()
        self.deleteLater()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.drawPixmap(0, 0, self.light)
        c = self.center
        radius = max(hypot(x - c.x(), y - c.y()) for x in (0, self.width())
                     for y in (0, self.height())) + 1
        radius *= self.fraction()
        if radius > 0:
            path = QPainterPath()
            path.addEllipse(c, radius, radius)
            p.save()
            p.setClipPath(path)
            p.drawPixmap(0, 0, self.dark)
            if self.target:
                # Blend local regions only after the circular edge has reached them.
                ms = self.anim.currentTime()
                for i, rects in enumerate(self.groups):
                    alpha = 0.38 * (1.0 - phase(ms, i * 60, 200))
                    if alpha > 0.001:
                        for rect in rects:
                            p.save()
                            p.setClipRect(rect, Qt.IntersectClip)
                            p.setOpacity(alpha)
                            p.drawPixmap(0, 0, self.light)
                            p.restore()
            p.restore()
        p.save()
        p.translate(self.origin)
        self.toggle.draw_toggle(p)
        p.restore()


class SettingsRow(QWidget):
    """A clipped, layout-sized slot. Its child keeps its natural height."""
    def __init__(self, content):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.content = content
        content.setParent(self)
        self.opacity = QGraphicsOpacityEffect(content)
        self.opacity.setOpacity(1.0)
        content.setGraphicsEffect(self.opacity)
        self.state = (1.0, 1.0, 0.0)
        self.set_frame(*self.state)

    def set_frame(self, height, opacity, offset):
        self.state = (height, opacity, offset)
        full = self.content.sizeHint().height()
        pixels = round(height * full)
        if self.maximumHeight() != pixels:
            self.setFixedHeight(pixels)
        if self.opacity.opacity() != opacity:
            self.opacity.setOpacity(opacity)
        # Skip the offscreen effect entirely for the steady state.
        enabled = 0.0 < opacity < 1.0
        if self.opacity.isEnabled() != enabled:
            self.opacity.setEnabled(enabled)
        self.content.setVisible(pixels > 0 and opacity > 0)
        self._place()

    def _place(self):
        self.content.setGeometry(0, round(self.state[2]), self.width(), self.content.sizeHint().height())

    def resizeEvent(self, event):
        self._place()
        super().resizeEvent(event)


class SettingsDisclosure(QVariantAnimation):
    def __init__(self, parent, rows):
        super().__init__(parent)
        self.rows = rows
        self.setStartValue(0.0)
        self.setEndValue(1.0)
        self.valueChanged.connect(lambda _: self.frame(self.currentTime()))
        self.finished.connect(lambda: self.settled(self.target))

    def settled(self, opened):
        self.target = opened
        for row in self.rows:
            row.set_frame(float(opened), float(opened), 0.0 if opened else 22.0)
            row.content.setAttribute(Qt.WA_TransparentForMouseEvents, not opened)

    def play(self, opened, animate=True):
        self.stop()
        self.target = opened
        if not animate:
            self.settled(opened)
            return
        self.starts = [row.state for row in self.rows]
        for row in self.rows:
            row.content.setAttribute(Qt.WA_TransparentForMouseEvents, not opened)
        self.setDuration(620 if opened else 560)
        self.frame(0)
        self.start()

    def frame(self, ms):
        for i, row in enumerate(self.rows):
            delay = (160 + 80 * i) if self.target else (80 if i == 0 else 0)
            span = self.duration() - delay if self.target else 480
            h = phase(ms, delay, span, "out" if self.target else "inout")
            a = phase(ms, delay, min(span, 300), "out" if self.target else "inout")
            y = phase(ms, delay, min(span, 340), "out" if self.target else "inout")
            dest = (1.0, 1.0, 0.0) if self.target else (0.0, 0.0, 22.0)
            row.set_frame(*(x + (z - x) * f for x, z, f in zip(self.starts[i], dest, (h, a, y))))
