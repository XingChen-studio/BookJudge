# -*- coding: utf-8 -*-
"""FluentQt 版主窗口。

结构对齐 Fluent-Qt Gallery：
- 标题栏（TitleBar，44px）承载应用身份、文件路径、编码与「开始分析」，
  以及左侧的导航折叠按钮——它是整窗唯一的集成 dock；
- NavigationView 左侧使用同一组导航按钮，展开和收起时共用图标位置；
- 侧栏底部承载在线 AI / 模型 / 深色模式等设置。

窗口底色由 _Backdrop 自绘（不用 Mica）：Mica 的明暗由系统决定，
不跟随 fluentqt.set_theme()，深色模式下会露出浅色材质。
"""
from __future__ import annotations

import os
import multiprocessing
import sys
import time

from PySide6.QtCore import (QEvent, QPoint, QPointF, QPropertyAnimation,
                            QRect, QRectF, QSize, Qt, QThread, QTimer,
                            Signal, QVariantAnimation)
from PySide6.QtGui import (QBrush, QColor, QKeySequence, QPainter, QPen,
                           QPixmap, QShortcut)
from PySide6.QtWidgets import (QApplication, QFileDialog, QGraphicsOpacityEffect,
                               QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout,
                               QWidget)

import fluentqt
from fluentqt import (Button, ComboBox, Divider, FontRole, LineEdit,
                      NavigationView, ProgressBar, Window)

from ..analyzer import analyze_text, _analysis_worker_main, supports_process_analysis
from ..constants import (APP_SUBTITLE, APP_TITLE, SELFTEST_TEXT, VERSION,
                         fmt_size)
from ..fileio import ENCODING_CHOICES, read_text_file
from .. import glm_client as GLM
from . import brand, glyphs, theme as T
from .motion import BackgroundNavigation, ParticleLayer, StartupOverlay
from .model_picker import ModelPicker
from .submit_morph import SubmitMorph
from .pages import (AnglesPage, AspectsPage, ContentPage, DetailPage, DiagPage,
                    EditorialPage, EmotionPage, EmptyPage, ReportPage, SuitPage,
                    Txt, _toast)
from .skeleton import SkeletonPage
from .tooltip import ToolTipBubble
from .tween import ProgressTween
from .widgets import Card, JellyToggle, font
from .springs import reduced_motion
from .transitions import SettingsDisclosure, SettingsRow, ThemeSweep

# 内容页在导航栏里的名字与图标。顺序即导航顺序，报告原文固定在最后。
NAV_ITEMS = [
    ("维度得分", "Grid"),
    ("角度地图", "MapPin"),
    ("内容概览", "People"),
    ("情感曲线", "Heart"),
    ("鉴赏维度", "Star"),
    ("适合人群", "Group"),
    ("编辑总评", "Edit"),
    ("诊断建议", "Shield"),
    ("报告原文", "Document"),
]

TITLE_BAR_HEIGHT = 44
# 标题栏里所有可操作控件统一这个高度（按钮 / 输入框 / 下拉框 / 折叠钮）。
# 原来按钮 28、输入框 32，同一行里按钮看着像陷进去一截。
_BAR_H = 32
_COMPACT_PANE = 20 + 2 * T.SPACE_1
_EXPANDED_PANE = 232
# 进度条量程。100 格时补间只能落在整格上，看着还是一跳一跳；
# 1000 格才能把亚百分比的中间态画出来。
_BAR_STEPS = 1000
# 内容面板的不透明度：204 ≈ 80%。光带本身已经是细小的短弧（不是横贯
# 全宽的大色块），这个透明度既能让它隐约流动，又不会影响正文阅读；
# 卡片本身仍是完全不透明的白底，正文永远落在卡片上。
_PANEL_ALPHA = 204
# 从图标栏出发：先展开宽度，再淡入文字；反向沿同一时间轴播放。
_PANE_MS = 280
_PANE_WIDTH_PHASE = 2 / 3
# 骨架屏交接：每块错开 60ms 依次浮现，单块 300ms 完成（淡入 + 上移 8px）。
_HANDOVER_STEP = 60
_HANDOVER_MS = 300
# 内容不推迟起步。曾经让内容晚 110ms、骨架先退干净，结果是骨架 65ms 就没了、
# 内容 110ms 才开始浮，中间空了四十多毫秒——那才是真正的「闪白」。正确做法
# 是两层同时起步，但骨架用更短的时长（见 _play_handover 里的 _hide_curtain）：
# 两个 OutQuint 一起跑，骨架 160ms 走完、内容 300ms 走完，前 80ms 内容已经
# 过半、骨架只剩不到 5%，既没有空帧，也没有长时间各占一半的双影。
_HANDOVER_DELAY = 0


def _icon(name):
    """图标名 → fluentqt.Icons 值（供 Button.setIconGlyph 使用）。"""
    if hasattr(fluentqt.Icons, name):
        return getattr(fluentqt.Icons, name)
    for fallback in ("Info", "CircleRing", "Document"):
        if hasattr(fluentqt.Icons, fallback):
            return getattr(fluentqt.Icons, fallback)
    return None


def _process_worker_entry(conn, text, path, encoding, online, model,
                          ai_enabled):
    """模块级 spawn 入口；Windows 子进程按名字重新导入本模块。"""
    return _analysis_worker_main(conn, text, path, encoding, online, model,
                                 ai_enabled)


def _import_ok_text(path):
    """导入成功提示的一行文案：文件名 + 体积。

    Toast 是单行控件，放不下完整路径（路径已经填在标题栏输入框里，不必重复），
    所以只报「哪一个文件、多大」。取不到体积时（文件刚被移走、权限不足）就只
    报文件名，不让提示本身抛异常。
    """
    name = os.path.basename(path) or path
    try:
        return "已导入 %s · %s" % (name, fmt_size(os.path.getsize(path)))
    except OSError:
        return "已导入 %s" % name


class _Backdrop(QWidget):
    """窗口底色层。

    FluentQt 的 Mica 由 DWM 按**系统**明暗合成，`fluentqt.set_theme()` 只改
    Fluent 令牌，改不动材质本身；于是切到深色时会出现「浅色材质 + 浅色文字
    不可见」的错配。这里放弃 Mica，改用 Solid 窗口 + 自绘主题底色。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAutoFillBackground(False)
        T.theme_bus.changed.connect(self.update)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), T.color("bg"))


def _backdrop_surface(parent=None):
    return _Backdrop(parent)


def _sync_fluent_palette():
    """把 FluentQt 的底色令牌对齐到本项目的调色板。"""
    spec = {
        "light": {"bgCanvas": T.hex_of("bg", False),
                  "bgLayer": T.hex_of("card", False),
                  "bgLayerAlt": T.hex_of("card_alt", False),
                  "bgSolid": T.hex_of("bg", False)},
        "dark": {"bgCanvas": T.hex_of("bg", True),
                 "bgLayer": T.hex_of("card", True),
                 "bgLayerAlt": T.hex_of("card_alt", True),
                 "bgSolid": T.hex_of("bg", True)},
    }
    try:
        fluentqt.apply_theme_overrides(spec)
    except Exception:
        pass


def _plain_label(text, px=13, bold=False, color_key="body", wrap=False):
    lb = QLabel(text)
    lb.setFont(font(px, bold))
    if wrap:
        lb.setWordWrap(True)
    lb.setStyleSheet("color:%s;background:transparent;" % T.hex_of(color_key))
    return lb


class TitleContent(QWidget):
    """标题栏内容：折叠按钮 + 应用身份 + 文件输入 + 开始分析。"""

    choose_file = Signal()
    start = Signal()
    toggle_pane = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAutoFillBackground(False)
        lay = QHBoxLayout(self)
        # 左右各留 4：折叠按钮的 32x32 热区因此正好居中在 44 高的标题栏里，
        # 也不会紧贴窗口左边缘。间距统一 8，与卡片内的 ROW_GAP 同一档。
        lay.setContentsMargins(T.SPACE_1, 0, T.SPACE_2, 0)
        lay.setSpacing(T.SPACE_2)

        self.btn_menu = Button("", self)
        self.btn_menu.setFluentStyle(Button.ButtonStyle.Subtle)
        self.btn_menu.setFluentLayout(Button.ButtonLayout.IconOnly)
        self.btn_menu.setFluentSize(Button.ButtonSize.Small)
        self.btn_menu.setIconGlyph(_icon("Menu"), 16)
        self.btn_menu.setFixedSize(_BAR_H, _BAR_H)
        self.btn_menu.setToolTip("收起 / 展开导航栏")
        self.btn_menu.clicked.connect(self.toggle_pane.emit)
        lay.addWidget(self.btn_menu)

        self.lbl_icon = QLabel(self)
        self.lbl_icon.setFixedSize(20, 20)
        self.lbl_icon.setPixmap(brand.app_pixmap(20))
        self.lbl_icon.setScaledContents(True)
        self.lbl_icon.setToolTip(APP_TITLE)
        # QLabel 默认会按 pixmap 的 DPR 再缩一次，20px 的图标会被压成 10px
        # 甚至糊成一团；显式给 20x20 的固定尺寸 + 居中，保证清晰可见。
        self.lbl_icon.setAlignment(Qt.AlignCenter)
        self.lbl_icon.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        lay.addWidget(self.lbl_icon)

        self.lbl_app = fluentqt.Label(APP_TITLE, self)
        self.lbl_app.setFluentTypography(FontRole.Caption)
        self.lbl_app.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.lbl_app.setFixedHeight(_BAR_H)
        lay.addWidget(self.lbl_app)

        self.edit_path = LineEdit(self)
        self.edit_path.setPlaceholderText("选择一本 txt，或把它的完整路径粘贴到这里…")
        self.edit_path.setClearButtonEnabled(True)
        self.edit_path.setFrameVisible(False)
        self.edit_path.setFixedHeight(_BAR_H)
        self.edit_path.returnPressed.connect(self.start.emit)
        lay.addWidget(self.edit_path, 1)

        self.cmb_enc = ComboBox(self)
        self.cmb_enc.addItems(ENCODING_CHOICES)
        self.cmb_enc.setCurrentIndex(0)
        self.cmb_enc.setFixedWidth(112)
        self.cmb_enc.setFixedHeight(_BAR_H)
        lay.addWidget(self.cmb_enc)

        self.btn_pick = SubmitMorph("选择文件")
        self.btn_pick.setFixedHeight(_BAR_H)
        # 先进入 morph，再由窗口打开原生文件对话框；对话框运行在同一事件循环中，
        # 因此收缩与加载环仍会持续绘制，选定结果后由窗口回报成功/失败。
        self.btn_pick.clicked.connect(self.choose_file.emit)
        lay.addWidget(self.btn_pick)

        self.btn_run = Button("开始分析", self)
        self.btn_run.setIconGlyph(_icon("Search"), 16)
        self.btn_run.setFluentLayout(Button.ButtonLayout.IconBefore)
        self.btn_run.setFluentStyle(Button.ButtonStyle.Accent)
        self.btn_run.setFluentSize(Button.ButtonSize.Small)
        self.btn_run.setFixedHeight(_BAR_H)
        self.btn_run.clicked.connect(self.start.emit)
        lay.addWidget(self.btn_run)

    def set_status(self, text, tone="dim"):
        # 状态文字不占标题栏（空间宝贵），统一走 Toast + 页面副标题。
        self.setToolTip(text or "")

    def set_busy(self, busy):
        """分析进行中：锁住输入与按钮，避免重复提交。"""
        busy = bool(busy)
        self.btn_run.setEnabled(not busy)
        self.btn_pick.setEnabled(not busy)
        self.edit_path.setEnabled(not busy)
        self.cmb_enc.setEnabled(not busy)
        self.btn_run.setText("分析中…" if busy else "开始分析")
        if not busy:
            self.btn_run.setIconGlyph(_icon("Search"), 16)


class _NavButton(QPushButton):
    """One hit target per row; only the label and row background respond to width."""

    def __init__(self, name, glyph, pane, parent):
        super().__init__(name, parent)
        self.pane = pane
        self.glyph = glyph
        # 提示文字交给窗口自己的气泡；保留 Qt 的 toolTip 属性会让系统
        # 再弹一个原生黑框，两个提示叠在一起。
        self._tip_text = name
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(T.NAV_ROW_H)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)

    def enterEvent(self, e):
        window = self.window()
        bubble = getattr(window, "_tooltip_bubble", None)
        if bubble is not None:
            anchor = QRect(self.mapToGlobal(QPoint(0, 0)), self.size())
            bubble.schedule(
                self._tip_text, anchor,
                to_right=not bool(getattr(getattr(window, "nav_pane", None),
                                         "_collapsed_tip", False)))
        return super().enterEvent(e)

    def leaveEvent(self, e):
        window = self.window()
        bubble = getattr(window, "_tooltip_bubble", None)
        if bubble is not None:
            bubble.cancel()
        return super().leaveEvent(e)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        row = QRectF(self.rect()).adjusted(4, 2, -4, -2)
        if self.isChecked() or self.underMouse() or self.hasFocus():
            p.setPen(QPen(T.color("accent"), 1) if self.hasFocus() else Qt.NoPen)
            p.setBrush(T.color("accent_soft" if self.isChecked() or self.isDown() else "card_alt"))
            p.drawRoundedRect(row, 6, 6)
        icon = glyphs.glyph_pixmap(self.glyph, 20, T.hex_of("body"))
        icon_x = (_COMPACT_PANE - 20) // 2 + 4
        p.drawPixmap(QPoint(icon_x, (self.height() - 20) // 2), icon, icon.rect())
        if self.isChecked():
            p.setPen(Qt.NoPen)
            p.setBrush(T.color("accent"))
            p.drawRoundedRect(QRectF(2, (self.height() - 16) / 2, 3, 16), 1.5, 1.5)
        if self.pane.label_opacity > 0:
            p.setOpacity(self.pane.label_opacity)
            p.setPen(T.color("text" if self.isChecked() else "body"))
            p.drawText(QRectF(_COMPACT_PANE, 0, self.width() - _COMPACT_PANE, self.height()),
                       Qt.AlignLeft | Qt.AlignVCenter, self.text())


class NavPane(QWidget):
    """一组导航项贯穿展开和收起，图标始终使用相同的绘制坐标。"""

    activated = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        self.label_opacity = 1.0
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea(self)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setStyleSheet("background: transparent;")
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll)
        rows = QWidget()
        scroll.setWidget(rows)
        rows.setAutoFillBackground(False)
        layout = QVBoxLayout(rows)
        layout.setContentsMargins(0, 4, 0, 4)
        layout.setSpacing(0)
        self._buttons = []
        for i, (name, icon) in enumerate(NAV_ITEMS):
            button = _NavButton(name, icon, self, rows)
            button.clicked.connect(lambda _=False, index=i: self._on_clicked(index))
            layout.addWidget(button)
            self._buttons.append(button)
        layout.addStretch(1)

    def _on_clicked(self, index):
        self.activated.emit(index)
        # Reconcile the native checkable state even if no result page is available.
        self.select(self._index)

    def set_label_opacity(self, opacity):
        if opacity != self.label_opacity:
            self.label_opacity = opacity
            for button in self._buttons:
                button.update()

    def select(self, index):
        self._index = index
        for i, button in enumerate(self._buttons):
            button.setChecked(i == index)

    def set_busy(self, busy):
        self.setEnabled(not busy)
        if busy and self.graphicsEffect() is None:
            effect = QGraphicsOpacityEffect(self)
            effect.setOpacity(0.55)
            self.setGraphicsEffect(effect)
        elif not busy:
            self.setGraphicsEffect(None)

    def refresh_icons(self):
        glyphs.clear_cache()
        for button in self._buttons:
            button.update()


class _GearButton(QWidget):
    """侧栏的齿轮设置按钮。

    自绘而不是用 Button：FluentQt 的按钮带内边距和最小宽度，塞进窄侧栏后
    会把「深色模式」挤到换行。这里固定 26×26，悬停时底色渐显、按下缩放
    0.90，点击后齿轮转 90° 再打开设置窗口。
    """

    clicked = Signal()

    SIZE = 26

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(self.SIZE, self.SIZE)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover, True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setToolTip("设置 · 模型与提供商")
        self.setAccessibleName("设置")
        self._hover = 0.0
        self._press = 1.0
        self._spin = 0.0
        self._hover_anim = QVariantAnimation(self)
        self._hover_anim.setDuration(160)
        self._hover_anim.valueChanged.connect(self._on_hover)
        self._press_anim = QVariantAnimation(self)
        self._press_anim.setDuration(180)
        self._press_anim.valueChanged.connect(self._on_press)
        self._spin_anim = QVariantAnimation(self)
        self._spin_anim.setDuration(520)
        self._spin_anim.valueChanged.connect(self._on_spin)

    def _on_hover(self, value):
        self._hover = float(value)
        self.update()

    def _on_press(self, value):
        self._press = float(value)
        self.update()

    def _on_spin(self, value):
        self._spin = float(value)
        self.update()

    def _animate_hover(self, target):
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover)
        self._hover_anim.setEndValue(float(target))
        self._hover_anim.start()

    def enterEvent(self, e):
        self._animate_hover(1.0)
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._animate_hover(0.0)
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._press_anim.stop()
            self._press_anim.setStartValue(self._press)
            self._press_anim.setEndValue(0.90)
            self._press_anim.start()
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._press_anim.stop()
            self._press_anim.setStartValue(self._press)
            self._press_anim.setEndValue(1.0)
            self._press_anim.start()
            if self.rect().contains(e.position().toPoint()):
                self.bump()
                self.clicked.emit()
        super().mouseReleaseEvent(e)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.bump()
            self.clicked.emit()
            e.accept()
            return
        super().keyPressEvent(e)

    def bump(self):
        """点击时齿轮转 90°：既有反馈，也不至于把齿轮转成一团模糊。"""
        if reduced_motion():
            return
        self._spin_anim.stop()
        self._spin_anim.setStartValue(0.0)
        self._spin_anim.setEndValue(1.0)
        self._spin_anim.start()

    def paintEvent(self, _e):
        import math as _m
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        cx, cy = self.width() / 2, self.height() / 2
        scale = self._press
        p.translate(cx, cy)
        p.scale(scale, scale)
        p.translate(-cx, -cy)
        if self._hover > 0.01 or self.hasFocus():
            colour = QColor(T.hex_of("accent_soft" if self.hasFocus() else "card_alt"))
            colour.setAlphaF(max(self._hover, 0.55 if self.hasFocus() else 0.0))
            p.setPen(Qt.NoPen)
            p.setBrush(colour)
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 6, 6)
        # 齿轮：一圈 8 个齿 + 中心孔，用旋转角做「咬合转动」的观感
        angle = self._spin * 90.0
        p.save()
        p.translate(cx, cy)
        p.rotate(angle)
        pen = QPen(QColor(T.hex_of("body" if self._hover > 0.4 else "dim")), 1.5,
                   Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        radius = 6.4
        for i in range(8):
            a = _m.radians(i * 45)
            p.drawLine(QPointF(_m.cos(a) * (radius - 1.6), _m.sin(a) * (radius - 1.6)),
                       QPointF(_m.cos(a) * (radius + 2.0), _m.sin(a) * (radius + 2.0)))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(0, 0), radius, radius)
        p.drawEllipse(QPointF(0, 0), 2.4, 2.4)
        p.restore()


class ProgressOverlay(QWidget):
    """分析进度浮层：一条 1% → 100% 的进度条 + 当前在做什么。

    分析是在 Worker 线程里跑的，主线程只负责把进度画出来。浮层贴在标题栏
    下方居中，鼠标事件穿透，不影响用户看页面；分析结束或失败即淡出隐藏。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setVisible(False)
        self._note = "准备中…"
        self._pct = 0.0
        self._t0 = 0.0

        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 14, 22, 16)
        lay.setSpacing(8)

        top = QHBoxLayout()
        top.setSpacing(8)
        self.lbl_note = QLabel("准备中…", self)
        self.lbl_note.setFont(font(12.5, True))
        top.addWidget(self.lbl_note, 1)
        # 百分比右侧再加一个耗时：长文本要跑几十秒，光看百分比不知道还要等多久。
        self.lbl_time = QLabel("已用 0.0 秒", self)
        self.lbl_time.setFont(font(12))
        top.addWidget(self.lbl_time, 0)
        self.lbl_pct = QLabel("0%", self)
        self.lbl_pct.setFont(font(12.5, True))
        top.addWidget(self.lbl_pct, 0)
        lay.addLayout(top)

        self.bar = ProgressBar(self)
        # 量程给到 0~1000：真实进度是 1% 一格的，100 格量程下补间只能落在
        # 整格上，看着还是一跳一跳；1000 格能把亚百分比的中间态画出来。
        self.bar.setRange(0, _BAR_STEPS)
        self.bar.setValue(0)
        try:
            self.bar.setBarWidth(200)
            self.bar.setTrackThickness(6)
            self.bar.setRailVisible(True)
        except Exception:
            pass
        lay.addWidget(self.bar)

        # 补间器：真实进度只改它的目标值，它每帧吐出「现在该画到哪」。
        self._tween = ProgressTween(self, lo=0.0, hi=100.0)
        self._tween.changed.connect(self._paint_value)

        self._clock = QTimer(self)
        self._clock.setInterval(100)
        self._clock.timeout.connect(self._tick)

        T.theme_bus.changed.connect(self._restyle)
        self._restyle()

    def _tick(self):
        if not self._t0:
            return
        try:
            self.lbl_time.setText("已用 %.1f 秒" % (time.time() - self._t0))
        except Exception:
            pass

    # -- 外观 ---------------------------------------------------------- #
    def _restyle(self):
        dark = T.is_dark()
        self.lbl_note.setStyleSheet(
            "color:%s;background:transparent;" % T.hex_of("text", dark))
        self.lbl_time.setStyleSheet(
            "color:%s;background:transparent;" % T.hex_of("dim", dark))
        self.lbl_pct.setStyleSheet(
            "color:%s;background:transparent;" % T.hex_of("accent", dark))
        self.update()

    def paintEvent(self, _e):
        dark = T.is_dark()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        card = QColor(T.hex_of("card", dark))
        card.setAlpha(246)
        p.setPen(QPen(QColor(T.hex_of("border", dark)), 1))
        p.setBrush(QBrush(card))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 12, 12)

    # -- 对外 ---------------------------------------------------------- #
    def begin(self):
        self._pct = 0.0
        self._t0 = time.time()
        self.lbl_time.setText("已用 0.0 秒")
        self._clock.start()
        self.set_note("准备分析…")
        # 起点直接落到 0（不补间），随后第一个真实进度进来才开始挪。
        self._tween.reset(0.0)
        self.lbl_pct.setText("0%")
        self.setVisible(True)
        self.raise_()

    def set_progress(self, pct, note=""):
        """收到一次真实进度：改目标值，由补间把填充条挪过去。"""
        if note:
            self.set_note(note)
        self._apply(pct)

    def set_note(self, note):
        self._note = note
        self.lbl_note.setText(note)

    def _apply(self, pct):
        try:
            pct = min(100.0, float(pct))
        except Exception:
            return
        # 目标值只增不减：多线程回报的顺序偶有倒挂，进度条不该往回跳。
        if pct > self._pct:
            self._pct = pct
        self._tween.set_target(self._pct)

    def _paint_value(self, value):
        """补间每帧回调：把插值后的位置画到条上。"""
        try:
            self.bar.setValue(int(round(float(value) / 100.0 * _BAR_STEPS)))
        except Exception:
            pass
        # 百分比数字跟着补间一起走，才不会「条在动、数字是下一个目标」。
        try:
            self.lbl_pct.setText("%d%%" % int(round(float(value))))
        except Exception:
            pass

    def finish(self, note="分析完成"):
        self._pct = 100.0
        # 收尾时不再等补间走完：直接把目标拉满并强制落到终点，
        # 否则「共 N.N 秒」已经显示了，条还在慢慢爬。
        self._tween.set_target(100.0, duration=260, force=True)
        self.set_note(note)
        if self._t0:
            try:
                self.lbl_time.setText("共 %.1f 秒" % (time.time() - self._t0))
            except Exception:
                pass
        self._clock.stop()
        QTimer.singleShot(650, self.hide)

    def abort(self, note="分析中断"):
        self.set_note(note)
        self._tween.stop()
        self._clock.stop()
        QTimer.singleShot(650, self.hide)

    def reposition(self, parent_rect):
        """贴在内容区底部居中，宽度随窗口自适应。

        早先是钉在标题栏下方，但那一带正好压住页面标题（「维度得分 · 五维
        评分」），分析一跑起来标题就被遮住。挪到底部，既不影响读页面，又
        在视线自然落点上。
        """
        width = max(360, min(720, parent_rect.width() - 120))
        height = 78
        x = (parent_rect.width() - width) // 2
        y = max(TITLE_BAR_HEIGHT + 16, parent_rect.height() - height - 26)
        self.setGeometry(int(x), int(y), int(width), height)
        # 进度条铺满浮层可用宽度：早先钉死 200px，右边会空出一大片。
        try:
            self.bar.setBarWidth(max(120, int(width) - 44))
        except Exception:
            pass


_LIVE_WORKERS = set()


class _Aborted(BaseException):
    """内部信号：分析被用户中断（关窗），不是错误，不上报。

    继承 BaseException 而不是 Exception，是有意的：分析链路上到处是
    `except Exception: pass`（进度回调转发就是这么写的），用 Exception
    派生会被一路吞掉，中断请求传不出去。BaseException 只有真正的
    except 兜底才会拦住它，正好用于「立刻收尾」。
    """


class Worker(QThread):
    """后台分析线程，避免阻塞界面。"""

    done = Signal(object)
    failed = Signal(str)
    progress = Signal(float, str)

    def __init__(self, path, encoding, text=None, enc_name="", parent=None):
        super().__init__(parent)
        self._path = path
        self._encoding = encoding
        self._text = text
        self._enc_name = enc_name
        self._process = None
        # 在主线程取一次快照。spawn 子进程不会继承模块级在线设置，显式传参
        # 才能让长文本与短文本使用同一个模型和在线审读开关。
        self._ai_enabled = bool(GLM.glm_enabled())
        self._model = GLM.GLM_MODEL

    def run(self):
        try:
            self.progress.emit(1.0, "读取正文…")
            if self._text is not None:
                text, enc = self._text, self._enc_name
            else:
                text, enc = read_text_file(self._path, self._encoding)
            if self.isInterruptionRequested():
                return
            self.progress.emit(2.0, "已读入 %s 字…" % ("%d" % len(text)))
            online = None if self._ai_enabled else False
            if supports_process_analysis(text):
                res = self._run_in_process(text, enc, online, self._model,
                                           self._ai_enabled)
            else:
                # 窗口在分析期间不能改这两项；这里仍显式对齐，避免通过
                # 快捷入口启动 Worker 时读到不同的模块状态。
                GLM.set_glm_enabled(self._ai_enabled)
                GLM.set_glm_model(self._model)
                res = analyze_text(text, path=self._path, encoding=enc,
                                   online=online, progress=self._relay)
            if self.isInterruptionRequested():
                return
            self.progress.emit(100.0, "完成")
            self.done.emit(res)
        except _Aborted:
            return
        except Exception as exc:
            if self.isInterruptionRequested():
                return
            self.failed.emit("%s: %s" % (type(exc).__name__, exc))

    def _run_in_process(self, text, enc, online, model, ai_enabled):
        """长文本走独立进程。

        纯 Python 统计在 QThread 里依然会抢 GIL，窗口动画只能一小段一小段
        地跑。spawn 出来的子进程有自己的解释器与 GIL；Qt 对象不跨进程，
        这里只传文本 / 路径，回传纯 dict，窗口与图表仍全部在主进程创建。
        """
        ctx = multiprocessing.get_context("spawn")
        parent, child = ctx.Pipe(duplex=False)
        proc = ctx.Process(target=_process_worker_entry,
                           args=(child, text, self._path, enc, online,
                                 model, ai_enabled),
                           daemon=True)
        self._process = proc
        self.progress.emit(3.0, "启动后台分析进程…")
        proc.start()
        child.close()
        try:
            while True:
                if self.isInterruptionRequested():
                    try:
                        proc.terminate()
                    except Exception:
                        pass
                    raise _Aborted()
                if not parent.poll(0.1):
                    continue
                try:
                    message = parent.recv()
                except EOFError:
                    try:
                        parent.close()
                    except Exception:
                        pass
                    proc.join(0.5)
                    detail = ""
                    if proc.exitcode not in (0, None):
                        # 子进程如果因导入错误直接退出，父进程只看到 EOF。
                        # 把退出码带上，界面至少能显示可定位的错误。
                        detail = "（子进程退出码 %s）" % proc.exitcode
                    raise RuntimeError("分析进程意外退出" + detail)
                kind = message[0]
                if kind == "progress":
                    self._relay(message[1], message[2])
                elif kind == "done":
                    GLM.GLM_LAST_ERROR = message[2] or ""
                    return message[1]
                elif kind == "error":
                    raise RuntimeError(message[1])
        finally:
            try:
                parent.close()
            except Exception:
                pass
            try:
                proc.join(3.0)
                if proc.is_alive():
                    proc.terminate()
                    proc.join(1.0)
            except Exception:
                pass
            self._process = None

    def terminate_process(self):
        """窗口退出时立即结束仍在跑的 spawn 进程。"""
        proc = self._process
        if proc is None:
            return
        try:
            if proc.is_alive():
                proc.terminate()
        except Exception:
            pass

    def _relay(self, pct, note=""):
        """转发进度，顺便给关窗留一个退出点。

        分析本身是一次长调用，没有地方插 yield；能中断的只有这个回调。
        收到中断请求就抛出去，让 run() 直接收尾，而不是等整篇分析跑完
        再退出——否则关窗要干等十几秒。
        """
        if self.isInterruptionRequested():
            raise _Aborted()
        self.progress.emit(float(pct), note)


class ProbeWorker(QThread):
    """后台探活线程。"""

    done = Signal(bool, str)

    def run(self):
        try:
            ok, msg = GLM.probe_glm()
            self.done.emit(ok, msg)
        except Exception as exc:
            self.done.emit(False, "%s: %s" % (type(exc).__name__, exc))


class JudgeWindow(Window):
    """主窗口：自绘底色 + 标题栏集成 dock + 左侧导航 + 八个内容页。"""

    def __init__(self, initial_file=None, selftest=False):
        super().__init__()
        self.setWindowTitle(APP_TITLE)
        # 任务栏 / Alt-Tab / 窗口图标都要有：不给的话系统只显示一个默认空白方块。
        try:
            self.setWindowIcon(brand.app_icon(64))
        except Exception:
            pass
        self.resize(1280, 880)
        self.setCustomWindowChromeEnabled(True)
        try:
            self.setBackdropEffect(fluentqt.BackdropEffect.Solid)
        except Exception:
            pass

        dark = bool(fluentqt.theme_uses_dark_appearance(fluentqt.current_theme()))
        fluentqt.set_accent_color(QColor(T.ACCENT_DARK if dark else T.ACCENT))

        self._collapsed = False

        # —— 标题栏：折叠按钮 + 身份 + 文件 dock ——
        self.title_content = TitleContent(self)
        self.title_content.choose_file.connect(self._pick_file)
        self.title_content.start.connect(self._start)
        self.title_content.toggle_pane.connect(self._toggle_pane)
        bar = self.titleBar()
        bar.setTitleBarHeight(TITLE_BAR_HEIGHT)
        bar.setContentWidget(self.title_content)
        self.title_content.show()
        # 兼容旧代码里对 header 的引用
        self.header = self.title_content

        # —— 导航视图 ——
        self.nav = BackgroundNavigation(self)
        self.nav.setAnimationEnabled(False)  # 宽度只由 _pane_anim 驱动
        self.nav.setDisplayMode(NavigationView.DisplayMode.Left)
        self.nav.setCompactPaneWidth(_COMPACT_PANE + 8)  # FluentQt reserves an 8px pane inset.
        self.nav.setExpandedPaneWidth(_EXPANDED_PANE)
        self.nav.setAutoFillBackground(False)
        self.nav.setStyleSheet("background:transparent;")

        self.nav_pane = NavPane(self)
        self.nav_pane.activated.connect(self._switch_to)
        self._tooltip_bubble = ToolTipBubble()
        for _button in self.nav_pane._buttons:
            _button.installEventFilter(self)
            _button.setProperty("_tip_bubble", True)
        self.nav.setOwnedMainChromeWidget(self.nav_pane)
        self.nav.setOwnedFooterChromeWidget(self._build_sidebar_footer())
        self.nav.setPaneOpen(True)

        # —— 内容页 ——
        self._host = self.nav.contentHost()
        self.pages = [
            DetailPage(), AnglesPage(), ContentPage(), EmotionPage(),
            AspectsPage(), SuitPage(), EditorialPage(), DiagPage(), ReportPage(),
        ]
        for p in self.pages:
            self._host.addOwnedPage(p)
        self.page_report = self.pages[8]
        self.page_diag = self.pages[7]
        self.page_suit = self.pages[5]
        self.page_empty = EmptyPage()
        self._host.addOwnedPage(self.page_empty)

        # —— 分析中的骨架屏：与结果页同构的占位块 + 扫光 ——
        self.page_skeleton = SkeletonPage()
        self._host.addOwnedPage(self.page_skeleton)
        self._skeleton_index = len(self.pages) + 1

        # 骨架屏交接用的过渡遮罩（延迟创建）：骨架屏退场的那一帧靠它盖住，
        # 否则切页瞬间露出的窗口底色就是「闪白」。
        self._curtain = None
        self._curtain_eff = None

        self._switch_to(len(self.pages))
        self._install_shortcuts()
        self.refresh_conn()

        self.setContentWidget(self.nav)

        # —— 分析进度浮层：贴在标题栏下方，1% → 100% ——
        self.progress_overlay = ProgressOverlay(self)
        self.progress_overlay.reposition(self.rect())

        # Paint the backdrop below native navigation children without z-order changes.
        self._particles = ParticleLayer(self.nav, alpha=_PANEL_ALPHA)
        self._particles.watch(self._ai_disclosure)
        self._particles.watch(self.model_picker._anim)
        self._pane_progress = 1.0
        self._pane_anim = QVariantAnimation(self)
        self._pane_anim.valueChanged.connect(self._pane_frame)
        self._pane_anim.finished.connect(lambda: self._particles.set_busy("pane", False))
        self._foot_opacity = QGraphicsOpacityEffect(self.foot)
        self._foot_opacity.setOpacity(1.0)
        self._foot_opacity.setEnabled(False)
        self.foot.setGraphicsEffect(self._foot_opacity)

        # —— 页面切换转场（Gallery 的 slide 过渡）——
        try:
            self._host.setTransitionAnimationEnabled(True)
            self._host.setTransitionEffect(
                fluentqt.StackContentHost.TransitionEffect.SlideFromLeft)
        except Exception:
            pass

        T.theme_bus.changed.connect(self._on_theme_changed)

        if initial_file:
            self.edit_path_set(initial_file)

    # ------------------------------------------------------------------ #
    # 侧栏
    # ------------------------------------------------------------------ #
    def _build_sidebar_footer(self):
        w = QWidget()
        self.foot = w
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 8, 16, 14)
        lay.setSpacing(0)

        row_ai = QHBoxLayout()
        row_ai.setSpacing(8)
        row_ai.addWidget(Txt("在线 AI 审读", 12.5, False, "body"))
        row_ai.addStretch(1)
        self.sw_ai = JellyToggle()
        self.sw_ai.defer_close = True
        self.sw_ai.setIsOn(bool(GLM.glm_enabled()), animate=False)
        self.sw_ai.toggled.connect(self._set_ai)
        row_ai.addWidget(self.sw_ai)
        lay.addLayout(row_ai)

        model = QWidget()
        model_layout = QVBoxLayout(model)
        model_layout.setContentsMargins(0, 10, 0, 0)
        model_layout.setSpacing(4)
        model_layout.addWidget(Txt("审读模型选项", 11.5, True, "dim"))
        choices = [(key, GLM.glm_short_name(key), GLM.GLM_MODEL_NAMES.get(key, key))
                   for key in GLM.GLM_MODEL_CHOICES]
        self.model_picker = ModelPicker(choices, GLM.GLM_MODEL)
        self.model_picker.set_tooltip_bubble(self._tooltip_bubble)
        self.model_picker.selected.connect(self._set_model)
        self.model_picker.goto_settings.connect(self._open_settings)
        if not choices:
            # 冷启动时一个模型都没勾选：构造时目录是空的，这里直接进空态，
            # 别等下一次改设置才提示。
            self.model_picker.set_empty(True)
        model_layout.addWidget(self.model_picker)
        model_slot = SettingsRow(model)
        self.model_picker.height_changed.connect(lambda: model_slot.set_frame(*model_slot.state))
        lay.addWidget(model_slot)
        connection = QWidget()
        connection_layout = QVBoxLayout(connection)
        connection_layout.setContentsMargins(0, 8, 0, 0)
        connection_layout.setSpacing(4)

        # 状态行：一个小圆点 + 一句状态词。不再重复模型名——上面下拉框就在写，
        # 重复一遍会把侧栏底部挤成两行，而且橙色的「未探明 · 模型名」比侧栏任何
        # 内容都抢眼，读起来像报错。
        row_state = QHBoxLayout()
        row_state.setSpacing(6)
        self.lbl_dot = QLabel("●")
        self.lbl_dot.setFont(font(7.0, False))
        self.lbl_dot.setFixedWidth(8)
        self.lbl_dot.setStyleSheet("color:%s;background:transparent;"
                                   % T.hex_of("faint"))
        row_state.addWidget(self.lbl_dot)
        self.lbl_conn = _plain_label("", 11, False, "faint")
        self.lbl_conn.setWordWrap(False)
        row_state.addWidget(self.lbl_conn, 1)
        connection_layout.addLayout(row_state)

        # 「测试连接」用带底色的 Standard 按钮：Subtle 在浅色卡片上没有边框也没有
        # 底色，贴着状态文字时完全看不出是个按钮，像一行说明文字。
        # 宽度按内容：铺满整行时图标+四个字居中在一大片空白里，反而像个占位框。
        self.btn_test = SubmitMorph("测试连接")
        self.btn_test.clicked.connect(self._test_conn)
        row_test = QHBoxLayout()
        row_test.setSpacing(0)
        row_test.addWidget(self.btn_test, 0)
        row_test.addStretch(1)
        connection_layout.addLayout(row_test)
        conn_slot = SettingsRow(connection)
        lay.addWidget(conn_slot)
        self._ai_disclosure = SettingsDisclosure(w, (model_slot, conn_slot))
        self._ai_disclosure.settled(self.sw_ai.isOn())
        lay.addSpacing(10)
        lay.addWidget(Divider())
        lay.addSpacing(10)

        row_theme = QHBoxLayout()
        row_theme.setSpacing(8)
        # 齿轮放在「深色模式」左边：整块左对齐，文字右移 2px 让齿轮有呼吸位，
        # 不改变右侧开关的位置。
        self.btn_settings = _GearButton(w)
        self.btn_settings.clicked.connect(self._open_settings)
        row_theme.addWidget(self.btn_settings, 0)
        self.lbl_theme = Txt("深色模式", 12.5, False, "body")
        self.lbl_theme.setContentsMargins(2, 0, 0, 0)
        row_theme.addWidget(self.lbl_theme, 0)
        row_theme.addStretch(1)
        self.sw_theme = JellyToggle()
        self.sw_theme.setIsOn(T.is_dark(), animate=False)
        self.sw_theme.toggled.connect(self._set_theme)
        row_theme.addWidget(self.sw_theme)
        lay.addLayout(row_theme)
        return w

    def _toggle_pane(self):
        self._collapsed = not self._collapsed
        self._animate_pane(bool(self._collapsed))

    def _animate_pane(self, collapsed):
        target = 0.0 if collapsed else 1.0
        self._pane_anim.stop()
        current = self._pane_progress
        if reduced_motion() or current == target:
            self._pane_frame(target)
            self._particles.set_busy("pane", False)
            return
        self._particles.set_busy("pane", True)
        self._pane_anim.setStartValue(current)
        self._pane_anim.setEndValue(target)
        self._pane_anim.setDuration(max(1, round(_PANE_MS * abs(target - current))))
        self._pane_anim.start()

    def _pane_frame(self, value):
        self._pane_progress = value
        self.nav_pane._collapsed_tip = value < _PANE_WIDTH_PHASE
        width_t = min(1.0, value / _PANE_WIDTH_PHASE)
        # Smoothstep keeps the width stationary at both ends of its phase.
        width_t = width_t * width_t * (3 - 2 * width_t)
        width = round(_COMPACT_PANE + (_EXPANDED_PANE - _COMPACT_PANE) * width_t)
        label = max(0.0, (value - _PANE_WIDTH_PHASE) / (1 - _PANE_WIDTH_PHASE))
        self.nav_pane.set_label_opacity(label)
        if label > 0.0:
            self._foot_opacity.setOpacity(label)
            self._foot_opacity.setEnabled(label < 1.0)
            if self.foot.maximumHeight() == 0:
                self.foot.setMaximumHeight(16777215)
                self.foot.show()
        elif self.foot.maximumHeight() != 0:
            self.foot.hide()
            self.foot.setMaximumHeight(0)
        if width != self.nav.expandedPaneWidth():
            self.nav.setExpandedPaneWidth(width)

    # ------------------------------------------------------------------ #
    # 快捷键
    # ------------------------------------------------------------------ #
    def _install_shortcuts(self):
        for i in range(len(self.pages)):
            QShortcut(QKeySequence("Ctrl+%d" % (i + 1)), self).activated.connect(
                lambda idx=i: self._switch_to(idx))
        QShortcut(QKeySequence("F5"), self).activated.connect(self._start)
        QShortcut(QKeySequence("Ctrl+O"), self).activated.connect(self._pick_file)
        QShortcut(QKeySequence("Ctrl+S"), self).activated.connect(
            lambda: self.page_report._save())

    # ------------------------------------------------------------------ #
    # 导航
    # ------------------------------------------------------------------ #
    def _switch_to(self, index):
        try:
            self._host.setCurrentIndex(index, 1, False)
        except TypeError:
            self._host.setCurrentIndex(index)
        self.nav_pane.select(index)

    def eventFilter(self, obj, event):
        """侧栏提示的悬停计时；离开或窗口失焦时立即收回。"""
        bubble = getattr(self, "_tooltip_bubble", None)
        if bubble is None:
            return super().eventFilter(obj, event)
        if event.type() == QEvent.ApplicationDeactivate or (
                obj is self and event.type() in (QEvent.WindowDeactivate, QEvent.Hide)):
            bubble.cancel()
        return super().eventFilter(obj, event)

    def switchTo(self, page):
        for i, p in enumerate(self.pages):
            if p is page:
                self._switch_to(i)
                return

    # ------------------------------------------------------------------ #
    # 交互
    # ------------------------------------------------------------------ #
    def _pick_file(self):
        morph = getattr(self.title_content, "btn_pick", None)
        if morph is not None:
            morph.begin()
        path, _ = QFileDialog.getOpenFileName(
            self, "选择文本文件", "", "文本文件 (*.txt *.md);;所有文件 (*.*)")
        if path:
            self.edit_path_set(path)
            if morph is not None:
                morph.complete(True)
            _toast(self, _import_ok_text(path), severity="Success")
        elif morph is not None:
            # 取消选择不是导入失败：恢复按钮原状，不显示错误状态。
            morph.cancel()

    def edit_path_set(self, path):
        self.title_content.edit_path.setText(path)

    def load_file(self, path):
        self.edit_path_set(path)
        self._start()

    def _start(self):
        path = self.title_content.edit_path.text().strip()
        if not path:
            _toast(self, "请先选择或输入一个文件路径。", severity="Warning")
            return
        if not os.path.exists(path):
            _toast(self, "文件不存在：" + path, severity="Error", duration=3600)
            return
        self.title_content.set_busy(True)
        self._t0 = time.time()
        enc = self.title_content.cmb_enc.currentText()
        # 不把 worker 挂到窗口下面：父对象一销毁就会连带销毁 QThread，
        # 而分析可能正在 C 层跑着，那一刀会直接把进程带走。
        self._worker = Worker(path, enc)
        _LIVE_WORKERS.add(self._worker)
        self._worker.done.connect(self._on_done)
        self._worker.failed.connect(self._on_failed)
        self._worker.progress.connect(self._on_progress)
        self._worker.finished.connect(lambda w=self._worker: _LIVE_WORKERS.discard(w))
        # 骨架屏：切过去先摆好版式，扫光自己跑；进度浮层叠在上面继续报数。
        self._show_skeleton(animated=False)
        try:
            self.progress_overlay.reposition(self.rect())
            self.progress_overlay.begin()
        except Exception:
            pass
        self._worker.start()

    def _show_skeleton(self, animated=False):
        """分析开始：切到骨架屏，让「正在跑」这件事看得见。"""
        page = getattr(self, "page_skeleton", None)
        if page is None:
            return
        # 不在这里给整个导航栏挂 QGraphicsOpacityEffect。那会让每次重绘
        # 都重新合成侧栏所有子控件；分析线程正在算，骨架又在扫光，这层
        # 合成正是首几秒掉帧的放大器。导航锁定由 setEnabled 完成即可。
        self.nav_pane.setEnabled(False)
        try:
            # 低开销切入：不做整页滑入，先让骨架稳定占屏，随后短淡入。
            self._host.setCurrentIndex(self._skeleton_index, 1, bool(animated))
        except Exception:
            try:
                self._host.setCurrentIndex(self._skeleton_index)
            except Exception:
                pass
        page.start_shimmer(fade_ms=150 if not animated else 0)

    def _hide_skeleton(self):
        try:
            self.nav_pane.setEnabled(True)
        except Exception:
            pass

    def _on_progress(self, pct, note):
        ov = getattr(self, "progress_overlay", None)
        if ov is None:
            return
        try:
            ov.set_progress(pct, note)
        except Exception:
            pass
        # 骨架屏上方那句说明也跟着走，用户能看出卡在哪一步。
        sk = getattr(self, "page_skeleton", None)
        if sk is not None and note:
            try:
                sk.set_caption(note)
            except Exception:
                pass

    def _on_done(self, res):
        self.title_content.set_busy(False)
        self._hide_skeleton()
        if getattr(self, "progress_overlay", None) is not None:
            self.progress_overlay.finish("分析完成")
        elapsed = time.time() - getattr(self, "_t0", time.time())
        # handover=True：骨架屏还在屏幕上，让它淡出的同时把内容逐块托出来，
        # 而不是硬切一帧（那一帧露的是窗口底色，看着像闪白）。
        self.render(res, handover=True)
        _toast(self, "分析完成 %.1f 分 · %.2f 秒"
               % (res.get("total") or 0, elapsed), severity="Success")

    def _on_failed(self, msg):
        self.title_content.set_busy(False)
        self._hide_skeleton()
        if getattr(self, "progress_overlay", None) is not None:
            self.progress_overlay.abort("分析中断")
        _toast(self, msg, severity="Error", duration=4200)

    def closeEvent(self, e):
        """关窗时把后台线程收干净。

        分析线程是 QThread 子类，窗口一关父对象就跟着销毁；如果线程还在跑，
        Qt 会打印 “QThread: Destroyed while thread is still running” 并可能
        在退出瞬间崩溃。这里先请求中断、等它退出来，再放行关窗。
        """
        bubble = getattr(self, "_tooltip_bubble", None)
        if bubble is not None:
            bubble.cancel()
        self._shutdown_worker()
        super().closeEvent(e)

    def _shutdown_worker(self):
        """请求中断并给线程一点时间收尾，但不阻塞关窗。

        分析是一次长调用，中断只能落在进度回调上，所以这里不能死等：
        等 800ms 没退就交给 _LIVE_WORKERS 继续托管，进程退出时由
        _wait_live_workers() 统一等一次，避免「线程还在跑就被销毁」。
        """
        w = getattr(self, "_worker", None)
        self._worker = None
        if w is None:
            return
        try:
            w.terminate_process()
        except Exception:
            pass
        try:
            w.requestInterruption()
        except Exception:
            pass
        try:
            if w.isRunning():
                w.wait(800)
        except Exception:
            pass

    def resizeEvent(self, e):
        super().resizeEvent(e)
        sweep = getattr(self, "_theme_sweep", None)
        if sweep is not None:
            sweep.finish()
        ov = getattr(self, "progress_overlay", None)
        if ov is not None:
            try:
                ov.reposition(self.rect())
            except Exception:
                pass

    def _set_theme(self, dark):
        dark = bool(dark)
        sweep = getattr(self, "_theme_sweep", None)
        if sweep is not None:
            self.sw_theme.bump()
            sweep.play(dark)
            return
        if dark == T.is_dark():
            return
        if not self.isVisible() or not self.sw_theme.isVisible() or reduced_motion():
            self._apply_theme(dark)
            return
        self.sw_theme.bump()
        center = self.sw_theme.mapTo(self, QPointF(self.sw_theme.width() / 2,
                                                    self.sw_theme.height() / 2))
        self.sw_theme.skip_paint = True
        try:
            before = self.grab()
            self._apply_theme(dark)
            after = self.grab()
        finally:
            self.sw_theme.skip_paint = False
        deck = [*self.pages, self.page_empty, self.page_skeleton]
        idx = self._host.currentIndex()
        cards = [c for c in deck[idx].findChildren(Card) if c.isVisible()] if 0 <= idx < len(deck) else []
        groups = [[QRect(w.mapTo(self, QPoint()), w.size()).intersected(self.rect())
                   for w in widgets if w.isVisible()]
                  for widgets in (cards, [self.foot], [self.title_content.edit_path])]
        self._theme_sweep = ThemeSweep(self, center, before if dark else after,
                                       after if dark else before, groups, self._finish_theme, self.sw_theme)
        self._theme_sweep.play(dark, initial=True)

    def _finish_theme(self, dark):
        self._theme_sweep = None
        if T.is_dark() != dark:
            self._apply_theme(dark)

    def _apply_theme(self, dark):
        fluentqt.set_theme(fluentqt.Theme.Dark if dark else fluentqt.Theme.Light)
        fluentqt.set_accent_color(QColor(T.ACCENT_DARK if dark else T.ACCENT))
        # 开关状态与主题保持一致（快捷键/外部调用也能把 UI 对齐）。
        # animate=False：这一步是「界面追状态」，用户没有点开关，
        # 再播一次滑动会像被点了两下。
        if hasattr(self, "sw_theme") and self.sw_theme.isOn() != dark:
            self.sw_theme.setIsOn(dark, animate=False)
        T.notify_theme_changed()

    def _on_theme_changed(self):
        try:
            self.nav_pane.refresh_icons()
        except Exception:
            pass
        # 粒子层与半透明面板要跟着换色（浅色白面板 / 深色卡片色）。
        if getattr(self, "_particles", None) is not None:
            try:
                self._particles.sync()
            except Exception:
                pass

    def _set_model(self, model_id):
        GLM.set_glm_model(model_id)
        self.refresh_conn()

    # ------------------------------------------------------------------ #
    # 设置窗口（模型 / 提供商）
    # ------------------------------------------------------------------ #
    def _open_settings(self):
        """齿轮点击：先弹一下按钮，再让设置面板带背景变暗渐显弹出。"""
        panel = getattr(self, "_settings", None)
        if panel is None:
            from .settings_window import SettingsWindow
            panel = SettingsWindow(self)
            panel.changed.connect(self._on_providers_changed)
            panel.closed.connect(self._on_settings_closed)
            self._settings = panel
        panel.open_panel()

    def _on_settings_closed(self):
        self._settings = None

    def _on_providers_changed(self):
        """设置窗口里改了模型/Key：重建侧栏下拉框并刷新连接状态。"""
        try:
            GLM.sync_models()
        except Exception:
            pass
        self._rebuild_model_picker()
        self.refresh_conn()

    def _rebuild_model_picker(self):
        entries = list(GLM.GLM_MODEL_CHOICES or [])
        if not entries:
            # 一个模型都没勾选：下拉框里没有可选项，头部改成一句提示，
            # 点它直接进设置。旧实现直接 return，于是侧栏留着一片空白，
            # 用户看不出该去哪里补模型。
            try:
                self.model_picker.set_empty(True)
                self.model_picker.set_open(False, animate=False)
            except Exception:
                pass
            return
        current = GLM.GLM_MODEL if GLM.GLM_MODEL in entries else entries[0]
        if current != GLM.GLM_MODEL:
            GLM.set_glm_model(current)
        choices = [(key, GLM.glm_short_name(key), GLM.GLM_MODEL_NAMES.get(key, key))
                   for key in entries]
        try:
            self.model_picker.set_empty(False)
            self.model_picker.set_choices(choices, current)
        except Exception:
            return
    def _set_ai(self, on):
        GLM.set_glm_enabled(on)
        self.refresh_conn()
        if not on:
            self.model_picker.set_open(False)
        self._ai_disclosure.play(on, animate=self.foot.isVisible() and not reduced_motion())

    def _test_conn(self):
        if not GLM.glm_enabled():
            _toast(self, "请先开启「在线 AI 审读」再测试连接。", severity="Warning")
            return
        if not self.btn_test.begin():
            return
        self.lbl_conn.setText("测试中…")
        self.lbl_conn.setStyleSheet("color:%s;background:transparent;"
                                    % T.hex_of("dim"))
        try:
            self.lbl_dot.setStyleSheet("color:%s;background:transparent;"
                                       % T.hex_of("warn"))
        except Exception:
            pass
        probe = ProbeWorker()
        _LIVE_WORKERS.add(probe)
        probe.done.connect(self._on_probe)
        probe.finished.connect(lambda w=probe: _LIVE_WORKERS.discard(w))
        probe.finished.connect(probe.deleteLater)
        probe.start()

    def _on_probe(self, ok, msg):
        self.btn_test.complete(ok)
        self.refresh_conn()
        if not self.isVisible() or not GLM.glm_enabled():
            return
        if ok:
            _toast(self, "连接成功：" + msg, severity="Success")
        else:
            _toast(self, "连接失败：" + msg, severity="Error", duration=4200)

    def refresh_conn(self):
        state = GLM.glm_mode()
        tone = {"online": "ok", "local": "warn", "off": "faint",
                "auto": "faint"}.get(state, "faint")
        self.lbl_conn.setText(GLM.glm_status_word())
        # 文字统一用 dim：橙色只留给左侧小圆点做「状态灯」，不再用整句橙字抢视线。
        self.lbl_conn.setStyleSheet("color:%s;background:transparent;"
                                    % T.hex_of("dim"))
        self.lbl_conn.setToolTip(GLM.glm_status_text())
        try:
            self.lbl_dot.setStyleSheet("color:%s;background:transparent;"
                                       % T.hex_of(tone))
        except Exception:
            pass
        self.btn_test.setEnabled(bool(GLM.glm_enabled()))

    # ------------------------------------------------------------------ #
    # 渲染 / 自检
    # ------------------------------------------------------------------ #
    def begin_startup(self):
        """显示启动画面（SplashScreen），返回可驱动的覆盖层。

        退场时图标会飞向标题栏左侧的应用图标，与 Gallery 的启动体验一致。
        """
        try:
            ov = StartupOverlay(self)
        except Exception:
            return None
        try:
            ov.setTransitionTarget(self.title_content.lbl_icon)
        except Exception:
            pass
        try:
            ov.show()
            ov.raise_()
        except Exception:
            return None
        self._splash = ov
        return ov

    def render(self, res, handover=False):
        for p in self.pages:
            p.update_result(res)
        if handover and self._host is not None:
            self._handover(res)
        else:
            self._switch_to(0)

    # ------------------------------------------------------------------ #
    # 骨架屏 → 结果页的交接
    # ------------------------------------------------------------------ #
    def _handover(self, res):
        """分析完成后的转场：骨架淡出，内容自上而下逐块浮现。

        为什么不能直接 `_switch_to(0)`：骨架屏和结果页是堆栈里的两个页面，
        切过去的那一帧骨架已经没了、内容还在 0 透明状态——中间露出的是
        窗口底色，也就是「白闪」。这里的做法是：

        1. 先把结果页各块摆成「已占位、完全不可见」（只改绘制，不动几何），
           此刻版式已经是最终位置；
        2. 硬切到结果页（不播滑入），并在同一帧把切走前拍下的骨架位图盖在
           上面——两层像素完全对齐，看不出换过页；
        3. 骨架位图淡出的同时，各块按 60ms 的间隔从上往下浮现，
           骨架块和真实卡片在同一位置交叉溶解。
        """
        snap = None
        sk = getattr(self, "page_skeleton", None)
        if sk is not None:
            try:
                snap = sk.snapshot()
            except Exception:
                snap = None

        page = self.pages[0] if self.pages else None
        if page is not None:
            try:
                page._handover_pending = True
                page.hold_enter()
            except Exception:
                pass
        try:
            self.nav_pane.set_busy(False)
        except Exception:
            pass
        self._switch_to(0)
        self._show_curtain(snap)
        if page is not None:
            page._schedule_motion(0, lambda p=page: self._play_handover(p))
        else:
            self._hide_curtain(260)

    def _play_handover(self, page):
        # 先让布局彻底跑到最终位置，再开始计时：hold_enter 之后可能还有一次
        # 重排，如果这时就开播，第一块会带着布局前的坐标往上浮。
        try:
            lay = page.layout()
            if lay is not None:
                lay.activate()
            if page.scroll is not None:
                page.scroll.col.activate()
                page.scroll.inner.adjustSize()
        except Exception:
            pass
        try:
            page.play_handover(step=_HANDOVER_STEP, duration=_HANDOVER_MS,
                               delay=_HANDOVER_DELAY)
        except Exception:
            pass
        # 骨架位图和真实内容是两套版式：占位条比真文字宽、灰圆环比真圆环
        # 大一圈。两层只要在同一位置同时有可观的不透明度，就会被看成「字上
        # 叠着灰条」的双影。所以骨架的退场要短得多——90ms 的 OutQuint 在
        # 30ms 就掉到不足四成、55ms 不足一成；那时第一块内容才浮到三成，
        # 观感是「灰条先化开，字跟着浮上来」，不会长时间各占一半。
        self._hide_curtain(90)

    def _show_curtain(self, pixmap):
        """把骨架位图当作过渡遮罩盖在内容区上。"""
        try:
            if self._curtain is None:
                self._curtain = QLabel(self)
                self._curtain.setAttribute(Qt.WA_TransparentForMouseEvents, True)
                # 抓屏得到的是设备像素图（DPR 1.5 时 2160x1350），而遮罩的
                # 几何是逻辑像素（1440x900）。不缩放就会被裁掉右下角、只露出
                # 左上角一块放大过的骨架——看着像重影。这里统一按拉伸贴满。
                self._curtain.setScaledContents(True)
                self._curtain.setStyleSheet("background:transparent;")
            if pixmap is None or pixmap.isNull():
                return
            pm = QPixmap(pixmap)
            pm.setDevicePixelRatio(1.0)
            self._curtain.setPixmap(pm)
            self._curtain.setGeometry(self._content_rect())
            self._curtain.show()
            self._curtain.raise_()
            self._curtain.setGraphicsEffect(None)
            eff = QGraphicsOpacityEffect(self._curtain)
            eff.setOpacity(1.0)
            self._curtain.setGraphicsEffect(eff)
            self._curtain_eff = eff
        except Exception:
            self._curtain = None

    def _hide_curtain(self, duration=320):
        """骨架位图淡出并销毁。

        曲线用 OutQuint 而不是 OutCubic：骨架和真实内容是两套版式，只要
        两层同时有可观的不透明度就会被看成重影。OutQuint 在前 40% 时间里
        已经走完九成，110ms 的退场里前 45ms 就基本化开——那时第一块内容
        才浮出五成，两层不会长时间各占一半。
        """
        cur, eff = self._curtain, self._curtain_eff
        if cur is None or eff is None:
            return
        self._curtain = None
        self._curtain_eff = None
        try:
            anim = QPropertyAnimation(eff, b"opacity", self)
            anim.setDuration(int(duration))
            anim.setEasingCurve(T.ease_out())
            anim.setStartValue(1.0)
            anim.setEndValue(0.0)

            def _done():
                try:
                    cur.hide()
                    cur.deleteLater()
                except Exception:
                    pass

            anim.finished.connect(_done)
            self._curtain_anim = anim
            anim.start()
        except Exception:
            try:
                cur.hide()
                cur.deleteLater()
            except Exception:
                pass

    def _content_rect(self):
        """内容区在窗口坐标系里的矩形（不含标题栏与侧栏）。"""
        try:
            host = self._host
            if host is not None:
                top = host.mapTo(self, QPoint(0, 0))
                return QRect(top, host.size())
        except Exception:
            pass
        return QRect(0, TITLE_BAR_HEIGHT, self.width(), max(0, self.height() - TITLE_BAR_HEIGHT))

    def run_selftest(self):
        res = analyze_text(SELFTEST_TEXT, path="内置示例", encoding="内置", online=False)
        self.render(res)
        for i in range(len(self.pages)):
            self._host.setCurrentIndex(i, 1, False)
            QApplication.processEvents()
        self._toggle_pane()
        QApplication.processEvents()
        self._toggle_pane()
        QApplication.processEvents()
        self._switch_to(0)
        return res


def main_gui(initial_file=None, selftest=False):
    fluentqt.prepare_high_dpi_application()
    app = QApplication.instance() or QApplication(sys.argv)
    fluentqt.initialize_resources()
    app.setFont(fluentqt.font_for_role(FontRole.Body))
    # 应用级图标：所有窗口 / 任务栏 / Alt-Tab 都用它。
    try:
        app.setWindowIcon(brand.app_icon(64))
    except Exception:
        pass

    _sync_fluent_palette()
    dark = bool(fluentqt.theme_uses_dark_appearance(fluentqt.current_theme()))
    fluentqt.set_accent_color(QColor(T.ACCENT_DARK if dark else T.ACCENT))

    win = JudgeWindow(initial_file, selftest)
    if selftest:
        res = win.run_selftest()
        win.close()
        return res
    win.show()
    win.raise_()
    win.activateWindow()
    _run_startup(win, initial_file)
    code = app.exec()
    _wait_live_workers()
    return code


def _wait_live_workers(timeout_ms=6000):
    """退出前等还在跑的分析线程自己收尾。

    分析函数内部有大量 `except Exception: pass`，中断请求能到达的地方只有
    进度回调，所以线程可能比窗口活得久。这里统一等一次；等不到就用
    terminate 强收——进程马上要退出了，此时硬断比留下一个「线程还在跑
    就被销毁」的崩溃更干净。
    """
    for w in list(_LIVE_WORKERS):
        try:
            w.terminate_process()
        except Exception:
            pass
        try:
            w.requestInterruption()
        except Exception:
            pass
    deadline = time.time() + timeout_ms / 1000.0
    for w in list(_LIVE_WORKERS):
        left = max(0, int((deadline - time.time()) * 1000))
        try:
            if w.isRunning() and left:
                w.wait(left)
        except Exception:
            pass
        try:
            if w.isRunning():
                w.terminate()
                w.wait(1000)
        except Exception:
            pass
        try:
            _LIVE_WORKERS.discard(w)
        except Exception:
            pass


def _warm_engine():
    """预热分析引擎：把 jieba 词典真正加载进内存。

    这是启动里最费时的一步（首次数百毫秒），以前它藏在第一次分析的
    第一句里，用户以为界面卡住了。现在提到启动阶段，进度条上报的就是
    这件事真的做完了。
    """
    try:
        from ..content import _jieba_modules
        _jieba_modules()
    except Exception:
        pass


def _run_startup(win, initial_file=None):
    """启动画面 + 真实进度。

    进度不造假：每一格都是「某个步骤真的做完了」。步骤清单是
    装配界面（窗口已建好，算第一格）→ 预热引擎 → 读取文件 → 绘制首屏，
    上报的百分比就是「已完成步数 / 总步数」。步与步之间留了间隔，是为了
    让补间把填充条从上一格平滑挪到下一格，而不是让它瞬间跳过去。
    """
    overlay = None
    try:
        overlay = win.begin_startup()
    except Exception:
        overlay = None
    if overlay is None:
        if initial_file:
            win.load_file(initial_file)
        return

    steps = [("正在载入分析引擎", _warm_engine)]
    if initial_file:
        steps.append(("正在读取 " + os.path.basename(initial_file),
                      lambda: win.load_file(initial_file)))
    steps.append(("正在绘制首屏", lambda: QApplication.processEvents()))

    # 第一格：窗口装配已经在 begin_startup 之前完成，如实上报。
    total = len(steps) + 1
    overlay.step(1, total)
    overlay.say("正在装配界面")

    def run(i):
        if i >= len(steps):
            # 全部做完，如实上报满格，再收尾退场。
            overlay.step(total, total)
            overlay.finish()
            return
        note, fn = steps[i]
        # 先把「正在做什么」显示出来，再动手；否则文字和进度同时到，
        # 用户读不到这一步在干什么。
        overlay.say(note)

        def work():
            try:
                fn()
            except Exception:
                pass
            # 做完了才上报这一格——进度代表已完成，不代表已开始。
            overlay.step(i + 2, total)
            # 留出时间让补间把条挪过去，再进下一步。
            QTimer.singleShot(200, lambda: run(i + 1))

        QTimer.singleShot(60, work)

    QTimer.singleShot(120, lambda: run(0))
