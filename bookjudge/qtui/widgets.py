# -*- coding: utf-8 -*-
"""Qt 界面基础控件：页面、卡片、指标行、等级徽章、滚动容器。

所有绘制都读取主题色，因此切换浅色/深色后自动重绘。
"""
from __future__ import annotations

from PySide6.QtCore import (QEasingCurve, QRectF, Qt, QVariantAnimation, Signal)
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QScrollArea, QSizePolicy,
                               QVBoxLayout, QWidget)

from qfluentwidgets import isDarkTheme, qconfig

from . import theme as T


def font(px_size, bold=False, family="Microsoft YaHei UI"):
    f = QFont(family)
    f.setPixelSize(max(9, int(px_size)))
    f.setBold(bold)
    return f


class Themed(object):
    """主题变化时重新取色的混入。"""

    def track_theme(self):
        qconfig.themeChanged.connect(self._theme_changed)

    def _theme_changed(self, *_):
        self.update()


class Page(QWidget, Themed):
    """整页容器：自己画背景，避免 Fluent 默认底色在切换主题后残留。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_StyledBackground, False)
        self.track_theme()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), T.color("bg"))


class ChartScroll(QScrollArea, Themed):
    """透明滚动区：内容画在页面底色上，滚动条跟随主题。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.viewport().setAutoFillBackground(False)
        self.setStyleSheet("QScrollArea{background:transparent;border:none;}")
        self.inner = QWidget()
        self.inner.setAutoFillBackground(False)
        self.inner.setStyleSheet("background:transparent;")
        self.col = QVBoxLayout(self.inner)
        self.col.setContentsMargins(0, 0, 10, 12)
        self.col.setSpacing(12)
        self.setWidget(self.inner)
        self.track_theme()
        self._style_scrollbar()

    def _theme_changed(self, *_):
        self._style_scrollbar()
        self.update()

    def _style_scrollbar(self):
        dark = isDarkTheme()
        handle = T.hex_of("border", dark)
        track = "transparent"
        self.verticalScrollBar().setStyleSheet(
            "QScrollBar:vertical{background:%s;width:10px;margin:2px 0 2px 0;}"
            "QScrollBar::handle:vertical{background:%s;border-radius:5px;min-height:30px;}"
            "QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0px;}"
            "QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical{background:transparent;}"
            % (track, handle))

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


class Card(QFrame, Themed):
    """圆角卡片：可选标题、副标题与右侧插槽。"""

    def __init__(self, title=None, subtitle=None, parent=None, padding=18, radius=12):
        super().__init__(parent)
        self._radius = radius
        self._padding = padding
        self.setAttribute(Qt.WA_StyledBackground, False)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(padding, padding - 2, padding, padding)
        outer.setSpacing(10)
        self.head = QHBoxLayout()
        self.head.setSpacing(8)
        self.title_label = None
        self.sub_label = None
        if title:
            box = QVBoxLayout()
            box.setSpacing(3)
            self.title_label = QLabel(title)
            self.title_label.setFont(font(15.5, True))
            box.addWidget(self.title_label)
            if subtitle:
                self.sub_label = QLabel(subtitle)
                self.sub_label.setFont(font(12))
                self.sub_label.setWordWrap(True)
                box.addWidget(self.sub_label)
            self.head.addLayout(box, 1)
            outer.addLayout(self.head)
        self.body = QVBoxLayout()
        self.body.setSpacing(9)
        outer.addLayout(self.body)
        self.track_theme()
        self._restyle()

    def _theme_changed(self, *_):
        self._restyle()
        self.update()

    def _restyle(self):
        dark = isDarkTheme()
        self.title_label and self.title_label.setStyleSheet(
            "color:%s;background:transparent;" % T.hex_of("text", dark))
        self.sub_label and self.sub_label.setStyleSheet(
            "color:%s;background:transparent;" % T.hex_of("dim", dark))

    def add(self, w):
        self.body.addWidget(w)
        return w

    def add_layout(self, lay):
        self.body.addLayout(lay)

    def paintEvent(self, _e):
        dark = isDarkTheme()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setBrush(QBrush(T.color("card", dark)))
        p.setPen(QPen(T.color("border", dark), 1))
        p.drawRoundedRect(r, self._radius, self._radius)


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
        dark = isDarkTheme()
        base = T.level_color(self._level or self._guess(), dark)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        fill = QColor(base.red(), base.green(), base.blue(), 26 if not dark else 34)
        p.setBrush(QBrush(fill))
        pen = QPen(QColor(base.red(), base.green(), base.blue(), 120), 1)
        p.setPen(pen)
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
        dark = isDarkTheme()
        base = T.color(self._tone, dark)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setBrush(QBrush(QColor(base.red(), base.green(), base.blue(), 30 if not dark else 44)))
        p.setPen(QPen(QColor(base.red(), base.green(), base.blue(), 110), 1))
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
        dark = isDarkTheme()
        base = T.color("accent", dark)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        for rect, text, f, rel in self._boxes:
            alpha = int(18 + 42 * rel) if not dark else int(24 + 56 * rel)
            pen_a = int(70 + 90 * rel) if not dark else int(80 + 100 * rel)
            p.setBrush(QBrush(QColor(base.red(), base.green(), base.blue(), alpha)))
            p.setPen(QPen(QColor(base.red(), base.green(), base.blue(), pen_a), 1))
            p.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5),
                              rect.height() / 2.0, rect.height() / 2.0)
            p.setPen(QPen(base))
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
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.valueChanged.connect(self._on_anim)
        qconfig.themeChanged.connect(lambda *_: self.update())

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
        dark = isDarkTheme()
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


class MetricRow(QFrame, Themed):
    """一个可解释指标：名称 / 数值 / 得分条 / 分数 / 等级，可点击看口径。"""

    clicked = Signal(dict)

    def __init__(self, item, sub="", wrap=760, animate=True, parent=None):
        super().__init__(parent)
        self.item = item or {}
        self.setAttribute(Qt.WA_StyledBackground, False)
        self.setCursor(Qt.PointingHandCursor)
        self._hover = False
        self._stripe = False
        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 6, 10, 6)
        outer.setSpacing(2)

        row = QHBoxLayout()
        row.setSpacing(10)
        self.lbl_name = QLabel(str(self.item.get("name") or "—"))
        self.lbl_name.setFont(font(13))
        self.lbl_name.setMinimumWidth(158)
        row.addWidget(self.lbl_name)

        self.lbl_val = QLabel(str(self.item.get("value_text") or "—"))
        self.lbl_val.setFont(font(13, True))
        self.lbl_val.setMinimumWidth(96)
        row.addWidget(self.lbl_val)
        row.addStretch(1)

        self.bar = MiniBar(height=5)
        self.bar.setFixedWidth(120)
        row.addWidget(self.bar)

        sc = self.item.get("score")
        self.lbl_score = QLabel("—" if sc is None else "%.0f" % (float(sc) * 100))
        self.lbl_score.setFont(font(13, True))
        self.lbl_score.setFixedWidth(38)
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
        self.track_theme()
        self._restyle()

    def _theme_changed(self, *_):
        self._restyle()
        self.update()

    def _restyle(self):
        dark = isDarkTheme()
        sc = self.item.get("score")
        self.lbl_name.setStyleSheet("color:%s;background:transparent;" % T.hex_of("body", dark))
        self.lbl_val.setStyleSheet("color:%s;background:transparent;" % T.hex_of("text", dark))
        col = T.hex_of("faint", dark) if sc is None else T.score_color(sc, dark).name()
        self.lbl_score.setStyleSheet("color:%s;background:transparent;" % col)
        if self.lbl_sub is not None:
            self.lbl_sub.setStyleSheet("color:%s;background:transparent;" % T.hex_of("faint", dark))

    def enterEvent(self, e):
        self._hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self.update()
        super().leaveEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.clicked.emit(self.item)
        super().mouseReleaseEvent(e)

    def paintEvent(self, _e):
        if not self._hover:
            return
        dark = isDarkTheme()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = QColor(T.hex_of("accent", dark))
        c.setAlpha(20 if not dark else 30)
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(c))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0, 0.5, 0, -0.5), 8, 8)


class StatTile(QWidget, Themed):
    """小统计块：小标题 + 大数值 + 可选的补充说明。"""

    def __init__(self, label="", value="—", note="", parent=None):
        super().__init__(parent)
        self._label = label
        self._value = value
        self._note = note
        self.setMinimumHeight(58)
        self.track_theme()

    def set_value(self, value, note=None):
        self._value = value
        if note is not None:
            self._note = note
        self.update()

    def paintEvent(self, _e):
        dark = isDarkTheme()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setFont(font(11.5))
        p.setPen(QPen(T.color("dim", dark)))
        p.drawText(QRectF(0, 2, self.width(), 16), Qt.AlignLeft | Qt.AlignVCenter, self._label)
        p.setFont(font(20, True))
        p.setPen(QPen(T.color("text", dark)))
        p.drawText(QRectF(0, 20, self.width(), 26), Qt.AlignLeft | Qt.AlignVCenter, str(self._value))
        if self._note:
            p.setFont(font(11))
            p.setPen(QPen(T.color("faint", dark)))
            p.drawText(QRectF(0, 44, self.width(), 16), Qt.AlignLeft | Qt.AlignVCenter, self._note)


class BulletList(QWidget, Themed):
    """带彩色圆点的条目列表（亮点 / 问题 / 建议）。"""

    def __init__(self, items=None, tone="ok", parent=None):
        super().__init__(parent)
        self._items = list(items or [])
        self._tone = tone
        self._labels = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(7)
        for text in self._items:
            line = QHBoxLayout()
            line.setSpacing(8)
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
        dark = isDarkTheme()
        col = T.hex_of(self._tone, dark) if self._tone in ("ok", "warn", "bad", "accent") else T.hex_of("dim", dark)
        for dot, lbl in self._labels:
            dot.setStyleSheet("color:%s;background:transparent;" % col)
            lbl.setStyleSheet("color:%s;background:transparent;" % T.hex_of("body", dark))


class Divider(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(1)
        qconfig.themeChanged.connect(lambda *_: self.update())
        self.setStyleSheet("background:%s;" % T.hex_of("hairline"))

    def paintEvent(self, e):
        super().paintEvent(e)


class SectionTitle(QWidget, Themed):
    """小节标题：主标题 + 说明，左侧一条强调色竖线。"""

    def __init__(self, title, note="", parent=None):
        super().__init__(parent)
        self._title = title
        self._note = note
        self.setMinimumHeight(44 if note else 26)
        self.track_theme()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)

    def paintEvent(self, _e):
        dark = isDarkTheme()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        accent = T.color("accent", dark)
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(accent))
        p.drawRoundedRect(QRectF(0, 3, 3, 15), 1.5, 1.5)
        p.setFont(font(15, True))
        p.setPen(QPen(T.color("text", dark)))
        p.drawText(QRectF(12, 2, self.width() - 12, 20), Qt.AlignLeft | Qt.AlignVCenter, self._title)
        if self._note:
            p.setFont(font(11.5))
            p.setPen(QPen(T.color("dim", dark)))
            p.drawText(QRectF(12, 22, self.width() - 12, 18),
                       Qt.AlignLeft | Qt.AlignVCenter | Qt.TextWordWrap, self._note)
