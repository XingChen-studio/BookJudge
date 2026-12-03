# -*- coding: utf-8 -*-
"""界面配色主题、字体选择与 Canvas 绘图辅助函数。"""
from __future__ import annotations

import sys

from ..constants import clamp

# 五、图形界面（现代桌面风格 · 浅色 / 深色双主题）
# ----------------------------------------------------------------------------

def _pick_font():
    """挑一个好看的中文字体。"""
    try:
        import tkinter.font as tkfont
        fams = set(tkfont.families())
    except Exception:
        fams = set()
    for name in ("Microsoft YaHei UI", "Microsoft YaHei", "微软雅黑",
                 "PingFang SC", "Source Han Sans SC", "Noto Sans CJK SC",
                 "Segoe UI", "SimHei"):
        if name in fams:
            return name
    return "TkDefaultFont"


def _pick_mono():
    """挑一个等宽字体（报告原文用）。"""
    try:
        import tkinter.font as tkfont
        fams = set(tkfont.families())
    except Exception:
        fams = set()
    for name in ("Cascadia Mono", "Consolas", "JetBrains Mono",
                 "Sarasa Mono SC", "DejaVu Sans Mono", "Courier New"):
        if name in fams:
            return name
    return "Courier"


# 配色方案：界面所有颜色都从这里取，切换主题只需换一份字典
THEMES = {
    "浅色": {
        "dark": False,
        "bg": "#EFF1F5", "surface": "#FFFFFF", "surface_alt": "#F6F8FB",
        "border": "#E4E8EF", "hairline": "#EDF0F5", "soft_line": "#F1F4F8",
        "track": "#EEF1F6", "sel": "#EBF1FE",
        "text": "#17202B", "body": "#4C5666", "dim": "#7E8899",
        "dim2": "#939CAB", "faint": "#A6AEBB",
        "accent": "#3660F4", "accent_hover": "#5C83FA", "accent_press": "#2D4FC9",
        "accent_soft": "#EBF1FE", "accent_border": "#C3D6FC", "accent_text": "#2E5EDB",
        "on_accent": "#FFFFFF", "segment": "#F1F4F9", "segment_on": "#FFFFFF",
        "scroll": "#D6DCE5", "scroll_track": "#F1F4F8", "dot": "#D9DFE8",
        "ok": "#12A150", "mid": "#3B6FF5", "warn": "#DE8B00", "bad": "#E2493F",
        "warm": "#E2493F", "cool": "#3660F4",
        "grade": {"S": "#0B8F46", "A": "#12A150", "B": "#3660F4",
                  "C": "#DE8B00", "D": "#E06A15", "E": "#E2493F"},
    },
    "深色": {
        "dark": True,
        "bg": "#0F141B", "surface": "#171E27", "surface_alt": "#1E2733",
        "border": "#28323F", "hairline": "#222B37", "soft_line": "#1F2833",
        "track": "#242E3B", "sel": "#1E2B45",
        "text": "#E9EEF5", "body": "#B7C2D0", "dim": "#8C99AA",
        "dim2": "#7C8A9C", "faint": "#6B7789",
        "accent": "#5C83FA", "accent_hover": "#7A9BFF", "accent_press": "#4770E8",
        "accent_soft": "#1D2A44", "accent_border": "#33456B", "accent_text": "#8FAEFF",
        "on_accent": "#FFFFFF", "segment": "#101720", "segment_on": "#26303D",
        "scroll": "#3A4657", "scroll_track": "#1B232E", "dot": "#333E4C",
        "ok": "#3FBF77", "mid": "#6E93FF", "warn": "#E0A63A", "bad": "#F2645A",
        "warm": "#F2645A", "cool": "#6E93FF",
        "grade": {"S": "#3FBF77", "A": "#3FBF77", "B": "#6E93FF",
                  "C": "#E0A63A", "D": "#EE8A3C", "E": "#F2645A"},
    },
}


def _enable_hidpi():
    """Windows 下开启 DPI 感知，让高分屏上的文字不再发虚（失败则忽略）。"""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def _mix(c1, c2, t):
    """两个 #rrggbb 颜色按比例 t 混合（t 为 c2 的占比）。"""
    t = max(0.0, min(1.0, t))
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


def _round_rect(canvas, x1, y1, x2, y2, r, **kw):
    """在 Canvas 上画圆角矩形（用平滑多边形近似）。"""
    if x2 - x1 < 2 or y2 - y1 < 2:
        return None
    r = max(0.0, min(r, (x2 - x1) / 2.0, (y2 - y1) / 2.0))
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
           x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
           x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return canvas.create_polygon(pts, smooth=True, **kw)


def _level_key(ratio):
    """按得分率给出颜色档位。"""
    if ratio >= 0.85:
        return "ok"
    if ratio >= 0.70:
        return "mid"
    if ratio >= 0.50:
        return "warn"
    return "bad"


def _tone(theme, lvl):
    """按档位返回 (主色, 浅底, 描边, 文字色)。"""
    c = theme[lvl]
    if theme["dark"]:
        return (c, _mix(theme["surface"], c, 0.20),
                _mix(theme["surface"], c, 0.40), c)
    return (c, _mix(theme["surface"], c, 0.13),
            _mix(theme["surface"], c, 0.34), _mix(c, "#000000", 0.24))


