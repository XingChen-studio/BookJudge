"""Paint-only submit morph: the footer keeps the same layout throughout."""
from math import hypot

from PySide6.QtCore import QElapsedTimer, QPointF, QRectF, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QPushButton

from . import theme as T
from .springs import progress, reduced_motion


class SubmitMorph(QPushButton):
    def __init__(self, text):
        super().__init__(text)
        self.setFixedSize(max(100, self.fontMetrics().horizontalAdvance(text) + 40), 32)
        self.setCursor(Qt.PointingHandCursor)
        self.state = "idle"
        self._amount = self._ink = 0.0
        self._pending = None
        self._reduced = False
        self._elapsed = QElapsedTimer()
        self._spin = QTimer(self, interval=16, timerType=Qt.PreciseTimer)
        self._spin.timeout.connect(self.update)
        self._minimum_spin = QTimer(self, singleShot=True, interval=110, timerType=Qt.PreciseTimer)
        self._minimum_spin.timeout.connect(self._show_pending)
        self._hold = QTimer(self, singleShot=True, interval=1000, timerType=Qt.PreciseTimer)
        self._hold.timeout.connect(self._restore)
        self._anim = QVariantAnimation(self, startValue=0.0, endValue=1.0)
        self._anim.valueChanged.connect(self._frame)
        self._anim.finished.connect(self._advance)
        T.theme_bus.changed.connect(self.update)

    @property
    def busy(self):
        return self.state != "idle"

    def begin(self):
        if self.busy or not self.isEnabled():
            return False
        self._pending = None
        self._reduced = reduced_motion()
        self.state = "shrink"
        self.setAccessibleName("测试连接，正在测试")
        if self._reduced:
            self._advance()
        else:
            self._anim.setDuration(300)
            self._anim.start()
        return True

    def cancel(self):
        """取消文件对话框时直接回到 idle，不展示失败结果。"""
        if self.state == "idle":
            return
        for timer in (self._spin, self._minimum_spin, self._hold):
            timer.stop()
        self._anim.stop()
        self.state = "idle"
        self._pending = None
        self._amount = self._ink = 0.0
        self.setAccessibleName(self.text())
        self.update()

    def complete(self, ok):
        if self.state == "shrink":
            self._pending = bool(ok)
        elif self.state == "loading":
            self._pending = bool(ok)
            if not self._minimum_spin.isActive():
                self._show_pending()

    def _show_pending(self):
        if self.state == "loading" and self._pending is not None:
            self._result(self._pending)

    def _frame(self, t):
        if self.state == "shrink":
            self._amount = progress(t, "inout")
        elif self.state == "restore":
            self._amount = 1.0 - progress(t, "inout")
        elif self.state in ("success", "failure"):
            self._ink = progress(t, velocity=1.8)
        self.update()

    def _advance(self):
        if self.state == "shrink":
            self.state = "loading"
            if not self._reduced:
                self._amount = 1.0
                self._elapsed.start()
                if self.isVisible():
                    self._spin.start()
                self._minimum_spin.start()
            else:
                self._show_pending()
        elif self.state in ("success", "failure"):
            self._ink = 1.0
            self._hold.start()
        elif self.state == "restore":
            self.state = "idle"
            self._amount = self._ink = 0.0
            self.setAccessibleName(self.text())
        self.update()

    def _result(self, ok):
        self._spin.stop()
        self.state = "success" if ok else "failure"
        self.setAccessibleName("连接成功" if ok else "连接失败")
        self._ink = 0.0
        if self._reduced:
            self._advance()
        else:
            self._anim.setDuration(160)
            self._anim.start()
        self.update()

    def _restore(self):
        self.state = "restore"
        if self._reduced:
            self._advance()
        else:
            self._anim.setDuration(300)
            self._anim.start()

    def showEvent(self, event):
        super().showEvent(event)
        if self.state == "loading" and not self._reduced:
            self._spin.start()

    def hideEvent(self, event):
        self._spin.stop()
        super().hideEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        h = self.height() - 1.0
        w = self.width() - 1.0
        amount = self._amount
        box = QRectF(0.5, 0.5, w + (h - w) * amount, h)
        radius = 5 + (h / 2 - 5) * amount
        result = self.state in ("success", "failure")
        if result:
            fill = QColor("#16834D" if self.state == "success" else "#C43939")
            border = fill
        else:
            active = self.isEnabled() and not self.busy
            fill = T.color("card_alt" if active and (self.underMouse() or self.isDown()) else "card")
            border = T.color("accent" if active and self.hasFocus() else "border")
        p.setBrush(fill)
        p.setPen(QPen(border, 1))
        p.drawRoundedRect(box, radius, radius)
        if self._reduced and self.busy:
            label = {"loading": "测试中…", "success": "连接成功", "failure": "连接失败"}.get(self.state, self.text())
            p.setPen(Qt.white if result else T.color("text"))
            p.drawText(box, Qt.AlignCenter, label)
            return
        if self.state in ("idle", "shrink", "restore"):
            p.save()
            p.setClipRect(box)
            p.setOpacity(max(0.0, 1.0 - amount * 2.8))
            p.setPen(T.color("text" if self.isEnabled() else "faint"))
            p.drawText(QRectF(0, 0, self.width(), self.height()), Qt.AlignCenter, self.text())
            p.restore()
        p.translate(box.center())
        if self.state == "loading":
            ring = QRectF(-7, -7, 14, 14)
            p.setPen(QPen(T.color("track"), 2))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(ring)
            p.setPen(QPen(T.color("accent"), 2, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(ring, -(self._elapsed.elapsed() % 850) * 5760 // 850, 125 * 16)
        elif result:
            p.setPen(QPen(Qt.white, 2, Qt.SolidLine, Qt.RoundCap))
            strokes = ([((-6, 0), (-2, 4)), ((-2, 4), (6, -4))] if self.state == "success"
                       else [((-4, -4), (4, 4)), ((4, -4), (-4, 4))])
            lengths = [hypot(b[0] - a[0], b[1] - a[1]) for a, b in strokes]
            remaining = self._ink * sum(lengths)
            for (a, b), length in zip(strokes, lengths):
                if remaining <= 0:
                    break
                f = min(1.0, remaining / length)
                p.drawLine(QPointF(*a), QPointF(a[0] + f * (b[0] - a[0]), a[1] + f * (b[1] - a[1])))
                remaining -= length
