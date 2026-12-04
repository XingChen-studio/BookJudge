# -*- coding: utf-8 -*-
"""FluentQt 版七个内容页面。

与旧 qtui/pages.py 保持同样的页面划分与 res 数据结构，但控件层换成
FluentQt 的原生控件（按钮 / 输入框 / 富文本 / 弹窗 / Toast），自绘的数据
可视化（环形评分、雷达、情感折线、权重彩带）继续复用移植过来的 charts.py
与 widgets.py。页面背景透明，让窗口的 Mica 材质透出来；卡片作为浮层承载
每一块内容。
"""
from __future__ import annotations

import math
import os

from PySide6.QtCore import (QEasingCurve, QPoint, QPointF, QPropertyAnimation, QRectF, Qt, QTimer, QVariantAnimation,
                            Signal)
from PySide6.QtGui import QBrush, QColor, QPainter, QPen
from PySide6.QtWidgets import (QDialog, QFileDialog, QGraphicsOpacityEffect,
                               QGridLayout, QHBoxLayout, QLabel, QSizePolicy,
                               QVBoxLayout, QWidget)

import fluentqt
from fluentqt import Button, TextEdit

from .. import emotion as EMO
from . import charts, theme as T, widgets
from .widgets import (BalancedLabel, BulletList, Card, ChartScroll, Divider,
                      LevelChip, MetricRow, MiniBar, Page, SectionTitle, StatTile,
                      Themed, balanced_lines, font, num_font, tabular_width)


def _toast(parent, message, severity="Informational", duration=2400):
    """弹一个 Fluent 风格的短暂通知。"""
    sev = getattr(fluentqt.Toast.Severity, severity, fluentqt.Toast.Severity.Informational)
    anchor = parent.window() if parent is not None else None
    try:
        fluentqt.Toast.showToast(anchor, message, severity=sev, durationMs=duration)
    except Exception:
        pass


def _button(text, accent=False, subtle=False, parent=None):
    """统一生成 FluentQt 按钮，避免每处重复写样式枚举。"""
    b = Button(text, parent)
    if accent:
        b.setFluentStyle(Button.ButtonStyle.Accent)
    elif subtle:
        b.setFluentStyle(Button.ButtonStyle.Subtle)
    else:
        b.setFluentStyle(Button.ButtonStyle.Standard)
    return b


def _num(v, default=0.0):
    """安全转 float：None / 非数字统一回落到 default。"""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return default
    return f if f == f else default      # 挡掉 nan


def _clamp01(v):
    return max(0.0, min(1.0, _num(v)))


def _span_text(chars, minutes):
    """把字数与预估时长写成人话：短文本不要出现「0.0 万字 / 0 分钟」。"""
    chars = _num(chars)
    minutes = _num(minutes)
    if chars < 10000:
        size = "%d 字" % int(round(chars))
    else:
        size = "%.1f 万字" % (chars / 10000.0)
    if minutes < 1:
        dur = "不到 1 分钟"
    elif minutes < 60:
        dur = "%d 分钟" % int(round(minutes))
    elif minutes < 600:
        dur = "约 %.1f 小时" % (minutes / 60.0)
    else:
        # 长篇（几百小时）写成「约 269 小时」：小数位没必要，且更容易被裁。
        dur = "约 %d 小时" % int(round(minutes / 60.0))
    return size, dur


class Txt(QLabel, Themed):
    """跟随主题变色的文本标签（复用移植后的 Themed 与主题色）。"""

    def __init__(self, text="", px=13, bold=False, key="body", wrap=False, parent=None):
        super().__init__(text, parent)
        self._px = px
        self._bold = bold
        self._key = key
        self.setFont(font(px, bold))
        if wrap:
            self.setWordWrap(True)
        self.track_theme()
        self._restyle()

    def _theme_changed(self, *_):
        self._restyle()

    def _restyle(self):
        self.setFont(font(self._px, self._bold))
        self.setStyleSheet("color:%s;background:transparent;" % T.hex_of(self._key))


class MetricDialog(QDialog):
    """指标口径弹窗：这个指标在评什么、怎么算、出处。"""

    def __init__(self, item, parent=None):
        super().__init__(parent)
        self.setWindowTitle("指标口径 · %s" % item.get("name", ""))
        self.setMinimumWidth(560)
        dark = T.is_dark()
        self.setStyleSheet("QDialog{background:%s;}" % T.hex_of("card", dark))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(T.SPACE_5, T.SPACE_5,
                                T.SPACE_5, T.SPACE_5)
        lay.setSpacing(T.SPACE_2)

        lay.addWidget(Txt(item.get("name") or "—", 17, True, "text", True))
        sc = item.get("score")
        head = QHBoxLayout()
        head.setSpacing(T.SPACE_2)
        head.addWidget(Txt("原始数值 %s" % (item.get("value_text") or "—"), 12.5, False, "dim"))
        head.addStretch(1)
        if sc is not None:
            head.addWidget(Txt("得分 %.1f / 100" % (float(sc) * 100), 13, True, "text"))
            head.addWidget(LevelChip(item.get("level") or "—"))
        lay.addLayout(head)

        lay.addWidget(Divider())
        for title, value in (("在评什么", item.get("what")),
                             ("怎么算", item.get("how")),
                             ("出处", item.get("ref"))):
            if not value:
                continue
            lay.addWidget(Txt(title, 11.5, True, "dim"))
            v = Txt(str(value), 12.5, False, "body", True)
            v.setTextInteractionFlags(Qt.TextSelectableByMouse)
            lay.addWidget(v)

        if sc is None:
            lay.addWidget(Txt("样本太短或该指标不适用，本次不参与打分。", 12, False, "warn", True))

        lay.addSpacing(4)
        btn = QHBoxLayout()
        btn.addStretch(1)
        ok = _button("知道了", accent=True, parent=self)
        ok.clicked.connect(self.accept)
        btn.addWidget(ok)
        lay.addLayout(btn)


class BasePage(Page):
    """所有内容页的骨架：标题 + 说明 + 滚动区。

    ``fill_mode`` 为 True 的页面不使用滚动区，内容直接铺满页面剩余高度
    （报告原文这种「整块文本要占满可视区」的页面用得到）。
    """

    page_title = ""
    page_sub = ""
    fill_mode = False

    def __init__(self, parent=None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        # 左右留白从令牌取：PAGE_PAD_L 就是「标题、卡片、正文共用同一条
        # 左竖线」这条基准。原来右侧是 12，而滚动区里又给 col 加了 10px
        # 内边距 + 滚动条本身 10px，卡片右缘比左缘多缩进一倍，看着像整块
        # 内容偏左。现在滚动条槽位常驻（见 ChartScroll），右侧只留
        # PAGE_PAD_R，四边就平衡了。
        outer.setContentsMargins(T.PAGE_PAD_L, T.PAGE_PAD_T,
                                 T.PAGE_PAD_R, T.PAGE_PAD_B)
        outer.setSpacing(T.SPACE_3)
        # 记下外层布局：需要「常驻在页面上、不随每次 rebuild 重建」的控件
        # （报告页工具条）要插到这里，而不是插进 fill —— fill 会被 _clear()
        # 清空重建，常驻控件放进去第一轮就被删掉了。
        self.outer = outer

        head = QVBoxLayout()
        # 标题与副标题之间 4px：原来是 4，但它俩现在紧贴同一条左竖线，
        # 间距再大就会读成两块不相关的内容。
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(T.SPACE_1)
        # 页面标题也走均衡折行：窄窗口下「维度得分 · 五维评分」不会断成
        # 「维度得分 · 五维评」+「分」这种末行只剩一两个字的形状。
        self.lbl_title = BalancedLabel(self.page_title, 24, True, self,
                                       max_lines=2, color_key="text")
        # 关键：QLabel 自己有 9px 的内部缩进（字体左右 bearing），在
        # 「标题 vs 卡片」这种跨控件对齐里就是一条 9px 的错位。把
        # contentsMargins 归零，标题的绘制原点才和卡片的左边缘重合。
        self.lbl_title.setContentsMargins(0, 0, 0, 0)
        self.lbl_title.setIndent(0)
        head.addWidget(self.lbl_title)
        self.lbl_sub = None
        if self.page_sub:
            self.lbl_sub = Txt(self.page_sub, 12.5, False, "dim", True)
            self.lbl_sub.setContentsMargins(0, 0, 0, 0)
            self.lbl_sub.setIndent(0)
            head.addWidget(self.lbl_sub)
        # 标题区装进一个垂直 Fixed 的容器：QVBoxLayout 在「下方内容为空」
        # 时（例如还没分析就切到报告原文）会把多余高度均分给标题，标题就
        # 飘到页面中间。Fixed 容器不会被拉伸，标题永远贴顶。
        head_box = QWidget(self)
        head_box.setLayout(head)
        head.setContentsMargins(0, 0, 0, 0)
        # 关键：卡片为了画柔和阴影，四周留了 SHADOW_PAD 的透明边，真正能被
        # 看见的白底从布局框再往里缩 SHADOW_PAD。标题若贴着布局框画，肉眼
        # 看到的就是「标题比卡片左边缘突出 13px」。
        # 这里把标题区右移同样的距离，让标题的字与卡片的白边落在同一条竖线上；
        # 再减 2px 抵掉字形自身的左边距（bearing），对齐的是墨迹而不是外框。
        head_box.setContentsMargins(max(0, T.SHADOW_PAD - 2), 0, 0, 0)
        head_box.setSizePolicy(QSizePolicy.Policy.Preferred,
                               QSizePolicy.Policy.Fixed)
        outer.addWidget(head_box)

        self.scroll = None
        self.fill = None
        self.fill_host = None
        if self.fill_mode:
            # fill 布局装进一个 Expanding 的容器：空的 QVBoxLayout 最大尺寸是
            # 0，塞在 outer 里吃不到剩余高度，QVBoxLayout 就把多余空间均分给
            # 标题（未分析时切到报告原文，标题会飘到页面中间）。
            self.fill = QVBoxLayout()
            # 右边留出与滚动条槽位等宽的 10px：滚动区的页（其余七页）卡片
            # 右缘会被滚动条槽位占掉 10px，fill 模式的页（报告原文）没有
            # 滚动条。不留这一条，切到报告页时整块内容会横向多出 10px。
            self.fill.setContentsMargins(0, 0, T.SCROLL_GUTTER, 0)
            self.fill.setSpacing(T.SPACE_3)
            self.fill_host = QWidget(self)
            self.fill_host.setLayout(self.fill)
            self.fill_host.setContentsMargins(0, 0, 0, 0)
            self.fill_host.setSizePolicy(QSizePolicy.Policy.Preferred,
                                         QSizePolicy.Policy.Expanding)
            outer.addWidget(self.fill_host, 1)
        else:
            self.scroll = ChartScroll(self)
            outer.addWidget(self.scroll, 1)
        self.res = None
        self._fade = None
        self._handover_pending = False
        self._motion_timers = []

    def _schedule_motion(self, delay, callback):
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._motion_timers.append(timer)
        def fire():
            try:
                callback()
            finally:
                if timer in self._motion_timers:
                    self._motion_timers.remove(timer)
                timer.deleteLater()
        timer.timeout.connect(fire)
        timer.start(max(0, int(delay)))
        return timer

    def _cancel_motion(self):
        for timer in tuple(self._motion_timers):
            timer.stop()
            timer.deleteLater()
        self._motion_timers.clear()
        for w in self._enter_items():
            if getattr(w, "_revealed", True) is False:
                continue
            try:
                anim = getattr(w, "_reveal_anim", None)
                if anim is not None:
                    anim.stop()
                    w._reveal = 1.0
                    group_effect = getattr(w, "_group_reveal", None)
                    if group_effect is not None:
                        group_effect.set_opacity(1.0)
                    w.update()
            except Exception:
                pass
            try:
                anim = getattr(w, "_rise_anim", None)
                if (not isinstance(w, Card)
                        and isinstance(w.graphicsEffect(), widgets._RiseEffect)):
                    if anim is not None:
                        anim.stop()
                        anim.deleteLater()
                        w._rise_anim = None
                    w.setGraphicsEffect(None)
                    w._revealed = True
            except Exception:
                pass

    # —— 入场动画：切到本页时，标题、卡片、图表依次错开浮现 ——
    def showEvent(self, e):
        super().showEvent(e)
        # 骨架屏交接：切过来的这一帧由 window 统一编排（骨架淡出 + 内容
        # 逐块浮现），这里不能再播一遍，否则两套动画叠在一起会看到两次淡入。
        if self._handover_pending:
            self._handover_pending = False
            return
        self._prepare_enter()

    def _prepare_enter(self):
        if self.scroll is not None:
            self.scroll._reveal_ready = False
        self.hold_enter()
        self._schedule_motion(0, self._delayed_enter)

    def hold_enter(self):
        """把所有一级元素摆成「已占位、完全不可见」，等骨架屏交接。

        关键点是只改绘制、不改几何、不 setVisible(False)：布局此刻已经跑到
        最终位置，内容浮出来时下面的卡片不会被顶下去——这就是「整页不跳动」。
        """
        for w in self._enter_items():
            try:
                w._revealed = True
            except Exception:
                pass
            if hasattr(w, "reveal_hold"):
                widgets._safe_call(w, "reveal_hold")
            else:
                widgets.hold(w)

    def play_handover(self, step=60, duration=300, delay=0):
        """从 hold 状态按视觉顺序逐块浮现：每块错开 `step` 毫秒。

        顺序就是 `_enter_items()` 的顺序（标题 → 副标题 → 卡片自上而下），
        所以观感是「从上到下依次出现」，而不是整页一起亮起来。

        `delay` 是整体推迟：骨架位图和真实内容是两套版式，占位条比真文字
        宽、灰圆环比真圆环大，两层同时有可观的不透明度就是双影。让内容
        晚 `delay` 毫秒起步，等骨架先退掉大半，两层就不会叠在一起看。
        """
        items = self._enter_items()
        # 首屏之下的块不参与这轮错峰：它们此刻在屏幕外，播了也看不见，却会
        # 把 _revealed 置成 True，等滚到视口时滚动显现就认为「已经出现过」而
        # 不再浮现——等于白丢了整页下半部分的入场。这里让它们保持 hold，
        # 交回给 ChartScroll 的滚动显现。
        on_screen, off_screen = self._split_visible()
        if off_screen:
            for w in off_screen:
                try:
                    w._revealed = False
                except Exception:
                    pass
            visible_set = set(id(w) for w in on_screen)
        else:
            visible_set = None
        slot = 0      # 只给真正会浮现的块编号，避免屏幕外的块占掉时间槽
        for w in items:
            if visible_set is not None and id(w) not in visible_set:
                continue
            delay_i = int(delay + slot * step)
            slot += 1
            if hasattr(w, "reveal_show"):
                fn = (lambda w=w: widgets._safe_call2(w, "reveal_show", duration))
            else:
                fn = (lambda w=w: widgets._rise(w, duration))
            if delay_i <= 0:
                fn()
            else:
                self._schedule_motion(delay_i, fn)
        if self.scroll is not None:
            self.scroll._reveal_ready = True
        return items

    def _enter_items(self):
        """按视觉顺序收集本页的一级元素，用于错峰入场。"""
        items = []
        t = getattr(self, "lbl_title", None)
        if t is not None:
            items.append(t)
        s = getattr(self, "lbl_sub", None)
        if s is not None:
            items.append(s)
        for index in range(1, self.outer.count() - 1):
            widget = self.outer.itemAt(index).widget()
            if widget is not None and not widget.isHidden():
                items.append(widget)
        if self.scroll is not None:
            items.extend(self.scroll._reveal_targets())
        elif self.fill is not None:
            for i in range(self.fill.count()):
                it = self.fill.itemAt(i)
                w = it.widget() if it is not None else None
                # 用 isHidden() 而不是 isVisible()：骨架屏交接时本页还没显示，
                # isVisible() 会一律为 False，收集结果就是空的。
                if w is not None and not w.isHidden():
                    items.append(w)
        return items

    def _play_enter(self):
        """把入场拆到元素级：标题先落，卡片一张张跟上。

        整页一起淡入看起来只是「画面刷新了一下」；元素依次出现才读得出
        「这页是被搭起来的」。每块错峰 50ms。

        滚动区里的内容还要分两拨：首屏之内的走错峰入场，首屏之下的先摆成
        「未出现」，等滚动到视口再浮现（scroll reveal）。
        """
        try:
            on_screen, off_screen = self._split_visible()
            widgets.stagger(on_screen, step=50, duration=280,
                            schedule=self._schedule_motion)
            for w in off_screen:
                w._revealed = False
            if self.scroll is not None:
                self.scroll._reveal_ready = True
        except Exception:
            pass

    def _split_visible(self):
        """把一级元素分成「首屏内」与「首屏外」两拨。"""
        items = self._enter_items()
        if self.scroll is None:
            return items, []
        lo, hi = self.scroll._viewport_band()
        head = []
        body = []
        for w in items:
            if w in (getattr(self, "lbl_title", None),
                     getattr(self, "lbl_sub", None)):
                head.append(w)
                continue
            try:
                y = w.mapTo(self.scroll.inner, QPoint(0, 0)).y()
            except Exception:
                head.append(w)
                continue
            if y <= hi:
                head.append(w)
            else:
                body.append(w)
        return head, body

    def _end_enter(self):
        # 兼容旧调用点：现在动画由 widgets._rise 自己收尾，这里只清标记。
        self._fade = None

    def hideEvent(self, e):
        self._cancel_motion()
        # 半路被切走时收尾，免得下次进来带着半透明效果.
        if self._fade is not None:
            try:
                self._fade.stop()
            except Exception:
                pass
            try:
                self.setGraphicsEffect(None)
            except Exception:
                pass
            self._fade = None
        super().hideEvent(e)

    # 两种模式下统一的「往页面里加东西」入口
    def put(self, w, stretch=0):
        if self.fill is not None:
            self.fill.addWidget(w, stretch)
        else:
            self.scroll.add(w, stretch)
        return w

    def put_layout(self, lay):
        if self.fill is not None:
            self.fill.addLayout(lay)
        else:
            self.scroll.add_layout(lay)

    def put_inset(self, w, stretch=0, text=False):
        """放入一个「自己不是 Card」的控件，但让它与卡片的基准线对齐。

        滚动列里的 Card 四周留了 SHADOW_PAD 的透明边画阴影，肉眼看到的白底
        比控件框往里缩 13px。原生控件（LineChart 自带白底、纯文字提示）直接
        addWidget 会贴着列边缘，比卡片左出 13px，一页里就出现两条不同的竖线。

        text=True 用于纯文字：再减 2px 抵掉字形自身的左边距，对齐的是墨迹。
        """
        inset = T.SHADOW_PAD - 2 if text else T.SHADOW_PAD
        host = QWidget()
        lay = QVBoxLayout(host)
        lay.setContentsMargins(inset, 0, inset, 0)
        lay.setSpacing(0)
        lay.addWidget(w)
        host.setSizePolicy(QSizePolicy.Policy.Preferred,
                           QSizePolicy.Policy.Expanding if stretch else
                           QSizePolicy.Policy.Preferred)
        self.put(host, stretch)
        return host

    def _clear(self):
        if self.scroll is not None:
            self.scroll.clear()
            return
        while self.fill.count():
            item = self.fill.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

    def update_result(self, res):
        self._cancel_motion()
        self.res = res
        self._clear()
        if self.scroll is not None:
            self.scroll.reset_reveal()
        try:
            self.build(res)
        except Exception as exc:  # 单页出错不该拖垮整个界面
            box = Card("这一页渲染出错了")
            box.add(Txt("%s: %s" % (type(exc).__name__, exc), 12.5, False, "bad", True))
            self.put(box)
        if self.scroll is not None:
            self.scroll.col.addStretch(1)
        elif self.fill is not None and self.fill.count() == 0:
            # 空 fill 布局不能扩展，QVBoxLayout 会把多余高度均分给标题，
            # 标题就被顶到页面中间（未分析就切到报告原文就是这样）。
            # 补一个 spacer 让 fill 吃掉剩余高度，标题永远贴顶。
            self.fill.addStretch(1)
        # 分析完成时当前页已经可见，不会再触发 showEvent；这里补一次错峰入场，
        # 让「新数据落进页面」也是一段有节奏的呈现。
        if self.isVisible():
            self._prepare_enter()

    def _delayed_enter(self):
        """先把布局跑到最终位置，再决定谁在首屏、谁要等滚动。

        不做这一步时 mapTo() 拿到的是布局前的坐标（全部挤在 0 附近），
        滚动显现的「首屏 / 首屏外」就会判错。
        """
        try:
            lay = self.layout()
            if lay is not None:
                lay.activate()
            if self.scroll is not None:
                self.scroll.col.activate()
                self.scroll.inner.adjustSize()
        except Exception:
            pass
        self._play_enter()

    def build(self, res):
        raise NotImplementedError


def _dimension_details(items):
    """同一卡片的名称、数值与说明共用列；缺少说明时仍保留列位置。"""
    grid = QGridLayout()
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setHorizontalSpacing(T.SPACE_3)
    grid.setVerticalSpacing(T.SPACE_2)
    grid.setColumnMinimumWidth(0, 150)
    grid.setColumnMinimumWidth(1, 150)
    grid.setColumnStretch(2, 1)
    for row, item in enumerate(items):
        if len(item) < 2:
            continue
        label, value = item[:2]
        cells = [(label, False, "body"), (value, True, "text")]
        if len(item) >= 3 and item[2]:
            cells.append((item[2], False, "dim"))
        for col, (text, bold, tone) in enumerate(cells):
            cell = Txt(str(text), 12.5, bold, tone, True)
            # 只对齐文字，让控件填满网格单元，长说明按实际列宽换行。
            cell.setAlignment(Qt.AlignLeft | Qt.AlignTop)
            grid.addWidget(cell, row, col)
    return grid


class _ScoreRingCard(Card):
    def __init__(self, ring_size):
        super().__init__()
        self.ring = charts.ScoreRing(size=ring_size)

    def _play_reveal(self, duration=None, dy=None, bounce=False):
        super()._play_reveal(duration=duration, dy=dy, bounce=bounce)
        self.ring.roll_in()


class DetailPage(BasePage):
    page_title = "维度得分 · 五维评分"
    page_sub = "结构、文采、可读、规范、原创五个维度各 20 分，合计 100 分。"

    def build(self, res):
        g = res.get("grade") or {}

        top = _ScoreRingCard(168)
        row = QHBoxLayout()
        row.setSpacing(T.SPACE_5)
        ring = top.ring
        ring.set_value(res.get("total") or 0, color=g.get("color"), caption="综合评分",
                       sub="满分 100", animate=False)
        row.addWidget(ring, 0, Qt.AlignTop)

        side = QVBoxLayout()
        side.setSpacing(T.SPACE_1)
        side.addWidget(Txt(g.get("code") or "—", 34, True, "text"))
        side.addWidget(Txt(g.get("title") or "—", 15, True, "body"))
        side.addWidget(Txt(g.get("comment") or "", 12.5, False, "dim", True))
        side.addStretch(1)
        stat = QHBoxLayout()
        stat.setSpacing(T.SPACE_5)
        w = res.get("wonder") or {}
        _st = res.get("stats") or {}
        _chars, _dur = _span_text(_st.get("chars"), _st.get("read_minutes"))
        for label, val in (("字数", _chars),
                           ("情感基调", w.get("level") or "—"),
                           ("阅读时长", _dur)):
            t = StatTile(label, val)
            # 宽度按实际文字算，不再写死 110px——否则「约 269 小时」会被裁掉。
            t.setMinimumWidth(t.fit_width())
            stat.addWidget(t)
        stat.addStretch(1)
        side.addLayout(stat)
        row.addLayout(side, 1)
        top.add_layout(row)
        self.put(top)

        dims = res.get("dimensions") or {}
        from ..constants import DIM_ORDER

        axes = []
        for key in DIM_ORDER:
            d = dims.get(key)
            if not d:
                continue
            ratio = d.get("ratio")
            axes.append((d.get("short") or d.get("name") or key,
                         ratio if ratio is not None else 0.0,
                         d.get("name") or key))

        # 在线五维评分才展示 AI 的作品类型判断；离线维持单张大雷达。
        online_dims = any(bool((value or {}).get("online")) for value in dims.values())
        if len(axes) >= 3:
            radar_card = Card("五维雷达", "五个维度各 20 分，越靠外越好；颜色代表强弱。")
            radar = charts.RadarChart()
            radar.setFixedSize(280, 300) if online_dims else radar.setFixedSize(560, 400)
            radar.set_data(axes, animate=True)
            radar_wrap = QHBoxLayout()
            radar_wrap.addStretch(1)
            radar_wrap.addWidget(radar, 0)
            radar_wrap.addStretch(1)
            radar_card.add_layout(radar_wrap)

            if online_dims:
                literary = res.get("literary_type") or {}
                type_card = Card("作品类型判断", "AI 通读 · 类型倾向不代表作品优劣")
                if literary:
                    badge_row = QHBoxLayout()
                    badge_row.addWidget(widgets.Badge(literary.get("label") or "综合判断",
                                                       tone="accent"))
                    badge_row.addStretch(1)
                    badge_row.addWidget(Txt("判断把握 %d%%" % int(literary.get("confidence", 0)),
                                            11.5, False, "dim"))
                    type_card.add_layout(badge_row)
                    type_card.add(Txt(literary.get("summary") or "本次在线分析未生成概括。",
                                      13, True, "text", True))

                    signals = literary.get("signals") or {}
                    signal_labels = (("character_complexity", "人物复杂性"),
                                     ("motive_depth", "行为动因"),
                                     ("value_challenge", "价值观冲击"),
                                     ("human_social_insight", "人性与社会洞察"))
                    signal_rows = [(label, signals[key]) for key, label in signal_labels
                                   if key in signals]
                    if signal_rows:
                        signal_grid = QGridLayout()
                        signal_grid.setHorizontalSpacing(T.SPACE_2)
                        signal_grid.setVerticalSpacing(T.SPACE_1)
                        for i, (label, value) in enumerate(signal_rows):
                            signal_grid.addWidget(Txt(label, 11.5, False, "dim", True), i, 0)
                            bar = MiniBar(height=5)
                            bar.setMinimumWidth(56)
                            ratio = max(0.0, min(1.0, float(value) / 100.0))
                            bar.set_ratio(ratio, T.score_color(ratio))
                            signal_grid.addWidget(bar, i, 1)
                            signal_grid.addWidget(Txt("%d" % int(value), 11.5,
                                                      True, "text"), i, 2)
                        signal_grid.setColumnStretch(1, 1)
                        type_card.add_layout(signal_grid)

                    evidence = literary.get("evidence") or []
                    if evidence:
                        type_card.add(Divider())
                        type_card.add(Txt("判断依据", 11.5, True, "dim"))
                        type_card.add(BulletList(evidence, tone="accent"))
                    counterpoint = literary.get("counterpoint")
                    if counterpoint:
                        type_card.add(Txt("另一面 · " + str(counterpoint), 11.5,
                                          False, "dim", True))
                else:
                    type_card.add(Txt("在线五维评分已返回；本次没有可展示的作品类型判断。",
                                      12.5, False, "dim", True))

                pair = QHBoxLayout()
                pair.setSpacing(T.SPACE_3)
                pair.addWidget(radar_card, 1)
                pair.addWidget(type_card, 1)
                group = QWidget()
                group.setLayout(pair)
                group._reveal_items = (radar_card, type_card)
                self.put(group)
            else:
                self.put(radar_card)

        for key in DIM_ORDER:
            d = dims.get(key)
            if not d:
                continue
            card = Card()
            head = QHBoxLayout()
            head.setSpacing(T.SPACE_2)
            head.addWidget(Txt(d.get("name") or key, 15.5, True, "text"))
            head.addWidget(Txt(d.get("short") or "", 12, False, "dim"))
            head.addStretch(1)
            mb = MiniBar(height=6)
            mb.setFixedWidth(140)
            mb.set_ratio(d.get("ratio"), color=T.score_color(d.get("ratio")))
            head.addWidget(mb)
            head.addWidget(Txt("%.1f" % (d.get("score") or 0), 15, True, "text"))
            head.addWidget(Txt("/ %d" % (d.get("max") or 20), 12, False, "faint"))
            card.add_layout(head)
            details = _dimension_details(d.get("detail") or [])
            if details.count():
                card.add_layout(details)
            self.put(card)


class AnglesPage(BasePage):
    page_title = "角度地图 · 这本书是从哪些角度被判断的"
    page_sub = "8 个大角度、50 个可解释指标；点任意指标可查看它的口径与出处。"

    def update_result(self, res):
        amap = res.get("angles") or {}
        if getattr(self, "lbl_sub", None) is not None:
            head = ("8 个大角度、50 个可解释指标。在线模式下 8 个角度的得分由 AI 通读全文判断，"
                    "指标数值仍由本地统计算出；点任意指标可查看它的口径与出处。"
                    if amap.get("online") else
                    "8 个大角度、50 个可解释指标；离线时全部由本地统计算出，"
                    "点任意指标可查看它的口径与出处。")
            self.lbl_sub.setText(head)
        super().update_result(res)

    def build(self, res):
        amap = res.get("angles") or {}
        angles = amap.get("angles") or []
        ai_on = bool(amap.get("online"))

        # 概览
        ov = _ScoreRingCard(150)
        row = QHBoxLayout()
        row.setSpacing(T.SPACE_5)
        total = amap.get("score")
        ring = ov.ring
        ring.set_value(total or 0, color=T.score_color((total or 0) / 100.0),
                       caption="角度总分", sub="满分 100", animate=False)
        row.addWidget(ring, 0, Qt.AlignTop)

        right = QVBoxLayout()
        right.setSpacing(T.SPACE_2)
        cap = QHBoxLayout()
        cap.setSpacing(T.SPACE_2)
        cap.addWidget(Txt("各角度权重", 12, True, "dim"))
        cap.addWidget(widgets.Badge("8 个角度 · AI 通读判断" if ai_on else "8 个角度 · 本地统计",
                                    tone="accent" if ai_on else "dim"))
        cap.addStretch(1)
        right.addLayout(cap)
        items = []
        for a in angles:
            sc = a.get("score")
            # 段宽=权重，段色=该角度得分（一眼看出哪块拖了后腿）
            c = (T.color("track")).name() if sc is None else T.score_color(sc).name()
            items.append((a.get("short") or a.get("name") or "", a.get("weight") or 0,
                          sc or 0, c))
        wb = charts.WeightBar()
        wb.set_data(items)
        right.addWidget(wb)

        bw = QHBoxLayout()
        bw.setSpacing(T.SPACE_5)
        best = amap.get("best") or {}
        worst = amap.get("worst") or {}
        for label, node, tone in (("最强角度", best, "ok"), ("最弱角度", worst, "warn")):
            box = QVBoxLayout()
            box.setSpacing(T.SPACE_1)
            box.addWidget(Txt(label, 11.5, False, "dim"))
            line = QHBoxLayout()
            line.setSpacing(T.SPACE_1)
            line.addWidget(Txt(node.get("name") or "—", 14, True, "text"))
            sc = node.get("score")
            line.addWidget(Txt("—" if sc is None else "%.0f" % (sc * 100), 14, True, tone))
            line.addStretch(1)
            box.addLayout(line)
            bw.addLayout(box)
        bw.addStretch(1)
        right.addLayout(bw)
        if amap.get("note"):
            right.addWidget(Txt(amap["note"], 12, False, "dim", True))
        row.addLayout(right, 1)
        ov.add_layout(row)
        self.put(ov)

        # 雷达
        radar_card = Card("八角度雷达", "越靠外表示该角度表现越好；灰色代表样本不足。")
        rc = charts.RadarChart()
        rc.setMinimumHeight(340)
        rc.set_data([(a[0], a[1], a[0]) for a in (amap.get("radar") or [])])
        radar_card.add(rc)
        self.put(radar_card)

        # 逐角度
        for a in angles:
            card = Card()
            head = QHBoxLayout()
            head.setSpacing(T.SPACE_2)
            head.addWidget(Txt(a.get("name") or "—", 16, True, "text"))
            if a.get("level"):
                head.addWidget(LevelChip(a.get("level")))
            if a.get("online"):
                head.addWidget(widgets.Badge("AI", tone="accent"))
            if a.get("partial"):
                head.addWidget(Txt("部分指标样本不足", 11.5, False, "faint"))
            head.addStretch(1)
            head.addWidget(Txt("权重 %.0f%%" % ((a.get("weight") or 0) * 100), 12, False, "dim"))
            sc = a.get("score")
            head.addWidget(Txt("—" if sc is None else "%.0f" % (sc * 100), 17, True, "text"))
            card.add_layout(head)
            if a.get("desc"):
                card.add(Txt(a["desc"], 12.5, False, "body", True))
            if a.get("note"):
                card.add(Txt(a["note"], 12, False, "dim", True))

            for i, m in enumerate(a.get("metrics") or []):
                sub = m.get("what") or ""
                if m.get("how"):
                    sub = ("%s 算法：%s" % (sub, m["how"])).strip()
                if m.get("ref"):
                    sub = "%s · 出处：%s" % (sub, m["ref"])
                row = MetricRow(m, sub=sub.strip(), wrap=880, animate=(i < 3))
                row.clicked.connect(self._show_metric)
                card.add(row)
            self.put(card)

    def _show_metric(self, item):
        dlg = MetricDialog(item, self)
        dlg.exec()


class ContentPage(BasePage):
    page_title = "内容概览 · 这本书在讲什么"
    page_sub = "人物、结构推进与整体梗概（离线为规则抽取，接入在线模型后会更准确）。"

    def update_result(self, res):
        if getattr(self, "lbl_sub", None) is not None:
            online = bool((res.get("content") or {}).get("online"))
            self.lbl_sub.setText(
                "人物与梗概由在线模型读完文本后给出，频次仍取自本地全文统计。"
                if online else
                "人物与梗概由本地规则抽取（jieba 词性 + 对白归因）；接入在线模型后会更准。")
        super().update_result(res)

    def build(self, res):
        c = res.get("content") or {}
        chars = c.get("characters") or []
        online = bool(c.get("online"))

        kws = c.get("keywords") or []
        if kws:
            card = Card("主题词", "jieba TF-IDF 抽取的高权重名词，越大表示越能代表全书主题。")
            cloud = widgets.KeywordCloud(kws)
            card.add(cloud)
            self._kw_cloud = cloud
            self.put(card)

        if c.get("gist"):
            card = Card("一句话梗概")
            card.add(Txt(c["gist"], 14, False, "body", True))
            self.put(card)

        acts = c.get("acts") or []
        if acts:
            note = ("按开端—发展—高潮—结局逐段拆解，由在线模型读完正文后给出。"
                    if online else "按开端 / 发展 / 结局从正文中挑句拼成。")
            card = Card("结构推进", note)
            if online:
                card.head.addWidget(widgets.Badge("AI 通读", tone="accent"))
            for i, a in enumerate(acts):
                if i:
                    card.add(Divider())
                box = QVBoxLayout()
                box.setSpacing(T.SPACE_1)
                head = QHBoxLayout()
                head.setSpacing(T.SPACE_2)
                head.addWidget(Txt(a.get("label") or "—", 13, True, "accent"))
                head.addStretch(1)
                body_txt = (a.get("text") or "").strip()
                head.addWidget(Txt("%d 字" % len(body_txt), 11, False, "faint"))
                box.addLayout(head)
                box.addWidget(Txt(body_txt, 12.5, False, "body", True))
                card.add_layout(box)
            self.put(card)

        if chars:
            note = ("人物由在线模型认定并按重要度排序。" if online
                    else "按出场重要度排序，只列人名。")
            card = Card("主要人物", note)
            if online:
                card.head.addWidget(widgets.Badge("AI 认定", tone="accent"))
            grid = QGridLayout()
            grid.setHorizontalSpacing(T.SPACE_4)
            grid.setVerticalSpacing(T.SPACE_3)
            for i, ch in enumerate(chars[:12]):
                cell = QHBoxLayout()
                cell.setSpacing(T.SPACE_1)
                cell.addWidget(Txt(ch.get("name") or "—", 14, True, "text"))
                role = (ch.get("role") or "").strip()
                if role:
                    cell.addWidget(Txt(role[:10], 11, False, "faint"))
                cell.addStretch(1)
                grid.addLayout(cell, i // 4, i % 4)
            card.add_layout(grid)
            self.put(card)

        ov = c.get("overview") or []
        if ov:
            note = ("由在线模型读完正文后归纳，覆盖冲突、转折与主题落点。"
                    if online else "从正文中抽取的高信息量句子。")
            card = Card("内容要点", note)
            if online:
                card.head.addWidget(widgets.Badge("AI 通读", tone="accent"))
            grid = QGridLayout()
            grid.setHorizontalSpacing(T.SPACE_3)
            grid.setVerticalSpacing(T.SPACE_2)
            for i, line in enumerate(ov[:8]):
                idx = QLabel("%02d" % (i + 1))
                idx.setFont(font(11, True))
                idx.setStyleSheet("color:%s;" % T.hex_of("accent"))
                idx.setFixedWidth(24)
                idx.setAlignment(Qt.AlignRight | Qt.AlignTop)
                grid.addWidget(idx, i, 0)
                grid.addWidget(Txt(str(line), 12.5, False, "body", True), i, 1)
            grid.setColumnStretch(1, 1)
            card.add_layout(grid)
            self.put(card)

        protagonist = c.get("protagonist") if online else None
        if protagonist and protagonist.get("rows"):
            self.put(self._protagonist_card(protagonist))

    @staticmethod
    def _protagonist_card(protagonist):
        card = Card("小说主角分析")
        card.head.addWidget(widgets.Badge("AI 审读", tone="accent"))

        def label(text, size, bold=False, key="body"):
            item = Txt(text, size, bold, key, wrap=True)
            item.setTextFormat(Qt.PlainText)
            item.setTextInteractionFlags(Qt.TextSelectableByMouse)
            return item

        intro = QVBoxLayout()
        intro.setSpacing(T.SPACE_1)
        intro.addWidget(label(protagonist["name"], 16, True, "text"))
        if protagonist.get("summary"):
            intro.addWidget(label(protagonist["summary"], 13))
        card.add_layout(intro)

        for row in protagonist["rows"]:
            group = QVBoxLayout()
            group.setSpacing(T.SPACE_1)
            group.addWidget(label(row["label"], 13, True, "text"))
            group.addWidget(label(row["analysis"], 13))
            group.addWidget(label("依据：" + row["evidence"], 12, key="body"))
            card.add_layout(group)
        return card


class _OnlineEmotionChart(fluentqt.LineChart):
    def __init__(self, values, turns):
        super().__init__()
        self.values = values
        self.turns = turns
        self.setMouseTracking(True)

    def _positions(self):
        rect = self.plotRect()
        return [QPointF(rect.left() + (i + 0.5) * rect.width() / len(self.values),
                        rect.center().y() - value * rect.height() / 200)
                for i, value in enumerate(self.values)]

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        accent = QColor(T.color("accent"))
        painter.setPen(QPen(accent, 2))
        selected = self.currentRow()
        for i, pos in enumerate(self._positions()):
            marked = i in self.turns or i == selected
            painter.setBrush(accent if marked else QColor(T.color("card")))
            radius = 7 if i == selected else 5 if marked else 3
            painter.drawEllipse(pos, radius, radius)
        painter.end()

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        rect = self.plotRect()
        pos = event.position()
        if rect.contains(pos) and rect.width() > 0:
            column = int((pos.x() - rect.left()) * len(self.values) / rect.width())
            self.setCurrentPoint(0, min(column, len(self.values) - 1))
        else:
            self.setCurrentPoint(-1, -1)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.setCurrentPoint(-1, -1)


class EmotionPage(BasePage):
    page_title = "情感曲线 · 情绪如何起伏"
    page_sub = "逐句情感打分后滚动平均，曲线向上是正向情绪，向下是压抑或负面。"

    def __init__(self, parent=None):
        super().__init__(parent)
        self._window = None
        self._step = 1

    def build(self, res):
        emo = res.get("emotion") or {}
        if emo.get("online_sentiment") or (res.get("content") or {}).get("online"):
            self.lbl_sub.setText("AI 按情节阶段评估全书的情绪起伏。")
            self._build_online(emo)
            return
        self.lbl_sub.setText(self.page_sub)
        n = int(emo.get("sent_count") or 0)
        auto_win = EMO.suggest_window(n) if n else 100

        ctrl = Card()
        row = QHBoxLayout()
        row.setSpacing(T.SPACE_2)

        # 单位写进输入框右侧（NumberBox 自带的 trailing 槽位），而不是在框外
        # 再挂一个孤立的「句」——那样两个「句」飘在行里，和「自动 5」按钮
        # 的距离又比组间距离还近，读起来像是同一个词组。
        row.addWidget(Txt("统计窗口", 12.5, False, "body"))
        self.spin_win = fluentqt.NumberBox()
        self.spin_win.setRange(1, max(2, max(n, 2)))
        self.spin_win.setValue(float(auto_win))
        self.spin_win.setTrailingText("句")
        self.spin_win.setFixedWidth(132)
        self.spin_win.valueChanged.connect(self._replot)
        row.addWidget(self.spin_win)

        self.btn_auto = _button("自动 %d" % auto_win, subtle=True)
        self.btn_auto.setToolTip("按句数自动推荐一个平滑窗口")
        self.btn_auto.clicked.connect(self._use_auto_window)
        row.addWidget(self.btn_auto)

        # 组间距（24）明显大于组内间距（8），两个参数的边界一眼可分。
        row.addSpacing(T.SPACE_5)
        row.addWidget(Txt("步长", 12.5, False, "body"))
        self.spin_step = fluentqt.NumberBox()
        self.spin_step.setRange(1, max(2, max(n, 2)))
        self.spin_step.setValue(1.0)
        self.spin_step.setTrailingText("句")
        self.spin_step.setFixedWidth(132)
        self.spin_step.valueChanged.connect(self._replot)
        row.addWidget(self.spin_step)
        row.addStretch(1)
        row.addWidget(Txt("共 %d 句" % n, 12, False, "dim"))
        ctrl.add_layout(row)

        hint = Txt("窗口越大曲线越平滑、越能看出整体走向；窗口越小越能看清局部波动。"
                   "步长决定每隔几句取一个点。", 12, False, "dim", wrap=True)
        ctrl.add(hint)
        self.put(ctrl)

        # 用 FluentQt 原生 LineChart：自带白卡 + 标题 + 图例 + 双轴刻度 + 纯折线，
        # 与 Gallery 的图表示例一致。它自己就是一张卡，外面不再套 Card，避免双层边框。
        self.line = fluentqt.LineChart()
        self.line.setMinimumHeight(360)
        self.line.setTitle("情感曲线")
        self.line.setSubtitle("逐句情感打分 · 滚动平均，向上为正向情绪")
        self.line.setLegendVisible(True)
        self._series = fluentqt.ChartModel(self.line)
        self._series.setName("情感均值")
        self.line.setModel(self._series)
        # LineChart 自带白底，但它不画阴影、也不会自己往里缩，直接放进列里
        # 会比别的卡片左出 13px。用 put_inset 补齐同一条基准线。
        self.put_inset(self.line)

        self.lbl_tip = Txt("", 12, False, "dim", wrap=True)
        self.lbl_tip.setContentsMargins(0, 0, 0, 0)
        self.lbl_tip.setIndent(0)
        self.put_inset(self.lbl_tip, text=True)
        self._first_plot = True

        pairs = [
            ("平均情感", "%+.3f" % (emo.get("avg") or 0)),
            ("正向句", "%d" % (emo.get("pos_sent") or 0)),
            ("负向句", "%d" % (emo.get("neg_sent") or 0)),
            ("阴沉标记", "%d" % (emo.get("yin_total") or 0)),
            ("分析句数", "%d" % n),
            ("截断", "是" if emo.get("sent_truncated") else "否"),
        ]
        self._put_stats(pairs)
        self._replot()

    def _put_stats(self, pairs, summary=""):
        stats = Card("情感统计", summary)
        grid = QGridLayout()
        grid.setHorizontalSpacing(T.SPACE_5)
        grid.setVerticalSpacing(T.SPACE_2)
        # 每一对「标签 + 数值」自己成组，标签定宽、数值右对齐。
        # 早先是 6 列网格（标签列、数值列交替），Qt 会把列宽平均分配，
        # 「平均情感」和它自己的「+0.000」之间被撑出一大段空白，读起来像两列
        # 无关的数据，第二行的标签又会跟第一行的数值对齐错位。
        for i, (k, v) in enumerate(pairs):
            cell = QWidget()
            h = QHBoxLayout(cell)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(T.SPACE_2)
            lbl = Txt(k, 12, False, "dim")
            lbl.setFixedWidth(64)
            val = Txt(v, 14, True, "text")
            val.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            h.addWidget(lbl)
            h.addWidget(val, 1)
            grid.addWidget(cell, i // 3, i % 3)
        for c in range(3):
            grid.setColumnStretch(c, 1)
        stats.add_layout(grid)
        self.put(stats)

    def _build_online(self, emo):
        values = emo.get("online_sentiment") or []
        if not values:
            self.put(Card("在线审读未返回情感曲线"))
            return
        meta = emo.get("online_sentiment_meta") or []
        arc = emo.get("online_arc") or {}
        turns = {}
        for point in arc.get("turning_points") or []:
            index = point.get("stage_index")
            if type(index) is int and 1 <= index <= len(values):
                turns.setdefault(index - 1, []).append(point)

        self.line = _OnlineEmotionChart(values, turns)
        self.line.setFixedHeight(360)
        self.line.setTitle("情感曲线")
        self.line.setSubtitle("AI 审读 · %d 个情节阶段" % len(values))
        self.line.setMaximumPointCount(max(240, len(values)))
        self.line.setXRange(-0.5, len(values) - 0.5)
        self.line.setYRange(-100, 100)
        self._series = fluentqt.ChartModel(self.line)
        self._series.setName("AI 情绪评分")
        self._series.setPoints([QPointF(i, v) for i, v in enumerate(values)],
                               [str(i + 1) for i in range(len(values))])
        self.line.setModel(self._series)
        self.put_inset(self.line)

        detail = Card(animate=False)
        heading = Txt("", 15, True, "text", wrap=True)
        turning = Txt("", 13, False, "body", wrap=True)
        plot = Txt("", 13, False, "body", wrap=True)
        for label in (heading, turning, plot):
            label.setTextFormat(Qt.PlainText)
            detail.add(label)
        host = QWidget()
        host._reveal_items = ()
        layout = QVBoxLayout(host)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(detail)
        opacity = QGraphicsOpacityEffect(host)
        opacity.setOpacity(0)
        host.setGraphicsEffect(opacity)
        self.put(host)
        host.hide()
        anim = QVariantAnimation(host)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        bounce = QEasingCurve(QEasingCurve.OutBack)
        bounce.setOvershoot(1.65)
        smooth = QEasingCurve(QEasingCurve.InOutCubic)
        shown = pending = -1
        entering = False
        start_height = target_height = 0
        start_opacity = 0.0

        def frame(progress):
            easing = bounce if entering else smooth
            height = start_height + (target_height - start_height) * easing.valueForProgress(progress)
            host.setMaximumHeight(max(0, round(height)))
            fade = smooth.valueForProgress(progress)
            opacity.setOpacity(start_opacity + ((1.0 if entering else 0.0) - start_opacity) * fade)

        def play(reveal):
            nonlocal entering, start_height, target_height, start_opacity
            anim.stop()
            entering = reveal
            start_height = 0 if reveal else host.height()
            start_opacity = opacity.opacity()
            width = self.line.width() + 2 * T.SHADOW_PAD
            target_height = (max(layout.totalHeightForWidth(width), detail.sizeHint().height())
                             if reveal else 0)
            anim.setDuration(440 if reveal else 180)
            frame(0.0)
            anim.start()

        def show_stage(index):
            nonlocal shown
            shown = index
            stage = meta[index] if index < len(meta) else {}
            points = turns.get(index, [])
            heading.setText("第 %d 阶段 · %s · 情绪评分 %+d" %
                            (index + 1, stage.get("stage") or "全书情节", values[index]))
            events = [" · ".join(filter(None, (p.get("at"), p.get("event"))))
                      for p in points]
            turning.setText("转折体现：%s" % "；".join(filter(None, events)))
            turning.setVisible(any(events))
            plot.setText("主要情节：%s" % (stage.get("plot") or "AI 未提供情节描述"))
            host.show()
            play(True)

        def finished():
            nonlocal shown
            if entering:
                host.setMaximumHeight(16777215)
            else:
                host.hide()
                shown = -1
                if pending >= 0:
                    show_stage(pending)

        def hover_stage(index):
            nonlocal pending
            pending = index
            if shown < 0:
                if index >= 0:
                    show_stage(index)
            elif index != shown and entering:
                play(False)

        anim.valueChanged.connect(frame)
        anim.finished.connect(finished)
        self.line.currentPointChanged.connect(lambda _, row: hover_stage(row))
        self._put_stats([
            ("平均情绪", "%+.1f" % (sum(values) / len(values))),
            ("正向阶段", str(sum(v > 0 for v in values))),
            ("负向阶段", str(sum(v < 0 for v in values))),
            ("中性阶段", str(values.count(0))),
            ("起伏幅度", str(max(values) - min(values))),
            ("情节阶段", str(len(values))),
        ], " · ".join(filter(None, (arc.get("ups_downs"), arc.get("shape")))))

    def _use_auto_window(self):
        res = self.res or {}
        n = int((res.get("emotion") or {}).get("sent_count") or 0)
        if n:
            self.spin_win.setValue(float(EMO.suggest_window(n)))

    def _replot(self, *_):
        if not hasattr(self, "line"):
            return
        res = self.res or {}
        emo = res.get("emotion") or {}
        n = int(emo.get("sent_count") or 0)
        window = int(self.spin_win.value()) if hasattr(self, "spin_win") else 100
        step = int(self.spin_step.value()) if hasattr(self, "spin_step") else 1
        if window > max(1, n):
            window = max(1, n)
        if step > max(1, n):
            step = max(1, n)
        try:
            curve = EMO.emotion_curve(emo, window=window, step=step) if n else []
        except Exception:
            curve = []
        pts = [float(p.get("value") or 0) for p in curve]
        labels = ["第%d-%d句" % (p.get("start") or 0, p.get("end") or 0) for p in curve]
        # 采样点过多时按最大点数抽稀，避免曲线糊成一团（原生控件自带上限保护）。
        try:
            self.line.setMaximumPointCount(240)
        except Exception:
            pass
        # Y 轴自适应会把 ±0.02 的小波动放大成「断崖式暴跌」的假象；但一刀切锁死
        # ±1 又会把整条曲线压平。折中：以数据中位为中心，半跨度取「数据跨度 ×0.75」
        # 与 0.1 的较大者，再吸附到一组合适的「整」刻度上，避免 0.061818 这种读数。
        try:
            if pts:
                lo_d, hi_d = min(pts), max(pts)
                mid = (lo_d + hi_d) / 2.0
                half = max(0.10, (hi_d - lo_d) * 0.75)
            else:
                mid, half = 0.0, 0.10
            # 刻度取「好看」的步长：0.1 / 0.2 / 0.25 / 0.5 / 1.0，且保证范围是
            # 步长的整数倍，否则轴标签会冒出 0.3875、-0.5375 这种读不出意义的数。
            for tick in (0.05, 0.1, 0.2, 0.25, 0.5, 1.0):
                if half <= tick * 2:
                    break
            else:
                tick = 1.0
            lo = math.floor((mid - half) / tick) * tick
            hi = math.ceil((mid + half) / tick) * tick
            if hi - lo < tick * 2:
                mid = (lo + hi) / 2.0
                lo, hi = mid - tick, mid + tick
            lo = max(-1.0, lo)
            hi = min(1.0, hi)
            if hi - lo < tick:
                hi = min(1.0, lo + tick)
            self.line.setYRange(lo, hi)
        except Exception:
            pass
        try:
            self._series.setPoints([QPointF(float(i), v) for i, v in enumerate(pts)],
                                   labels)
            self.line.setModel(self._series)
        except Exception:
            pass
        # X 轴左右各留 0.9 个点的空：自动 X 范围把首尾点压在坐标轴上，于是最右
        # 那个刻度「第12-16句」的半截字压在卡片圆角上（实测右缘只差 3px 就出血）。
        # 手动设范围会关掉 X 自适应，但点数变了我们会重新设，不影响跟随。
        try:
            if len(pts) >= 2:
                self.line.setXRange(-0.9, len(pts) - 1 + 0.9)
        except Exception:
            pass
        self.line.setToolTip("窗口 %d 句 · 步长 %d 句" % (window, step))
        if hasattr(self, "lbl_tip"):
            if n < 2:
                self.lbl_tip.setText("这本书的句子太少，暂时画不出情感起伏。")
            else:
                flat = max(pts) - min(pts) if pts else 0.0
                self.lbl_tip.setText(
                    "当前：窗口 %d 句 · 步长 %d 句 · 共 %d 个采样点，起伏幅度 %.3f。"
                    % (window, step, len(pts), flat))


class DiagPage(BasePage):
    page_title = "诊断与建议 · 哪里好、哪里要改"
    page_sub = "亮点、问题与可执行的修改建议，按重要性排序。"

    def build(self, res):
        hl = res.get("highlights") or []
        iss = res.get("issues") or []
        sug = res.get("suggestions") or []

        if hl:
            card = Card("亮点", "%d 条" % len(hl))
            card.add(BulletList(hl, tone="ok"))
            self.put(card)
        if iss:
            card = Card("问题", "%d 条" % len(iss))
            card.add(BulletList(iss, tone="bad"))
            self.put(card)
        if sug:
            card = Card("修改建议", "照着改可以最快提升分数")
            card.add(BulletList(sug, tone="warn"))
            self.put(card)

        w = res.get("wonder") or {}
        if w:
            card = Card("故事感体检", w.get("comment") or "")
            grid = QGridLayout()
            grid.setHorizontalSpacing(T.SPACE_5)
            grid.setVerticalSpacing(T.SPACE_2)
            # 同上：每项自己成组，标签定宽、数值紧跟，避免 6 列网格把
            # 「起伏」和它自己的 0.00 拉开一整列空白。
            for i, (k, label) in enumerate((("swing", "起伏"), ("intensity", "强度"),
                                            ("tension", "张力"), ("dialogue", "对话"),
                                            ("pacing", "节奏"), ("water", "注水"))):
                v = w.get(k)
                cell = QWidget()
                h = QHBoxLayout(cell)
                h.setContentsMargins(0, 0, 0, 0)
                h.setSpacing(T.SPACE_2)
                lbl = Txt(label, 11.5, False, "dim")
                lbl.setFixedWidth(40)
                h.addWidget(lbl)
                h.addWidget(Txt("—" if v is None else "%.2f" % float(v),
                                13.5, True, "text"), 1)
                grid.addWidget(cell, i // 3, i % 3)
            for c in range(3):
                grid.setColumnStretch(c, 1)
            card.add_layout(grid)
            if w.get("reasons"):
                card.add(Divider())
                card.add(BulletList(list(w["reasons"]), tone="accent"))
            self.put(card)


class ReportPage(BasePage):
    page_title = "报告原文 · 可复制可导出"
    page_sub = "完整的 Markdown 分析报告，包含第十节「评价角度地图」。"
    fill_mode = True

    def __init__(self, parent=None):
        super().__init__(parent)
        # 工具条和正文都常驻：只在 build() 里创建的话，没分析就切到这一页
        # 会是一整片空白（连按钮都没有），用户看到的就是「复制和导出按钮
        # 没了」。常驻之后按钮永远在位，只是未分析时置灰。
        self._build_toolbar()
        self.edit = TextEdit()
        self.edit.setReadOnly(True)
        # FluentQt 的 TextEdit 默认开 autoResize，高度会被钉在内容行数上；
        # 报告页要的是「整块可拉满的阅读区」，所以关掉自适应再放开上下限。
        try:
            self.edit.setAutoResizeEnabled(False)
        except Exception:
            pass
        self.edit.setMinimumHeight(240)
        self.edit.setMaximumHeight(16777215)
        # 正文区吃掉页面剩下的全部高度。
        self.edit.setSizePolicy(QSizePolicy.Policy.Expanding,
                                QSizePolicy.Policy.Expanding)
        try:
            self.edit.setLineHeight(1.55)
        except Exception:
            pass
        # 正文区外面包一层左右各 SHADOW_PAD 的容器：其余七页的卡片四周
        # 留了这么多透明边给阴影，肉眼看到的白底比控件框往里缩 13px。
        # 正文直接贴布局框会比其他页的内容左出 13px，切页时整块横向错位。
        self.edit_wrap = QWidget(self)
        wrap_lay = QVBoxLayout(self.edit_wrap)
        wrap_lay.setContentsMargins(T.SHADOW_PAD, 0, T.SHADOW_PAD, 0)
        wrap_lay.setSpacing(0)
        wrap_lay.addWidget(self.edit)
        self.put(self.edit_wrap, 1)
        self._set_empty(True)

    def _build_toolbar(self):
        # padding / shadow_pad 都收紧：工具条只有一行控件，用卡片默认值
        # 会让上下各多出近 30px 空白。
        # animate=False：这张卡片常驻，不能参与错峰入场——被摆成 _reveal=0
        # 而动画还没轮到它时，整张卡片连同按钮都不可见。
        bar = Card(padding=8, animate=False)
        row = QHBoxLayout()
        row.setSpacing(T.SPACE_2)
        self.lbl_lines = Txt("共 0 行", 12, False, "dim")
        row.addWidget(self.lbl_lines)
        row.addStretch(1)
        self.btn_copy = _button("复制全文")
        self.btn_copy.clicked.connect(self._copy)
        row.addWidget(self.btn_copy)
        self.btn_save = _button("导出为 .md", accent=True)
        self.btn_save.clicked.connect(self._save)
        row.addWidget(self.btn_save)
        bar.add_layout(row)
        # 工具条只占它需要的那一行高度，不吃垂直空间。
        # 注意：不要 setFixedHeight。Card 内部四周留了 SHADOW_PAD 给柔和阴影，
        # 写死高度会把按钮那一行挤没。
        bar.setSizePolicy(QSizePolicy.Policy.Preferred,
                          QSizePolicy.Policy.Maximum)
        self.bar = bar
        # 插在标题区和正文之间：outer 里此刻是 [标题, fill_host]。
        # 包一层只留右侧 10px 的容器：其余七页的卡片右缘都被滚动条槽位占掉
        # 10px，报告页没有滚动条，直接塞进 outer 会让工具条比别页宽 10px，
        # 切页时右边缘横向跳一下（实测 1222 vs 1212）。
        self.bar_wrap = QWidget(self)
        bar_lay = QVBoxLayout(self.bar_wrap)
        bar_lay.setContentsMargins(0, 0, T.SCROLL_GUTTER, 0)
        bar_lay.setSpacing(0)
        bar_lay.addWidget(bar)
        self.outer.insertWidget(1, self.bar_wrap)

    def _set_empty(self, empty):
        """未分析 / 报告为空时把按钮置灰，但按钮本身始终在位。"""
        self.btn_copy.setEnabled(not empty)
        self.btn_save.setEnabled(not empty)
        if empty:
            self.lbl_lines.setText("还没有报告")
            try:
                self.edit.setPlaceholderText(
                    "分析完成后，完整的 Markdown 报告会显示在这里。")
            except Exception:
                pass
            self.edit.setPlainText("")

    def _clear(self):
        # 正文框和工具条都是常驻控件（在 __init__ 里建好）。基类 _clear()
        # 会把 fill 里的控件 deleteLater 掉，第二次分析后正文框就没了，
        # 所以这一页不清空任何东西，build() 只更新内容。
        return

    def build(self, res):
        text = (res.get("report") or "")
        empty = not text.strip()
        self.edit.setPlainText(text)
        self.lbl_lines.setText("共 %d 行" % len(text.splitlines()) if not empty else "还没有报告")
        self._set_empty(empty)

    def _copy(self):
        from PySide6.QtWidgets import QApplication
        QApplication.clipboard().setText(self.edit.toPlainText())
        _toast(self, "报告全文已复制到剪贴板。", severity="Success", duration=2000)

    def _save(self):
        path, _ = QFileDialog.getSaveFileName(self, "导出报告", "书评报告.md",
                                              "Markdown (*.md)")
        if not path:
            return
        with open(path, "w", encoding="utf-8") as f:
            f.write(self.edit.toPlainText())
        _toast(self, "已导出：" + path, severity="Success", duration=2600)


class _AspectOverview(Card):
    def __init__(self, value, online, aspects):
        super().__init__("总览", "在线审读" if online else "离线规则判定")
        caption = "通读综合得分" if online else "离线综合得分"
        self.gauge = charts.ScoreGauge(value, caption)
        row = QHBoxLayout()
        row.setSpacing(T.SPACE_4)
        row.addWidget(self.gauge)
        details = QVBoxLayout()
        details.setSpacing(T.SPACE_2)
        details.addWidget(Txt(caption, 15, True, "text", True))
        details.addWidget(Txt("鉴赏维度平均分 · 满分 100", 12.5, False, "body", True))
        scored = [a for a in aspects if a.get("score") is not None]
        if scored:
            details.addSpacing(T.SPACE_2)
            for label, item in (("最强", max(scored, key=lambda a: a["score"])),
                                ("最弱", min(scored, key=lambda a: a["score"]))):
                details.addWidget(Txt("%s：%s（%.1f 分）" % (label, item["name"], item["score"]),
                                      13, False, "body", True))
        row.addLayout(details, 1)
        self.add_layout(row)

    def _play_reveal(self, duration=None, dy=None, bounce=False):
        super()._play_reveal(duration=duration, dy=dy, bounce=bounce)
        self.gauge.sweep()


class AspectsPage(BasePage):
    page_title = "鉴赏维度 · 六个文学侧面"
    page_sub = "人物、情节、语言、主题、氛围、结构六个侧面各自的得分与证据。"

    def build(self, res):
        aspects = res.get("aspects") or []
        summary = res.get("aspect_summary") or {}
        avg = summary.get("avg")
        if aspects and avg is not None and math.isfinite(float(avg)):
            self.put(_AspectOverview(avg, summary.get("online"), aspects))
        elif summary.get("text"):
            card = Card("总览", "在线审读" if summary.get("online") else "离线规则判定")
            card.add(Txt(summary["text"], 13, False, "body", True))
            self.put(card)

        for a in aspects:
            card = Card()
            head = QHBoxLayout()
            head.setSpacing(T.SPACE_2)
            head.addWidget(Txt(a.get("name") or "—", 15.5, True, "text"))
            if a.get("level"):
                head.addWidget(LevelChip(a.get("level")))
            head.addStretch(1)
            # 右端的分数与「维度得分」页保持同一套排版：细条 + 分数 + 满分。
            # 只甩一个数字会孤零零贴在卡片右缘，两页翻来翻去像两个软件。
            sc = a.get("score")
            ratio = None if sc is None else max(0.0, min(1.0, float(sc) / 100.0))
            mb = MiniBar(height=6)
            mb.setFixedWidth(140)
            mb.set_ratio(ratio, color=(T.color("track") if ratio is None
                                       else T.score_color(ratio)))
            head.addWidget(mb)
            head.addWidget(Txt("—" if sc is None else "%.0f" % float(sc),
                               15.5, True, "text"))
            head.addWidget(Txt("/ 100", 12, False, "faint"))
            card.add_layout(head)
            if a.get("desc"):
                card.add(Txt(a["desc"], 12.5, False, "dim", True))
            if a.get("note"):
                card.add(Txt(a["note"], 12.5, False, "body", True))
            ev = a.get("evidence") or []
            if ev:
                card.add(BulletList(list(ev)[:8], tone="accent"))
            self.put(card)


class SuitPage(BasePage):
    """适合人群：把可解释指标换算成读者画像。

    不引入任何新数据来源，只把已有的句长 / 词汇 / 情节 / 情感 / 篇幅指标
    重新组合成人话，并给出「推荐给谁」与「可能不适合谁」。
    """

    page_title = "适合人群 · 这本书是写给谁的"
    page_sub = "把句长、词汇、情节推进、情感浓度、篇幅这些可解释指标，换算成读者画像。"

    def update_result(self, res):
        aud = res.get("audience") or {}
        if getattr(self, "lbl_sub", None) is not None:
            if aud.get("online"):
                self.lbl_sub.setText(
                    "由在线模型读完正文后判断：推荐给谁、可能不适合谁，"
                    "都落在书里的具体特征上。")
            else:
                self.lbl_sub.setText(
                    "把句长、词汇、情节推进、情感浓度、篇幅这些可解释指标，"
                    "换算成读者画像。")
        super().update_result(res)

    def build(self, res):
        aud = res.get("audience") or {}
        if aud.get("fit") or aud.get("summary") or aud.get("profile"):
            self._build_online(aud, res)
            return
        self._build_local(res)

    # ------------------------------------------------------------------ #
    # 在线：直接用模型给出的读者画像
    # ------------------------------------------------------------------ #
    def _build_online(self, aud, res):
        summary = (aud.get("summary") or "").strip()
        fits = [f for f in (aud.get("fit") or []) if (f.get("name") or "").strip()]
        avoids = [a for a in (aud.get("avoid") or []) if str(a).strip()]

        if summary:
            card = Card("一句话结论")
            card.head.addWidget(widgets.Badge("AI 通读", tone="accent"))
            card.add(Txt(summary, 16, True, "text", True))
            self.put(card)

        if fits:
            card = Card("推荐给", "匹配度由模型读完正文后判断，满分 100。")
            card.head.addWidget(widgets.Badge("AI 认定", tone="accent"))
            for f in fits[:6]:
                score = f.get("score")
                fit = 0.0 if score is None else _clamp01(_num(score) / 100.0)
                card.add(self._fit_row(
                    str(f.get("name") or "—"),
                    fit,
                    (f.get("reason") or "").strip() or "模型未给出具体依据。"))
            self.put(card)

        if avoids:
            card = Card("可能不适合", "这些不是缺点，只是口味不匹配。")
            card.add(BulletList([str(a) for a in avoids[:5]], tone="warn"))
            self.put(card)

        prof = aud.get("profile") or {}
        if prof:
            labels = (
                ("threshold", "阅读门槛", "越高越需要耐心，句子与词汇更密"),
                ("plot", "情节浓度", "推进、张力与对白的合成"),
                ("emotion", "情感浓度", "情绪起伏与压抑/温暖的强度"),
                ("length", "篇幅负担", "读完这本书要花的时间"),
            )
            card = Card("读者画像", "四个体感维度，越高表示这一项越突出。")
            grid = QGridLayout()
            grid.setHorizontalSpacing(T.SPACE_5)
            grid.setVerticalSpacing(T.SPACE_3)
            # 两列等宽：不加 stretch 时列宽只按内容取最小值，左列的条会被
            # 压到 190px、右列却铺满，同一张卡里出现两根长度不同的「满格条」。
            grid.setColumnStretch(0, 1)
            grid.setColumnStretch(1, 1)
            shown = 0
            for key, name, note in labels:
                if key not in prof:
                    continue
                ratio = _clamp01(_num(prof.get(key)) / 100.0)
                box = QVBoxLayout()
                box.setSpacing(T.SPACE_1)
                head = QHBoxLayout()
                head.setSpacing(T.SPACE_2)
                head.addWidget(Txt(name, 12.5, True, "body"))
                head.addStretch(1)
                head.addWidget(Txt("%.0f" % (ratio * 100), 13, True, "text"))
                box.addLayout(head)
                bar = MiniBar(height=7)
                bar.setMinimumWidth(190)
                bar.set_ratio(ratio, T.score_color(ratio), animate=True)
                box.addWidget(bar)
                box.addWidget(Txt(note, 11, False, "faint", True))
                grid.addLayout(box, shown // 2, shown % 2)
                shown += 1
            if shown:
                card.add_layout(grid)
                self.put(card)

    # ------------------------------------------------------------------ #
    # 离线：本地指标换算
    # ------------------------------------------------------------------ #
    def _build_local(self, res):
        st = res.get("stats") or {}
        w = res.get("wonder") or {}
        emo = res.get("emotion") or {}
        dims = res.get("dimensions") or {}
        ang = {a.get("key"): a for a in ((res.get("angles") or {}).get("angles") or [])}
        asp = {a.get("key"): a for a in (res.get("aspects") or [])}

        def dim(key):
            return _clamp01(_num((dims.get(key) or {}).get("ratio")))

        def angle(key):
            # angles.py 里每个角度的 score 已经是 0~1 的比率（radar 直接用，
            # 报告里写「%.0f 分」时才乘 100），这里不要再除一次。
            v = (ang.get(key) or {}).get("score")
            return None if v is None else _clamp01(_num(v))

        def aspect(key):
            v = (asp.get(key) or {}).get("score")
            return None if v is None else _clamp01(_num(v) / 100.0)

        avg_sent = _num(st.get("avg_sent"))
        minutes = _num(st.get("read_minutes"))
        chars = _num(st.get("chars"))
        pos = _num(emo.get("pos_sent"))
        neg = _num(emo.get("neg_sent"))
        # 只有 1 句负向、0 句正向时，裸比值就是 100%，写出来很吓人；
        # 极性句太少（<5 句）时按拉普拉斯平滑压一压，并且不据此下「负向为主」的结论。
        _pn = pos + neg
        neg_ratio = (neg + 0.5) / (_pn + 1.0) if _pn > 0 else 0.0
        neg_ratio_raw = neg / _pn if _pn > 0 else 0.0
        _pn_enough = _pn >= 5

        readability = dim("readability")
        richness = dim("richness")
        structure = dim("structure")
        originality = dim("originality")
        clean = dim("cleanliness")

        pacing = _clamp01(_num(w.get("pacing")))
        dialogue = _clamp01(_num(w.get("dialogue")))
        tension = _clamp01(_num(w.get("tension")))
        intensity = _clamp01(_num(w.get("intensity")))

        people = []   # (匹配度, 人群, 依据)
        frowns = []   # (强度, 提示)

        # —— 推荐给 ——
        size_txt, dur_txt = _span_text(chars, minutes)
        if minutes and minutes <= 150:
            fit = _clamp01(1.0 - minutes / 260.0)
            people.append((fit, "通勤碎片时间读者",
                           "全文 %s，正常阅读 %s，一两趟通勤就能读完。"
                           % (size_txt, dur_txt)))
        if minutes and minutes >= 180:
            fit = _clamp01((minutes - 150.0) / 420.0 + 0.35)
            people.append((fit, "长程沉浸读者",
                           "%s的体量，适合留整块时间一口气沉进去。" % dur_txt))

        fit_fast = 0.55 * pacing + 0.25 * dialogue + 0.20 * tension
        if fit_fast >= 0.45:
            people.append((fit_fast, "快节奏故事党",
                           "情节推进指数 %.2f，对白密度 %.0f%%，叙事张力 %.2f。"
                           % (pacing, dialogue * 100, tension)))

        fit_slow = 0.6 * (1.0 - pacing) + 0.4 * richness
        if fit_slow >= 0.45:
            people.append((fit_slow, "慢热文学读者",
                           "叙事偏缓（推进指数 %.2f），笔墨更多落在氛围与语言上。" % pacing))

        if richness >= 0.55:
            detail = ""
            a_lex = angle("lexical")
            if a_lex is not None:
                detail = "，词汇丰富度角度 %.0f 分" % (a_lex * 100)
            people.append((richness, "文笔党",
                           "文采维度 %.0f 分%s。" % (richness * 100, detail)))

        if structure >= 0.6:
            a_str = angle("structure")
            detail = "" if a_str is None else "，篇章结构角度 %.0f 分" % (a_str * 100)
            people.append((structure, "结构控",
                           "结构维度 %.0f 分%s。" % (structure * 100, detail)))

        fit_easy = 0.5 * readability + 0.5 * (1.0 - _clamp01(avg_sent / 42.0))
        if fit_easy >= 0.5:
            people.append((fit_easy, "轻松入门读者",
                           "平均句长 %.1f 字，可读维度 %.0f 分，句子不难啃。"
                           % (avg_sent, readability * 100)))

        a_syntax = angle("syntax")
        fit_hard = 0.55 * _clamp01((avg_sent - 22.0) / 22.0) + 0.45 * (a_syntax or 0.0)
        if fit_hard >= 0.5:
            people.append((fit_hard, "喜欢密实文本的读者",
                           "平均句长 %.1f 字%s。"
                           % (avg_sent,
                              "" if a_syntax is None
                              else "，句法复杂度角度 %.0f 分" % (a_syntax * 100))))

        a_emo = angle("emotion")
        fit_emo = 0.6 * (a_emo or 0.0) + 0.4 * neg_ratio
        if fit_emo >= 0.35:
            if _pn_enough:
                _emo_detail = "情感张力角度 %s，负向句占比 %.0f%%。" % (
                    "—" if a_emo is None else "%.0f 分" % (a_emo * 100), neg_ratio_raw * 100)
            else:
                _emo_detail = "情感张力角度 %s，全书情绪起伏明显。" % (
                    "—" if a_emo is None else "%.0f 分" % (a_emo * 100))
            people.append((fit_emo, "要情绪冲击的读者", _emo_detail))

        a_char = aspect("character")
        if a_char is not None and a_char >= 0.35:
            n = len((res.get("content") or {}).get("characters") or [])
            people.append((a_char, "人物党 / 群像控",
                           "人物侧面得分 %.0f 分，识别出 %d 个主要人物。" % (a_char * 100, n)))

        a_scene = aspect("scene")
        if a_scene is not None and a_scene >= 0.4:
            people.append((a_scene, "氛围与场景党",
                           "场景侧面得分 %.0f 分，画面感是这本书的强项。" % (a_scene * 100)))

        a_theme = aspect("theme")
        if a_theme is not None and a_theme >= 0.4:
            people.append((a_theme, "主题思辨党",
                           "主题侧面得分 %.0f 分，读完之后有可讨论的东西。" % (a_theme * 100)))

        if clean >= 0.85 or originality >= 0.85:
            people.append((0.5 * clean + 0.5 * originality, "在意文字干净的读者",
                           "规范维度 %.0f 分，原创维度 %.0f 分（注水指数 %.2f）。"
                           % (clean * 100, originality * 100, _clamp01(_num(w.get("water"))))))

        # —— 可能不适合 ——
        if pacing <= 0.45 and minutes >= 150:
            frowns.append((1.0 - pacing, "只想看快节奏故事的人：这本书推进偏慢，爆点不多。"))
        if avg_sent >= 28:
            frowns.append((_clamp01((avg_sent - 24.0) / 24.0),
                           "不习惯长句的人：平均句长 %.1f 字，读起来需要一点耐心。" % avg_sent))
        if (_pn_enough and neg_ratio_raw >= 0.45) or intensity >= 0.6:
            frowns.append((max(neg_ratio_raw if _pn_enough else 0.0, intensity),
                           "想找轻松读物的人：负向句占 %.0f%%，情绪强度偏重。" % (neg_ratio_raw * 100)))
        if minutes >= 360:
            frowns.append((_clamp01((minutes - 300.0) / 400.0 + 0.4),
                           "篇幅敏感的人：全文 %s，读完要 %s。" % (size_txt, dur_txt)))
        if structure <= 0.45:
            frowns.append((1.0 - structure,
                           "需要清晰主线的人：结构维度只有 %.0f 分，叙事线索偏散。"
                           % (structure * 100)))

        people.sort(key=lambda x: -x[0])
        frowns.sort(key=lambda x: -x[0])
        top = [p for p in people if p[0] >= 0.4][:4] or people[:3]

        # —— 顶部结论 ——
        if top:
            names = "、".join("「%s」" % p[1] for p in top[:2])
            concl = Card("一句话结论")
            concl.add(Txt("这本书更适合 %s。" % names, 16, True, "text", True))
            if len(top) > 2:
                concl.add(Txt("其次也会打到 %s。" % "、".join("「%s」" % p[1] for p in top[2:]),
                              13, False, "body", True))
            self.put(concl)

        # —— 推荐给 ——
        if people:
            card = Card("推荐给", "匹配度由该人群对应的指标组合加权算出，满分 100。")
            for fit, name, why in people[:6]:
                card.add(self._fit_row(name, fit, why))
            self.put(card)

        # —— 可能不适合 ——
        if frowns:
            card = Card("可能不适合", "这些是同一批指标的另一面，不构成缺点，只是口味差异。")
            card.add(BulletList([t for _, t in frowns[:4]], tone="warn"))
            self.put(card)

        # —— 读者画像 ——
        card = Card("读者画像", "四个体感维度，越高表示这一项越突出。")
        grid = QGridLayout()
        grid.setHorizontalSpacing(T.SPACE_5)
        grid.setVerticalSpacing(T.SPACE_3)
        # 同 _build_online：两列必须等宽，否则两根满格条长度不一样。
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        profile = [
            ("阅读门槛", 1.0 - (0.5 * readability + 0.5 * richness),
             "句子越长、词汇越密，门槛越高"),
            ("情节浓度", 0.4 * pacing + 0.3 * tension + 0.3 * dialogue,
             "推进、张力与对白的合成"),
            ("情感浓度", 0.6 * (a_emo or 0.0) + 0.4 * neg_ratio,
             "情感张力与负向句占比"),
            ("篇幅负担", _clamp01(minutes / 480.0),
             "按每分钟 300 字估算的阅读时长"),
        ]
        for i, (name, ratio, note) in enumerate(profile):
            box = QVBoxLayout()
            box.setSpacing(T.SPACE_1)
            head = QHBoxLayout()
            head.setSpacing(T.SPACE_2)
            head.addWidget(Txt(name, 12.5, True, "body"))
            head.addStretch(1)
            head.addWidget(Txt("%.0f" % (_clamp01(ratio) * 100), 13, True, "text"))
            box.addLayout(head)
            bar = MiniBar(height=7)
            bar.setMinimumWidth(190)
            bar.set_ratio(_clamp01(ratio), T.score_color(_clamp01(ratio)), animate=True)
            box.addWidget(bar)
            box.addWidget(Txt(note, 11, False, "faint", True))
            grid.addLayout(box, i // 2, i % 2)
        card.add_layout(grid)
        self.put(card)

    def _fit_row(self, name, fit, why):
        row = QWidget()
        lay = QVBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(T.SPACE_1)
        head = QHBoxLayout()
        head.setSpacing(T.SPACE_2)
        head.addWidget(Txt(name, 13, True, "text"))
        head.addStretch(1)
        head.addWidget(Txt("匹配度 %.0f" % (_clamp01(fit) * 100), 12, True, "accent"))
        lay.addLayout(head)
        bar = MiniBar(height=6)
        bar.setMinimumWidth(320)
        bar.set_ratio(_clamp01(fit), T.score_color(_clamp01(fit)), animate=True)
        lay.addWidget(bar)
        lay.addWidget(Txt(why, 11.5, False, "dim", True))
        return row


class EditorialPage(BasePage):
    """在线 AI 生成编辑总评，或根据本地指标生成编辑建议。"""
    page_title = "编辑总评"
    page_sub = "从编辑视角回答：这是不是一本好书，最值得读在哪里，又有什么地方值得警惕。"

    def update_result(self, res):
        editorial = res.get("editorial") or {}
        if getattr(self, "lbl_sub", None) is not None:
            if editorial.get("online"):
                self.lbl_sub.setText("在线 AI 编辑总评 · 已结合全文情节给出结论")
            else:
                self.lbl_sub.setText("本地编辑总评 · 根据多维评分自动生成")
        super().update_result(res)

    def build(self, res):
        editorial = res.get("editorial") or {}
        if editorial:
            self._build_editorial(editorial)
            return
        self._build_local(res)

    def _build_editorial(self, editorial):
        verdict = (editorial.get("verdict") or "").strip()
        strength = (editorial.get("strength") or "").strip()
        weakness = (editorial.get("weakness") or "").strip()
        bottom_line = (editorial.get("bottom_line") or "").strip()
        # 忽略空白和标点，避免模型仅换了标点就把同一段话显示两次。
        def text_key(text):
            return "".join(c for c in text.casefold() if c.isalnum())

        if text_key(bottom_line) in {text_key(t) for t in (verdict, strength, weakness)}:
            bottom_line = ""

        card = Card()
        if editorial.get("online"):
            badge_row = QHBoxLayout()
            badge_row.addWidget(widgets.Badge("AI 审读", tone="accent"))
            badge_row.addStretch(1)
            card.add_layout(badge_row)
        if verdict:
            card.add(Txt(verdict, 18, True, "text", True))
        if strength:
            card.add(Divider())
            card.add(Txt("最成功之处", 13, True, "text"))
            card.add(Txt(strength, 13, False, "body", True))
        if weakness:
            card.add(Txt("最影响阅读", 13, True, "text"))
            card.add(Txt(weakness, 13, False, "body", True))
        if bottom_line:
            card.add(Txt("核心结论", 13, True, "text"))
            card.add(Txt(bottom_line, 13, False, "body", True))
        self.put(card)

    def _build_local(self, res):
        dims = res.get("dimensions") or {}
        total = res.get("total") or 0

        structure = _clamp01(_num((dims.get("structure") or {}).get("ratio")))
        richness = _clamp01(_num((dims.get("richness") or {}).get("ratio")))
        readability = _clamp01(_num((dims.get("readability") or {}).get("ratio")))
        originality = _clamp01(_num((dims.get("originality") or {}).get("ratio")))
        cleanliness = _clamp01(_num((dims.get("cleanliness") or {}).get("ratio")))

        if total >= 88:
            verdict = "这是一本整体完成度很高、值得优先阅读的作品。"
        elif total >= 76:
            verdict = "这是一本值得推荐阅读的作品。"
        elif total >= 64:
            verdict = "这是一本优缺点都比较明显，可以有条件阅读的作品。"
        elif total >= 50:
            verdict = "这是一本只适合特定读者、阅读前需要降低预期的作品。"
        else:
            verdict = "这是一本整体表现较弱，不太建议作为优先选择的读物。"

        strength_parts = []
        if richness >= 0.75:
            strength_parts.append("文采与词汇表现突出，描写有较强的感染力")
        if structure >= 0.70:
            strength_parts.append("结构较为完整，情节和章节安排清晰连贯")
        if originality >= 0.70:
            strength_parts.append("题材或写法具有一定原创性，辨识度较高")
        if cleanliness >= 0.70:
            strength_parts.append("文本规范度较好，语言基础扎实")
        if not strength_parts:
            strength_parts.append("各项指标相对均衡，尚未形成特别突出的单项优势")

        weakness_parts = []
        if structure < 0.55:
            weakness_parts.append("结构完整性偏弱，部分情节衔接不够充分")
        if richness < 0.55:
            weakness_parts.append("文采与词汇表现偏弱，语言感染力不足")
        if readability < 0.55:
            weakness_parts.append("可读性偏低，表达或节奏可能增加阅读负担")
        if cleanliness < 0.55:
            weakness_parts.append("文本规范度不足，存在较多语言层面的问题")
        if originality < 0.55:
            weakness_parts.append("原创性表现不足，内容或写法趋同")
        if not weakness_parts:
            weakness_parts.append("没有明显短板，主要问题集中在局部细节而非整体表现")

        if total >= 88:
            next_step = "如果正在几本书之间做选择，可以把这本排在前面。"
        elif total >= 76:
            next_step = "题材合口味的话，可以直接开始读。"
        elif total >= 64:
            next_step = "建议先读一章，再决定是否继续。"
        elif total >= 50:
            next_step = "只有对题材特别感兴趣时，才建议先试读。"
        else:
            next_step = "如果手头还有同类读物，建议先看其他选择。"
        bottom_line = "本地综合评分 %.1f / 100。%s" % (total, next_step)

        self._build_editorial({
            "verdict": verdict,
            "strength": "；".join(strength_parts) + "。",
            "weakness": "；".join(weakness_parts) + "。",
            "bottom_line": bottom_line,
            "online": False,
        })



class EmptyPage(Page):
    """未分析时的欢迎页（透明，露出 Mica 材质）。"""

    opened = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.track_theme()

    def paintEvent(self, _e):
        dark = T.is_dark()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)

        w, h = self.width(), self.height()
        cx, cy = w / 2.0, h / 2.0 - 30
        accent = T.color("accent", dark)
        # 图标：三层同心圆环
        p.setBrush(Qt.NoBrush)
        for i, r in enumerate((74, 56, 38)):
            pen = QPen(QColor(accent.red(), accent.green(), accent.blue(), 60 + i * 40), 2)
            p.setPen(pen)
            p.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(QColor(accent.red(), accent.green(), accent.blue(), 40)))
        p.drawEllipse(QRectF(cx - 20, cy - 20, 40, 40))

        p.setPen(QPen(T.color("text", dark)))
        p.setFont(font(21, True))
        p.drawText(QRectF(0, cy + 100, w, 32), Qt.AlignHCenter, "选一本书，开始体检")
        p.setFont(font(13))
        p.setPen(QPen(T.color("dim", dark)))
        p.drawText(QRectF(0, cy + 138, w, 56), Qt.AlignHCenter | Qt.TextWordWrap,
                   "支持 txt 文本。分析会给出综合评分、五个维度、八个评价角度、\n"
                   "五十个可解释指标与完整的文字报告。")
