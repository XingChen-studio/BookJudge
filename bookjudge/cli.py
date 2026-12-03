# -*- coding: utf-8 -*-
"""命令行入口：python -m bookjudge [--cli 文件 | --selftest]。"""
from __future__ import annotations

import sys

from . import analyzer, constants as C, fileio, glm_client, report
from .constants import VERSION
from .emotion import EMO_STEP_DEFAULT, EMO_WINDOW_DEFAULT, emotion_curve
from .ui import main_gui

def run_cli(path):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    if path and path != "--selftest":
        text, enc = fileio.read_text_file(path)
        res = analyzer.analyze_text(text, path, enc)
    else:
        res = analyzer.analyze_text(C.SELFTEST_TEXT, "", "内置")
    print(res["report"])
    return 0


def run_selftest():
    """以隐藏窗口构建完整界面、跑一次分析并渲染，验证界面无异常。"""
    res = main_gui(selftest=True)
    assert res is not None and res["total"] > 0
    assert "综合结论" in res["report"]
    assert "emotion" in res and res["emotion"]["sent_count"] >= 2
    cur = emotion_curve(res["emotion"], EMO_WINDOW_DEFAULT, EMO_STEP_DEFAULT)
    assert cur, "情感曲线应至少有一个区间"
    # v1.8：六维文学鉴赏维度（离线 / 在线通用），不改变五维总分与等级
    assert "aspects" in res and len(res["aspects"]) == 6, "应给出 6 个鉴赏维度"
    assert all(0 <= a["score"] <= 100 and a.get("level") and a.get("note")
               for a in res["aspects"]), "鉴赏维度字段应完整"
    assert "文学鉴赏维度" in res["report"], "报告应含文学鉴赏维度章节"
    assert "aspect_summary" in res and res["aspect_summary"].get("text")
    # v2.0：八角度 / 50 个可解释指标的「评价角度地图」（纯本地统计，不联网）
    from . import angles as ANG
    amap = res.get("angles") or {}
    assert amap and len(amap.get("angles") or []) == 8, "应给出 8 个评价角度"
    assert all(a.get("name") and a.get("desc") and a.get("metrics")
               for a in amap["angles"]), "每个角度都应带说明与指标清单"
    assert amap.get("radar") and len(amap["radar"]) == 8, "角度雷达应有 8 个轴"
    assert "metrics" in res and len(res["metrics"]) >= 45, "应算出 45+ 个扩展指标"
    assert ANG.metric_count() >= 50, "角度地图应覆盖 50+ 个可解释指标"
    assert "评价角度地图" in res["report"], "报告应含评价角度地图章节"
    assert ("共 **%d 个大角度" % len(amap["angles"])) in res["report"], \
        "报告的角度地图应写明共几个角度"
    assert ("%d 个可解释指标**" % ANG.metric_count()) in res["report"], \
        "报告的角度地图应写明共几个指标"
    # 每个指标都必须能解释「怎么算的」与「出处」，这是给用户看角度信息的要求
    missing = []
    for a in amap["angles"]:
        for it in a["metrics"]:
            if not (it.get("what") and it.get("how") and it.get("ref")):
                missing.append(it["key"])
    assert not missing, "指标缺少口径说明：%s" % missing
    from .ui import (FLUENTUI_ERROR, QTUI_ERROR, fluentui_available,
                     qtui_available)
    if fluentui_available():
        ui_name = "FluentQt 界面"
    elif qtui_available():
        ui_name = "PySide6 + Fluent 界面"
    else:
        ui_name = "tkinter 界面"
    if FLUENTUI_ERROR and not fluentui_available():
        print("提示：FluentQt 界面不可用（%s）。" % FLUENTUI_ERROR)
    if QTUI_ERROR and not qtui_available():
        print("提示：Qt 界面不可用（%s），已回退到 tkinter。" % QTUI_ERROR)
    print("selftest OK：%s可构建并渲染，分析引擎可用，"
          "内置示例综合评分 %.1f（%s 级）" % (ui_name, res["total"], res["grade"]["code"]))
    return 0


def main(argv):
    args = [a for a in argv[1:] if a.strip()]
    if args and args[0] == "--cli":
        return run_cli(args[1] if len(args) > 1 else "")
    if args and args[0] == "--selftest":
        return run_selftest()
    if args and args[0] == "--version":
        print("BookJudge v%s" % VERSION)
        return 0
    if args and args[0] in ("--help", "-h", "/?"):
        print("书评官 BookJudge v%s\n"
              "用法：\n"
              "  python 书籍质量分析器.py [文件路径]      打开图形界面（默认 PySide6 + Fluent）\n"
              "  python 书籍质量分析器.py --tkinter [路径] 使用旧版 tkinter 界面\n"
              "  python 书籍质量分析器.py --cli 文件       只在终端打印文字报告\n"
              "  python 书籍质量分析器.py --selftest       自检（不打开窗口）\n"
              "  python 书籍质量分析器.py --version        版本号" % VERSION)
        return 0
    if args and args[0] == "--tkinter":
        main_gui(args[1] if len(args) > 1 else None, tkinter=True)
        return 0
    initial = args[0] if args else None
    main_gui(initial)
    return 0


