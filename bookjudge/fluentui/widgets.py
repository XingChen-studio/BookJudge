# -*- coding: utf-8 -*-
"""Qt 界面基础控件：页面、卡片、指标行、等级徽章、滚动容器。

所有绘制都读取主题色，因此切换浅色/深色后自动重绘。
"""
from __future__ import annotations

from PySide6.QtCore import (QEasingCurve, QEvent, Property, QObject, QPoint, QPointF,
                            QPropertyAnimation, QRectF, Qt, QTimer,
                            QVariantAnimation, Signal)
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetrics, QLinearGradient,
                           QPainter, QPainterPath, QPen, QRadialGradient)
from PySide6.QtWidgets import (QFrame, QGraphicsEffect, QGraphicsOpacityEffect,
                               QHBoxLayout, QLabel, QScrollArea, QSizePolicy,
                               QVBoxLayout, QWidget)


from . import theme as T
from .springs import curve

# 入场时向上浮起的距离。全界面统一 8px：卡片（自绘 _reveal）与普通控件
# （_RiseEffect）用同一个数值，混排时才像同一套动作。
_RISE_PX = 8.0
_STAGGER_RISE_PX = 16.0
_STAGGER_OVERSHOOT = 0.32
_STAGGER_POSITION = curve(velocity=3.0, bounce=_STAGGER_OVERSHOOT, rate=9.0)
_STAGGER_OPACITY = T.ease_out()


def rise_distance(dy=_RISE_PX):
    """入场位移距离；系统开了「减少动态效果」时归零，只保留淡入。

    淡入本身不引起前庭不适，位移才会。所以这里不是把动画关掉（那样内容
    会硬闪出来），而是把「从下托上来」的那 8px 收掉，观感是安静的溶解。
    """
    try:
        if T.reduced_motion():
            return 0.0
    except Exception:
        pass
    return float(dy)


def font(px_size, bold=False, family="Microsoft YaHei UI", tabular=True):
    """正文/标题字体。

    tabular=True 时打开 OpenType 的 `tnum`（等宽数字）特性：像 82.8 → 83.2
    这种数值刷新，数字宽度不变，整行不会左右跳一下。中文等宽字体里数字
    本来就是等宽的，这里再显式打开一次，换成 Segoe UI 等西文字体也不会破。
    """
    f = QFont(family)
    f.setPixelSize(max(9, int(px_size)))
    f.setBold(bold)
    if tabular:
        try:
            f.setFeature(QFont.Tag("tnum"), 1)
        except Exception:
            pass
    return f


def num_font(px_size, bold=False, family="Microsoft YaHei UI"):
    """纯数值字体：等宽数字 + 明确关掉连字，读数时字距绝对稳定。"""
    f = font(px_size, bold, family, tabular=True)
    for tag in ("liga", "clig", "kern"):
        try:
            f.setFeature(QFont.Tag(tag), 0)
        except Exception:
            pass
    return f


def tabular_width(text, px_size, bold=False):
    """等宽数字下这段文字的宽度，用来给数值留固定宽度、避免跳动。"""
    return QFontMetrics(num_font(px_size, bold)).horizontalAdvance(str(text))


def _elide(painter, text, width):
    """宽度不够时用「…」收尾，而不是把字硬切掉半个。"""
    text = "" if text is None else str(text)
    if width <= 0 or not text:
        return text
    return QFontMetrics(painter.font()).elidedText(
        text, Qt.ElideRight, int(width))


def balanced_lines(text, max_width, px_size, bold=False, max_lines=2):
    """把标题按「行宽尽量均衡」的方式折行，避免最后一行只剩一个词。

    做法：先按自然折行拿到最少行数 n，再在 n 行内二分最小可行宽度，
    取到的宽度会让各行长度接近——「五维评分与综合结论」不会变成
    「五维评分与综合」+「结论」这种尾巴。
    """
    text = "" if text is None else str(text)
    if not text:
        return []
    fm = QFontMetrics(font(px_size, bold))
    if fm.horizontalAdvance(text) <= max_width:
        return [text]

    def wrap(width):
        lines, cur = [], ""
        for ch in text:
            if fm.horizontalAdvance(cur + ch) <= width or not cur:
                cur += ch
            else:
                lines.append(cur)
                cur = ch
        if cur:
            lines.append(cur)
        return lines

    natural = wrap(max_width)
    n = min(len(natural), max(1, int(max_lines)))
    if n <= 1:
        return natural[:1]
    lo, hi = 1, int(max_width)
    best = natural
    for _ in range(14):
        mid = (lo + hi) // 2
        got = wrap(mid)
        if len(got) <= n:
            best = got
            hi = mid
        else:
            lo = mid + 1
    # 尾巴只有一个字时，把上一行最后一个词挪下来，视觉上更平衡。
    if len(best) >= 2 and len(best[-1]) <= 1 and len(best[-2]) >= 4:
        best[-2], best[-1] = best[-2][:-2], best[-2][-2:] + best[-1]
    return best


def draw_shadow(painter, rect, radius, dark=None, spread=1.0, base_alpha=1.0):
    """多层柔和阴影：一圈圈外扩的极淡圆角矩形叠出高斯模糊的效果。

    比 1px 实线描边好在「换背景也能自然融入」——它靠明度差浮起来，
    不靠一条硬边把卡片和背景切开。

    做法是从最外圈往里画，每层透明度很低（约 4%），层与层叠加时靠近卡片
    的地方自然更浓、外缘更淡，得到连续渐变；层数少的时候能看见台阶，所以
    这里用 10 层。所有卡片、浮层、弹窗共用这一套。
    """
    if dark is None:
        dark = T.is_dark()
    col = T.shadow_color(dark)
    painter.setPen(Qt.NoPen)
    reach = (11.0 if not dark else 12.0) * spread      # 阴影最外缘的扩散距离
    steps = 10
    # 深色底上黑影几乎不可见，透明度给低一点才不会糊成一圈脏边；
    # 浅色底反过来需要一点灰才看得出层次。
    per = (2.4 if not dark else 2.0) * base_alpha       # 每层透明度（%）
    for i in range(steps, 0, -1):
        g = reach * (i / float(steps))
        c = QColor(col)
        c.setAlpha(int(round(per)))
        painter.setBrush(QBrush(c))
        # 落影略偏下：光源在上方，卡片下面的影子比上面厚。
        r = QRectF(rect).adjusted(-g, -g + 2.0, g, g + 2.0)
        painter.drawRoundedRect(r, radius + g, radius + g)


class Themed(object):
    """主题变化时重新取色的混入。"""

    def track_theme(self):
        T.theme_bus.changed.connect(self._theme_changed)

    def _theme_changed(self, *_):
        self.update()


def stagger(widgets, step=45, duration=260, schedule=None):
    """让一组控件依次错开入场（0ms、45ms、90ms…）。

    入场动画拆到「元素」这一级：标题先落，然后卡片一张张跟上，
    而不是整页一起淡入——后者看起来像画面刷新，前者才是「界面被搭起来」。

    Card 自带「淡入 + 上浮」的入场（`_play_reveal`），这里不叠一层透明度
    效果，只把它的启动时间往后挪，否则两层淡入相乘会显得发闷。
    """
    items = [w for w in (widgets or []) if w is not None]
    bounce = not T.reduced_motion()
    for w in items:
        # 打过标记的元素不再参与「滚动显现」：它们要么已经出现在首屏，
        # 要么正被这轮错峰动画接管，重复入场会看到两次淡入。
        try:
            w._revealed = True
        except Exception:
            pass
    for w in items:
        if hasattr(w, "_arm_reveal"):
            _safe_call(w, "_arm_reveal")
        else:
            hold(w)
    for i, w in enumerate(items):
        delay = int(i * step)
        if hasattr(w, "_play_reveal"):
            fn = lambda w=w: _safe_call2(w, "_play_reveal", duration, None, bounce)
        else:
            fn = lambda w=w: _rise(w, duration, bounce=bounce)
        if delay <= 0:
            fn()
        elif schedule is not None:
            schedule(delay, fn)
        else:
            QTimer.singleShot(delay, fn)
    return items


def _safe_call(widget, name):
    """延迟调用时控件可能已被 _clear() 销毁，这里吞掉那种 RuntimeError。"""
    try:
        getattr(widget, name)()
    except Exception:
        pass


def _safe_call2(widget, name, *args):
    """同 `_safe_call`，但带位置参数。"""
    try:
        getattr(widget, name)(*args)
    except Exception:
        pass


class _RiseEffect(QGraphicsEffect):
    """位移 + 透明度合成效果：淡入的同时把控件从下方 8px 托上来。

    为什么不用 QGraphicsOpacityEffect + move()：move() 会改控件的真实
    几何，父布局下一次重排就把它推回去，而且中途会和邻居重叠。效果器
    只影响「怎么画」，控件逻辑位置一秒都没动过——布局不会跳，邻居不会
    被挤开，这就是「整页不跳动」的实现方式。

    QGraphicsEffect 要求自己重写 draw 并在需要时重绘：这里在动画期间
    每帧 update()，结束后由调用方摘掉效果器。
    """

    def __init__(self, parent=None, dy=8.0):
        super().__init__(parent)
        self._opacity = 0.0
        self._progress = 0.0
        self._dy = rise_distance(dy)
        self._offset = self._dy
        self.bounce = False

    def _set_frame(self, opacity, offset):
        opacity = max(0.0, min(1.0, opacity))
        if (abs(opacity - self._opacity) < 1e-4
                and abs(offset - self._offset) < 1e-4):
            return
        self._opacity = opacity
        self._offset = offset
        self.update()

    def set_opacity(self, value):
        self._set_frame(value, (1.0 - value) * self._dy)

    def _get_progress(self):
        return self._progress

    def set_progress(self, value):
        self._progress = value
        if self.bounce:
            opacity = _STAGGER_OPACITY.valueForProgress(value)
            offset = (1.0 - _STAGGER_POSITION.valueForProgress(value)) * _STAGGER_RISE_PX
            self._set_frame(opacity, offset)
        else:
            self.set_opacity(value)

    progress = Property(float, _get_progress, set_progress)

    def boundingRectFor(self, sourceRect):
        return sourceRect.adjusted(0, -_STAGGER_RISE_PX * _STAGGER_OVERSHOOT - 1, 0,
                                   max(self._dy, _STAGGER_RISE_PX) + 1)

    def draw(self, painter):
        if self._opacity <= 0.001:
            return
        painter.setOpacity(self._opacity)
        if self.bounce and abs(self._offset) > 0.001:
            origin = QPoint()
            pixmap = self.sourcePixmap(Qt.LogicalCoordinates, origin,
                                       QGraphicsEffect.PixmapPadMode.NoPad)
            painter.drawPixmap(QPointF(origin.x(), origin.y() + self._offset), pixmap)
            return
        painter.translate(0, self._offset)
        self.drawSource(painter)


def hold(widget):
    """把控件摆成「已占位、完全不可见」，用于骨架屏交接前的预置。

    用效果器而不是 setVisible(False)：隐藏的控件不参与布局，一显示就会
    把下面的东西往下顶；效果器只影响绘制，几何一秒都没动过，所以内容
    浮出来时版式已经是最终位置。
    """
    if widget is None:
        return
    try:
        anim = getattr(widget, "_rise_anim", None)
        if anim is not None:
            anim.stop()
            anim.deleteLater()
        eff = widget.graphicsEffect()
        if not isinstance(eff, _RiseEffect):
            eff = _RiseEffect(widget, dy=_RISE_PX)
            widget.setGraphicsEffect(eff)
        eff.set_opacity(0.0)
        widget._rise_anim = None
    except Exception:
        pass


def reveal(widget, duration=300, delay=0):
    """从 hold 状态浮现：淡入 + 上移 8px；`delay` 毫秒后才开始。"""
    if widget is None:
        return
    if delay and delay > 0:
        QTimer.singleShot(int(delay), lambda w=widget: _rise(w, duration))
    else:
        _rise(widget, duration)


def _rise(widget, duration=260, dy=_RISE_PX, bounce=False):
    """单个控件的淡入 + 上移 8px，结束后摘掉效果器。"""
    try:
        # 已经 hold 过的控件复用同一个效果器：换一个新的会先以不透明画一帧，
        # 也就是「闪一下才淡入」。
        dy = rise_distance(dy)
        eff = widget.graphicsEffect()
        if not isinstance(eff, _RiseEffect):
            eff = _RiseEffect(widget, dy=dy)
            widget.setGraphicsEffect(eff)
        elif abs(eff._dy - dy) > 1e-4:
            # 复用旧效果器时把距离同步过去：hold 阶段建的效果器可能带着
            # 上一轮的位移值，主题或系统设置刚变过就会对不上。
            eff._dy = dy
            eff._offset = (1.0 - eff._opacity) * dy
        eff.bounce = bounce
        eff.set_progress(0.0)
        anim = QPropertyAnimation(eff, b"progress", widget)
        anim.setDuration(int(duration))
        anim.setEasingCurve(QEasingCurve.Type.Linear if bounce else T.ease_out())
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)

        def _done():
            try:
                widget.setGraphicsEffect(None)
                widget._rise_anim = None
                anim.deleteLater()
            except Exception:
                pass

        anim.finished.connect(_done)
        widget._rise_anim = anim      # 持有引用，否则被 GC 掉动画立刻结束
        anim.start()
    except Exception:
        pass


class HoverAnim(object):
    """悬停 / 按下进度的动画混入。

    以前悬停是「瞬时换色」，观感生硬；这里把 0→1 的进度做成补间，
    绘制时按进度插值透明度与位移，于是有了 Fluent 那种轻微回弹的过渡。
    """

    _HOVER_MS = 165

    def _init_hover(self, start=0.0):
        self._hover_prog = float(start)
        self._hover_target = float(start)
        self._press_prog = 0.0
        self._press_target = 0.0
        self._hover_anim = QVariantAnimation(self)
        self._hover_anim.setDuration(self._HOVER_MS)
        self._hover_anim.setEasingCurve(T.ease_out())
        self._hover_anim.valueChanged.connect(self._apply_hover_value)
        self._press_anim = QVariantAnimation(self)
        self._press_anim.setDuration(110)
        self._press_anim.setEasingCurve(T.ease_out())
        self._press_anim.valueChanged.connect(self._apply_press_value)

    def _apply_hover_value(self, value):
        self._hover_prog = float(value)
        self.update()

    def _apply_press_value(self, value):
        self._press_prog = float(value)
        self.update()

    def _hover_to(self, target):
        target = 1.0 if target else 0.0
        if abs(target - self._hover_target) < 1e-3:
            return
        self._hover_target = target
        try:
            self._hover_anim.stop()
            self._hover_anim.setStartValue(self._hover_prog)
            self._hover_anim.setEndValue(target)
            self._hover_anim.start()
        except Exception:
            self._hover_prog = target
            self.update()

    def _press_to(self, target):
        target = 1.0 if target else 0.0
        if abs(target - self._press_target) < 1e-3:
            return
        self._press_target = target
        try:
            self._press_anim.stop()
            self._press_anim.setStartValue(self._press_prog)
            self._press_anim.setEndValue(target)
            self._press_anim.start()
        except Exception:
            self._press_prog = target
            self.update()


class EnterRise(object):
    """（保留）为需要「淡入上浮」的控件提供统一时长与偏移。"""

    _ENTER_MS = 280
    _ENTER_OFFSET = 7.0


class BalancedLabel(QLabel):
    """标题用标签：按行宽均衡折行，避免最后一行只剩一个词。

    QLabel 自带的 wordWrap 是「填满一行再换行」，末行经常只剩「结论」
    两个字；这里用二分找最小可行宽度，让各行长度接近，标题读起来才整齐。
    """

    def __init__(self, text="", px=15.5, bold=True, parent=None,
                 max_lines=2, color_key="text"):
        super().__init__(parent)
        self._px = float(px)
        self._bold = bool(bold)
        self._max_lines = int(max_lines)
        self._color_key = color_key
        self._raw = "" if text is None else str(text)
        self.setFont(font(px, bold))
        self.setWordWrap(False)
        self.setTextFormat(Qt.PlainText)
        QLabel.setText(self, self._raw)
        T.theme_bus.changed.connect(self._on_theme)
        self._apply_color()

    def _apply_color(self):
        dark = T.is_dark()
        self.setStyleSheet("color:%s;background:transparent;"
                           % T.hex_of(self._color_key, dark))

    def _on_theme(self, *_):
        self._apply_color()
        self.update()

    def set_balanced(self, text):
        self._raw = "" if text is None else str(text)
        self._reflow(self.width())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._reflow(e.size().width())

    def _reflow(self, width):
        width = int(width or 0)
        if width <= 0:
            return
        lines = balanced_lines(self._raw, width, self._px, self._bold,
                               self._max_lines)
        txt = "\n".join(lines) if lines else ""
        if txt != QLabel.text(self):
            QLabel.setText(self, txt)
            self.updateGeometry()

    def sizeHint(self):
        from PySide6.QtCore import QSize
        fm = QFontMetrics(self.font())
        lines = QLabel.text(self).split("\n") or [""]
        w = max((fm.horizontalAdvance(x) for x in lines), default=0)
        h = fm.lineSpacing() * max(1, len(lines))
        return QSize(w, h)

    def minimumSizeHint(self):
        from PySide6.QtCore import QSize
        fm = QFontMetrics(self.font())
        return QSize(min(self.sizeHint().width(), fm.horizontalAdvance("一二三")),
                     self.sizeHint().height())


class Page(QWidget, Themed):
    """整页容器：自己画背景，避免 Fluent 默认底色在切换主题后残留。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_StyledBackground, False)
        self.track_theme()

    def paintEvent(self, _e):
        # 透明页面：让窗口的 Mica / NavigationView 材质透出来，卡片作为浮层。
        pass


class ChartScroll(QScrollArea, Themed):
    """透明滚动区：内容画在页面底色上，滚动条跟随主题。

    另外负责「滚动显现」：内容比视口长时，首屏之下的卡片先保持未出现
    状态，滚到快进视口时再浮现（`REVEAL_PRELOAD` 像素的提前量，滚动到
    位时动画已经播完，不会看到「先空一下再冒出来」）。
    """

    # 提前量：控件顶部进入视口下沿往下的这段距离就开始播，滚到眼前时正好落定。
    REVEAL_PRELOAD = 90
    # 同一批进入视口的块也要错开，否则快速滚动时它们会「啪」地一起亮起来。
    # 40ms 比切页的 50ms 略紧：滚动是用户自己在动的，节奏拖长会显得跟不上手。
    REVEAL_STEP = 40
    # 一批最多铺开的时长上限：视口里挤进七八块时，最后一块不该等半秒。
    REVEAL_SPREAD = 240

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.viewport().setAutoFillBackground(False)
        self.setStyleSheet("QScrollArea{background:transparent;border:none;}")
        # 滚动条槽位始终保留：原来「有滚动条的页卡片宽 1208、没有的 1218」，
        # 切页时卡片右边缘会横向跳 10px。改成槽位常驻（不用时滚动条本身
        # 透明），所有页的卡片宽度就都是同一个数。
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        self.inner = QWidget()
        self.inner.setAutoFillBackground(False)
        self.inner.setStyleSheet("background:transparent;")
        self.col = QVBoxLayout(self.inner)
        # 右边只留 0：滚动条槽位已经由 ScrollArea 自己占掉了 10px，
        # 再叠 10px 内边距会让卡片右缘比左缘多缩进一倍。
        self.col.setContentsMargins(0, 0, 0, T.SPACE_3)
        self.col.setSpacing(T.CARD_GAP)
        self.setWidget(self.inner)
        self.track_theme()
        self._style_scrollbar()
        # 内容长短变化时把手要在「透明 / 可见」之间切：范围一变就重刷样式。
        self.verticalScrollBar().rangeChanged.connect(
            lambda *_: self._style_scrollbar())
        # 滚动显现：挂视口自己的 resize/滚动手动触发，避免依赖 inner 的
        # 尺寸变化（内容不变、只滚动时 inner 的尺寸是不变的）。
        self._reveal_ready = False
        self.verticalScrollBar().valueChanged.connect(self._on_scrolled)

    # -- 滚动显现 ---------------------------------------------------- #
    def reset_reveal(self):
        """重新分析后调用：把标记清掉，让新内容重新走一遍滚动显现。"""
        self._reveal_ready = False
        for w in self._reveal_targets():
            try:
                w._revealed = False
            except Exception:
                pass

    def _reveal_targets(self):
        out = []
        for i in range(self.col.count()):
            it = self.col.itemAt(i)
            if it is None:
                continue
            w = it.widget()
            if w is not None and not w.isHidden():
                out.extend(child for child in getattr(w, "_reveal_items", (w,))
                           if not child.isHidden())
        return out

    def _on_scrolled(self, _value=0):
        if self._reveal_ready:
            self._reveal_visible()

    def _viewport_band(self):
        """视口在 inner 坐标系里的纵向范围（含提前量）。

        不能拿 `viewport().mapTo(inner, ...)` 求：inner 是被 setWidget 塞进
        viewport 的，viewport 自己不在 inner 的父链上，mapTo 会报警告并返回
        错值。滚动条的值本身就是 inner 顶边相对视口的偏移，直接用它。
        """
        try:
            top = float(self.verticalScrollBar().value())
        except Exception:
            top = 0.0
        return top - self.REVEAL_PRELOAD, top + self.viewport().height() + self.REVEAL_PRELOAD

    def _reveal_visible(self):
        lo, hi = self._viewport_band()
        pending = []
        # 这一批里已经浮现过几块——用来算错峰延迟。
        shown = 0
        for w in self._reveal_targets():
            if getattr(w, "_revealed", False):
                continue
            try:
                y = w.mapTo(self.inner, QPoint(0, 0)).y()
            except Exception:
                continue
            if y + w.height() < lo:
                # 用户快速向下滚过该块时，直接补成完整状态，避免它永远透明。
                try:
                    w._revealed = True
                except Exception:
                    pass
                anim = getattr(w, "_reveal_anim", None)
                if anim is not None:
                    anim.stop()
                    w._reveal = 1.0
                    group_effect = getattr(w, "_group_reveal", None)
                    if group_effect is not None:
                        group_effect.set_opacity(1.0)
                    w.update()
                else:
                    rise_anim = getattr(w, "_rise_anim", None)
                    if rise_anim is not None:
                        rise_anim.stop()
                    effect = w.graphicsEffect()
                    if effect is not None:
                        if hasattr(effect, "set_opacity"):
                            effect.set_opacity(1.0)
                        w.setGraphicsEffect(None)
                continue
            if y > hi:
                pending.append(w)  # 还在视口下方，等滚到
                continue
            try:
                w._revealed = True
            except Exception:
                pass
            # 同批错峰：视口里一次进来好几块时，从上到下依次浮现，而不是
            # 整片同时亮起。延迟按 40ms 递增，超过 REVEAL_SPREAD 就不再往后
            # 推（第 7 块以后都跟第 7 块同时），否则快速滚动会追不上手。
            delay = min(shown * self.REVEAL_STEP, self.REVEAL_SPREAD)
            shown += 1
            if hasattr(w, "_play_reveal"):
                fn = lambda w=w: _safe_call(w, "_play_reveal")
            else:
                fn = lambda w=w: _rise(w, 260)
            if delay <= 0:
                fn()
            else:
                QTimer.singleShot(int(delay), fn)
        return pending

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self._reveal_ready:
            self._reveal_visible()

    def _theme_changed(self, *_):
        self._style_scrollbar()
        self.update()

    def _style_scrollbar(self):
        """滚动条：槽位固定 10px，不需要滚动时把手画成全透明。

        槽位常驻是为了让所有页的卡片宽度一致（见 __init__ 里的说明）；
        但「不需要滚动」时若还画一根满高的把手，看起来就是一条多出来的
        竖线，所以按范围切换把手的颜色。
        """
        dark = T.is_dark()
        bar = self.verticalScrollBar()
        idle = bar.maximum() <= bar.minimum()
        handle = "transparent" if idle else T.hex_of("border", dark)
        w = int(T.SCROLL_GUTTER)
        bar.setStyleSheet(
            "QScrollBar:vertical{background:transparent;width:%dpx;margin:2px 0 2px 0;}"
            "QScrollBar::handle:vertical{background:%s;border-radius:%dpx;min-height:30px;}"
            "QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0px;}"
            "QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical{background:transparent;}"
            % (w, handle, w // 2))

    def add(self, w, stretch=0):
        self.col.addWidget(w, stretch)
        return w

    def add_layout(self, lay):
        self.col.addLayout(lay)

    def clear(self):
        while self.col.count():
            item = self.col.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()


class Card(QFrame, Themed, HoverAnim):
    """圆角卡片：可选标题、副标题与右侧插槽。

    视觉规则（v3.6）：
    * 不再画 1px 实线描边，改用四层极低透明度的柔和阴影 + 一点点内高光，
      卡片靠明度差从背景里浮起来，换任何背景色都不会露出突兀的硬边；
    * 圆角同心：外框半径 R、内边距 P，则内部行高亮用 R-P 的半径，圆心对齐；
    * 标题用 BalancedLabel，行宽均衡，末行不会只剩一个词；
    * 卡片内容按行错峰入场（stagger），而不是整块一起出现。
    """

    _STAGGER_MS = 42
    _STAGGER_CAP = 9

    def __init__(self, title=None, subtitle=None, parent=None,
                 padding=None, radius=None, hover=True, shadow_pad=None,
                 animate=True):
        super().__init__(parent)
        self._radius = float(T.RADIUS_CARD if radius is None else radius)
        self._padding = int(T.CARD_PADDING if padding is None else padding)
        # 阴影留白可逐控件覆盖：像报告页工具条这种「只有一行控件」的薄卡片，
        # 用默认 13px 会让上下各多出近 30px 空白。
        self._shadow_pad = int(T.SHADOW_PAD if shadow_pad is None else shadow_pad)
        self._hover_enabled = bool(hover)
        # animate=False 的卡片永不参与入场动画：它常驻在页面上（工具条之类），
        # 一旦被 stagger 摆成 _reveal=0 而动画没轮到，就会整体看不见——
        # 表现为「按钮没了」。
        self._no_reveal = not bool(animate)
        self._reveal = 1.0
        # 入场时向上浮起的距离：和 _rise() 的 8px 对齐，卡片与普通块
        # 用的是同一套「淡入 + 上移 8px」，混排时节奏才一致。
        self._rise_px = 8.0
        self._group_reveal = _RiseEffect(self, dy=self._rise_px)
        self.setGraphicsEffect(self._group_reveal)
        self._group_reveal.set_opacity(1.0)
        self._reveal_anim = QVariantAnimation(self)
        self._reveal_anim.setDuration(300)
        self._reveal_anim.setEasingCurve(T.ease_out())
        self._reveal_anim.setStartValue(0.0)
        self._reveal_anim.setEndValue(1.0)
        self._reveal_anim.valueChanged.connect(self._on_reveal)
        self.setAttribute(Qt.WA_StyledBackground, False)
        self.setAttribute(Qt.WA_Hover, True)
        # 四周留出阴影要占的地方，否则阴影会被父布局裁掉一半。
        pad, sp = self._padding, self._shadow_pad
        outer = QVBoxLayout(self)
        # 上边原来是 pad-2，想让标题看起来「略提」；但 padding=8 的薄卡片
        # （报告页工具条）减完只剩 6px，文字像顶到边。四边等距才稳。
        outer.setContentsMargins(pad, pad, pad, pad)
        outer.setSpacing(T.SPACE_2)
        self.head = QHBoxLayout()
        self.head.setSpacing(T.SPACE_2)
        self.title_label = None
        self.sub_label = None
        if title:
            box = QVBoxLayout()
            box.setSpacing(T.SPACE_1)
            self.title_label = BalancedLabel(title, 15.5, True, self,
                                             max_lines=2, color_key="text")
            # 标题与卡片左边缘同一条竖线：QLabel 自带的 9px 内部缩进要清掉。
            self.title_label.setContentsMargins(0, 0, 0, 0)
            self.title_label.setIndent(0)
            box.addWidget(self.title_label)
            if subtitle:
                self.sub_label = QLabel(subtitle)
                self.sub_label.setFont(font(12))
                self.sub_label.setWordWrap(True)
                self.sub_label.setContentsMargins(0, 0, 0, 0)
                self.sub_label.setIndent(0)
                box.addWidget(self.sub_label)
            self.head.addLayout(box, 1)
            outer.addLayout(self.head)
        self.body = QVBoxLayout()
        self.body.setSpacing(T.SPACE_2)
        outer.addLayout(self.body)
        self._init_hover()
        self.track_theme()
        self._restyle()
        # 给阴影留白：白底画在 rect 往里缩 sp 的位置（见 paintEvent），布局
        # 内容再往里缩 pad，所以布局边距是 pad + sp。
        # 控件自身的 contentsMargins 必须留 0：QWidget 的 sizeHint 会把
        # 「控件 contentsMargins」和「布局 contentsMargins」叠加计算，两处都
        # 写 sp 等于阴影留白算了两遍，一行按钮的薄卡片会被撑到 100 高
        # （实际只需要 74），卡片比内容高出一大截。
        self.setContentsMargins(0, 0, 0, 0)
        outer.setContentsMargins(pad + sp, pad + sp, pad + sp, pad + sp)

    def _on_reveal(self, value):
        self._group_reveal.set_progress(float(value))
        self._reveal = self._group_reveal._opacity
        self.update()

    def _arm_reveal(self):
        """先把卡片摆到「还没出现」的状态，再等 stagger 轮到它。

        顺序很重要：如果等轮到了才置 0，卡片会先以完整状态画一帧、再跳回
        透明重新淡入，看起来像闪一下。

        `animate=False` 的卡片（工具条这种常驻控件）永远保持不透明：它没有
        「入场」这一说，被摆成 0 只会让它消失。
        """
        if self._no_reveal:
            self._reveal = 1.0
            self._group_reveal.set_opacity(1.0)
            self.update()
            return
        try:
            self._reveal_anim.stop()
        except Exception:
            pass
        self._reveal = 0.0
        self._group_reveal.set_opacity(0.0)
        self.update()

    def _play_reveal(self, duration=None, dy=None, bounce=False):
        if self._no_reveal:
            self._reveal = 1.0
            self._group_reveal.set_opacity(1.0)
            self.update()
            return
        try:
            self._reveal_anim.stop()
            if duration is not None:
                self._reveal_anim.setDuration(int(duration))
            if dy is not None:
                self._rise_px = float(dy)
            self._group_reveal.bounce = bounce
            self._reveal_anim.setEasingCurve(
                QEasingCurve.Type.Linear if bounce else T.ease_out())
            self._on_reveal(0.0)
            self._reveal_anim.start()
        except Exception:
            self._on_reveal(1.0)

    def reveal_hold(self):
        """保持「已占位但不可见」：用于骨架屏交接。

        只改绘制透明度、不动几何、不动 visible 标记，于是布局早就跑到了
        最终位置——内容一浮出来就是最终版式，不会把下面的卡片往下顶。

        `animate=False` 的常驻卡片不参与：它从头到尾都该是可见的。
        """
        if self._no_reveal:
            self._reveal = 1.0
            self._group_reveal.set_opacity(1.0)
            self.update()
            return
        try:
            self._reveal_anim.stop()
        except Exception:
            pass
        self._reveal = 0.0
        self._group_reveal.set_opacity(0.0)
        self.update()

    def reveal_show(self, duration=300):
        """从 hold 状态浮出来（淡入 + 上移 8px）。"""
        self._play_reveal(duration=duration)

    def showEvent(self, e):
        # 入场由页面统一编排（widgets.stagger），这里不自己播，也不动 _reveal，
        # 否则会覆盖 stagger 刚刚设置好的「待出现」状态。
        super().showEvent(e)

    def _theme_changed(self, *_):
        self._restyle()
        self.update()

    def _restyle(self):
        dark = T.is_dark()
        if self.sub_label is not None:
            self.sub_label.setStyleSheet(
                "color:%s;background:transparent;" % T.hex_of("dim", dark))

    def add(self, w):
        self.body.addWidget(w)
        return w

    def add_layout(self, lay):
        self.body.addLayout(lay)

    def enterEvent(self, e):
        if self._hover_enabled:
            self._hover_to(True)
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover_to(False)
        super().leaveEvent(e)

    def paintEvent(self, _e):
        dark = T.is_dark()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        hp = self._hover_prog
        sp = float(self._shadow_pad)
        base = T.color("card", dark)
        if hp > 0.001:
            base = T.mix(base.name(), T.hex_of("card_alt", dark), 0.5 * hp)
        # 入场时整体轻微上浮 + 淡入（rv 0→1）。
        rect = QRectF(self.rect()).adjusted(sp, sp, -sp, -sp)

        # 起点不要压到 0.35：那样一帧之内就能看出「卡片已经在那儿、只是半透明」，
        # 和骨架屏交接时会留下一个明显的方框影子。从 0 起才真的是「浮现」。
        p.setOpacity(1.0)
        # 悬停时阴影加深一点，卡片像被轻轻托起。
        draw_shadow(p, rect, self._radius, dark,
                    spread=1.0 + 0.35 * hp,
                    base_alpha=1.0 + 0.55 * hp)
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(base))
        p.drawRoundedRect(rect, self._radius, self._radius)
        # 顶部一道极淡内高光：让纯色卡片有「纸面」的厚度，而不是死平。
        # 深色下也留一层（更弱），否则去掉描边后卡片会完全融进背景。
        hl = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        if dark:
            hl.setColorAt(0.0, QColor(255, 255, 255, 26))
            hl.setColorAt(min(0.42, 0.9), QColor(255, 255, 255, 0))
        else:
            hl.setColorAt(0.0, QColor(255, 255, 255, 190))
            hl.setColorAt(min(0.42, 0.9), QColor(255, 255, 255, 0))
        p.setBrush(QBrush(hl))
        p.drawRoundedRect(rect, self._radius, self._radius)
        # 深色下再补一圈极淡的白色外缘：靠它把卡片从深底里「提」起来，
        # 比 1px 实线描边柔和得多，换背景也不会露出硬边。
        if dark:
            rim = QColor(255, 255, 255, 18)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(rim, 1.0))
            p.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5),
                              self._radius - 0.5, self._radius - 0.5)
            p.setPen(Qt.NoPen)
        p.setOpacity(1.0)


class LevelChip(QWidget):
    """等级徽章：圆角底色 + 描边 + 文字。"""

    def __init__(self, text="", level=None, parent=None):
        super().__init__(parent)
        self._text = text or ""
        self._level = level
        self.setFont(font(11.5, True))
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)

    def set_text(self, text, level=None):
        self._text = text or ""
        if level is not None:
            self._level = level
        self.updateGeometry()
        self.update()

    def sizeHint(self):
        fm = QFontMetrics(self.font())
        return fm.size(0, self._text).expandedTo(super().sizeHint()) + _sz(fm.horizontalAdvance(self._text) + 20, 22)

    def paintEvent(self, _e):
        if not self._text:
            return
        dark = T.is_dark()
        base = T.level_color(self._level or self._guess(), dark)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        # 胶囊不再描边：底色略浓一点、加一圈极淡的同色柔光，边缘自然融进卡片。
        fill = QColor(base.red(), base.green(), base.blue(), 30 if not dark else 40)
        glow = QColor(base.red(), base.green(), base.blue(), 12 if not dark else 16)
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(glow))
        p.drawRoundedRect(r.adjusted(-1.0, -1.0, 1.0, 1.0),
                          r.height() / 2.0 + 1.0, r.height() / 2.0 + 1.0)
        p.setBrush(QBrush(fill))
        p.drawRoundedRect(r, r.height() / 2.0, r.height() / 2.0)
        p.setPen(QPen(base))
        p.setFont(self.font())
        p.drawText(r, Qt.AlignCenter, self._text)

    def _guess(self):
        for lv in ("优秀", "良好", "一般", "偏弱", "薄弱"):
            if lv in self._text:
                return lv
        return None


class Badge(QWidget):
    """小胶囊标记：用于「AI 判断」「本地统计」这类来源标签。"""

    def __init__(self, text="", parent=None, tone="accent"):
        super().__init__(parent)
        self._text = text or ""
        self._tone = tone
        self.setFont(font(10.5, True))
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)

    def set_text(self, text, tone=None):
        self._text = text or ""
        if tone:
            self._tone = tone
        self.updateGeometry()
        self.update()

    def sizeHint(self):
        fm = QFontMetrics(self.font())
        return _sz(fm.horizontalAdvance(self._text) + 18, 21)

    def paintEvent(self, _e):
        if not self._text:
            return
        dark = T.is_dark()
        base = T.color(self._tone, dark)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(QColor(base.red(), base.green(), base.blue(),
                                 34 if not dark else 46)))
        p.drawRoundedRect(r, r.height() / 2.0, r.height() / 2.0)
        p.setPen(QPen(base))
        p.setFont(self.font())
        p.drawText(r, Qt.AlignCenter, self._text)


def _sz(w, h):
    from PySide6.QtCore import QSize
    return QSize(int(w), int(h))


class KeywordCloud(QWidget):
    """主题词云：圆角标签按权重自动换行排列，权重越大字号越大、底色越实。

    自己算流式布局，避免 FlowLayout 在卡片里高度塌陷的坑。
    """

    def __init__(self, words=None, parent=None):
        super().__init__(parent)
        self._words = []
        self._boxes = []          # [(QRectF, text, font, level)]
        self._height = 40
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.set_words(words or [])

    def set_words(self, words):
        self._words = [w for w in (words or []) if (w or {}).get("word")]
        self._relayout(self.width())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._relayout(e.size().width())

    def _relayout(self, width):
        import math
        w = max(240, int(width or 600))
        items = self._words
        if not items:
            self._boxes = []
            self._set_h(0)
            return
        top = max((float(x.get("weight") or 0.0) for x in items), default=1.0) or 1.0
        gap_x, gap_y = 8, 8
        pad_x, pad_y = 13, 7
        x, y, row_h = 0, 0, 0
        boxes = []
        for it in items:
            text = str(it.get("word"))
            rel = max(0.0, min(1.0, float(it.get("weight") or 0.0) / top))
            size = 11.5 + 4.0 * math.sqrt(rel)
            f = font(size, rel >= 0.55)
            fm = QFontMetrics(f)
            cw = fm.horizontalAdvance(text) + pad_x * 2
            ch = fm.height() + pad_y * 2
            if x > 0 and x + cw > w:
                x = 0
                y += row_h + gap_y
                row_h = 0
            boxes.append((QRectF(x, y, cw, ch), text, f, rel))
            x += cw + gap_x
            row_h = max(row_h, ch)
        self._boxes = boxes
        self._set_h(int(y + row_h))

    def _set_h(self, h):
        h = int(h)
        if h != self._height:
            self._height = h
            self.setMinimumHeight(h)
            self.setMaximumHeight(h)
            self.updateGeometry()
        self.update()

    def paintEvent(self, _e):
        if not self._boxes:
            return
        dark = T.is_dark()
        base = T.color("accent", dark)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        for rect, text, f, rel in self._boxes:
            # 词云胶囊也不用描边：靠「底色浓度 + 字号」分层，边缘更干净。
            alpha = int(16 + 40 * rel) if not dark else int(22 + 52 * rel)
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(QColor(base.red(), base.green(), base.blue(), alpha)))
            p.drawRoundedRect(rect, rect.height() / 2.0, rect.height() / 2.0)
            p.setPen(QPen(QColor(base.red(), base.green(), base.blue(),
                                 150 + int(70 * rel))))
            p.setFont(f)
            p.drawText(rect, Qt.AlignCenter, text)


class MiniBar(QWidget):
    """细得分条（左侧轨道 + 右侧填充），带生长动画。"""

    def __init__(self, parent=None, height=6):
        super().__init__(parent)
        self._ratio = 0.0
        self._target = 0.0
        self._color = None
        self.setFixedHeight(height)
        self.setMinimumWidth(60)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(620)
        # 620ms 属于长动效，用 soft 曲线，否则前 300ms 就走完 97%，
        # 后半段看着像静止。
        self._anim.setEasingCurve(T.ease_out_soft())
        self._anim.valueChanged.connect(self._on_anim)
        T.theme_bus.changed.connect(lambda *_: self.update())

    def _on_anim(self, v):
        self._ratio = float(v)
        self.update()

    def set_ratio(self, ratio, color=None, animate=True):
        self._target = 0.0 if ratio is None else max(0.0, min(1.0, float(ratio)))
        self._color = QColor(color) if color is not None else None
        if animate:
            self._anim.stop()
            self._anim.setStartValue(self._ratio)
            self._anim.setEndValue(self._target)
            self._anim.start()
        else:
            self._ratio = self._target
            self.update()

    def paintEvent(self, _e):
        dark = T.is_dark()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        h = r.height()
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(T.color("track", dark)))
        p.drawRoundedRect(r, h / 2, h / 2)
        col = self._color or T.score_color(self._target, dark)
        w = r.width() * self._ratio
        if w > 1:
            p.setBrush(QBrush(col))
            p.drawRoundedRect(QRectF(r.left(), r.top(), max(h, w), h), h / 2, h / 2)


class MetricRow(QFrame, Themed, HoverAnim):
    """一个可解释指标：名称 / 数值 / 得分条 / 分数 / 等级，可点击看口径。

    悬停 165ms 淡入强调底色，按下再叠一层 110ms 的按压色，
    点开口径弹窗的反馈因此是「压下去—弹起来」而不是瞬间闪一下。
    """

    clicked = Signal(dict)

    def __init__(self, item, sub="", wrap=760, animate=True, parent=None):
        super().__init__(parent)
        self.item = item or {}
        self.setAttribute(Qt.WA_StyledBackground, False)
        self.setAttribute(Qt.WA_Hover, True)
        self.setCursor(Qt.PointingHandCursor)
        self._stripe = False
        outer = QVBoxLayout(self)
        outer.setContentsMargins(T.SPACE_2, T.SPACE_1, T.SPACE_2, T.SPACE_1)
        outer.setSpacing(T.SPACE_1)

        row = QHBoxLayout()
        row.setSpacing(T.SPACE_2)
        self.lbl_name = QLabel(str(self.item.get("name") or "—"))
        self.lbl_name.setFont(font(13))
        self.lbl_name.setMinimumWidth(158)
        row.addWidget(self.lbl_name)

        self.lbl_val = QLabel(str(self.item.get("value_text") or "—"))
        self.lbl_val.setFont(num_font(13, True))
        self.lbl_val.setMinimumWidth(96)
        row.addWidget(self.lbl_val)
        row.addStretch(1)

        self.bar = MiniBar(height=5)
        self.bar.setFixedWidth(120)
        row.addWidget(self.bar)

        sc = self.item.get("score")
        self.lbl_score = QLabel("—" if sc is None else "%.0f" % (float(sc) * 100))
        # 分数用等宽数字 + 固定宽度：0 → 100 之间跳变时不会把右边的等级徽章推来推去。
        self.lbl_score.setFont(num_font(13, True))
        self.lbl_score.setFixedWidth(int(tabular_width("100", 13, True)) + 6)
        self.lbl_score.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        row.addWidget(self.lbl_score)

        self.chip = LevelChip(str(self.item.get("level") or "—"))
        row.addWidget(self.chip)
        outer.addLayout(row)

        self.lbl_sub = None
        if sub:
            self.lbl_sub = QLabel(sub)
            self.lbl_sub.setFont(font(11.5))
            self.lbl_sub.setWordWrap(True)
            self.lbl_sub.setMaximumWidth(wrap)
            outer.addWidget(self.lbl_sub)

        self.bar.set_ratio(sc, animate=animate)
        self._init_hover()
        self.track_theme()
        self._restyle()

    def _theme_changed(self, *_):
        self._restyle()
        self.update()

    def _restyle(self):
        dark = T.is_dark()
        sc = self.item.get("score")
        self.lbl_name.setStyleSheet("color:%s;background:transparent;" % T.hex_of("body", dark))
        self.lbl_val.setStyleSheet("color:%s;background:transparent;" % T.hex_of("text", dark))
        col = T.hex_of("faint", dark) if sc is None else T.score_color(sc, dark).name()
        self.lbl_score.setStyleSheet("color:%s;background:transparent;" % col)
        if self.lbl_sub is not None:
            self.lbl_sub.setStyleSheet("color:%s;background:transparent;" % T.hex_of("faint", dark))

    def enterEvent(self, e):
        self._hover_to(True)
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover_to(False)
        self._press_to(False)
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._press_to(True)
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._press_to(False)
            self.clicked.emit(self.item)
        super().mouseReleaseEvent(e)

    def paintEvent(self, _e):
        hp = self._hover_prog
        pp = self._press_prog
        if hp <= 0.001 and pp <= 0.001:
            return
        dark = T.is_dark()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = QColor(T.hex_of("accent", dark))
        c.setAlpha(int((18 if not dark else 26) * hp + (24 if not dark else 32) * pp))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(c))
        # 圆角与卡片同心：卡片 R=20、内边距 12，行内高亮取 R-P=8，
        # 高亮块的弧心正好落在卡片弧心上，套起来才是「同圆心」。
        r = QRectF(self.rect()).adjusted(0, 0.5, 0, -0.5)
        p.drawRoundedRect(r, T.RADIUS_ROW, T.RADIUS_ROW)


class StatTile(QWidget, Themed, HoverAnim):
    """小统计块：小标题 + 大数值 + 可选的补充说明。

    数值更新时做一次 300ms 的「旧值淡出、新值淡入」，悬停时描一层淡底色。
    """

    def __init__(self, label="", value="—", note="", parent=None):
        super().__init__(parent)
        self._label = label
        self._value = value
        self._note = note
        self._prev_value = value
        self._swap = 1.0
        self.setMinimumHeight(58)
        self.setAttribute(Qt.WA_Hover, True)
        self._swap_anim = QVariantAnimation(self)
        self._swap_anim.setDuration(300)
        self._swap_anim.setEasingCurve(T.ease_out())
        self._swap_anim.setStartValue(0.0)
        self._swap_anim.setEndValue(1.0)
        self._swap_anim.valueChanged.connect(self._on_swap)
        self._init_hover()
        self.track_theme()

    def _on_swap(self, value):
        self._swap = float(value)
        self.update()

    def fit_width(self, pad=6):
        """按「小标题 / 数值 / 说明」三行文字的实际宽度算一个够用的最小宽度。

        以前调用方写死 setMinimumWidth(110)，「约 269.1 小时」这种长数值
        会被直接裁掉半截（画的时候没有 elide，也没有换行）。
        """
        fm_lbl = QFontMetrics(font(11.5))
        fm_val = QFontMetrics(num_font(20, True))
        fm_note = QFontMetrics(font(11))
        need = max(fm_lbl.horizontalAdvance(str(self._label or "")),
                   fm_val.horizontalAdvance(str(self._value or "")),
                   fm_note.horizontalAdvance(str(self._note or "")) if self._note else 0)
        return int(need) + pad * 2

    def sizeHint(self):
        from PySide6.QtCore import QSize
        return QSize(self.fit_width(), 58)

    def minimumSizeHint(self):
        return self.sizeHint()

    def set_value(self, value, note=None):
        changed = str(value) != str(self._value)
        if changed:
            self._prev_value = self._value
            self._swap = 0.0
            try:
                self._swap_anim.stop()
                self._swap_anim.start()
            except Exception:
                self._swap = 1.0
        self._value = value
        if note is not None:
            self._note = note
        self.update()

    def enterEvent(self, e):
        self._hover_to(True)
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover_to(False)
        super().leaveEvent(e)

    def paintEvent(self, _e):
        dark = T.is_dark()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)

        hp = self._hover_prog
        if hp > 0.001:
            c = QColor(T.hex_of("accent", dark))
            c.setAlpha(int(14 * hp))
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(c))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(-4, -2, 4, 2), 9, 9)

        p.setFont(font(11.5))
        p.setPen(QPen(T.color("dim", dark)))
        p.drawText(QRectF(0, 2, self.width(), 16), Qt.AlignLeft | Qt.AlignVCenter,
                   _elide(p, self._label, self.width()))

        # 数值切换：旧值淡出、新值淡入，中间不闪空。字体用等宽数字，
        # 于是「82.8 → 83.2」这种刷新不会让整块数字左右跳一格。
        if self._swap < 1.0 and str(self._prev_value) != str(self._value):
            p.setFont(num_font(20, True))
            old = T.color("text", dark)
            old.setAlphaF(max(0.0, 1.0 - self._swap))
            p.setPen(QPen(old))
            p.drawText(QRectF(0, 20, self.width(), 26), Qt.AlignLeft | Qt.AlignVCenter,
                       _elide(p, str(self._prev_value), self.width()))
            new = T.color("text", dark)
            new.setAlphaF(max(0.0, self._swap))
            p.setPen(QPen(new))
        else:
            p.setFont(num_font(20, True))
            p.setPen(QPen(T.color("text", dark)))
        p.drawText(QRectF(0, 20, self.width(), 26), Qt.AlignLeft | Qt.AlignVCenter,
                   _elide(p, str(self._value), self.width()))

        if self._note:
            p.setFont(font(11))
            p.setPen(QPen(T.color("faint", dark)))
            p.drawText(QRectF(0, 44, self.width(), 16), Qt.AlignLeft | Qt.AlignVCenter,
                       _elide(p, self._note, self.width()))


class BulletList(QWidget, Themed):
    """带彩色圆点的条目列表（亮点 / 问题 / 建议）。"""

    def __init__(self, items=None, tone="ok", parent=None):
        super().__init__(parent)
        self._items = list(items or [])
        self._tone = tone
        self._labels = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(T.SPACE_2)
        for text in self._items:
            line = QHBoxLayout()
            line.setSpacing(T.SPACE_2)
            dot = QLabel("●")
            dot.setFont(font(9))
            dot.setFixedWidth(12)
            line.addWidget(dot, 0, Qt.AlignTop)
            lbl = QLabel(str(text))
            lbl.setFont(font(12.5))
            lbl.setWordWrap(True)
            line.addWidget(lbl, 1)
            lay.addLayout(line)
            self._labels.append((dot, lbl))
        self.track_theme()
        self._restyle()

    def _theme_changed(self, *_):
        self._restyle()

    def _restyle(self):
        dark = T.is_dark()
        col = T.hex_of(self._tone, dark) if self._tone in ("ok", "warn", "bad", "accent") else T.hex_of("dim", dark)
        for dot, lbl in self._labels:
            dot.setStyleSheet("color:%s;background:transparent;" % col)
            lbl.setStyleSheet("color:%s;background:transparent;" % T.hex_of("body", dark))


class Divider(QFrame):
    """分隔线：从实线改成「中间深、两端淡出」的渐变细线。

    实线会把卡片切成两半；渐变线只在内容中间轻轻托一下，视觉上更轻。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(1)
        T.theme_bus.changed.connect(lambda *_: self.update())

    def paintEvent(self, _e):
        dark = T.is_dark()
        c = T.color("hairline", dark)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        g = QLinearGradient(0, 0, self.width(), 0)
        a = QColor(c)
        a.setAlpha(0)
        b = QColor(c)
        b.setAlpha(210 if not dark else 180)
        g.setColorAt(0.0, a)
        g.setColorAt(0.18, b)
        g.setColorAt(0.82, b)
        g.setColorAt(1.0, a)
        p.setPen(QPen(QBrush(g), 1))
        p.drawLine(0, 0, self.width(), 0)


class SectionTitle(QWidget, Themed):
    """小节标题：主标题 + 说明，左侧一条强调色竖线。

    竖线在首次显示时从 0 长到 15px，切换页面后小节标题会「划」出来。
    """

    def __init__(self, title, note="", parent=None):
        super().__init__(parent)
        self._title = title
        self._note = note
        self._bar = 1.0
        self.setMinimumHeight(44 if note else 26)
        self.track_theme()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self._grow = QVariantAnimation(self)
        self._grow.setDuration(260)
        self._grow.setEasingCurve(T.ease_out())
        self._grow.setStartValue(0.0)
        self._grow.setEndValue(1.0)
        self._grow.valueChanged.connect(self._on_grow)

    def _on_grow(self, value):
        self._bar = float(value)
        self.update()

    def showEvent(self, e):
        super().showEvent(e)
        if self._bar >= 1.0:
            self._bar = 0.0
            try:
                self._grow.start()
            except Exception:
                self._bar = 1.0

    def paintEvent(self, _e):
        dark = T.is_dark()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        accent = T.color("accent", dark)
        # 竖条改成两端渐隐的柔和胶囊，不再是一条硬边。
        g = QLinearGradient(0, 3, 0, 3 + 15 * self._bar)
        a0 = QColor(accent)
        a0.setAlpha(90)
        g.setColorAt(0.0, a0)
        g.setColorAt(0.35, accent)
        g.setColorAt(1.0, a0)
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(g))
        p.drawRoundedRect(QRectF(0, 3, 3, 15 * self._bar), 1.5, 1.5)
        p.setFont(font(15, True))
        p.setPen(QPen(T.color("text", dark)))
        p.drawText(QRectF(12, 2, self.width() - 12, 20), Qt.AlignLeft | Qt.AlignVCenter,
                   _elide(p, self._title, self.width() - 12))
        if self._note:
            p.setFont(font(11.5))
            p.setPen(QPen(T.color("dim", dark)))
            p.drawText(QRectF(12, 22, self.width() - 12, 18),
                       Qt.AlignLeft | Qt.AlignVCenter | Qt.TextWordWrap, self._note)


class JellyToggle(QWidget, Themed):
    """果冻开关：弹簧驱动圆点和颜色，圆点在边界轻微回弹。"""
    toggled = Signal(bool)

    # 轨道
    TRACK_W = 46
    TRACK_H = 24
    KNOB_INSET = 3.0
    # 滑动时长。用户要求约 350ms。
    SLIDE_MS = 350
    COLOR_MS = 240
    # 最大拉伸量（相对圆点直径）。1.42 意味着直径 18px 的圆点最长到约 26px，
    # 正好吃满轨道内宽，再多就会顶到轨道两端的圆弧上。
    STRETCH = 0.42
    # 过冲量。见 theme.ease_back 的说明。
    OVERSHOOT = 1.2

    def __init__(self, parent=None, on=False, on_color=None, off_color=None):
        super().__init__(parent)
        self._on = bool(on)
        self._t = 1.0 if self._on else 0.0      # 位移进度
        self._stretch = 0.0                     # 当前拉伸量
        self._hover = False
        self._press = False
        self.skip_paint = False
        self.defer_close = False
        self._close_motion = QTimer(self)
        self._close_motion.setSingleShot(True)
        self._close_motion.timeout.connect(lambda: self._animate_to(False, duration=260))
        self._scale = 1.0
        self._bump = QVariantAnimation(self)
        self._bump.setDuration(270)
        self._bump.setStartValue(0.0)
        self._bump.setEndValue(1.0)
        self._bump.valueChanged.connect(self._scale_frame)
        self._on_color = on_color               # None = 用主题的 ok 色
        self._off_color = off_color
        self.setFixedSize(self.TRACK_W, self.TRACK_H)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAttribute(Qt.WA_Hover, True)
        self.track_theme()

        self._anim = QVariantAnimation(self)
        self._anim.setDuration(self.SLIDE_MS)
        self._anim.setEasingCurve(T.ease_back(self.OVERSHOOT))
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.valueChanged.connect(self._on_frame)
        self._anim.finished.connect(self._on_landed)

        self._color = QVariantAnimation(self)
        self._color.setDuration(self.COLOR_MS)
        self._color.setEasingCurve(T.ease_out_soft())
        self._color.setStartValue(0.0)
        self._color.setEndValue(1.0)
        self._color.valueChanged.connect(self._on_color_frame)

        self._paint_on = 1.0 if self._on else 0.0   # 底色当前混合比例

    # ---------------- 状态 ----------------
    def isOn(self):
        return self._on

    def setIsOn(self, on, animate=True):
        """外部改状态（快捷键、主题同步、初始化）。

        `animate=False` 用于「界面追着状态跑」的场合：比如点了深色开关后
        又用快捷键切回来，此时开关是被动跟随的，再播一次滑动反而像用户
        多点了一次。
        """
        on = bool(on)
        if on == self._on:
            if not animate:
                self._close_motion.stop()
                self._anim.stop()
                self._color.stop()
                self._stretch = 0.0
                self._t = 1.0 if on else 0.0
                self._paint_on = 1.0 if on else 0.0
                self.update()
            return
        self._on = on
        if animate:
            self._animate_to(on)
        else:
            self._close_motion.stop()
            self._anim.stop()
            self._color.stop()
            self._t = 1.0 if on else 0.0
            self._stretch = 0.0
            self._paint_on = 1.0 if on else 0.0
            self.update()

    def _animate_to(self, on, duration=None):
        self._anim.stop()
        self._anim.setStartValue(self._t)
        self._anim.setEndValue(1.0 if on else 0.0)
        # 时长按剩余行程缩放：连续快点两下时，第二段不会又跑满 350ms
        # 从半路慢慢挪过去，而是按比例缩短，手感才跟得上手速。
        span = abs((1.0 if on else 0.0) - self._t)
        self._anim.setDuration(duration or max(120, int(self.SLIDE_MS * span)))
        self._anim.start()
        self._color.stop()
        self._color.setStartValue(self._paint_on)
        self._color.setEndValue(1.0 if on else 0.0)
        self._color.start()

    def _on_frame(self, value):
        # 位移用原始值：OutBack 的过冲就是「弹回来」那一下，夹掉就没回弹了。
        # 只把它限制在轨道内一点点，别让圆点真的飞出框外。
        self._t = max(-0.08, min(1.08, float(value)))
        # 拉伸用夹到 0~1 的值：4t(1-t) 在区间外会变负，两端必须归零，
        # 这样「滑到终点」时圆点已经恢复成正圆。
        c = max(0.0, min(1.0, float(value)))
        self._stretch = 4.0 * c * (1.0 - c) * self.STRETCH
        self.update()

    def _on_landed(self):
        self._stretch = 0.0
        self._t = 1.0 if self._on else 0.0
        self.update()

    def bump(self):
        self._bump.stop()
        self._scale_frame(0.0)
        self._bump.start()

    def _scale_frame(self, value):
        from .springs import progress
        self._scale = 0.90 + 0.10 * progress(float(value), velocity=2, bounce=0.09)
        self.update()

    def _on_color_frame(self, value):
        self._paint_on = max(0.0, min(1.0, float(value)))
        self.update()

    # ---------------- 交互 ----------------
    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        self._press = True
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        was = self._press
        self._press = False
        if was and self.rect().contains(e.position().toPoint()):
            self._flip()
        self.update()

    def _flip(self):
        self._on = not self._on
        self._close_motion.stop()
        if not self._on and self.defer_close and not T.reduced_motion():
            self._close_motion.start(300)
        elif T.reduced_motion():
            self.setIsOn(self._on, animate=False)
        else:
            self._animate_to(self._on)
        self.toggled.emit(self._on)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter):
            self._flip()
            return
        super().keyPressEvent(e)

    def enterEvent(self, e):
        self._hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self.update()
        super().leaveEvent(e)

    def focusInEvent(self, e):
        self.update()
        super().focusInEvent(e)

    def focusOutEvent(self, e):
        self.update()
        super().focusOutEvent(e)

    def sizeHint(self):
        return self.minimumSizeHint()

    def minimumSizeHint(self):
        from PySide6.QtCore import QSize
        return QSize(self.TRACK_W, self.TRACK_H)

    # ---------------- 绘制 ----------------
    def _off_hex(self):
        # 关：主题里的 track（浅色 #EAEFF6 / 深色 #242E3C）再压一点，
        # 让它比背景稍暗，看得出是个「槽」而不是一块贴纸。
        base = QColor(T.color("track"))
        if self._off_color is not None:
            return QColor(self._off_color)
        d = T.is_dark()
        return QColor(T.mix(base.name(), T.hex_of("dim", d), 0.28 if d else 0.16))

    def _on_hex(self):
        # 开：绿色。不用 LEVEL_COLORS 里的 #16A34A——那个是「优秀」等级色，
        # 饱和度高、偏冷；开关用略暖的 #2BB673，和侧栏的浅底更搭。
        if self._on_color is not None:
            return QColor(self._on_color)
        return QColor("#2BB673" if not T.is_dark() else "#3FC98A")

    def paintEvent(self, _e):
        if not self.skip_paint:
            self.draw_toggle(QPainter(self))

    def draw_toggle(self, p):
        p.setRenderHint(QPainter.Antialiasing)
        w, h = float(self.width()), float(self.height())
        p.translate(w / 2, h / 2)
        p.scale(self._scale, self._scale)
        p.translate(-w / 2, -h / 2)
        r = h / 2.0

        # 轨道底色：灰 → 绿，按 _paint_on 混合
        off = self._off_hex()
        on = self._on_hex()
        track = QColor.fromRgbF(
            off.redF() + (on.redF() - off.redF()) * self._paint_on,
            off.greenF() + (on.greenF() - off.greenF()) * self._paint_on,
            off.blueF() + (on.blueF() - off.blueF()) * self._paint_on,
            1.0,
        )
        # 悬停/按下在底色上叠一层极淡的高光或压暗，不改变色相。
        if self._press:
            track = QColor.fromRgbF(track.redF() * 0.94, track.greenF() * 0.94,
                                    track.blueF() * 0.94, 1.0)
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(track))
        p.drawRoundedRect(QRectF(0, 0, w, h), r, r)

        # 轨道内缘：开态时用同色加深一圈，让绿色有厚度
        if self._paint_on > 0.02:
            edge = QColor(on)
            edge.setAlpha(int(round(52 * self._paint_on)))
            p.setPen(QPen(edge, 1))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), r - 0.5, r - 0.5)
        elif self._hover:
            edge = QColor(T.color("dim"))
            edge.setAlpha(46)
            p.setPen(QPen(edge, 1))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), r - 0.5, r - 0.5)

        # 焦点框：键盘 Tab 到它时才出现，别在鼠标操作时闪
        if self.hasFocus():
            ring = QColor(T.color("accent"))
            ring.setAlpha(120)
            p.setPen(QPen(ring, 1.5))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(-1.5, -1.5, w + 3, h + 3), r + 1.5, r + 1.5)

        # 圆点
        d = h - self.KNOB_INSET * 2.0                     # 直径
        travel = w - d - self.KNOB_INSET * 2.0            # 可滑动距离
        cx = self.KNOB_INSET + d / 2.0 + travel * self._t
        cy = h / 2.0
        # 拉伸以中心为基准左右各撑开，圆点不会因为拉长而偏向某一侧
        dw = d * (1.0 + self._stretch)
        dh = d * (1.0 - self._stretch * 0.16)             # 拉长时略压扁，体积守恒感
        knob = QRectF(cx - dw / 2.0, cy - dh / 2.0, dw, dh)
        rad = min(dh / 2.0, dw / 2.0)

        # 圆点投影：只在浅色下给一点点，深色下靠明度差
        if not T.is_dark():
            sh = QColor(0, 0, 0)
            sh.setAlpha(28)
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(sh))
            p.drawRoundedRect(knob.adjusted(0, 1.2, 0, 1.2), rad, rad)

        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(QColor("#FFFFFF" if not T.is_dark() else "#F2F6FB")))
        p.drawRoundedRect(knob, rad, rad)

        # 圆点高光：左上角一点径向渐变，让白点不是一块死白
        if dw > 2 and dh > 2:
            g = QRadialGradient(knob.center().x() - dw * 0.18,
                                knob.center().y() - dh * 0.22, dw * 0.62)
            hi = QColor(255, 255, 255, 0)
            g.setColorAt(0.0, QColor(255, 255, 255, 90))
            g.setColorAt(1.0, hi)
            p.setBrush(QBrush(g))
            p.drawRoundedRect(knob, rad, rad)
