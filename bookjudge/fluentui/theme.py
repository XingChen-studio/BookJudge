# -*- coding: utf-8 -*-
"""FluentQt 界面的配色 / 字号 / 等级映射。

与旧的 qtui/theme.py 保持同名接口（color / hex_of / level_color / score_color /
mix / palette / LEVEL_COLORS），但把「是否深色」的判断从 qfluentwidgets 换成
FluentQt 的实时主题查询，并额外暴露一个主题变化信号，供自绘控件在浅/深切换时重绘。
"""
from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QColor

from .springs import curve, reduced_motion


def ease_out():
    return curve(velocity=3.0)


def ease_in():
    return curve("in", velocity=3.0)


def ease_out_soft():
    return curve(velocity=1.8, rate=4.5)


def ease_back(overshoot=1.2):
    return curve(velocity=3.0, bounce=0.11 * overshoot)


# 主题强调色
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

# ---------------------------------------------------------------------------
# 圆角与阴影令牌
#
# 同心圆角：外层半径 = 内层半径 + 内外之间的内边距。这样两层弧线的圆心落在
# 同一点上，视觉上才是「套在一起」而不是「随便各圆各的」。所有需要嵌套的
# 圆角都从这里取，别再散落魔法数字。
# ---------------------------------------------------------------------------
RADIUS_PANEL = 20.0   # 内容面板（NavigationView 的 contentSurface）
RADIUS_CARD = 20.0    # 卡片外框
RADIUS_ROW = 8.0      # 卡片内的行高亮（= RADIUS_CARD - CARD_PADDING）
RADIUS_CHIP = 999.0   # 胶囊（按高度取半）

CARD_PADDING = 12     # 卡片内边距（与 RADIUS_CARD 一起决定内层圆角）
SHADOW_PAD = 13       # 卡片四周为柔和阴影预留的空白（要 ≥ 阴影扩散半径）


def concentric(outer, inset):
    """由外层半径和内边距推出内层半径（圆心对齐）。"""
    r = float(outer) - float(inset)
    return max(2.0, r)


CARD_INNER_RADIUS = concentric(RADIUS_CARD, CARD_PADDING)   # = 8.0

# ---------------------------------------------------------------------------
# 间距基准（4px 网格）
#
# 界面里原来散落着 2/5/6/7/10/14/22/26/28 这些数字，每个控件自己挑一个，
# 结果就是「看着都差一点点」——标题比卡片右缩 9px、卡片宽度三种、按钮比
# 输入框矮 4px。这里定一条 4px 基准网格，所有间距只能从下面取：
#
#   SPACE_1 = 4   行内相邻（图标与文字、标签与数值）
#   SPACE_2 = 8   同一张卡片内的行间距
#   SPACE_3 = 12  卡片与卡片之间、标题区与内容区之间
#   SPACE_4 = 16  分区之间（大标题与它下面的一组卡片）
#   SPACE_5 = 24  页面左右留白（内容左边界）
#
# 页面留白单独给一套，因为它决定「标题、卡片、正文左边缘是否对齐」这条
# 最重要的竖线：三者都从 PAGE_PAD_L 起算，右边缘都收到 PAGE_PAD_R 减去
# 滚动条槽位，宽度就自然一致了。
# ---------------------------------------------------------------------------
SPACE_1 = 4
SPACE_2 = 8
SPACE_3 = 12
SPACE_4 = 16
SPACE_5 = 24

PAGE_PAD_L = 28        # 页面内容左边界（标题 / 卡片 / 正文共用这条线）
PAGE_PAD_R = 18        # 右侧留白（再让出 SCROLL_GUTTER 后与左侧视觉平衡）
PAGE_PAD_T = 20
PAGE_PAD_B = 14

SCROLL_GUTTER = 10     # 竖向滚动条的固定槽位：始终占位，不用时画成透明
CARD_GAP = SPACE_3     # 卡片纵向间距
ROW_GAP = SPACE_2      # 卡片内行距
HEAD_GAP = SPACE_1     # 标题与副标题
NAV_ROW_H = 40         # 侧栏每行高度（与折叠态 40x40 图标按钮同高）


def shadow_layers(dark=None):
    """多层柔和阴影的 (外扩, 透明度) 序列，从外到内。

    用多层极低透明度的黑色同心圆角矩形叠出「环境光 + 接触阴影」，
    取代 1px 实线描边：卡片在浅色、深色、以及将来换任何背景色时
    都靠自身明度差浮起来，不会出现一条突兀的硬边。
    """
    d = _dark() if dark is None else dark
    if d:
        return ((0.0, 34), (2.0, 26), (5.0, 16), (9.0, 8))
    return ((0.0, 16), (2.0, 12), (5.0, 8), (9.0, 4))


def shadow_color(dark=None):
    d = _dark() if dark is None else dark
    return QColor(0, 0, 0) if d else QColor(23, 38, 66)


class _ThemeBus(QObject):
    """轻量主题变化广播：自绘控件连接它的 changed 信号，切主题后重绘。"""

    changed = Signal()


theme_bus = _ThemeBus()


def _dark():
    """实时查询 FluentQt 当前是否为深色主题（失败时回退浅色）。"""
    try:
        import fluentqt
        return bool(fluentqt.theme_uses_dark_appearance(fluentqt.current_theme()))
    except Exception:
        return False


def is_dark():
    return _dark()


def notify_theme_changed():
    """主题切换后由 shell 调用，通知所有自绘控件重绘。"""
    theme_bus.changed.emit()


def palette(dark=None):
    """返回调色板字典。"""
    d = _dark() if dark is None else dark
    return dict(_DARK if d else _LIGHT)


def color(key, dark=None):
    """按 key 取当前主题颜色（返回 QColor）。"""
    d = _dark() if dark is None else dark
    hexv = (_DARK if d else _LIGHT).get(key, "#FF00FF")
    return QColor(hexv)


def hex_of(key, dark=None):
    d = _dark() if dark is None else dark
    return (_DARK if d else _LIGHT).get(key, "#FF00FF")


def level_color(level, dark=None):
    """等级文字 → 颜色。"""
    d = _dark() if dark is None else dark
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
