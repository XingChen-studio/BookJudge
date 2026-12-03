# -*- coding: utf-8 -*-
"""书评官 BookJudge —— 启动入口（兼容旧文件名）。

实际代码已拆分为同目录的 bookjudge/ 包；本文件只负责转调，
保证「双击」「python 书籍质量分析器.py --cli 文件.txt」等旧用法不变。

命令行：
    python 书籍质量分析器.py                 启动图形界面
    python 书籍质量分析器.py --cli 小说.txt  输出文字报告
    python 书籍质量分析器.py --selftest     界面自检
"""
import sys

from bookjudge import (APP_TITLE, VERSION, analyze_text, build_report,
                       glm_display_name, glm_mode, main, main_gui,
                       read_text_file, set_glm_model)

if __name__ == "__main__":
    sys.exit(main(sys.argv))
