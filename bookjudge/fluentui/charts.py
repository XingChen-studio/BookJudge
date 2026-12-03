# -*- coding: utf-8 -*-
"""自绘图表控件：环形评分、八轴雷达、情感折线、权重彩带。

全部用 QPainter 手绘，因此能与主题联动、带入场动画，且不依赖 QtCharts。
"""
from __future__ import annotations

import math

from PySide6.QtCore import (QEasingCurve, QPointF, QRectF, Qt, QVariantAnimation,
                            Signal)
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetrics, QLinearGradient,
                           QPainter, QPainterPath, QPen, QPolygonF)
from PySide6.QtWidgets import QSizePolicy, QWidget


from . import theme as T
from .springs import reduced_motion


def _font(px_size, bold=False, family="Microsoft YaHei UI", tabular=True):
    f = QFont(family)
    f.setPixelSize(max(9, int(px_size)))
    f.setBold(bold)
    if tabular:
        # 图表里的刻度、分数、百分比都是数字：打开等宽数字（tnum），
        # 数值从 9.9 变到 10.0 时字宽不变，轴标签和中心分数不会左右抖。
        try:
            f.setFeature(QFont.Tag("tnum"), 1)
        except Exception:
            pass
    return f


class _Anim(QWidget):
    """带入场动画的绘制控件基类。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._prog = 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(760)
        # 图表生长都是 680~900ms 的长动效，用 soft 曲线；
        # play() 里会再设一次，这里只是让未调 play 时也是合理值。
        self._anim.setEasingCurve(T.ease_out_soft())
        self._anim.valueChanged.connect(self._on_anim)
        T.theme_bus.changed.connect(self._on_theme)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def _on_theme(self, *_):
        self.update()

    def _on_anim(self, v):
        self._prog = float(v)
        self.update()

    def play(self, duration=760, curve=None):
        self._anim.stop()
        self._anim.setDuration(duration)
        self._anim.setEasingCurve(curve if curve is not None else T.ease_out_soft())
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.start()


class ScoreGauge(_Anim):
    """0–100 半圆刻度，数字固定，只有指针扫动。"""

    def __init__(self, value, caption, parent=None):
        super().__init__(parent)
        self._target = max(0.0, min(100.0, float(value)))
        self._needle = self._target
        self.setFixedSize(240, 150)
        self.setAccessibleName("%s：%.1f / 100" % (caption, self._target))
        self.setAccessibleDescription("红色：偏弱；黄色：一般；绿色：良好及以上。分界为 55 和 70 分。")
        self.setToolTip(self.accessibleDescription())

    def sweep(self):
        self._anim.stop()
        if not self.isVisible() or reduced_motion() or self._target == 0:
            self._on_anim(1.0)
            return
        self._on_anim(0.0)
        self.play(duration=640, curve=QEasingCurve(QEasingCurve.Type.Linear))

    def _on_anim(self, v):
        t = float(v)
        # 最高回弹 2.5 分；满分时只向表盘内回弹。
        bounce = min(2.5, self._target * 0.08)
        peak = min(100.0, self._target + bounce)
        rest = self._target - (bounce if self._target + bounce > 100.0 else 0.0)
        if t < 0.73:
            self._needle = peak * (1.0 - (1.0 - t / 0.73) ** 3)
        else:
            start, end, u = ((peak, rest, (t - 0.73) / 0.14) if t < 0.87 else
                             (rest, self._target, (t - 0.87) / 0.13))
            self._needle = start + (end - start) * (u * u * (3.0 - 2.0 * u))
        self.update()

    def hideEvent(self, event):
        self._anim.stop()
        self._on_anim(1.0)
        super().hideEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        cx, cy, r = 120.0, 111.0, 87.0

        def point(value, radius):
            angle = math.pi * (1.0 - value / 100.0)
            return QPointF(cx + radius * math.cos(angle), cy - radius * math.sin(angle))

        arc = QRectF(cx - r, cy - r, 2 * r, 2 * r)
        for left, right, tone in ((0, 55, "bad"), (55, 70, "warn"), (70, 100, "ok")):
            start = left + (0.8 if left else 0)
            end = right - (0.8 if right < 100 else 0)
            p.setPen(QPen(T.color(tone), 7, Qt.SolidLine, Qt.FlatCap))
            p.drawArc(arc, round((180 - 1.8 * start) * 16), round(-1.8 * (end - start) * 16))

        marks = (0, 55, 70, 100)
        for value in sorted(set(range(0, 101, 10)) | set(marks)):
            major = value in marks
            p.setPen(QPen(T.color("body"), 1.4) if major else QPen(T.color("border"), 1.2))
            p.drawLine(point(value, r - (13 if major else 10)), point(value, r - 6))
            if major:
                pos = point(value, r + 14)
                p.setPen(T.color("body"))
                p.setFont(_font(11))
                p.drawText(QRectF(pos.x() - 17, pos.y() - 7, 34, 14), Qt.AlignCenter, str(value))

        p.setPen(QPen(T.color("text"), 2.7, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(point(self._needle, -6), point(self._needle, r - 17))
        p.setPen(Qt.NoPen)
        p.setBrush(T.color("text"))
        p.drawEllipse(QPointF(cx, cy), 4.5, 4.5)
        p.setPen(T.color("text"))
        p.setFont(_font(23, True))
        p.drawText(QRectF(0, 119, 240, 30), Qt.AlignCenter, "%.1f" % self._target)


class ScoreRing(_Anim):
    """环形评分表盘：中间大数字 + 说明文字。"""

    def __init__(self, parent=None, size=170):
        super().__init__(parent)
        self._value = 0.0
        self._target = 0.0
        self._ticks = 0
        self._caption = "综合评分"
        self._sub = "满分 100"
        self._color = None
        self.setMinimumSize(size, size)
        self.setMaximumHeight(size + 6)

    def set_value(self, value, color=None, caption=None, sub=None, animate=True):
        self._target = max(0.0, min(100.0, float(value or 0)))
        if color is not None:
            self._color = QColor(color)
        if caption is not None:
            self._caption = caption
        if sub is not None:
            self._sub = sub
        self._ticks = int(("%.1f" % self._target).replace(".", ""))
        self.setAccessibleName("%s：%.1f / 100" % (self._caption, self._target))
        if animate:
            self.roll_in()
        else:
            self._anim.stop()
            self._on_anim(1.0)

    def roll_in(self):
        if not self.isVisible() or reduced_motion() or not self._ticks:
            self._anim.stop()
            self._on_anim(1.0)
            return
        self._on_anim(0.0)
        self.play(920, QEasingCurve(QEasingCurve.Type.OutCubic))

    def hideEvent(self, event):
        self._anim.stop()
        self._on_anim(1.0)
        super().hideEvent(event)

    def _on_anim(self, v):
        self._prog = float(v)
        self._value = self._target * self._prog
        self.update()

    def _paint_digits(self, p, area, fm):
        # Limit the travel so the tenths wheel stays readable between display frames.
        start = max(0, self._ticks - 24)
        position = start + (self._ticks - start) * self._prog
        whole = int(position)
        fraction = position - whole
        template = "%.1f" % self._target
        digit_width = max(fm.horizontalAdvance(str(i)) for i in range(10))
        dot_width = fm.horizontalAdvance(".")
        x = area.center().x() - ((len(template) - 1) * digit_width + dot_width) / 2
        baseline = area.top() + fm.ascent()

        p.save()
        p.setClipRect(area, Qt.IntersectClip)
        place = 10 ** (len(template) - 2)
        for char in template:
            if char == ".":
                p.drawText(QPointF(x, baseline), char)
                x += dot_width
                continue
            offset = fraction * area.height() if whole % place == place - 1 else 0.0
            for ticks, y in ((whole, baseline - offset),
                             (whole + 1, baseline + area.height() - offset)):
                if ticks != whole and not offset:
                    continue
                if place > 10 and ticks < place:
                    continue
                digit = str((ticks // place) % 10)
                p.drawText(QPointF(x + (digit_width - fm.horizontalAdvance(digit)) / 2, y), digit)
            x += digit_width
            place //= 10
        p.restore()

    def paintEvent(self, _e):
        w, h = self.width(), self.height()
        side = min(w, h)
        if side < 20:
            return
        dark = T.is_dark()
        col = self._color or T.score_color(self._target / 100.0, dark)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        pad = side * 0.085
        rect = QRectF((w - side) / 2 + pad, (h - side) / 2 + pad, side - 2 * pad, side - 2 * pad)
        thick = max(8.0, side * 0.072)

        # 轨道
        pen = QPen(T.color("track", dark), thick)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.drawArc(rect, 0, 360 * 16)

        # 进度（顺时针，从 12 点开始）
        if self._value > 0.01:
            pen = QPen(col, thick)
            pen.setCapStyle(Qt.RoundCap)
            p.setPen(pen)
            span = int(-360 * 16 * (self._value / 100.0))
            p.drawArc(rect, 90 * 16, span)
            # 端点光点
            ang = math.radians(90 - 360 * (self._value / 100.0))
            r = rect.width() / 2
            cx, cy = rect.center().x(), rect.center().y()
            dot = QPointF(cx + r * math.cos(ang), cy - r * math.sin(ang))
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(QColor(col.red(), col.green(), col.blue(), 70)))
            p.drawEllipse(dot, thick * 0.78, thick * 0.78)
            p.setBrush(QBrush(col))
            p.drawEllipse(dot, thick * 0.34, thick * 0.34)

        # 中央文字
        p.setPen(QPen(T.color("text", dark)))
        f = _font(side * 0.235, True)
        p.setFont(f)
        fm = QFontMetrics(f)
        ny = rect.center().y() + fm.ascent() * 0.30
        self._paint_digits(p, QRectF(rect.left(), ny - fm.ascent(), rect.width(), fm.height()), fm)

        p.setFont(_font(side * 0.072))
        p.setPen(QPen(T.color("dim", dark)))
        p.drawText(QRectF(rect.left(), rect.center().y() + side * 0.13, rect.width(), side * 0.10),
                   Qt.AlignHCenter | Qt.AlignTop, self._caption)

        p.setFont(_font(side * 0.062))
        p.setPen(QPen(T.color("faint", dark)))
        p.drawText(QRectF(rect.left(), rect.center().y() + side * 0.215, rect.width(), side * 0.09),
                   Qt.AlignHCenter | Qt.AlignTop, self._sub)


class RadarChart(_Anim):
    """八轴雷达图：网格 + 数据多边形 + 轴标签 + 悬停高亮。"""

    hovered = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._axes = []          # [(short, value01, full_name)]
        self._focus = -1
        self.setMouseTracking(True)
        self.setMinimumHeight(300)

    def set_data(self, axes, animate=True):
        self._axes = list(axes or [])
        self._focus = -1
        if animate:
            self.play(820, T.ease_out_soft())
        else:
            self._prog = 1.0
            self.update()

    def _geom(self):
        n = len(self._axes)
        if n < 3:
            return None
        w, h = self.width(), self.height()
        side = min(w, h)
        if side < 120:
            return None
        cx, cy = w / 2.0, h / 2.0
        R = side / 2.0 - max(46.0, side * 0.17)
        if R < 30:
            return None
        return w, h, cx, cy, R, n

    def _pt(self, cx, cy, R, i, n, frac):
        ang = -math.pi / 2 + 2 * math.pi * i / n
        return QPointF(cx + R * frac * math.cos(ang), cy + R * frac * math.sin(ang))

    def paintEvent(self, _e):
        dark = T.is_dark()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        g = self._geom()
        if g is None:
            p.setPen(QPen(T.color("faint", dark)))
            p.setFont(_font(13))
            p.drawText(self.rect(), Qt.AlignCenter, "数据不足，暂不绘制角度雷达")
            return
        w, h, cx, cy, R, n = g

        # 网格
        for k in (1, 2, 3, 4):
            frac = k / 4.0
            poly = QPolygonF([self._pt(cx, cy, R, i, n, frac) for i in range(n)])
            pen = QPen(T.color("grid", dark), 1.0)
            pen.setStyle(Qt.SolidLine if k == 4 else Qt.DotLine)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawPolygon(poly)

        # 轴线
        p.setPen(QPen(T.color("grid", dark), 1.0, Qt.DotLine))
        for i in range(n):
            p.drawLine(QPointF(cx, cy), self._pt(cx, cy, R, i, n, 1.0))

        # 数据多边形
        vals = [max(0.0, min(1.0, float(a[1] or 0))) for a in self._axes]
        if self._prog > 0.001:
            pts = [self._pt(cx, cy, R, i, n, vals[i] * self._prog) for i in range(n)]
            poly = QPolygonF(pts)
            accent = T.color("accent", dark)
            grad = QLinearGradient(QPointF(cx, cy - R), QPointF(cx, cy + R))
            grad.setColorAt(0.0, QColor(accent.red(), accent.green(), accent.blue(), 92))
            grad.setColorAt(1.0, QColor(accent.red(), accent.green(), accent.blue(), 26))
            p.setBrush(QBrush(grad))
            pen = QPen(accent, 2.0)
            pen.setJoinStyle(Qt.RoundJoin)
            p.setPen(pen)
            p.drawPolygon(poly)

            # 顶点
            p.setPen(Qt.NoPen)
            for i, pt in enumerate(pts):
                base = T.score_color(vals[i], dark)
                if i == self._focus:
                    p.setBrush(QBrush(base))
                    p.drawEllipse(pt, 5.6, 5.6)
                    p.setBrush(QBrush(QColor(base.red(), base.green(), base.blue(), 60)))
                    p.drawEllipse(pt, 10.5, 10.5)
                else:
                    p.setBrush(QBrush(base))
                    p.drawEllipse(pt, 3.6, 3.6)

        # 轴标签
        for i, (short, val, full) in enumerate(self._axes):
            frac = max(0.0, min(1.0, float(val or 0)))
            ang = -math.pi / 2 + 2 * math.pi * i / n
            lr = R + 26
            lx = cx + lr * math.cos(ang)
            ly = cy + lr * math.sin(ang)
            col = T.score_color(frac, dark)
            hot = (i == self._focus)
            p.setFont(_font(13.5, hot))
            p.setPen(QPen(col if hot else T.color("body", dark)))
            fm = QFontMetrics(p.font())
            name = short
            tw = fm.horizontalAdvance(name)
            if math.cos(ang) > 0.25:
                p.drawText(QPointF(lx, ly - 2), name)
                p.setFont(_font(11.5))
                p.setPen(QPen(col))
                p.drawText(QPointF(lx, ly + 12), "%.0f" % (frac * 100))
            elif math.cos(ang) < -0.25:
                p.drawText(QPointF(lx - tw, ly - 2), name)
                p.setFont(_font(11.5))
                p.setPen(QPen(col))
                p.drawText(QPointF(lx - fm.horizontalAdvance("%.0f" % (frac * 100)), ly + 12),
                           "%.0f" % (frac * 100))
            else:
                if math.sin(ang) < 0:
                    p.drawText(QPointF(lx - tw / 2, ly - 8), name)
                    p.setFont(_font(11.5))
                    p.setPen(QPen(col))
                    txt = "%.0f" % (frac * 100)
                    p.drawText(QPointF(lx - fm.horizontalAdvance(txt) / 2, ly + 8), txt)
                else:
                    p.setFont(_font(11.5))
                    p.setPen(QPen(col))
                    txt = "%.0f" % (frac * 100)
                    p.drawText(QPointF(lx - fm.horizontalAdvance(txt) / 2, ly - 2), txt)
                    p.setFont(_font(13.5, hot))
                    p.setPen(QPen(col if hot else T.color("body", dark)))
                    p.drawText(QPointF(lx - tw / 2, ly + 14), name)

    def _sector(self, pos):
        g = self._geom()
        if g is None:
            return -1
        _w, _h, cx, cy, R, n = g
        dx, dy = pos.x() - cx, pos.y() - cy
        d = math.hypot(dx, dy)
        if d > R + 52 or d < 6:
            return -1
        ang = math.atan2(dy, dx) + math.pi / 2
        if ang < 0:
            ang += 2 * math.pi
        idx = int(round(ang / (2 * math.pi / n))) % n
        return idx

    def mouseMoveEvent(self, e):
        idx = self._sector(e.position())
        if idx != self._focus:
            self._focus = idx
            self.hovered.emit(idx)
            self.update()
        super().mouseMoveEvent(e)

    def leaveEvent(self, e):
        if self._focus != -1:
            self._focus = -1
            self.hovered.emit(-1)
            self.update()
        super().leaveEvent(e)


class EmotionLine(_Anim):
    """情感折线：零轴 + 面积渐变 + 悬停十字线。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._points = []     # [(x_label, value, yin)]
        self._hover = -1
        self._xlabel = "句"
        self._disp = []       # 抽稀后用于绘制的原始索引
        self._disp_key = None
        self.setMouseTracking(True)
        self.setMinimumHeight(260)

    def set_data(self, points, xlabel="句", animate=True):
        self._points = list(points or [])
        self._xlabel = xlabel or "句"
        self._hover = -1
        self._disp_key = None
        if animate:
            self.play(900, T.ease_out_soft())
        else:
            self._prog = 1.0
            self.update()

    def _display_index(self, n):
        """按控件宽度抽稀绘制点。

        一本几十万字的书按 step=1 画出来可能有十万个点，paintEvent 逐点
        lineTo 会让拖动、悬停、缩放全部卡住。折线本身是滚动平均的结果，
        相邻点差异极小，按像素密度抽稀后视觉上完全一致。
        """
        limit = max(80, int(self.width() * 2.2))
        key = (n, limit)
        if self._disp_key == key and self._disp:
            return self._disp
        if n <= limit:
            idx = list(range(n))
        else:
            gap = (n - 1) / float(limit - 1)
            idx = [int(round(k * gap)) for k in range(limit)]
            idx[-1] = n - 1
        self._disp = idx
        self._disp_key = key
        return idx

    def _rect(self):
        w, h = self.width(), self.height()
        return QRectF(46, 22, max(10, w - 74), max(10, h - 74))

    def paintEvent(self, _e):
        dark = T.is_dark()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = self._rect()
        if not self._points or r.width() < 30:
            p.setPen(QPen(T.color("faint", dark)))
            p.setFont(_font(13))
            p.drawText(self.rect(), Qt.AlignCenter, "暂无情感数据")
            return

        vals = [float(v) for v in self._points]
        n = len(vals)
        lo = min(-0.2, min(vals))
        hi = max(0.2, max(vals))
        span = max(0.2, hi - lo)

        def y_of(v):
            return r.bottom() - (v - lo) / span * r.height()

        def x_of(i):
            return r.left() + (r.width() * i / max(1, n - 1))

        # 网格
        p.setPen(QPen(T.color("grid", dark), 1, Qt.DotLine))
        for k in range(5):
            y = r.top() + r.height() * k / 4.0
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))

        # 零轴
        y0 = y_of(0.0)
        pen = QPen(T.color("faint", dark), 1.2, Qt.DashLine)
        p.setPen(pen)
        p.drawLine(QPointF(r.left(), y0), QPointF(r.right(), y0))
        p.setFont(_font(10.5))
        p.setPen(QPen(T.color("faint", dark)))
        p.drawText(QRectF(2, y0 - 9, 40, 18), Qt.AlignRight | Qt.AlignVCenter, "0")

        # 面积（按像素密度抽稀后再画，十万点也不会卡）
        idx = self._display_index(n)
        cnt = max(2, int(len(idx) * self._prog))
        drawn = idx[:cnt]
        path = QPainterPath()
        path.moveTo(QPointF(x_of(drawn[0]), y0))
        for i in drawn:
            path.lineTo(QPointF(x_of(i), y_of(vals[i])))
        path.lineTo(QPointF(x_of(drawn[-1]), y0))
        path.closeSubpath()
        grad = QLinearGradient(QPointF(0, r.top()), QPointF(0, r.bottom()))
        accent = T.color("accent", dark)
        grad.setColorAt(0.0, QColor(accent.red(), accent.green(), accent.blue(), 78))
        grad.setColorAt(0.5, QColor(accent.red(), accent.green(), accent.blue(), 16))
        grad.setColorAt(1.0, QColor(accent.red(), accent.green(), accent.blue(), 6))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(grad))
        p.drawPath(path)

        # 折线
        line = QPainterPath()
        line.moveTo(QPointF(x_of(drawn[0]), y_of(vals[drawn[0]])))
        for i in drawn[1:]:
            line.lineTo(QPointF(x_of(i), y_of(vals[i])))
        pen = QPen(accent, 2.0)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawPath(line)

        # 端点
        last = drawn[-1]
        if self._prog > 0.98:
            last = n - 1
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(accent))
        p.drawEllipse(QPointF(x_of(last), y_of(vals[last])), 3.4, 3.4)

        # 悬停
        if 0 <= self._hover < n and self._prog > 0.98:
            i = self._hover
            x = x_of(i)
            p.setPen(QPen(T.color("accent_border", dark), 1.2))
            p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
            y = y_of(vals[i])
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(accent))
            p.drawEllipse(QPointF(x, y), 5.2, 5.2)
            p.setBrush(QBrush(QColor(255, 255, 255, 235)))
            p.drawEllipse(QPointF(x, y), 2.2, 2.2)
            txt = "第 %d %s · 情感 %+.2f" % (i + 1, self._xlabel, vals[i])
            p.setFont(_font(11.5))
            fm = QFontMetrics(p.font())
            tw = fm.horizontalAdvance(txt) + 16
            tx = min(max(r.left(), x - tw / 2), r.right() - tw)
            box = QRectF(tx, r.top() - 20, tw, 20)
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(T.color("accent_soft", dark)))
            p.drawRoundedRect(box, 5, 5)
            p.setPen(QPen(T.color("accent", dark)))
            p.drawText(box, Qt.AlignCenter, txt)

        # x 轴标签
        p.setFont(_font(10.5))
        p.setPen(QPen(T.color("faint", dark)))
        for k in range(5):
            i = int((n - 1) * k / 4.0)
            x = x_of(i)
            p.drawText(QRectF(x - 30, r.bottom() + 6, 60, 16), Qt.AlignCenter, str(i + 1))

    def mouseMoveEvent(self, e):
        r = self._rect()
        if self._points and r.width() > 30:
            rel = (e.position().x() - r.left()) / max(1.0, r.width())
            i = int(round(rel * (len(self._points) - 1)))
            i = max(0, min(len(self._points) - 1, i))
            if abs(e.position().y() - r.center().y()) < r.height():
                if i != self._hover:
                    self._hover = i
                    self.update()
                return
        if self._hover != -1:
            self._hover = -1
            self.update()
        super().mouseMoveEvent(e)

    def leaveEvent(self, e):
        if self._hover != -1:
            self._hover = -1
            self.update()
        super().leaveEvent(e)


class WeightBar(_Anim):
    """八段权重彩带：每段一个角度，下方标注短名。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._items = []     # [(short, weight, value01, color)]
        self._focus = -1
        self.setMouseTracking(True)
        self.setMinimumHeight(56)
        self.setMaximumHeight(64)

    def set_data(self, items, animate=True):
        self._items = list(items or [])
        if animate:
            self.play(680, T.ease_out_soft())
        else:
            self._prog = 1.0
            self.update()

    def paintEvent(self, _e):
        dark = T.is_dark()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if not self._items:
            return
        w = self.width()
        h = self.height()
        top = 14.0
        bar_h = max(8.0, h - 34.0)
        total = sum(max(0.0, float(it[1] or 0)) for it in self._items) or 1.0
        gap = 3.0
        x = 0.0
        usable = w - gap * max(0, len(self._items) - 1)
        spans = []
        for short, weight, val, _col in self._items:
            sw = usable * max(0.0, float(weight or 0)) / total
            spans.append((x, x + sw))
            x += sw + gap

        for i, (short, weight, val, col) in enumerate(self._items):
            x0, x1 = spans[i]
            if self._prog < 0.999:
                x1 = x0 + (x1 - x0) * self._prog
            if x1 - x0 < 0.6:
                continue
            alpha = 255 if i != self._focus or self._focus < 0 else 255
            c = QColor(col)
            c.setAlpha(alpha)
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(c))
            p.drawRoundedRect(QRectF(x0, top, x1 - x0, bar_h), 4, 4)
            if x1 - x0 >= 34 and self._prog > 0.999:
                p.setFont(_font(11))
                p.setPen(QPen(T.color("dim", dark)))
                p.drawText(QRectF(x0 - 2, top + bar_h + 3, x1 - x0 + 4, 16),
                           Qt.AlignHCenter | Qt.AlignTop, short)

    def mouseMoveEvent(self, e):
        if not self._items:
            return
        w = self.width()
        total = sum(max(0.0, float(it[1] or 0)) for it in self._items) or 1.0
        usable = w - 3.0 * max(0, len(self._items) - 1)
        x = 0.0
        idx = -1
        for i, it in enumerate(self._items):
            sw = usable * max(0.0, float(it[1] or 0)) / total
            if x <= e.position().x() <= x + sw:
                idx = i
                break
            x += sw + 3.0
        if idx != self._focus:
            self._focus = idx
            self.update()
