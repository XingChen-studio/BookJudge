"""Inline accordion for the sidebar's review model choices."""
from PySide6.QtCore import QPoint, QPointF, QRect, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QVBoxLayout, QWidget
from fluentqt import Button

from . import theme as T
from .model_logos import logo_icon, logo_size
from .springs import progress, reduced_motion


class _ModelButton(Button):
    def __init__(self, text):
        super().__init__(text)
        self._tooltip = ""
        self._bubble_getter = None

    def set_bubble(self, text, bubble_getter):
        self._tooltip = str(text or "")
        self._bubble_getter = bubble_getter

    def enterEvent(self, event):
        bubble = self._bubble_getter() if self._bubble_getter else None
        if bubble is not None:
            anchor = QRect(self.mapToGlobal(QPoint(0, 0)), self.size())
            bubble.schedule(self._tooltip, anchor, placement="right")
        return super().enterEvent(event)

    def leaveEvent(self, event):
        bubble = self._bubble_getter() if self._bubble_getter else None
        if bubble is not None:
            bubble.cancel()
        return super().leaveEvent(event)


class _PickerHeader(Button):
    def __init__(self):
        super().__init__("")
        self.angle = 0.0
        self.setFluentStyle(Button.ButtonStyle.Standard)
        self.setFixedHeight(32)
        self.setCursor(Qt.PointingHandCursor)

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(self.width() - 16, self.height() / 2)
        p.rotate(self.angle)
        p.setPen(QPen(T.color("body"), 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPolyline([QPointF(-4, -2), QPointF(0, 2), QPointF(4, -2)])


class ModelPicker(QWidget):
    selected = Signal(str)
    height_changed = Signal()

    def __init__(self, choices, current):
        super().__init__()
        self._names = {key: (short, full) for key, short, full in choices}
        self._tooltip_bubble = None
        self.opened = False
        self.progress = 0.0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.header = _PickerHeader()
        self.header.clicked.connect(lambda: self.set_open(not self.opened))
        layout.addWidget(self.header)
        self.slot = QWidget()
        self.slot.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        layout.addWidget(self.slot)
        self.options = QWidget(self.slot)
        rows = QVBoxLayout(self.options)
        rows.setContentsMargins(0, 4, 0, 0)
        rows.setSpacing(4)
        self.buttons = {}
        for key, short, full in choices:
            button = _ModelButton(short)
            button.setFluentStyle(Button.ButtonStyle.Standard)
            button.setFixedHeight(28)
            button.setIcon(logo_icon(key, 16))
            button.setIconSize(logo_size(16))
            button.set_bubble(full, lambda: self._tooltip_bubble)
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(lambda _checked=False, key=key: self._choose(key))
            rows.addWidget(button)
            self.buttons[key] = button
        self._anim = QVariantAnimation(self)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.valueChanged.connect(self._tick)
        self._anim.finished.connect(self._settle)
        T.theme_bus.changed.connect(self.header.update)
        self.set_current(current)
        self._settle()

    def set_current(self, key):
        short, full = self._names.get(key, (key, key))
        self.header.setText(short)
        self.header.setIcon(logo_icon(key, 16))
        self.header.setIconSize(logo_size(16))
        self.current = key
        self._describe()
        for model, button in self.buttons.items():
            full = self._names[model][1]
            button.setAccessibleName(full + ("，当前模型" if model == key else ""))

    def _describe(self):
        state = "已展开" if self.opened else "已收起"
        self.header.setAccessibleName(f"审读模型选项：{self.header.text()}，{state}")

    def set_tooltip_bubble(self, bubble):
        self._tooltip_bubble = bubble

    def _choose(self, key):
        self.header.setFocus(Qt.OtherFocusReason)
        changed = key != self.current
        self.set_current(key)
        self.set_open(False)
        if changed:
            self.selected.emit(key)

    def set_open(self, opened, animate=True):
        self.opened = bool(opened)
        self._describe()
        self._anim.stop()
        target = float(self.opened)
        if not self.opened and self.options.isAncestorOf(self.focusWidget()):
            self.header.setFocus(Qt.OtherFocusReason)
        # Keep closing rows visible but remove their keyboard and mouse targets.
        self.options.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        for button in self.buttons.values():
            button.setFocusPolicy(Qt.NoFocus)
        if not animate or not self.isVisible() or reduced_motion() or target == self.progress:
            self._settle()
            return
        start = self.progress
        self._anim.blockSignals(True)
        self._anim.setCurrentTime(0)
        self._anim.setDuration(max(100, round((270 if self.opened else 230) * abs(target - start))))
        self._anim.blockSignals(False)
        self._start, self._target = start, target
        self._anim.start()

    def _tick(self, time_fraction):
        eased = progress(time_fraction, velocity=1.8, rate=5.5)
        self._frame(self._start + (self._target - self._start) * eased)

    def _settle(self):
        self._frame(float(self.opened))
        self.options.setAttribute(Qt.WA_TransparentForMouseEvents, not self.opened)
        for button in self.buttons.values():
            button.setFocusPolicy(Qt.StrongFocus if self.opened else Qt.NoFocus)

    def _frame(self, value):
        self.progress = float(value)
        height = round(self.options.sizeHint().height() * self.progress)
        resized = self.slot.height() != height or self.slot.maximumHeight() != height
        self.header.angle = 180 * self.progress
        self.header.update()
        if resized:
            self.slot.setFixedHeight(height)
            self.options.setVisible(height > 0)
            self.layout().invalidate()
            self.updateGeometry()
            self.height_changed.emit()

    def _place_options(self):
        self.options.setGeometry(0, 0, self.width(), self.options.sizeHint().height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._place_options()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape and self.opened:
            self.set_open(False)
            event.accept()
        else:
            super().keyPressEvent(event)
