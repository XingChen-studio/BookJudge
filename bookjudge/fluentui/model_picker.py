"""Inline accordion for the sidebar's review model choices."""
from PySide6.QtCore import QPoint, QPointF, QRect, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QIcon, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QVBoxLayout, QWidget
from fluentqt import Button

from . import theme as T
from .model_logos import logo_icon, logo_size
from .springs import progress, reduced_motion

# 空态头部不挂模型 logo：留白比随便借一个品牌图标更不容易被误读
_EMPTY_ICON = QIcon()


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
    # 一个模型都没勾选时点头部：侧栏没有可选项，直接把用户送到设置里勾
    goto_settings = Signal()
    EMPTY_TEXT = "请前往设置添加模型"

    def __init__(self, choices, current):
        super().__init__()
        self._names = {key: (short, full) for key, short, full in choices}
        self._tooltip_bubble = None
        self.empty = False
        self.opened = False
        self.progress = 0.0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.header = _PickerHeader()
        self.header.clicked.connect(self._on_header)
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

    def _on_header(self):
        """空态时头部不是折叠开关，而是「去设置」的入口。"""
        if self.empty:
            self.goto_settings.emit()
            return
        self.set_open(not self.opened)

    def set_empty(self, empty=True):
        """空目录状态：没有可选模型时头部改写成一句提示，点它去设置。"""
        self.empty = bool(empty)
        if not self.empty:
            self.header.angle = 180 * self.progress
            self.header.update()
            return
        self._names = {}
        self.set_open(False, animate=False)
        self.header.setText(self.EMPTY_TEXT)
        self.header.setIcon(_EMPTY_ICON)
        self.header.setEnabled(True)
        self.header.setToolTip("打开设置，在「提供商」里填写密钥并勾选模型")
        # 箭头指右：这一栏此时不是折叠开关，而是通往设置的入口
        self.header.angle = -90.0
        self.header.update()
        self._describe()

    def set_current(self, key):
        if self.empty:
            return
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
        if self.empty:
            self.header.setAccessibleName("审读模型选项：没有选择任何模型，点击前往设置")
            return
        state = "已展开" if self.opened else "已收起"
        self.header.setAccessibleName(f"审读模型选项：{self.header.text()}，{state}")

    def set_tooltip_bubble(self, bubble):
        self._tooltip_bubble = bubble

    def _make_button(self, key, short, full):
        button = _ModelButton(short)
        button.setFluentStyle(Button.ButtonStyle.Standard)
        button.setFixedHeight(28)
        button.setIcon(logo_icon(key, 16))
        button.setIconSize(logo_size(16))
        button.set_bubble(full, lambda: self._tooltip_bubble)
        button.setCursor(Qt.PointingHandCursor)
        button.clicked.connect(lambda _checked=False, key=key: self._choose(key))
        return button

    def set_choices(self, choices, current=None):
        """按新目录同步选项行（设置窗口改了勾选的模型后调用）。

        原地增量同步，不整批重建：旧实现只把旧按钮 setParent(None)，
        却没有从布局里摘掉，于是每勾选/取消一次布局项就多一批——
        反复操作后下拉框里同一个模型会叠出好几行。
        """
        choices = list(choices or [])
        if not choices:
            return
        self._names = {key: (short, full) for key, short, full in choices}
        keep = [key for key, _short, _full in choices]
        was_open = self.opened
        self.set_open(False, animate=False)

        # 多余的行：先从布局摘掉，再释放
        rows = self.options.layout()
        for key in [k for k in self.buttons if k not in keep]:
            button = self.buttons.pop(key)
            rows.removeWidget(button)
            button.setParent(None)
            button.deleteLater()

        # 全部摘出布局（控件不销毁），再按新顺序放回去：顺序变了也不会叠行
        while rows.count():
            rows.takeAt(0)

        for key, short, full in choices:
            button = self.buttons.get(key)
            if button is None:
                button = self._make_button(key, short, full)
                self.buttons[key] = button
            else:
                button.setText(short)
                button.set_bubble(full, lambda: self._tooltip_bubble)
                button.setIcon(logo_icon(key, 16))
            rows.addWidget(button)

        target = current if current in self._names else keep[0]
        self.set_current(target)
        self._place_options()
        self._frame(0.0)
        if was_open:
            self.set_open(True)

    def _choose(self, key):
        self.header.setFocus(Qt.OtherFocusReason)
        changed = key != self.current
        self.set_current(key)
        self.set_open(False)
        if changed:
            self.selected.emit(key)

    def set_open(self, opened, animate=True):
        self.opened = bool(opened) and not self.empty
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
