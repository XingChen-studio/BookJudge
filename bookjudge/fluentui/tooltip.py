"""Theme-aware tooltip bubble shared by custom controls."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen, QTextLayout, QTextOption
from PySide6.QtWidgets import QApplication, QWidget

from . import theme as T
from .widgets import font


class ToolTipBubble(QWidget):
    """Small Fluent-styled tooltip that follows BookJudge's light/dark theme."""

    def __init__(self, parent=None):
        super().__init__(parent, Qt.ToolTip | Qt.FramelessWindowHint |
                         Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFocusPolicy(Qt.NoFocus)
        self._text = ""
        self._font = font(12)
        self._anchor = QRect()
        self._placement = "right"
        self._open_timer = QTimer(self)
        self._open_timer.setSingleShot(True)
        self._open_timer.setInterval(380)
        self._open_timer.timeout.connect(self._show_pending)
        self.hide()
        T.theme_bus.changed.connect(self._refresh)

    def _refresh(self):
        if self.isVisible():
            self._show_pending()
        else:
            self.update()

    def schedule(self, text, anchor, to_right=True, placement=None):
        self._text = str(text or "")
        self._anchor = QRect(anchor)
        self._placement = placement or ("right" if to_right else "left")
        if not self._text:
            self.cancel()
            return
        if self.isVisible():
            self._open_timer.stop()
            self._show_pending()
            return
        self._open_timer.start()

    def cancel(self):
        self._open_timer.stop()
        self.hide()

    def _show_pending(self):
        text, anchor = self._text, self._anchor
        if not text or anchor.isNull():
            return
        fm = self.fontMetrics()
        max_width = 460
        text_width = fm.horizontalAdvance(text)
        width = min(max_width, max(56, text_width + 24))
        lines = 1
        if text_width + 24 > max_width + 8:
            layout = QTextLayout(text, self._font)
            option = QTextOption()
            option.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
            layout.setTextOption(option)
            layout.beginLayout()
            lines = 0
            while True:
                line = layout.createLine()
                if not line.isValid():
                    break
                line.setLineWidth(max_width - 24)
                line.setPosition(QPointF(0, 0))
                lines += 1
            layout.endLayout()
        height = fm.height() * lines + 14

        gap = 10
        if self._placement == "below":
            x = anchor.x() + (anchor.width() - width) // 2
            y = anchor.y() + anchor.height() + 7
        elif self._placement == "above":
            x = anchor.x() + (anchor.width() - width) // 2
            y = anchor.y() - height - 7
        elif self._placement == "left":
            x = anchor.x() - width - gap
            y = anchor.y() + (anchor.height() - height) // 2
        else:
            x = anchor.x() + anchor.width() + gap
            y = anchor.y() + (anchor.height() - height) // 2

        screen = QApplication.screenAt(anchor.center())
        if screen is not None:
            avail = screen.availableGeometry()
            x = max(avail.left() + 4, min(x, avail.right() - width - 4))
            y = max(avail.top() + 4, min(y, avail.bottom() - height - 4))
        self.setFixedSize(width, height)
        self.move(int(x), int(y))
        self.update()
        self.show()
        self.raise_()

    def paintEvent(self, _event):
        dark = T.is_dark()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        shadow = QColor(0, 0, 0, 34 if not dark else 70)
        p.setPen(Qt.NoPen)
        p.setBrush(shadow)
        p.drawRoundedRect(rect.translated(0, 2), 7, 7)
        p.setBrush(T.color("card", dark))
        p.setPen(QPen(T.color("border", dark), 1))
        p.drawRoundedRect(rect, 7, 7)
        p.setFont(self._font)
        p.setPen(T.color("text", dark))
        flags = Qt.AlignLeft | Qt.AlignVCenter
        if self.height() > self.fontMetrics().height() + 14:
            flags |= Qt.TextWordWrap
        p.drawText(rect.adjusted(12, 0, -12, 0),
                   flags, self._text)

    def hideEvent(self, event):
        self._open_timer.stop()
        super().hideEvent(event)

