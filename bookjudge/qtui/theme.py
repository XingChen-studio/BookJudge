# -*- coding: utf-8 -*-
"""Qt 界面的配色 / 字号 / 等级映射。

只做两件事：
1. 提供浅色与深色两套调色板（与 QFluentWidgets 的主题开关联动）；
2. 提供等级（优秀/良好/一般/偏弱/薄弱）到颜色的映射，供图表与标签统一取色。
"""
from __future__ import annotations

from PySide6.QtGui import QColor

# 主题强调色（可在 setThemeColor 中使用）
ACCENT = "#2E6BF0"
ACCENT_DARK = "#6E9BFF"

_LIGHT = {
    "bg": "#F1F3F7",
    "bg2": "#E8EDF5",
    "card": "#FFFFFF",
    "card_alt": "#F7F9FC",
    "border": "#E1E7F0",
    "hairline": "#EDF0F6",
    "text": "#141B26",
    "body": "#48546A",
    "dim": "#76839A",
    "faint": "#A2ABBA",
    "track": "#EAEFF6",
    "accent": ACCENT,
    "accent_soft": "#E8F0FE",
    "accent_border": "#C2D5FB",
    "ok": "#12A150",
    "warn": "#DE8B00",
    "bad": "#E2493F",
    "grid": "#E6EBF3",
}

_DARK = {
    "bg": "#0E131A",
    "bg2": "#141B24",
    "card": "#171E28",
    "card_alt": "#1C2431",
    "border": "#2A3444",
    "hairline": "#232C39",
    "text": "#E9EEF6",
    "body": "#B4C0D0",
    "dim": "#8B98AA",
    "faint": "#6C7889",
    "track": "#242E3C",
    "accent": ACCENT_DARK,
    "accent_soft": "#1B2840",
    "accent_border": "#32456B",
    "ok": "#3FBF77",
    "warn": "#E0A63A",
    "bad": "#F2645A",
    "grid": "#26303E",
}

LEVEL_COLORS = {
    "优秀": "#16A34A",
    "良好": "#2563EB",
    "一般": "#D97706",
    "偏弱": "#EA580C",
    "薄弱": "#DC2626",
}


def palette(dark):
    """返回调色板字典。"""
    return dict(_DARK if dark else _LIGHT)


def color(key, dark=None):
    """按 key 取当前主题颜色（返回 QColor）。"""
    from qfluentwidgets import isDarkTheme
    d = isDarkTheme() if dark is None else dark
    hexv = (_DARK if d else _LIGHT).get(key, "#FF00FF")
    return QColor(hexv)


def hex_of(key, dark=None):
    from qfluentwidgets import isDarkTheme
    d = isDarkTheme() if dark is None else dark
    return (_DARK if d else _LIGHT).get(key, "#FF00FF")


def level_color(level, dark=None):
    """等级文字 → 颜色。"""
    from qfluentwidgets import isDarkTheme
    d = isDarkTheme() if dark is None else dark
    base = LEVEL_COLORS.get(level or "", None)
    if base is None:
        return color("dim", d)
    return QColor(_adjust(base, d))


def _adjust(hexv, dark):
    """深色主题下把纯色提亮一点，保证在深底上可读。"""
    c = QColor(hexv)
    if not dark:
        return c.name()
    h, s, l, a = c.getHslF()
    from colorsys import hls_to_rgb
    r, g, b = hls_to_rgb(h, min(0.72, l + 0.16), min(1.0, s * 0.92))
    return QColor.fromRgbF(r, g, b).name()


def score_color(ratio, dark=None):
    """0~1 的得分 → 颜色（与等级色一致的五档）。"""
    if ratio is None:
        return color("faint", dark)
    if ratio >= 0.85:
        return level_color("优秀", dark)
    if ratio >= 0.70:
        return level_color("良好", dark)
    if ratio >= 0.55:
        return level_color("一般", dark)
    if ratio >= 0.40:
        return level_color("偏弱", dark)
    return level_color("薄弱", dark)


def mix(hex_a, hex_b, t):
    """两色线性混合，返回 QColor。"""
    a, b = QColor(hex_a), QColor(hex_b)
    t = max(0.0, min(1.0, t))
    return QColor.fromRgbF(
        a.redF() + (b.redF() - a.redF()) * t,
        a.greenF() + (b.greenF() - a.greenF()) * t,
        a.blueF() + (b.blueF() - a.blueF()) * t,
        a.alphaF() + (b.alphaF() - a.alphaF()) * t,
    )
