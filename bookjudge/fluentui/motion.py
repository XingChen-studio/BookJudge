# -*- coding: utf-8 -*-
"""启动动画与动态背景。

两块内容：

* `StartupOverlay` —— 对齐 Fluent-Qt Gallery 的启动画面（SplashScreen）：
  居中应用图标 + 应用名 + 副标题 + 底部左侧状态文字 + 底部进度条，
  退场时图标飞向标题栏的落点（`setTransitionTarget`），随后淡出。
* `ParticleLayer` —— 动态背景。用自绘的极光光带（`AuroraBackdrop`）实现，
  而不是 FluentQt 的 `ParticleBackdrop`：后者在 `Transparent` 模式下
  直接往**父控件**的共享 backing store 上画，绕过了子控件的绘制顺序，
  于是粒子会盖在卡片和文字上面（v3.4 的显示 bug）。自绘的控件是普通的
  兄弟层，`lower()` 之后永远在内容之下，还能自己决定配色。
"""
from __future__ import annotations

import math
import time

from PySide6.QtCore import (QEvent, QMarginsF, QObject, QPointF, QSize, QTimer,
                            Qt, Signal)
from PySide6.QtGui import (QBrush, QColor, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap, QRadialGradient)
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

import fluentqt

from ..constants import APP_SUBTITLE
from . import brand, theme as T
from .tween import ProgressTween


class StartupOverlay(fluentqt.SplashScreen):
    """启动画面：进度条走完或外部触发时退场。

    除了 SplashScreen 自带的状态文字，还会在文字后面拼上「已用 N.N 秒」，
    这样用户知道卡住的到底是慢，还是真的没动。
    """

    finished = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setIcon(brand.app_icon(112))
        self.setIconSize(QSize(112, 112))
        self.setTitle("书评官")
        self.setSubtitle(APP_SUBTITLE)
        self.setText("正在准备分析引擎")
        self.setProgress(0, 100)
        self.dismissed.connect(self._on_dismissed)
        self._closed = False
        self._note = "正在准备分析引擎"
        self._applied_note = ""
        self._t0 = time.monotonic()
        # 进度由 ProgressTween 驱动：step() 只改目标值，补间负责把填充条
        # 平滑挪过去。没有任何「定时器自己往上爬」的成分，目标值全部来自
        # 真实上报的步骤。
        self._target = 0.0
        self._tween = ProgressTween(self, lo=0.0, hi=100.0, min_ms=260, max_ms=760)
        self._tween.changed.connect(self._paint_progress)
        # 百分比左侧的耗时标签（SplashScreen 只有左右两个文字槽，
        # 时间只能自己画一个）。
        self._lbl_time = QLabel(self)
        self._lbl_time.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self._lbl_time.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._sync_time_style()
        self._clock = QTimer(self)
        self._clock.setInterval(33)
        self._clock.timeout.connect(self._tick)
        self._clock.start()
        T.theme_bus.changed.connect(self._sync_time_style)

    # -- 内部 -------------------------------------------------------- #
    def _sync_time_style(self, *_a):
        try:
            self._lbl_time.setStyleSheet(
                "color:%s;background:transparent;" % T.hex_of("dim"))
        except Exception:
            pass

    def _elapsed(self):
        return max(0.0, time.monotonic() - self._t0)

    def _tick(self):
        if self._closed:
            return
        self._refresh_text()

    def _paint_progress(self, value):
        """补间每帧回调：把插值后的位置画到进度条上。"""
        try:
            self.setProgress(float(value), 100.0)
        except Exception:
            pass

    def _refresh_text(self):
        if self._closed:
            return
        try:
            self._lbl_time.setText("已用 %.1f 秒" % self._elapsed())
        except Exception:
            pass
        # setText 会触发 SplashScreen 重新排版，只在文字真的变了时才调。
        if self._note != self._applied_note:
            self._applied_note = self._note
            try:
                self.setText(self._note)
            except Exception:
                pass

    def _place_time(self):
        """把耗时标签贴到百分比左边（SplashScreen 的 branded 布局公式）。"""
        w, h = self.width(), self.height()
        if w <= 0 or h <= 0:
            return
        margin = min(32, min(w, h) // 8)
        available_w = max(0, w - margin * 2)
        available_h = max(0, h - margin * 2)
        gap = min(12, available_h // 16)
        caption = min(self.fontMetrics().height(), available_h // 6)
        bar_h = min(4, available_h // 8)
        status_top = h - margin - bar_h - gap - caption
        fm = self._lbl_time.fontMetrics()
        percent_w = min(available_w // 3, fm.horizontalAdvance("100%") + gap)
        tw = max(70, fm.horizontalAdvance("已用 00.0 秒") + 10)
        x = w - margin - percent_w - tw - 6
        self._lbl_time.setGeometry(max(margin, int(x)), int(status_top),
                                   int(tw), int(caption))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place_time()

    # -- 外部驱动 ---------------------------------------------------- #
    def step(self, done, total=100):
        """上报一次真实进度。补间负责把它挪过去，这里只改目标。"""
        try:
            total = float(total) or 100.0
            value = max(0.0, min(100.0, float(done) / total * 100.0))
        except Exception:
            return
        if value > self._target:
            self._target = value
        self._tween.set_target(self._target)

    def say(self, text):
        self._note = str(text or "")
        self._refresh_text()

    def finish(self):
        """走完进度并退场；重复调用安全。"""
        if self._closed:
            return
        self._target = 100.0
        # 收尾直接把目标拉满并走完剩下的路，不再等补间慢慢追，
        # 否则「准备就绪」已经写出来了，条还停在 92%。
        self._tween.set_target(100.0, duration=340, force=True)
        # 让进度条真的走到最右端再退场。
        QTimer.singleShot(420, self._close)

    def _close(self):
        if self._closed:
            return
        self._closed = True
        try:
            self._clock.stop()
        except Exception:
            pass
        try:
            self.setProgress(100, 100)
            self.setText("准备就绪 · 共 %.1f 秒" % self._elapsed())
            self._lbl_time.setText("已用 %.1f 秒" % self._elapsed())
        except Exception:
            pass
        QTimer.singleShot(140, self._dismiss)

    def _dismiss(self):
        try:
            self.dismiss()
        except Exception:
            self.hide()
            self._on_dismissed()

    def _on_dismissed(self):
        self.finished.emit()
        self.deleteLater()


# --------------------------------------------------------------------- #
# 动态背景：极光光带
# --------------------------------------------------------------------- #

# 每条光带的参数：(色相偏移, 饱和度, 明度, 中心高度比, 振幅比, 厚度比, 相速)
# 色相偏移围绕主题强调色展开，蓝 → 青 → 紫，观感对齐 Fluent-Qt Gallery
# 首页 hero 背景那种「多色轨道光带」。
# 每条光带：不画横贯全宽的长带，而是画「一小段弧光」在画面里缓慢漂移。
# (色相偏移, 饱和度, 明度, 中心高度比, 长度比, 厚度比, 波动相速, 漂移速度)
# 尺度小、彼此分散，才不会在卡片之间连成一大片色块压住文字。
_RIBBONS = (
    (-0.085, 0.90, 0.95, 0.13, 0.30, 0.0075, 0.115, 0.055),
    (0.055, 0.82, 0.90, 0.29, 0.24, 0.0058, -0.085, -0.040),
    (-0.015, 0.95, 0.97, 0.70, 0.34, 0.0088, 0.070, 0.032),
    (0.140, 0.76, 0.93, 0.86, 0.22, 0.0052, -0.125, -0.048),
)


def _hsv(hue, sat, val, alpha=255):
    c = QColor.fromHsvF(hue % 1.0, max(0.0, min(1.0, sat)),
                        max(0.0, min(1.0, val)))
    c.setAlpha(int(alpha))
    return c


class AuroraBackdrop(QWidget):
    """铺在 NavigationView 最底层的极光背景。

    自绘一个普通控件（不是 ParticleBackdrop），因此绘制顺序由 Qt 的
    兄弟 z 序决定：`lower()` 之后永远在内容面板之下，不会压住卡片。
    颜色由主题强调色的色相派生，深浅色各一套。
    """

    FPS = 30

    def __init__(self, parent=None, alpha=200):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        # 不要设 WA_OpaquePaintEvent：那个标志会告诉合成器「本控件完全覆盖
        # 自己的矩形」，在内容面板半透明（整窗走 translucent 合成）时，
        # 部分驱动会把这一层提到兄弟控件之上，于是光带盖住正文。
        self.setAutoFillBackground(False)
        self.setFocusPolicy(Qt.NoFocus)
        self._t = 0.0
        self._pane_w = 0
        self._running = True
        self._timer = QTimer(self)
        self._timer.setInterval(int(1000 / self.FPS))
        self._timer.timeout.connect(self._tick)
        self._timer.start()
        T.theme_bus.changed.connect(self._on_theme)

    # -- 状态 -------------------------------------------------------- #
    def _tick(self):
        self._t += 0.016
        if self.isVisible():
            self.update()

    def _on_theme(self, *_):
        self.update()

    def set_scrim_width(self, width):
        """左侧导航区的不透明压暗宽度，保证侧栏文字清晰。"""
        w = max(0, int(width))
        if w != self._pane_w:
            self._pane_w = w
            self.update()

    def set_running(self, on):
        self._running = bool(on)
        if self._running:
            if not self._timer.isActive():
                self._timer.start()
            self.update()
        else:
            self._timer.stop()
            self.update()

    def _colors(self):
        dark = T.is_dark()
        base = QColor(T.hex_of("accent", dark))
        hue = base.hsvHueF()
        if hue < 0:
            hue = 0.60
        out = []
        for dh, sat, val, cy, seg, thick, spd, drift in _RIBBONS:
            if dark:
                c = _hsv(hue + dh, sat * 0.92, min(1.0, val * 1.02))
            else:
                c = _hsv(hue + dh, sat * 0.72, min(1.0, val * 0.92))
            out.append((c, cy, seg, thick, spd, drift))
        return out

    # -- 绘制 -------------------------------------------------------- #
    def draw(self, p):
        p.setRenderHint(QPainter.Antialiasing, True)
        w = max(1, self.width())
        h = max(1, self.height())
        dark = T.is_dark()

        # 底色：整块不透明，内容面板半透明叠上来才能透出光带。
        p.fillRect(self.rect(), T.color("bg", dark))

        # 两团很淡的柔光，只给画面一点色彩倾向，不做大面积铺色。
        for cx, cy, r, hue_shift, a in (
                (0.16, 0.08, 0.90, -0.06, 26 if dark else 16),
                (0.88, 0.94, 1.00, 0.10, 24 if dark else 14)):
            col = self._colors()[0][0]
            c = QColor(col)
            c.setAlpha(int(a))
            g = QRadialGradient(QPointF(w * cx, h * cy), max(w, h) * r * 0.6)
            g.setColorAt(0.0, c)
            c2 = QColor(c)
            c2.setAlpha(0)
            g.setColorAt(1.0, c2)
            p.fillRect(self.rect(), QBrush(g))

        # 光带：不画横贯全宽的长带，而是画一小段弧光在画面里缓慢漂移。
        # 这样即使面板半透明，也只在局部露一点颜色，不会连成大片压住正文。
        for idx, (col, cy, seg, thick, spd, drift) in enumerate(self._colors()):
            span = w * seg                      # 这一段的水平长度
            # 中心点沿画面缓慢往返漂移，左右留出余量，避免贴边被裁断。
            cx = w * (0.5 + 0.34 * math.sin(self._t * drift * 2.0 * math.pi
                                            + idx * 1.31))
            x0 = cx - span / 2.0
            x1 = cx + span / 2.0
            k1 = 2.0 * math.pi / (span * 1.15)
            k2 = 2.0 * math.pi / (span * 0.52)
            ph = self._t * spd * 2.0 * math.pi + idx * 1.7
            base_y = h * cy
            amp_px = h * 0.030                 # 起伏幅度只有画面的 3%
            path = QPainterPath()
            step = 7.0
            first = True
            x = x0
            while x <= x1:
                # 两端做淡出用的权重，用同样的权重缩振幅，弧光才像「一段」
                edge = min(1.0, (x - x0) / (span * 0.28),
                           (x1 - x) / (span * 0.28))
                env = max(0.0, edge)
                y = (base_y
                     + amp_px * env * math.sin(k1 * (x - x0) + ph)
                     + amp_px * 0.45 * env * math.sin(k2 * (x - x0) - ph * 0.73))
                if first:
                    path.moveTo(x, y)
                    first = False
                else:
                    path.lineTo(x, y)
                x += step

            width = max(1.3, h * thick)
            # 辉光：三层同路径描边，越宽越淡。倍率压在 2.4 倍内，
            # 否则宽笔画会糊成一大片色块。
            for mult, alpha in ((2.4, 14), (1.6, 26),
                                (1.0, 168 if dark else 132)):
                c = QColor(col)
                c.setAlpha(int(alpha))
                pen = QPen(c)
                pen.setWidthF(width * mult)
                pen.setCapStyle(Qt.RoundCap)
                pen.setJoinStyle(Qt.RoundJoin)
                p.setPen(pen)
                p.drawPath(path)

        # 稀疏的漂浮亮点，增加一点「活」的感觉。
        p.setPen(Qt.NoPen)
        for i in range(26):
            a = i * 2.399963  # 黄金角，分布均匀
            rad = 0.30 + 0.55 * ((i * 37 % 100) / 100.0)
            x = w * (0.5 + 0.46 * math.cos(a + self._t * 0.045 * (1 + i % 3)))
            y = h * (0.5 + 0.44 * math.sin(a * 1.31 - self._t * 0.055 * (1 + i % 4)))
            r = 1.1 + 2.2 * ((i * 53 % 100) / 100.0)
            c = QColor(self._colors()[i % 4][0])
            c.setAlpha(int((34 if dark else 26) * (0.4 + 0.6 * rad)))
            p.setBrush(QBrush(c))
            p.drawEllipse(QPointF(x, y), r, r)

        # 左侧导航区压一层近乎不透明的底色，保证树形导航的文字可读；
        # 只在右边缘留一小段渐变过渡，避免出现生硬的直边。
        if self._pane_w > 0:
            solid = T.color("bg", dark)
            solid.setAlpha(250)
            p.fillRect(0, 0, self._pane_w, h, QBrush(solid))
            fade = min(46, max(18, int(w * 0.04)))
            g = QLinearGradient(self._pane_w, 0, self._pane_w + fade, 0)
            g.setColorAt(0.0, solid)
            edge = QColor(solid)
            edge.setAlpha(0)
            g.setColorAt(1.0, edge)
            p.fillRect(self._pane_w, 0, fade, h, QBrush(g))


class BackgroundNavigation(fluentqt.NavigationView):
    """Paint the aurora as the container surface, never as a host sibling."""

    def paintEvent(self, event):
        layer = getattr(self, "aurora", None)
        if layer is None or not layer.enabled:
            super().paintEvent(event)
            return
        p = QPainter(self)
        p.drawPixmap(0, 0, layer.frame())
        layer.paint_scrim(p)


class ParticleLayer(QObject):
    def __init__(self, nav, alpha=200):
        super().__init__(nav)
        self._nav = nav
        self._host = nav.contentHost()
        self._alpha = alpha
        self.enabled = True
        self._pb = AuroraBackdrop(nav)
        self._pb.hide()
        self._pb.set_running(False)
        self._frame = QPixmap()
        self._key = None
        self._dirty = True
        self._busy = set()
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)
        self._timer.start()
        nav.aurora = self
        self._host.installEventFilter(self)
        self.sync()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Move:
            # Only the narrow scrim edge changes when the native pane moves.
            from PySide6.QtCore import QRect
            left = min(event.oldPos().x(), event.pos().x())
            right = max(event.oldPos().x(), event.pos().x()) + 48
            self._nav.update(QRect(left, 0, right - left, self._nav.height()))
        return False

    def watch(self, anim):
        anim.stateChanged.connect(lambda state, _: self.set_busy(anim, state == anim.State.Running))

    def set_busy(self, source, busy):
        if busy:
            self._busy.add(source)
        else:
            self._busy.discard(source)

    def _tick(self):
        if self.enabled and self._nav.isVisible() and not self._busy:
            self._pb._t += 0.016
            self._dirty = True
            self._nav.update()

    def frame(self):
        size = self._nav.size()
        dpr = self._nav.devicePixelRatioF()
        key = (size, dpr, T.is_dark())
        if self._dirty or key != self._key:
            # Reuse the raster on every pane/layout frame; only the ambient
            # clock, DPI, theme or window size can invalidate it.
            if (self._frame.isNull() or key != self._key):
                self._frame = QPixmap(size * dpr)
                self._frame.setDevicePixelRatio(dpr)
            self._pb.resize(size)
            p = QPainter(self._frame)
            self._pb.draw(p)
            p.end()
            self._key, self._dirty = key, False
        return self._frame

    def paint_scrim(self, p):
        width = self._host.x()
        if width <= 0:
            return
        color = T.color("bg")
        color.setAlpha(250)
        height = self._nav.height()
        p.fillRect(0, 0, width, height, color)
        fade = min(46, max(18, int(self._nav.width() * 0.04)))
        gradient = QLinearGradient(width, 0, width + fade, 0)
        gradient.setColorAt(0.0, color)
        color.setAlpha(0)
        gradient.setColorAt(1.0, color)
        p.fillRect(width, 0, fade, height, QBrush(gradient))

    def sync(self):
        dark = T.is_dark()
        base = T.color("card" if dark else "bg", dark)
        base.setAlpha(self._alpha)
        self._host.setContentSurface(base, float(T.RADIUS_PANEL), QColor())
        self._dirty = True
        self._nav.update()
