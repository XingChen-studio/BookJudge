# -*- coding: utf-8 -*-
"""图形界面子包。

v3.3 起默认使用 FluentQt（fluentqt）+ PySide6 的新界面（bookjudge.fluentui）；
当 fluentqt / PySide6 缺失时，自动回退到 PyQt-Fluent-Widgets 界面（bookjudge.qtui），
再回退到内置 tkinter 界面（.app），保证在任何环境里「双击就能打开」。
也可用 --tkinter 参数强制走旧界面。
"""
from __future__ import annotations

FLUENTUI_ERROR = None
QTUI_ERROR = None


def fluentui_available():
    """尝试导入 FluentQt 界面，返回是否可用（失败原因记在 FLUENTUI_ERROR）。"""
    global FLUENTUI_ERROR
    try:
        from .. import fluentui  # noqa: F401
        FLUENTUI_ERROR = None
        return True
    except Exception as exc:  # pragma: no cover - 取决于运行环境
        FLUENTUI_ERROR = "%s: %s" % (type(exc).__name__, exc)
        return False


def qtui_available():
    """尝试导入 Qt 界面，返回是否可用（失败原因记在 QTUI_ERROR）。"""
    global QTUI_ERROR
    try:
        from .. import qtui  # noqa: F401
        QTUI_ERROR = None
        return True
    except Exception as exc:  # pragma: no cover - 取决于运行环境
        QTUI_ERROR = "%s: %s" % (type(exc).__name__, exc)
        return False


def main_gui(initial_file=None, selftest=False, tkinter=False):
    """启动图形界面。selftest=True 时构建并渲染后立即退出，返回分析结果。"""
    if not tkinter and fluentui_available():
        from ..fluentui import main_gui as fluent_main
        return fluent_main(initial_file, selftest)
    if not tkinter and qtui_available():
        from ..qtui import main_gui as qt_main
        return qt_main(initial_file, selftest)
    from .app import main_gui as tk_main
    return tk_main(initial_file, selftest)


__all__ = ["main_gui", "fluentui_available", "qtui_available",
           "FLUENTUI_ERROR", "QTUI_ERROR"]
