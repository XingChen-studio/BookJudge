# -*- coding: utf-8 -*-
"""应用标识：自绘的圆角渐变图标 + 书本字形。

FluentQt 自带的 `Icons.Book` 只是字形，没有底板；启动画面（SplashScreen）
和标题栏都需要一枚「应用图标」，所以这里用 QPainter 画：
渐变圆角方块 + 左上高光 + 白色书本字形，风格对齐 Fluent-Qt Gallery 的启动图标。
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QFont, QIcon, QLinearGradient,
                           QPainter, QPixmap)

from . import glyphs

# 品牌渐变：顶部偏亮的蓝 → 底部深蓝（与 theme.ACCENT 同一色系）。
_TOP = "#5B8DF8"
_BOTTOM = "#1D49C6"

_cache = {}


def app_pixmap(size=112):
    """渲染应用图标（透明底，圆角方块），同尺寸命中缓存。"""
    size = max(16, int(size))
    if size in _cache:
        return _cache[size]
    # 2x 超采样：20px 的小图标（标题栏）按 40px 画再标 2.0 的 DPR，
    # 缩到 20px 显示时边缘才不会糊。
    ss = size * 2
    pm = QPixmap(ss, ss)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.TextAntialiasing, True)

    body = QRectF(0.5, 0.5, ss - 1.0, ss - 1.0)
    radius = ss * 0.235
    grad = QLinearGradient(0.0, 0.0, 0.0, float(ss))
    grad.setColorAt(0.0, QColor(_TOP))
    grad.setColorAt(1.0, QColor(_BOTTOM))
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(grad))
    p.drawRoundedRect(body, radius, radius)

    # 左上高光，让平板色有轻微体积感。
    gloss = QRectF(ss * 0.06, ss * 0.05, ss * 0.88, ss * 0.44)
    p.setBrush(QBrush(QColor(255, 255, 255, 26)))
    p.drawRoundedRect(gloss, radius * 0.72, radius * 0.72)

    code = glyphs.codepoint("BookOpen") or glyphs.codepoint("Book") or 0xE178
    font = QFont("FluentQt Icons")
    font.setPixelSize(int(round(ss * 0.52)))
    font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    p.setFont(font)
    p.setPen(QColor("#FFFFFF"))
    p.drawText(QRectF(0, 0, ss, ss), Qt.AlignmentFlag.AlignCenter, chr(code))
    p.end()

    pm.setDevicePixelRatio(2.0)
    _cache[size] = pm
    return pm


def app_icon(size=112):
    """应用图标 → QIcon（启动画面、窗口图标共用）。"""
    ic = QIcon()
    for s in (16, 20, 24, 32, 48, 64, 112, 256):
        ic.addPixmap(app_pixmap(s))
    return ic
