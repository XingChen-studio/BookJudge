# -*- coding: utf-8 -*-
"""模型设置窗口：背景变暗 + 面板弹入，左侧提供商、右侧表单。

交互约定
--------
* 打开时按钮先弹一下（JellyToggle.bump 的手感），面板从 0.94 缩放到 1、
  同时上移 8px 淡入；背景遮罩从 0 渐到 0.42 的暗度。
* 面板里的元素跟着面板一起出现，不逐块错峰（错峰看起来是碎的）。
* 关掉时面板原地淡出、同时轻轻上浮几像素：渐隐比收缩安静，也不用抓快照，
  关闭是即时的。
* 所有动画走 springs.progress 的临界阻尼曲线，不做线性匀速。
"""
from __future__ import annotations

import threading

from PySide6.QtCore import QPoint, QRectF, Qt, QTimer, QUrl, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QCursor, QDesktopServices, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QApplication, QGraphicsOpacityEffect, QHBoxLayout,
                               QLabel, QScrollArea, QSizePolicy, QStackedWidget,
                               QVBoxLayout, QWidget)

import fluentqt
from fluentqt import Button, ComboBox, LineEdit

from .. import providers as PROV
from ..constants import APP_SUBTITLE, VERSION
from . import theme as T
from .springs import progress, reduced_motion
from .widgets import Divider, font

# 动画参数（毫秒 / 像素）
OPEN_MS = 380
CLOSE_MS = 240
# 打开时面板从下往上落位的距离；过冲会让它短暂越过 0 再回来，就是那一下「弹」。
PANEL_RISE = 18.0
DIM_ALPHA = 0.42
PANEL_W = 780
PANEL_H = 560

# 右侧模型列表分批填充：一次建这么多行，剩下的按帧补。
# 大目录（千问 190 条）一次性建完要 40ms 以上，切提供商时能看见一顿。
_FILL_CHUNK = 28

# 关于页：项目地址与两个视图各自的副标题
REPO_URL = "https://github.com/XingChen-studio/BookJudge"
SETTINGS_SUB = "选择用于审读的模型，最多 5 个。"
ABOUT_SUB = "版本信息、功能概览与开源地址。"


def _label(text, px=12.5, bold=False, key="body", wrap=False):
    lbl = QLabel(text)
    lbl.setFont(font(px, bold))
    if wrap:
        lbl.setWordWrap(True)
    lbl.setStyleSheet("color:%s;background:transparent;" % T.hex_of(key))
    return lbl


def _tint(lbl, key):
    lbl.setStyleSheet("color:%s;background:transparent;" % T.hex_of(key))


def _selected_ids():
    """当前勾选用于审读的模型 id（读注册表，失败就当没选）。"""
    try:
        return list(PROV.selected_models())
    except Exception:
        return []


def _clamp(value, low=0.0, high=1.0):
    """夹在 [low, high]：动画里到处都是 0..1 的进度，别让曲线跑出去。"""
    return low if value < low else (high if value > high else value)


def _style_scrollbar(area):
    """把滚动条画成主界面那一种：10px 槽位、圆角把手、无箭头。

    槽位常驻是为了左右两栏的卡片宽度一致；不需要滚动时把把手画成透明，
    否则会多出一条莫名其妙的竖线。
    """
    bar = area.verticalScrollBar()
    idle = bar.maximum() <= bar.minimum()
    dark = T.is_dark()
    handle = "transparent" if idle else T.hex_of("border", dark)
    w = int(T.SCROLL_GUTTER)
    bar.setStyleSheet(
        "QScrollBar:vertical{background:transparent;width:%dpx;margin:2px 0 2px 0;}"
        "QScrollBar::handle:vertical{background:%s;border-radius:%dpx;min-height:30px;}"
        "QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0px;}"
        "QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical{background:transparent;}"
        % (w, handle, w // 2))


class _EyeButton(QWidget):
    """密钥右侧的「显示 / 隐藏」小眼睛。自绘，避免依赖图标字体。"""

    toggled = Signal(bool)

    def __init__(self, shown=False, parent=None):
        super().__init__(parent)
        self.shown = bool(shown)
        self.hover = False
        self.setFixedSize(26, 26)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover, True)
        self.setToolTip("显示密钥")

    def enterEvent(self, e):
        self.hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.hover = False
        self.update()
        super().leaveEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.shown = not self.shown
            self.setToolTip("隐藏密钥" if self.shown else "显示密钥")
            self.update()
            self.toggled.emit(self.shown)
        super().mouseReleaseEvent(e)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        colour = QColor(T.hex_of("body" if self.hover else "faint"))
        p.setPen(QPen(colour, 1.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        cx, cy = self.width() / 2.0, self.height() / 2.0
        # 眼形：两段对称的二次曲线拼成杏仁形
        path = QPainterPath()
        path.moveTo(cx - 8.0, cy)
        path.quadTo(cx, cy - 6.4, cx + 8.0, cy)
        path.quadTo(cx, cy + 6.4, cx - 8.0, cy)
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        p.setBrush(colour)
        p.setPen(Qt.NoPen)
        p.drawEllipse(QRectF(cx - 2.1, cy - 2.1, 4.2, 4.2))
        if not self.shown:
            # 一道斜杠表示「已隐藏」
            p.setPen(QPen(colour, 1.4, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPoint(int(cx - 7), int(cy + 6)), QPoint(int(cx + 7), int(cy - 6)))


class _LinkLabel(QLabel):
    """可点击的地址文本：悬停加下划线、光标变手型，点击发 clicked。

    不用 HyperlinkButton 是因为它自带按钮的内边距与焦点框，在一段说明文字
    中间会显得像颗按钮；这里只要一行可点的地址。
    """

    clicked = Signal()

    def __init__(self, text, parent=None):
        super().__init__(text, parent)
        self.setCursor(QCursor(Qt.PointingHandCursor))
        self.setFont(font(12.5))
        self._color = T.hex_of("accent")
        self._apply()

    def _apply(self, underline=False):
        self.setStyleSheet("color:%s;background:transparent;%s"
                           % (self._color,
                              "text-decoration:underline;" if underline else ""))

    def set_color(self, color):
        self._color = color
        self._apply()

    def enterEvent(self, e):
        self._apply(True)
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._apply(False)
        super().leaveEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(e)


class _ProviderLogo(QWidget):
    """提供商徽标：智谱 / 千问用真实品牌图，其余不画（按需求「不显示 logo」）。"""

    MARKS = {
        "zhipu": ("智", "#3B6FF5"),
        "qwen": ("千", "#7A5CF0"),
        "deepseek": ("深", "#4D6BFE"),
    }

    def __init__(self, kind, size=26, parent=None):
        super().__init__(parent)
        self.kind = kind
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)

    def paintEvent(self, _e):
        from .model_logos import provider_logo_pixmap
        pixmap = provider_logo_pixmap(self.kind, max(12, self.width() - 4))
        if not pixmap.isNull():
            p = QPainter(self)
            p.setRenderHint(QPainter.SmoothPixmapTransform, True)
            p.drawPixmap(QRectF(2, 2, self.width() - 4, self.height() - 4),
                         pixmap, QRectF(pixmap.rect()))
            return
        mark = self.MARKS.get(self.kind)
        if not mark:
            return
        char, colour = mark
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(colour))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0, 0, -1, -1), 8, 8)
        p.setPen(QColor("#FFFFFF"))
        p.setFont(font(int(self.height() * 0.52), True))
        p.drawText(self.rect(), Qt.AlignCenter, char)


class _ProviderRow(QWidget):
    """左侧列表的一行：徽标 + 名称 + 已选模型数。"""

    clicked = Signal(str)

    def __init__(self, item, active=False, parent=None):
        super().__init__(parent)
        self.pid = item["id"]
        self.active = active
        self.hover = False
        self.setFixedHeight(40)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover, True)
        self.name = item.get("name") or item["id"]
        self.count = len(item.get("models") or [])
        self.used = len([m for m in (item.get("models") or [])
                         if m.get("id") in set(_selected_ids())])
        self.kind = item.get("kind") or "custom"
        self._hover_anim = QVariantAnimation(self)
        self._hover_anim.setDuration(140)
        self._hover_anim.valueChanged.connect(self._set_hover)
        self._hv = 0.0

    def _set_hover(self, value):
        self._hv = float(value)
        self.update()

    def enterEvent(self, e):
        self._animate(1.0)
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._animate(0.0)
        super().leaveEvent(e)

    def _animate(self, target):
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hv)
        self._hover_anim.setEndValue(target)
        self._hover_anim.start()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit(self.pid)
        super().mouseReleaseEvent(e)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 1.5, -0.5, -1.5)
        if self.active:
            p.setPen(QPen(QColor(T.hex_of("accent_border")), 1))
            p.setBrush(QColor(T.hex_of("accent_soft")))
            p.drawRoundedRect(r, 8, 8)
        elif self._hv > 0.01:
            colour = QColor(T.hex_of("card_alt"))
            colour.setAlphaF(0.85 * self._hv)
            p.setPen(Qt.NoPen)
            p.setBrush(colour)
            p.drawRoundedRect(r, 8, 8)
        # 徽标：智谱 / 千问用真实品牌图标（深色时反相），其它不画 logo
        from .model_logos import provider_logo_pixmap
        left = 10
        size = 26
        top = (self.height() - size) / 2
        pixmap = provider_logo_pixmap(self.kind, size - 4)
        if not pixmap.isNull():
            p.setRenderHint(QPainter.SmoothPixmapTransform, True)
            p.drawPixmap(QRectF(left + 2, top + 2, size - 4, size - 4), pixmap,
                         QRectF(pixmap.rect()))
            left += size + 9
        elif self.kind in _ProviderLogo.MARKS:
            char, colour = _ProviderLogo.MARKS[self.kind]
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(colour))
            p.drawRoundedRect(QRectF(left, top, size, size), 8, 8)
            p.setPen(QColor("#FFFFFF"))
            p.setFont(font(13, True))
            p.drawText(QRectF(left, top, size, size), Qt.AlignCenter, char)
            left += size + 9
        p.setPen(QColor(T.hex_of("text" if self.active else "body")))
        p.setFont(font(12.5, self.active))
        text_rect = QRectF(left, 0, self.width() - left - 64, self.height())
        metrics = p.fontMetrics()
        p.drawText(text_rect, Qt.AlignVCenter | Qt.AlignLeft,
                   metrics.elidedText(self.name, Qt.ElideRight, int(text_rect.width())))
        p.setPen(QColor(T.hex_of("accent" if self.used else "faint")))
        p.setFont(font(11))
        # 右端留 12px：行的圆角在 8px，文字贴着圆角会被切掉一截
        p.drawText(QRectF(self.width() - 58, 0, 46, self.height()),
                   Qt.AlignVCenter | Qt.AlignRight,
                   "%d/%d" % (self.used, self.count))


class _ModelRow(QWidget):
    """右侧模型列表的一行：勾选框 + 模型名 + 短名 + 删除。"""

    toggled = Signal(str)
    removed = Signal(str)

    def __init__(self, model, checked, enabled=True, parent=None):
        super().__init__(parent)
        self.model_id = model["id"]
        self.checked = bool(checked)
        self.enabled = enabled
        self.hover = False
        self.setFixedHeight(38)
        self.setCursor(Qt.PointingHandCursor if enabled else Qt.ArrowCursor)
        self.setAttribute(Qt.WA_Hover, True)
        self.title = model.get("name") or self.model_id
        self.subtitle = model.get("short") or ""

    def _on_trash(self, pos):
        return pos.x() >= self.width() - 30

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.rect().contains(
                e.position().toPoint()):
            if self._on_trash(e.position().toPoint()):
                self.removed.emit(self.model_id)
                return
            if self.enabled:
                self.toggled.emit(self.model_id)
        super().mouseReleaseEvent(e)

    def enterEvent(self, e):
        self.hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.hover = False
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self.hover and self.enabled:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(T.hex_of("card_alt")))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(0, 1, -1, -1), 7, 7)
        # 勾选框：18px 圆角方块，选中时填充强调色并画对勾
        box = QRectF(6, (self.height() - 18) / 2, 18, 18)
        if self.checked:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(T.hex_of("accent")))
            p.drawRoundedRect(box, 5, 5)
            p.setPen(QPen(QColor("#FFFFFF"), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPolyline([box.topLeft() + QPoint(4, 9),
                            box.topLeft() + QPoint(7.4, 12.4),
                            box.topLeft() + QPoint(13.6, 5.6)])
        else:
            p.setPen(QPen(QColor(T.hex_of("faint" if self.enabled else "hairline")), 1.3))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(box, 5, 5)
        text_left = 34
        p.setPen(QColor(T.hex_of("text" if self.enabled else "faint")))
        p.setFont(font(12.5))
        metrics = p.fontMetrics()
        room = self.width() - text_left - 118
        p.drawText(QRectF(text_left, 0, room, self.height()),
                   Qt.AlignVCenter | Qt.AlignLeft,
                   metrics.elidedText(self.title, Qt.ElideRight, int(room)))
        if self.subtitle and self.subtitle != self.title:
            p.setPen(QColor(T.hex_of("faint")))
            p.setFont(font(11))
            p.drawText(QRectF(self.width() - 118, 0, 84, self.height()),
                       Qt.AlignVCenter | Qt.AlignRight, self.subtitle)
        # 删除：常驻但很淡，悬停时变亮——不占位置，不打断阅读
        if self.hover and self.enabled:
            cx = self.width() - 16
            cy = self.height() / 2.0
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(T.hex_of("hairline")))
            p.drawEllipse(QRectF(cx - 9, cy - 9, 18, 18))
            p.setPen(QPen(QColor(T.hex_of("bad")), 1.5, Qt.SolidLine,
                          Qt.RoundCap, Qt.RoundJoin))
            p.drawLine(QPoint(int(cx - 3.4), int(cy - 3.4)),
                       QPoint(int(cx + 3.4), int(cy + 3.4)))
            p.drawLine(QPoint(int(cx + 3.4), int(cy - 3.4)),
                       QPoint(int(cx - 3.4), int(cy + 3.4)))


class _Backdrop(QWidget):
    """遮罩：只负责变暗，点击空白关闭。"""

    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.alpha = 0.0
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, False)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(6, 10, 16, int(255 * self.alpha)))

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(e)


class SettingsWindow(QWidget):
    """整窗覆盖式设置面板（非独立窗口，跟着主窗口一起缩放）。"""

    changed = Signal()          # 模型选择 / Key / 提供商变动，通知主窗口刷新侧栏
    closed = Signal()
    # 网络回调：在工作线程里 emit，Qt 自动排队到主线程执行槽函数。
    # 之前用 QTimer.singleShot 在工作线程里排期，定时器根本没有事件循环，
    # 于是「获取模型 / 测试连接」永远不回来——按钮卡死、结果不刷新。
    _fetch_done = Signal(str, bool, str, int)
    _test_done = Signal(bool, str)

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.hide()
        self._closing = False
        self._pid = "zhipu"
        self._rows = {}
        self._model_rows = []
        self._busy = False
        # 模型列表分批填充的状态。gen 用来作废上一轮没跑完的定时器：
        # 快速连续切提供商时，旧的一批必须立刻停手，否则会往新列表里插旧行。
        self._fill_gen = 0
        self._fill_models = []
        self._fill_index = 0
        self._fill_chosen = set()
        self._fill_timer = QTimer(self)
        self._fill_timer.setSingleShot(True)
        self._fill_timer.setInterval(0)
        self._fill_timer.timeout.connect(self._fill_tick)
        self._name_timer = QTimer(self)
        self._name_timer.setSingleShot(True)
        self._name_timer.setInterval(280)
        self._name_timer.timeout.connect(self._commit_name)
        # 面板内元素的错峰入场表：_build() 里就会往里登记，必须先于构建初始化。
        self._entrances = []
        # 关于页的标签登记表：换主题时统一改字色
        self._about_labels = []
        self._about_entrances = []
        self._view = "settings"

        self.backdrop = _Backdrop(self)
        self.backdrop.clicked.connect(self.close_panel)

        self.panel = _Panel(self)
        self.panel.setFixedSize(PANEL_W, PANEL_H)
        # 面板只做「淡入 + 带过冲的上移」：不逐帧改尺寸，表单文字就不会重排抖动。
        self._panel_opacity = QGraphicsOpacityEffect(self.panel)
        self._panel_opacity.setOpacity(1.0)
        self._panel_opacity.setEnabled(False)
        self.panel.setGraphicsEffect(self._panel_opacity)

        lay = QVBoxLayout(self.panel)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self._build(lay)

        self._anim = QVariantAnimation(self)
        self._anim.valueChanged.connect(self._frame)
        self._anim.finished.connect(self._settle)

        self._close_anim = QVariantAnimation(self)
        self._close_anim.valueChanged.connect(self._close_frame)
        self._close_anim.finished.connect(self._close_settle)

        self._fetch_done.connect(self._after_fetch)
        self._test_done.connect(self._after_test)

        T.theme_bus.changed.connect(self._restyle)

    # ---------------- 构建 ----------------
    def _build(self, lay):
        header = QWidget(self.panel)
        head = QHBoxLayout(header)
        head.setContentsMargins(22, 18, 14, 14)
        head.setSpacing(10)
        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(2)
        self.lbl_title = _label("设置", 17, True, "text")
        self.lbl_sub = _label("选择用于审读的模型，最多 5 个。", 11.5, False, "dim")
        col.addWidget(self.lbl_title)
        col.addWidget(self.lbl_sub)
        head.addLayout(col, 1)
        self.btn_about = Button("关于", header)
        self.btn_about.setFluentStyle(Button.ButtonStyle.Subtle)
        self.btn_about.setToolTip("查看软件介绍与开源地址")
        self.btn_about.clicked.connect(self._toggle_view)
        head.addWidget(self.btn_about, 0)
        self.btn_open_cfg = Button("打开配置文件", header)
        self.btn_open_cfg.setFluentStyle(Button.ButtonStyle.Subtle)
        self.btn_open_cfg.clicked.connect(self._open_config)
        head.addWidget(self.btn_open_cfg, 0)
        self.btn_close = Button("关闭", header)
        self.btn_close.setFluentStyle(Button.ButtonStyle.Subtle)
        self.btn_close.clicked.connect(self.close_panel)
        head.addWidget(self.btn_close, 0)
        lay.addWidget(header)
        lay.addWidget(Divider())

        body = QWidget(self.panel)
        body_lay = QHBoxLayout(body)
        body_lay.setContentsMargins(14, 12, 14, 14)
        body_lay.setSpacing(12)

        # 左：提供商列表（可滚动）
        nav = QWidget(body)
        nav.setFixedWidth(236)
        nav_lay = QVBoxLayout(nav)
        nav_lay.setContentsMargins(0, 0, 0, 0)
        nav_lay.setSpacing(6)
        nav_lay.addWidget(_label("提供商", 11.5, True, "dim"))
        self.nav_scroll = QScrollArea(nav)
        self.nav_scroll.setFrameShape(QScrollArea.NoFrame)
        self.nav_scroll.setStyleSheet("background:transparent;")
        self.nav_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.nav_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.nav_scroll.setWidgetResizable(True)
        holder = QWidget()
        holder.setStyleSheet("background:transparent;")
        self._nav_layout = QVBoxLayout(holder)
        # 右侧留 6px 给滚动条，否则行尾的模型数会被压到看不见
        self._nav_layout.setContentsMargins(0, 0, 6, 0)
        self._nav_layout.setSpacing(2)
        self._nav_layout.addStretch(1)
        self.nav_scroll.setWidget(holder)
        nav_lay.addWidget(self.nav_scroll, 1)
        self.btn_add = Button("+ 添加自定义提供商", nav)
        self.btn_add.setFluentStyle(Button.ButtonStyle.Standard)
        self.btn_add.setFixedHeight(32)
        self.btn_add.clicked.connect(self._start_custom)
        nav_lay.addWidget(self.btn_add)
        body_lay.addWidget(nav)

        # 右：表单
        right = QWidget(body)
        right_lay = QVBoxLayout(right)
        right_lay.setContentsMargins(0, 0, 0, 0)
        right_lay.setSpacing(10)
        self.lbl_prov = _label("智谱 AI", 14, True, "text")
        right_lay.addWidget(self.lbl_prov)
        self.lbl_hint = _label("", 11.5, False, "dim", wrap=True)
        right_lay.addWidget(self.lbl_hint)

        self.field_name = self._field(right_lay, "显示名称",
                                      placeholder="例如：我的中转站")
        self.field_name.edit.textChanged.connect(self._on_name_edited)
        self.field_key = self._field(right_lay, "API 密钥", secret=True)
        self.field_base = self._field(right_lay, "API 地址",
                                      placeholder="https://gateway.example/v1")
        self.field_proto = QWidget(right)
        proto_lay = QVBoxLayout(self.field_proto)
        proto_lay.setContentsMargins(0, 0, 0, 0)
        proto_lay.setSpacing(4)
        proto_lay.addWidget(_label("API 协议", 11.5, True, "dim"))
        self.cmb_proto = ComboBox(self.field_proto)
        self.cmb_proto.addItems(["OpenAI Chat Completions"])
        proto_lay.addWidget(self.cmb_proto)
        right_lay.addWidget(self.field_proto)

        # 按钮行包一层 QWidget：布局对象没法挂 QGraphicsOpacityEffect，
        # 想让它参与错峰入场就必须有真实控件。
        self._actions = QWidget(right)
        actions = QHBoxLayout(self._actions)
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(8)
        self.btn_fetch = Button("获取可用模型", self._actions)
        self.btn_fetch.setFluentStyle(Button.ButtonStyle.Standard)
        self.btn_fetch.clicked.connect(self._fetch_models)
        actions.addWidget(self.btn_fetch, 0)
        self.btn_test = Button("测试连接", self._actions)
        self.btn_test.setFluentStyle(Button.ButtonStyle.Standard)
        self.btn_test.clicked.connect(self._test)
        actions.addWidget(self.btn_test, 0)
        # 与上面两个同一套样式：之前用的是 Subtle，看起来像另一套控件
        self.btn_del = Button("删除提供商", self._actions)
        self.btn_del.setFluentStyle(Button.ButtonStyle.Standard)
        self.btn_del.clicked.connect(self._remove_provider)
        actions.addWidget(self.btn_del, 0)
        actions.addStretch(1)
        right_lay.addWidget(self._actions)

        self.lbl_status = _label("", 11.5, False, "dim", wrap=True)
        right_lay.addWidget(self.lbl_status)

        self._models_head = QWidget(right)
        models_head = QHBoxLayout(self._models_head)
        models_head.setContentsMargins(0, 0, 0, 0)
        models_head.setSpacing(8)
        self.lbl_models = _label("模型目录", 11.5, True, "dim")
        models_head.addWidget(self.lbl_models, 0)
        models_head.addStretch(1)
        self.lbl_count = _label("已选 0 / 5", 11.5, False, "dim")
        models_head.addWidget(self.lbl_count, 0)
        right_lay.addWidget(self._models_head)

        self.model_scroll = QScrollArea(right)
        self.model_scroll.setFrameShape(QScrollArea.NoFrame)
        self.model_scroll.setStyleSheet("background:transparent;")
        self.model_scroll.setWidgetResizable(True)
        self.model_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.model_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.model_holder = QWidget()
        self.model_holder.setStyleSheet("background:transparent;")
        self._model_layout = QVBoxLayout(self.model_holder)
        self._model_layout.setContentsMargins(0, 0, 0, 0)
        self._model_layout.setSpacing(0)
        self._model_layout.addStretch(1)
        self.model_scroll.setWidget(self.model_holder)
        right_lay.addWidget(self.model_scroll, 1)

        body_lay.addWidget(right, 1)

        # 设置与关于叠在同一个位置：面板尺寸不变，切换时只换当前页，
        # 所以不会出现「窗口弹一下再重新排版」的跳动。
        self._page_settings = body
        self._page_about = self._build_about()
        self._stack = QStackedWidget(self.panel)
        self._stack.setStyleSheet("background:transparent;")
        self._stack.addWidget(self._page_settings)
        self._stack.addWidget(self._page_about)
        lay.addWidget(self._stack, 1)

        # 面板内的主要分块。进场不再逐块错峰（整窗一起弹），
        # 这张表只用来在打开时清掉可能残留的透明度效果器。
        self._entrances = [
            header, nav, self.lbl_prov, self.lbl_hint,
            self.field_name, self.field_key, self.field_base, self.field_proto,
            self._actions, self.lbl_status, self._models_head, self.model_scroll,
        ]
        self._right = right
        self._header = header

    def _chip(self, text, parent):
        """版本号胶囊：浅色底 + 圆角，和卡片里的小标签同一套观感。"""
        chip = QLabel(text, parent)
        chip.setFont(font(11.5, True))
        chip.setAlignment(Qt.AlignCenter)
        chip.setFixedHeight(22)
        chip.setStyleSheet(
            "color:%s;background:%s;border-radius:11px;padding:0 10px;"
            % (T.hex_of("accent"), T.hex_of("accent_soft")))
        return chip

    def _section(self, lay, title, parent):
        """小节标题：上方留一点空，把「关于」拆成几段可读的内容。"""
        lbl = _label(title, 11.5, True, "dim")
        lay.addSpacing(6)
        lay.addWidget(lbl)
        self._about_labels.append((lbl, "dim"))
        return lbl

    def _build_about(self):
        """关于视图：软件介绍 + 功能概览 + 开源地址。

        尺寸与设置视图完全一致（都是 body 那一块），所以两页可以叠在
        QStackedWidget 里互相切换，面板不会因为内容多少而改高度。
        """
        page = QWidget(self.panel)
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = QScrollArea(page)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setStyleSheet("background:transparent;")
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        holder = QWidget()
        holder.setStyleSheet("background:transparent;")
        scroll.setWidget(holder)
        outer.addWidget(scroll, 1)

        lay = QVBoxLayout(holder)
        lay.setContentsMargins(22, 14, 22, 18)
        lay.setSpacing(10)

        # —— 抬头：名字 + 版本 + 一句话定位 ——
        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(8)
        name = _label("书评官 BookJudge", 20, True, "text")
        title_row.addWidget(name, 0)
        chip = self._chip("v" + VERSION, holder)
        title_row.addWidget(chip, 0, Qt.AlignVCenter)
        title_row.addStretch(1)
        lay.addLayout(title_row)
        self._about_labels.append((name, "text"))

        slogan = _label(APP_SUBTITLE, 13, False, "text")
        lay.addWidget(slogan)
        self._about_labels.append((slogan, "text"))

        intro = _label(
            "一个用来判断一本 txt 书（或任意长文本）写得好不好的小工具："
            "选一个文件，程序自动从五个维度打分，给出综合评分与等级结论，"
            "并列出亮点、问题与改进建议。所有结论都带数值与口径，"
            "点开就能看到这个分数是怎么来的。", 12.5, False, "dim", wrap=True)
        lay.addWidget(intro)
        self._about_labels.append((intro, "dim"))

        # —— 功能概览 ——
        self._section(lay, "功能概览", holder)
        feats = [
            ("五维评分 · 综合结论",
             "文笔、结构、人物、情节、立意五个维度各自打分，加权成综合分并映射到"
             "好书 / 一般 / 差三档，同时给出亮点与问题清单。"),
            ("情感曲线 · 阴阳句",
             "逐段计算情感值画出全文曲线，标出明褒实贬、反问带刺的阴阳句，"
             "并判断全书情感走向是否跌宕起伏。"),
            ("六维文学鉴赏 · 评价角度地图",
             "情节张力、人物塑造、场景质感、主题立意、情感共鸣、叙事节奏；"
             "8 个大角度、50 个可解释指标，每个都写明取分区间与算法口径。"),
            ("AI 通读 · 可换模型",
             "接入智谱 GLM、阿里云百炼千问、DeepSeek 或任意 OpenAI 兼容接口，"
             "让模型通读全文给出内容概览与适合人群；也可以只用本地算法。"),
        ]
        for head, body_text in feats:
            item = QWidget(holder)
            item_lay = QVBoxLayout(item)
            item_lay.setContentsMargins(0, 2, 0, 2)
            item_lay.setSpacing(2)
            h = _label(head, 12.5, True, "text")
            b = _label(body_text, 12, False, "dim", wrap=True)
            item_lay.addWidget(h)
            item_lay.addWidget(b)
            lay.addWidget(item)
            self._about_labels.append((h, "text"))
            self._about_labels.append((b, "dim"))
            self._about_entrances.append(item)

        # —— 开源地址 ——
        self._section(lay, "开源地址", holder)
        repo_row = QWidget(holder)
        repo_lay = QHBoxLayout(repo_row)
        repo_lay.setContentsMargins(0, 0, 0, 0)
        repo_lay.setSpacing(10)
        link = _LinkLabel(REPO_URL, repo_row)
        link.clicked.connect(self._open_repo)
        repo_lay.addWidget(link, 0)
        btn_open = Button("在浏览器中打开", repo_row)
        btn_open.setFluentStyle(Button.ButtonStyle.Standard)
        btn_open.setFixedHeight(30)
        btn_open.clicked.connect(self._open_repo)
        repo_lay.addWidget(btn_open, 0)
        btn_copy = Button("复制地址", repo_row)
        btn_copy.setFluentStyle(Button.ButtonStyle.Subtle)
        btn_copy.setFixedHeight(30)
        btn_copy.clicked.connect(self._copy_repo)
        repo_lay.addWidget(btn_copy, 0)
        # 按钮紧跟地址，不要被弹簧推到面板右缘：地址很长，拉开后两者
        # 看着像分属两块内容。
        repo_lay.addStretch(1)
        lay.addWidget(repo_row)
        self._repo_link = link
        self._repo_buttons = (btn_open, btn_copy)
        self._about_entrances.append(repo_row)

        note = _label("项目以开源方式维护，欢迎提交问题与建议。", 11.5, False, "dim",
                      wrap=True)
        lay.addWidget(note)
        self._about_labels.append((note, "dim"))
        self._about_entrances.append(note)

        lay.addStretch(1)
        # 抬头三行也参与错峰：整页从上到下依次浮现
        self._about_entrances.insert(0, slogan)
        self._about_entrances.insert(0, name)
        return page

    # ---------------- 设置 / 关于 两个视图 ----------------
    def show_settings(self):
        self._set_view("settings")

    def show_about(self):
        self._set_view("about")

    def _toggle_view(self):
        self._set_view("about" if self._view == "settings" else "settings")

    def _set_view(self, view, animate=True):
        """切换当前页。两页叠在同一块区域，面板几何完全不变。

        切页时不做逐块错峰：设置窗口的入场是「整窗弹簧」，页内再错峰会和
        面板的位移打架。这里只把可能残留的透明度效果器清掉。
        """
        view = "about" if view == "about" else "settings"
        self._view = view
        about = view == "about"
        self._stack.setCurrentWidget(self._page_about if about else self._page_settings)
        self.lbl_title.setText("关于" if about else "设置")
        self.lbl_sub.setText(ABOUT_SUB if about else SETTINGS_SUB)
        self.btn_open_cfg.setVisible(not about)
        self.btn_about.setText("返回设置" if about else "关于")
        self.btn_about.setToolTip("回到提供商与模型设置" if about
                                  else "查看软件介绍与开源地址")
        if animate:
            self._entrance_start()

    def _open_repo(self):
        QDesktopServices.openUrl(QUrl(REPO_URL))

    def _copy_repo(self):
        QApplication.clipboard().setText(REPO_URL)
        self._set_status("开源地址已复制：%s" % REPO_URL, "ok")

    def _field(self, lay, title, placeholder="", secret=False):
        box = QWidget(self.panel)
        box_lay = QVBoxLayout(box)
        # 顶部留 4px：标题与上一行的说明文字之间需要一点呼吸，否则像贴在一起
        box_lay.setContentsMargins(0, 4, 0, 0)
        box_lay.setSpacing(5)
        box_lay.addWidget(_label(title, 11.5, True, "dim"))
        edit = LineEdit(box)
        if placeholder:
            # 占位提示而不是预填值：示例地址不该被当成用户已经填好的内容
            edit.setPlaceholderText(placeholder)
        edit.setFixedHeight(34)
        box_lay.addWidget(edit)
        lay.addWidget(box)
        box.edit = edit
        box.eye = None
        if secret:
            eye = _EyeButton(False, edit)
            try:
                edit.setTrailingWidget(eye, fluentqt.WidgetOwnership.Reparented)
            except Exception:
                eye.setParent(box)
            eye.toggled.connect(lambda shown, e=edit: self._set_secret(e, shown))
            box.eye = eye
            edit.setEchoMode(LineEdit.EchoMode.Password)
        return box

    def _set_secret(self, edit, shown):
        """切换密钥的可见性：只改回显模式，不碰文本。"""
        edit.setEchoMode(LineEdit.EchoMode.Normal if shown
                         else LineEdit.EchoMode.Password)

    # ---------------- 数据渲染 ----------------
    def _rebuild_nav(self):
        for row in self._rows.values():
            row.setParent(None)
            row.deleteLater()
        self._rows = {}
        items = PROV.providers()
        for i, item in enumerate(items):
            row = _ProviderRow(item, active=item["id"] == self._pid)
            row.clicked.connect(self.select_provider)
            self._nav_layout.insertWidget(i, row)
            self._rows[item["id"]] = row
        self._style_scrolls()

    def _style_scrolls(self):
        for area in (getattr(self, "nav_scroll", None),
                     getattr(self, "model_scroll", None)):
            if area is not None:
                _style_scrollbar(area)

    def select_provider(self, pid):
        self._pid = pid
        chosen_ids = set(_selected_ids())
        for key, row in self._rows.items():
            row.active = key == pid
            item = PROV.provider(key) or {}
            models = item.get("models") or []
            row.count = len(models)
            row.used = len([m for m in models if m.get("id") in chosen_ids])
            row.update()
        self._load_provider()

    def _load_provider(self):
        item = PROV.provider(self._pid)
        if not item:
            return
        custom = item.get("kind") == "custom"
        self.lbl_prov.setText(item.get("name") or item["id"])
        if custom:
            self.lbl_hint.setText("连接中转站、自部署服务或其他兼容 OpenAI 的接口，"
                                  "需填写 API 地址、协议和模型。")
        else:
            self.lbl_hint.setText("填写 API 密钥即可使用该提供商的模型。")
        self.field_name.setVisible(custom)
        self.field_name.edit.setText(item.get("name") or "")
        self.field_key.edit.setText(item.get("api_key") or "")
        self.field_base.edit.setText(item.get("base") or "")
        self.field_base.setVisible(custom)
        self.field_proto.setVisible(custom)
        self.btn_del.setVisible(custom)
        self._rebuild_models()
        self._set_status("", "dim")

    def _rebuild_models(self):
        # 作废上一轮没跑完的分批填充：快速连点提供商时，旧的一批必须立刻
        # 停手，否则会往新列表里插上一家的行。
        self._fill_gen += 1
        self._fill_timer.stop()
        for row in self._model_rows:
            row.setParent(None)
            row.deleteLater()
        self._model_rows = []
        item = PROV.provider(self._pid) or {"models": []}
        self._fill_models = list(item.get("models") or [])
        self._fill_index = 0
        # 切提供商先回到列表顶部，否则会停在上一家的滚动位置
        self.model_scroll.verticalScrollBar().setValue(0)
        self._refresh_count()
        if self._fill_models:
            self._fill_tick()          # 首屏先给一批，剩下的按帧补
        self._style_scrolls()

    def _fill_tick(self):
        """补一批模型行。

        千问有 190 个模型，一次性建完要 40ms 以上，切换提供商时能看见一顿。
        这里每帧只建 _FILL_CHUNK 行，滚动条随着长出来，视觉上是连续加载。
        """
        if self._fill_index >= len(self._fill_models):
            return
        gen = self._fill_gen
        # 每批都重新读勾选状态：填充过程中用户可能已经点过某一行
        chosen = set(PROV.selected_models())
        holder = self.model_holder
        holder.setUpdatesEnabled(False)
        try:
            end = min(self._fill_index + _FILL_CHUNK, len(self._fill_models))
            for i in range(self._fill_index, end):
                model = self._fill_models[i]
                row = _ModelRow(model, model["id"] in chosen)
                row.toggled.connect(self._toggle_model)
                row.removed.connect(self._remove_model)
                self._model_layout.insertWidget(i, row)
                self._model_rows.append(row)
            self._fill_index = end
        finally:
            holder.setUpdatesEnabled(True)
        if gen != self._fill_gen:      # 中途换了提供商，这一轮作废
            return
        if self._fill_index < len(self._fill_models):
            self._fill_timer.start()
        else:
            self._fill_models = []
            self._style_scrolls()

    def _refresh_count(self):
        used = len(PROV.selected_models())
        self.lbl_count.setText("已选 %d / %d" % (used, PROV.MAX_SELECTED))
        _tint(self.lbl_count, "warn" if used >= PROV.MAX_SELECTED else "dim")

    def _set_status(self, text, key="dim"):
        self.lbl_status.setText(text)
        _tint(self.lbl_status, key)

    # ---------------- 动作 ----------------
    def _toggle_model(self, model_id):
        ok, msg = PROV.toggle_selected(model_id)
        if not ok:
            self._set_status(msg, "warn")
            return
        chosen = set(PROV.selected_models())
        for row in self._model_rows:
            row.checked = row.model_id in chosen
            row.update()
        self._refresh_count()
        chosen_ids = set(chosen)
        for row in self._rows.values():
            item = PROV.provider(row.pid)
            models = (item or {}).get("models") or []
            row.count = len(models)
            row.used = len([m for m in models if m.get("id") in chosen_ids])
            row.update()
        self._set_status("", "dim")
        self.changed.emit()

    def _remove_model(self, model_id):
        ok, msg = PROV.remove_model(self._pid, model_id)
        self._set_status(msg, "dim" if ok else "warn")
        if not ok:
            return
        self._rebuild_models()
        self._rebuild_nav()
        for key, row in self._rows.items():
            row.active = key == self._pid
            row.update()
        self.changed.emit()

    def _save_key(self):
        if self._busy:
            return
        PROV.set_api_key(self._pid, self.field_key.edit.text())
        if self.field_base.isVisible():
            PROV.set_base(self._pid, self.field_base.edit.text())
        if self.field_name.isVisible():
            PROV.set_name(self._pid, self.field_name.edit.text())
        self.changed.emit()

    def _fetch_models(self):
        if self._busy:
            return
        self._save_key()
        self._begin_busy("正在从上游获取模型…", "获取中…")
        pid = self._pid

        def work():
            ok, models, msg = False, [], "获取失败"
            try:
                ok, models, msg = PROV.fetch_models(pid)
                if ok:
                    before = {m["id"] for m in
                              (PROV.provider(pid) or {}).get("models") or []}
                    PROV.set_models(pid, models)
                    after = {m["id"] for m in
                             (PROV.provider(pid) or {}).get("models") or []}
                    added = len(after - before)
                    if added > 0:
                        msg = "%s，新增 %d 个" % (msg, added)
            except Exception as exc:                 # 兜底：绝不让按钮卡住
                ok, models, msg = False, [], "获取失败：%s" % (exc,)
            finally:
                self._fetch_done.emit(pid, ok, msg, len(models))

        threading.Thread(target=work, daemon=True).start()

    def _after_fetch(self, pid, ok, msg, count):
        self._end_busy()
        self._set_status(msg, "ok" if ok else "bad")
        if pid == self._pid:
            self._rebuild_models()
        self._rebuild_nav()
        for key, row in self._rows.items():
            row.active = key == self._pid
            row.update()
        if ok:
            self.changed.emit()

    def _test(self):
        if self._busy:
            return
        self._save_key()
        self._begin_busy("正在测试连接…", "测试中…")
        pid = self._pid

        def work():
            ok, msg = False, "测试失败"
            try:
                ok, msg = PROV.test_connection(pid)
            except Exception as exc:
                ok, msg = False, "测试失败：%s" % (exc,)
            finally:
                self._test_done.emit(ok, msg)

        threading.Thread(target=work, daemon=True).start()

    def _after_test(self, ok, msg):
        self._end_busy()
        self._set_status(msg, "ok" if ok else "bad")

    def _begin_busy(self, status, label):
        self._busy = True
        self._busy_label = label
        self.btn_fetch.setEnabled(False)
        self.btn_test.setEnabled(False)
        self.btn_fetch.setText(label)
        self._set_status(status, "dim")

    def _end_busy(self):
        self._busy = False
        self.btn_fetch.setText("获取可用模型")
        self.btn_fetch.setEnabled(True)
        self.btn_test.setEnabled(True)

    def _start_custom(self):
        """新增一个空白自定义提供商：名称、地址都留空，只给占位提示。"""
        name = "自定义提供商"
        existing = {p.get("name") for p in PROV.providers()}
        i = 2
        while name in existing:
            name = "自定义提供商 %d" % i
            i += 1
        PROV.add_custom(name, "", "openai", [])
        self._pid = PROV.providers()[-1]["id"]
        self._rebuild_nav()
        for key, row in self._rows.items():
            row.active = key == self._pid
            row.update()
        self._load_provider()
        self.field_name.edit.setFocus(Qt.OtherFocusReason)
        self.field_name.edit.selectAll()
        self._set_status("填写名称与 API 地址后，点「获取可用模型」。", "dim")

    def _on_name_edited(self, _text):
        """名称随手改：先即时更新左栏，停手 280ms 再落盘。"""
        row = self._rows.get(self._pid)
        if row is not None:
            row.name = self.field_name.edit.text().strip() or row.pid
            row.update()
        self.lbl_prov.setText(self.field_name.edit.text().strip() or self._pid)
        self._name_timer.start()

    def _commit_name(self):
        if not self.field_name.isVisible():
            return
        name = self.field_name.edit.text().strip()
        if not name:
            return
        PROV.set_name(self._pid, name)
        row = self._rows.get(self._pid)
        if row is not None:
            row.name = name
            row.update()
        self.changed.emit()

    def _remove_provider(self):
        item = PROV.provider(self._pid)
        if not item or item.get("kind") != "custom":
            return
        PROV.remove_provider(self._pid)
        self._pid = "zhipu"
        self._rebuild_nav()
        for key, row in self._rows.items():
            row.active = key == self._pid
            row.update()
        self._load_provider()
        self.changed.emit()

    def _open_config(self):
        try:
            import os
            os.startfile(PROV.config_path())      # noqa: S606 - 打开用户自己的配置文件
        except Exception:
            self._set_status("配置文件：%s" % PROV.config_path(), "dim")

    # ---------------- 动画 ----------------
    def open_panel(self):
        self._closing = False
        self._close_anim.stop()
        parent = self.parentWidget()
        if parent is not None:
            self.setGeometry(parent.rect())
        self.panel.show()
        self._place_panel(PANEL_RISE)
        self._rebuild_nav()
        self._load_provider()
        self._set_view("settings", animate=False)
        self.show()
        self.raise_()
        self.setFocus(Qt.OtherFocusReason)
        self._entrance_start()
        if reduced_motion():
            self._frame(1.0)
            self._settle()
            return
        self._anim.stop()
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setDuration(OPEN_MS)
        self._anim.start()

    def close_panel(self):
        if self._closing or not self.isVisible():
            return
        self._closing = True
        self._save_key()
        self._name_timer.stop()
        self._commit_name()
        self._anim.stop()
        # 关掉面板就别再补行：下一轮打开会整表重建
        self._fill_gen += 1
        self._fill_timer.stop()
        if reduced_motion():
            self.panel.show()
            self.hide()
            self._closing = False
            self.closed.emit()
            return
        # 渐隐：面板原地淡出并轻轻上浮，不改几何，里面的布局不会重排。
        self._panel_opacity.setEnabled(True)
        self._panel_opacity.setOpacity(1.0)
        self._close_anim.stop()
        self._close_anim.setStartValue(0.0)
        self._close_anim.setEndValue(1.0)
        self._close_anim.setDuration(CLOSE_MS)
        self._close_anim.start()

    def _close_frame(self, value):
        t = float(value)
        # 先快后慢：起手就压到半透明，尾巴慢慢收干净，看着像「化掉」
        eased = progress(t, shape="in", velocity=1.2, rate=6.0)
        self._panel_opacity.setOpacity(max(0.0, 1.0 - eased))
        self.backdrop.alpha = DIM_ALPHA * (1.0 - eased)
        self.backdrop.update()
        # 上浮 6px：只挪面板自身、不改尺寸，里面的控件不会重排
        self._place_panel(-6.0 * eased)

    def _close_settle(self):
        self._panel_opacity.setOpacity(1.0)
        self.hide()
        self._closing = False
        self.closed.emit()

    def _frame(self, value):
        # 只处理「打开」：关闭走 _close_frame，两条曲线不能共用同一个 t，
        # 否则 t=1 时透明度归零、t→0 又回到全亮，看起来就是闪一下再消失。
        t = float(value)
        # 整窗弹簧：位移与透明度都跟着这条带过冲的曲线走，落位时回弹一下。
        # 元素不再各自淡入，所以这里是唯一的速度来源。
        eased = progress(t, velocity=2.8, bounce=0.30, rate=5.6)
        self.backdrop.alpha = DIM_ALPHA * min(1.0, max(0.0, progress(t, velocity=1.6)))
        self._panel_opacity.setOpacity(min(1.0, max(0.0, eased * 1.15)))
        self._panel_opacity.setEnabled(True)
        self.backdrop.update()
        self._place_panel(PANEL_RISE * (1.0 - eased))

    def _place_panel(self, rise=0.0):
        parent = self.parentWidget()
        w = parent.width() if parent else self.width()
        h = parent.height() if parent else self.height()
        self.panel.move((w - PANEL_W) // 2,
                        (h - PANEL_H) // 2 + round(rise))

    def _entrance_start(self):
        """整窗一起进场：不做逐块错峰。

        以前这里给 12 块各挂一个 QGraphicsOpacityEffect、按 55ms 递进延迟
        淡入，看起来是「元素一个个蹦出来」。现在所有元素同时在场，动效只
        由面板本身承担——弹一下（弹簧回弹）+ 淡入，元素跟着面板一起走。
        """
        for widget in self._entrances:
            widget.setGraphicsEffect(None)
        for widget in self._about_entrances:
            widget.setGraphicsEffect(None)

    def _settle(self):
        self._frame(1.0)

    # ---------------- 事件 ----------------
    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.backdrop.setGeometry(self.rect())
        if self._anim.state() != QVariantAnimation.Running and not self._closing:
            self._place_panel(0.0)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.close_panel()
            e.accept()
            return
        super().keyPressEvent(e)

    def _restyle(self):
        for lbl in (self.lbl_title, self.lbl_sub, self.lbl_prov, self.lbl_hint,
                    self.lbl_status, self.lbl_models, self.lbl_count):
            key = "text" if lbl is self.lbl_title or lbl is self.lbl_prov else "dim"
            _tint(lbl, key)
        for row in self._rows.values():
            row.update()
        for row in self._model_rows:
            row.update()
        for lbl, key in self._about_labels:
            _tint(lbl, key)
        self._repo_link.set_color(T.hex_of("accent"))
        self._style_scrolls()
        self.panel.update()


class _Panel(QWidget):
    """面板本体：圆角卡片 + 柔和阴影，自绘，避免 QSS 圆角裁切子控件。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_NoSystemBackground, True)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        # 阴影：外扩两圈低透明度描边，比 QGraphicsDropShadowEffect 便宜且不糊字
        for i, alpha in ((3, 14), (2, 22), (1, 34)):
            p.setPen(QPen(QColor(6, 10, 18, alpha), 1))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(r.adjusted(-i, -i, i, i), T.RADIUS_PANEL + i,
                              T.RADIUS_PANEL + i)
        p.setPen(QPen(QColor(T.hex_of("border")), 1))
        p.setBrush(QColor(T.hex_of("card")))
        p.drawRoundedRect(r, T.RADIUS_PANEL, T.RADIUS_PANEL)
        # 顶部一条极淡的高光，让卡片有「浮起来」的厚度
        path = QPainterPath()
        path.addRoundedRect(r, T.RADIUS_PANEL, T.RADIUS_PANEL)
        p.setClipPath(path)
        grad = QColor(T.hex_of("card_alt"))
        grad.setAlpha(70)
        p.fillRect(QRectF(r.left(), r.top(), r.width(), 46), grad)
