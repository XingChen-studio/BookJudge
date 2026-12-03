# -*- coding: utf-8 -*-
"""FluentQt 版图形界面子包。

对外暴露与 bookjudge.qtui 相同的接口（JudgeWindow / main_gui），
供 bookjudge.ui 在优先加载 FluentQt 界面时导入。
"""
from __future__ import annotations

from .window import JudgeWindow, main_gui

__all__ = ["JudgeWindow", "main_gui"]
