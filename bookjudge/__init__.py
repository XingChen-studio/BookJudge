# -*- coding: utf-8 -*-
"""书评官 BookJudge —— TXT 文本作品质量分析器（多文件版）。

模块划分：
  constants  基础常量 / 词表 / 工具函数
  glm_client 智谱 GLM 在线分析（zai-sdk 或 urllib 回退）
  fileio     文件读取与编码识别
  scoring    五维评分
  emotion    情感曲线 / 阴阳句 / 精彩度
  content    章节 / 人物 / 摘要
  analyzer   核心分析编排
  report     Markdown 报告
  ui         图形界面（theme / widgets / app）
  cli        命令行与自检入口
"""
from .constants import APP_TITLE, VERSION
from .analyzer import analyze_text
from .fileio import read_text_file
from .report import build_report
from .glm_client import glm_display_name, set_glm_model, glm_mode
from .ui import main_gui
from .cli import main

__version__ = VERSION
__all__ = ["APP_TITLE", "VERSION", "analyze_text", "read_text_file",
           "build_report", "glm_display_name", "set_glm_model",
           "glm_mode", "main_gui", "main"]
