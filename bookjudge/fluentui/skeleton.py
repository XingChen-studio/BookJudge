# -*- coding: utf-8 -*-
"""分析中的骨架屏：占位块 + 扫光。

分析一本长书要几十秒。这段时间里页面要么停在上一本书的结果上，要么
停在空态页，用户看不出「正在干活」。骨架屏先用和结果页同构的灰色块
把版式占住，再让一道柔和的高光从左往右扫过去——它同时回答两个问题：
「在跑」和「跑完大概长这样」。

扫光不用 QPropertyAnimation 逐控件跑，而是整页共享一个相位：一个 50ms
的定时器推进 `_phase`，所有占位块用同一个相位画渐变。动画必须画在占位块
自己身上：页面父层位于 Card 下方，若在那里画整页扫光，光带会被卡片挡住。
"""
from __future__ import annotations

from PySide6.QtCore import (QEasingCurve, QRectF, Qt, QTimer,
                            QVariantAnimation)
from PySide6.QtGui import QColor, QLinearGradient, QPainter
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout,
                               QWidget)

from . import theme as T
from .widgets import Card, Page, font


def _shimmer_gradient(rect, phase, dark):
    """共用相位的高光渐变；矩形用页面坐标，笔刷再映射到块内。"""
    band = max(120.0, rect.width() * 0.55)
    span = rect.width() + band * 2.0
    x = rect.left() - band + span * phase
    g = QLinearGradient(x, 0, x + band, 0)
    g.setColorAt(0.0, QColor(255, 255, 255, 0))
    g.setColorAt(0.40, QColor(255, 255, 255, 18 if dark else 74))
    g.setColorAt(0.55, QColor(255, 255, 255, 58 if dark else 172))
    g.setColorAt(0.70, QColor(255, 255, 255, 18 if dark else 74))
    g.setColorAt(1.0, QColor(255, 255, 255, 0))
    return g


class Shimmer(QWidget):
    """一个会扫光的占位块。

    `radius` 为 None 时按高度取半（胶囊），否则用给定值——骨架屏里的
    大块（卡片轮廓）用大圆角，细行（文字占位）用胶囊，跟真实控件的
    圆角规则保持一致。
    """

    def __init__(self, parent=None, radius=None, height=None, width=None,
                 phase=0.0):
        super().__init__(parent)
        self._radius = radius
        self._phase = float(phase)
        if height is not None:
            self.setFixedHeight(int(height))
        if width is not None:
            self.setMinimumWidth(int(width))
            self.setMaximumWidth(int(width))
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

    def set_phase(self, phase):
        phase = float(phase)
        if phase != self._phase:
            self._phase = phase
            self.update()

    def paintEvent(self, _e):
        dark = T.is_dark()
        w, h = self.width(), self.height()
        if w <= 1 or h <= 1:
            return
        r = QRectF(0, 0, w, h)
        rad = (h / 2.0) if self._radius is None else float(self._radius)
        rad = min(rad, h / 2.0, w / 2.0)

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        # 底色：比卡片底色明显深一档的灰，一眼能看出「这里是占位」。
        # 深色下反而要更亮一点，否则和卡片糊在一起。
        if dark:
            base = T.mix(T.hex_of("card", dark), "#FFFFFF", 0.14)
        else:
            base = T.mix(T.hex_of("card", dark), T.hex_of("border", dark), 1.05)
        p.setBrush(base)
        p.drawRoundedRect(r, rad, rad)

        # 扫光：一道 80% 块宽的柔和高光，相位 0→1 循环。色标 55% 对准
        # 光带中心，让高光从块左缘进入、从右缘离开。
        p.setBrush(_shimmer_gradient(QRectF(0, 0, w, h), self._phase, dark))
        p.drawRoundedRect(r, rad, rad)


class SkeletonPage(Page):
    """分析进行中的骨架屏。

    版式照着「维度得分」页摆：标题占位 → 大评分卡（圆环 + 右侧三行）
    → 左右两张卡（雷达 + 指标行）→ 底部三行说明。用户看到的是「结果页
    的轮廓」，分析完成后内容填进同样的位置，视觉上不会跳。
    """

    FPS_MS = 50
    CYCLE = 1.55          # 一次扫光走完的时长（秒）
    CARD_R = 20.0         # 与真实卡片同心
    ROW_R = 8.0

    def __init__(self, parent=None):
        super().__init__(parent)
        self._t = 0.0
        self._phase = 0.0
        self._blocks = []
        self._caption = "正在分析…"
        self._fade = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 20, 22, 16)
        outer.setSpacing(14)

        # —— 标题区：一行标题占位 + 一行说明占位 + 阶段文字 ——
        head = QVBoxLayout()
        head.setSpacing(9)
        row = QHBoxLayout()
        row.setSpacing(10)
        self._title_block = self._block(row, height=26, width=232, radius=8)
        row.addStretch(1)
        head.addLayout(row)
        self._sub_block = self._block(head, height=12, width=430, radius=6)
        self.caption = QLabel(self._caption, self)
        self.caption.setFont(font(12.5, False))
        head.addWidget(self.caption)
        head_host = QWidget(self)
        head_host.setLayout(head)
        head_host.setSizePolicy(QSizePolicy.Policy.Preferred,
                                QSizePolicy.Policy.Fixed)
        outer.addWidget(head_host)

        # —— 大评分卡：真 Card 当壳，占位块落在卡内 ——
        hero = Card(padding=20, hover=False, animate=False, parent=self)
        hero.setSizePolicy(QSizePolicy.Policy.Expanding,
                           QSizePolicy.Policy.Fixed)
        hero.setFixedHeight(212)
        hl = QHBoxLayout()
        hl.setSpacing(28)
        self._ring = self._block(hl, height=140, width=140, radius=70)
        right = QVBoxLayout()
        right.setSpacing(14)
        right.addStretch(1)
        self._l1 = self._block(right, height=30, radius=8)
        self._l2 = self._block(right, height=12, radius=6)
        self._l3 = self._block(right, height=12, radius=6)
        right.addStretch(1)
        hl.addLayout(right, 1)
        hero.add_layout(hl)
        outer.addWidget(hero)

        # —— 左右两张卡：左雷达、右五条指标行 ——
        row2 = QHBoxLayout()
        row2.setSpacing(14)
        lcard = Card(padding=16, hover=False, animate=False, parent=self)
        lcard.setSizePolicy(QSizePolicy.Policy.Preferred,
                            QSizePolicy.Policy.Expanding)
        ll = QVBoxLayout()
        ll.setSpacing(10)
        self._radar = self._block(ll, height=246, radius=self.CARD_R)
        ll.addStretch(1)
        lcard.add_layout(ll)
        row2.addWidget(lcard, 5)

        rcard = Card(padding=16, hover=False, animate=False, parent=self)
        rcard.setSizePolicy(QSizePolicy.Policy.Preferred,
                            QSizePolicy.Policy.Expanding)
        rl = QVBoxLayout()
        rl.setSpacing(11)
        for _ in range(5):
            self._block(rl, height=34, radius=8)
        rl.addStretch(1)
        rcard.add_layout(rl)
        row2.addWidget(rcard, 6)
        outer.addLayout(row2, 1)

        # —— 底部一张卡：三行说明 ——
        fcard = Card(padding=16, hover=False, animate=False, parent=self)
        fl = QVBoxLayout()
        fl.setSpacing(10)
        for w in (0.94, 0.82, 0.58):
            self._block(fl, height=12, width=int(980 * w), radius=6)
        fcard.add_layout(fl)
        outer.addWidget(fcard)

        self._clock = QTimer(self)
        self._clock.setInterval(self.FPS_MS)
        self._clock.timeout.connect(self._tick)
        self.track_theme()
        self._theme_changed()

    # -- 内部 -------------------------------------------------------- #
    def _block(self, lay, height=None, width=None, radius=None):
        b = Shimmer(self, radius=radius, height=height, width=width,
                    phase=self._phase)
        if width is None:
            lay.addWidget(b)
        else:
            lay.addWidget(b, 0, Qt.AlignLeft)
        self._blocks.append(b)
        return b

    def _tick(self):
        self._t += self.FPS_MS / 1000.0
        self._phase = (self._t % self.CYCLE) / self.CYCLE
        for b in self._blocks:
            try:
                b.set_phase(self._phase)
            except RuntimeError:
                pass
        # Shimmer 自己重绘。它们位于 Card 内部，只有这样扫光才不会被卡片
        # 的实心底色盖住；20 FPS 与纯色块绘制仍保持很低的 CPU 占用。

    # -- 生命周期 ---------------------------------------------------- #
    def showEvent(self, e):
        super().showEvent(e)
        self.start_shimmer(0)

    def start_shimmer(self, fade_ms=0):
        """开始扫光；fade_ms 只做一次轻量淡入，不做滑入或整页合成。"""
        if self._fade is not None:
            try:
                self._fade.stop()
            except Exception:
                pass
            self._fade = None
            try:
                self.setGraphicsEffect(None)
            except Exception:
                pass
        # 先把静态骨架画出来，再让扫光在下一拍启动。若等淡入结束才首绘，
        # 用户会看到「空页面 → 骨架」的双跳。
        self.repaint()
        QTimer.singleShot(70, self._begin_clock)
        if fade_ms > 0:
            from PySide6.QtWidgets import QGraphicsOpacityEffect
            eff = QGraphicsOpacityEffect(self)
            eff.setOpacity(0.0)
            self.setGraphicsEffect(eff)
            # 被透明效果包住的控件会先显示一层底：显式设透明背景，避免
            # QGraphicsOpacityEffect 带来一块灰底。
            self.setAttribute(Qt.WA_TranslucentBackground, True)
            anim = QVariantAnimation(self)
            anim.setDuration(int(fade_ms))
            anim.setEasingCurve(QEasingCurve.OutCubic)
            anim.setStartValue(0.0)
            anim.setEndValue(1.0)
            anim.valueChanged.connect(eff.setOpacity)

            def done():
                try:
                    self.setGraphicsEffect(None)
                except Exception:
                    pass
                self.setAttribute(Qt.WA_TranslucentBackground, False)
                self._fade = None

            anim.finished.connect(done)
            self._fade = anim
            anim.start()

    def _begin_clock(self):
        if not self.isVisible():
            return
        self._t = 0.0
        self._phase = 0.0
        try:
            self._clock.start()
        except Exception:
            pass

    def hideEvent(self, e):
        # 切走就停摆：没人看的扫光没必要每秒跑 20 帧。
        try:
            self._clock.stop()
        except Exception:
            pass
        if self._fade is not None:
            try:
                self._fade.stop()
            except Exception:
                pass
            self._fade = None
            try:
                self.setGraphicsEffect(None)
            except Exception:
                pass
        super().hideEvent(e)

    def set_caption(self, text):
        """骨架屏上方那句「正在做什么」，跟随分析阶段更新。"""
        self._caption = str(text)
        try:
            self.caption.setText(self._caption)
        except Exception:
            pass

    def snapshot(self):
        """把当前骨架屏拍成一张位图。

        结果到达时要「骨架淡出、内容浮现」，但骨架屏和结果页是堆栈里的
        两个页面，直接切页骨架会瞬间消失，中间那一帧就是白闪。先拍成位图
        盖在结果页上再淡出，骨架块和真实卡片在同一个位置上交叉，看不出接缝。
        """
        try:
            self._clock.stop()
        except Exception:
            pass
        try:
            return self.grab()
        except Exception:
            return None

    def _theme_changed(self, *_):
        try:
            self.caption.setStyleSheet(
                "color:%s;background:transparent;" % T.hex_of("dim"))
        except Exception:
            pass
        self.update()
        for b in self._blocks:
            try:
                b.update()
            except RuntimeError:
                pass
