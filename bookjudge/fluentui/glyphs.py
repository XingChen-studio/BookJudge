# -*- coding: utf-8 -*-
"""把 FluentQt 的图标字体渲染成 QIcon / QPixmap。

FluentQt 的 `Icons.Xxx` 只是图标名（形如 `ic_fluent_grid_20_regular`），
不是字形本身。控件（Button / InfoBadge）内部会用私有字体把它解析成字符，
但 `QStandardItem.setIcon()` 需要真正的 QPixmap，所以这里自己画：

1. 从 FluentQt 安装目录旁的 `FluentQtIcons.json`（若可用）读图标名 → 码位；
   读不到就用内置的兜底表（本项目用到的十几个图标）。
2. 用 `FluentQt Icons` 字体在离屏 pixmap 上绘制，按 devicePixelRatio 放大，
   保证高分屏下不糊。
"""
from __future__ import annotations

import json
import os

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap

# 兜底表：FluentQt 资源目录读不到时的最小集合（本项目实际用到的图标）。
_FALLBACK = {
    "Grid": 0xF462,
    "MapPin": 0xF4F8,
    "People": 0xF5A8,
    "Heart": 0xF479,
    "Shield": 0xF6BE,
    "Star": 0xF70F,
    "Group": 0xF465,
    "Document": 0xF378,
    "Edit": 0xF3DD,  # FluentQt: ic_fluent_edit_20_regular
    "Menu": 0xF4E1,
    "Folder": 0xF418,
    "Search": 0xF68F,
    "ChevronRight": 0xF2B0,
    "ChevronLeft": 0xF2AA,
    "ChevronDown": 0xF2AC,
    "Settings": 0xF6A9,
    "Info": 0xF4A3,
    "Save": 0xF67F,
    "Copy": 0xF32B,
    "Clock": 0xF2DD,
    "CheckMark": 0xF28F,
    "Book": 0xF8FD,
    "BookOpen": 0xE178,
    "Library": 0xE762,
    "ReadingList": 0xF652,
    "Wand": 0xEE37,
    "Glasses": 0xE6AA,
}

_ICON_FONT = "FluentQt Icons"
_cache: dict[tuple, QPixmap] = {}

# 视觉重心微调（单位：逻辑像素，正值 = 向右/向下推）。
#
# 字形在设计时按「墨迹外框」居中的，但人眼看的是「视觉重心」：横线堆叠的
# 汉堡菜单（Menu）、眼镜（Glasses）墨迹天生矮，画在方形字身里会显得偏上；
# 放大镜（Search）的把手在右下，墨迹重心偏右下；人群（People）下重上轻。
# 这些偏移都在 1px 上下，单独看没问题，但和 Grid、Heart 这些对称图标排成
# 一列时，会明显看出「有几个图标矮了半格」。
#
# 数值来自逐图标的墨迹外框实测（40px 渲染，取 alpha>30 的包围盒，减去字身
# 中心），再取反得到补偿量。
_NUDGE = {
    "Menu": (0.0, 1.0),
    "Glasses": (0.0, 1.0),
    "People": (0.0, -0.5),
    "Search": (-1.0, -1.0),
}

# 光学尺寸补偿：Document / Book 这类「窄高」图标的墨迹只有 48/64 宽，和
# 满幅的 Grid 并排时会显得细瘦。轻微放大一点点（5%）就够了，再多笔画的
# 粗细就跟别的图标不一致了。
_SCALE = {
    "Document": 1.05,
    "Book": 1.05,
}


def _catalog() -> dict:
    """尝试从 FluentQt 安装位置读完整码位表；失败返回空表。"""
    try:
        import fluentqt

        base = os.path.dirname(os.path.abspath(fluentqt.__file__))
        for rel in ("../FluentQtIcons.json", "assets/FluentQtIcons.json",
                    "_FluentQtIcons.json"):
            path = os.path.normpath(os.path.join(base, rel))
            if os.path.isfile(path):
                with open(path, "r", encoding="utf-8") as fh:
                    raw = json.load(fh)
                out = {}
                for key, code in raw.items():
                    short = str(key)
                    for prefix in ("ic_fluent_",):
                        if short.startswith(prefix):
                            short = short[len(prefix):]
                    for suffix in ("_20_regular", "_16_regular", "_24_regular"):
                        if short.endswith(suffix):
                            short = short[: -len(suffix)]
                    out[short] = int(code)
                return out
    except Exception:
        pass
    return {}


_CATALOG = None


def codepoint(name):
    """图标名（如 "Grid"）→ 码位；找不到返回 None。"""
    global _CATALOG
    if _CATALOG is None:
        _CATALOG = _catalog()
    if name in _CATALOG:
        return _CATALOG[name]
    return _FALLBACK.get(name)


def glyph_icon(name, size=20, color="#5A6472"):
    """把一个图标名渲染成 QIcon（按当前 DPR 抗锯齿绘制）。"""
    return QIcon(glyph_pixmap(name, size, color))


def glyph_pixmap(name, size=20, color="#5A6472"):
    """渲染图标位图；同参数命中缓存，避免每次滚动都重画。"""
    code = codepoint(name)
    key = (name, size, color)
    if key in _cache:
        return _cache[key]
    pm = QPixmap(int(size * 2), int(size * 2))
    pm.fill(Qt.transparent)
    if code:
        dx, dy = _NUDGE.get(name, (0.0, 0.0))
        scale = _SCALE.get(name, 1.0)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.TextAntialiasing, True)
        font = QFont(_ICON_FONT)
        # 光学尺寸补偿直接作用在字号上（不是画布变换）：字形是按字号栅格化
        # 的，放大画布只会得到一张更大的模糊图。
        font.setPixelSize(int(round(size * 2 * scale)))
        font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        p.setFont(font)
        p.setPen(QColor(color))
        box = QRectF(0, 0, size * 2, size * 2)
        box.translate(dx * 2.0, dy * 2.0)
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, chr(code))
        p.end()
    pm.setDevicePixelRatio(2.0)
    _cache[key] = pm
    return pm


def clear_cache():
    """主题切换后图标颜色要变，清掉旧缓存。"""
    _cache.clear()
