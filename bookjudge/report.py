# -*- coding: utf-8 -*-
"""Markdown 分析报告生成。"""
from __future__ import annotations

import os

from . import glm_client
from .constants import DIM_ORDER
from .emotion import (EMO_STEP_DEFAULT, emotion_curve, emotion_summary,
                      suggest_window, _trim)
from .glm_client import glm_display_name
from .constants import fmt_duration, fmt_int
from .aspects import summary as _aspect_summary

# 四、报告生成
# ----------------------------------------------------------------------------

def build_report(res):
    """生成 Markdown 版分析报告。"""
    st = res["stats"]
    dims = res["dimensions"]
    g = res["grade"]
    lines = []
    if res["file"]:
        lines.append("# 《%s》质量分析报告" % os.path.splitext(res["name"])[0])
    else:
        lines.append("# %s·质量分析报告" % os.path.splitext(res["name"])[0])
    lines.append("")
    lines.append("- 分析时间：%s" % res["analyzed_at"])
    lines.append("- 文件路径：%s" % (res["file"] or "（内置文本）"))
    lines.append("- 文件编码：%s" % res["encoding"])
    lines.append("- 篇幅：%s 字（其中汉字 %s 个，段落 %s 段，句子 %s 句）"
                 % (fmt_int(st["chars"]), fmt_int(st["cjk"]),
                    fmt_int(st["paragraphs"]), fmt_int(st["sentences"])))
    lines.append("- 预估阅读时长：%s" % fmt_duration(st["read_minutes"]))
    lines.append("")
    lines.append("## 一、综合结论")
    lines.append("")
    lines.append("**%.1f / 100 —— %s（%s 级）**" % (res["total"], g["title"], g["code"]))
    lines.append("")
    lines.append("> %s" % g["comment"])
    lines.append("")
    lines.append("## 二、五维得分")
    lines.append("")
    lines.append("| 维度 | 得分 | 满分 | 得分率 | 评价 |")
    lines.append("| --- | ---: | ---: | ---: | --- |")
    for k in DIM_ORDER:
        d = dims[k]
        lines.append("| %s | %.1f | %.0f | %.0f%% | %s |"
                     % (d["name"], d["score"], d["max"], d["ratio"] * 100, _level_word(d["ratio"])))
    online_dims = [dims[k]["name"] for k in DIM_ORDER if dims[k].get("online")]
    if online_dims:
        if len(online_dims) == len(DIM_ORDER):
            lines.append("")
            lines.append("> 五维评分均由 %s 在线评估（非本地统计模型）。" % glm_display_name())
        else:
            lines.append("")
            lines.append("> %s 由 %s 在线评估，其余维度为本地统计模型。"
                         % ("、".join(online_dims), glm_display_name()))
    lines.append("")
    lines.append("## 三、文本概况")
    lines.append("")
    lines.append("| 指标 | 数值 |")
    lines.append("| --- | --- |")
    overview = [
        ("字符总数", fmt_int(st["chars"])),
        ("不含空白字符数", fmt_int(st["chars_nospace"])),
        ("汉字数量", fmt_int(st["cjk"])),
        ("不重复汉字", fmt_int(st["distinct_cjk"])),
        ("段落数 / 行数", "%s / %s" % (fmt_int(st["paragraphs"]), fmt_int(st["lines"]))),
        ("句子数", fmt_int(st["sentences"])),
        ("章节 / 小节标记", "%d 处" % st["chapters"]),
        ("平均句长", "%.1f 字" % st["avg_sent"]),
        ("最长句", "%s 字" % fmt_int(st["max_sent"])),
        ("平均段长", "%.0f 字" % st["avg_para"]),
        ("对话占比", "%.1f%%" % (st["dialogue_ratio"] * 100)),
        ("标点种类", "%d 种" % st["punct_types"]),
    ]
    for k, v in overview:
        lines.append("| %s | %s |" % (k, v))
    lines.append("")
    lines.append("## 四、指标明细")
    lines.append("")
    for k in DIM_ORDER:
        d = dims[k]
        lines.append("### %s（%.1f / %.0f）" % (d["name"], d["score"], d["max"]))
        lines.append("")
        lines.append("| 指标 | 数值 | 说明 |")
        lines.append("| --- | --- | --- |")
        for item in d["detail"]:
            note = item[2] if len(item) > 2 else ""
            lines.append("| %s | %s | %s |" % (item[0], item[1], note))
        lines.append("")
    lines.append("## 五、诊断")
    lines.append("")
    lines.append("### 亮点")
    lines.append("")
    for h in res["highlights"]:
        lines.append("- %s" % h)
    lines.append("")
    lines.append("### 问题")
    lines.append("")
    for i in res["issues"]:
        lines.append("- %s" % i)
    lines.append("")
    lines.append("### 改进建议")
    lines.append("")
    for s in res["suggestions"]:
        lines.append("- %s" % s)
    lines.append("")

    emo = res.get("emotion") or {}
    online_seg = emo.get("online_sentiment")
    if online_seg:
        cur = [{"start": i + 1, "end": i + 1,
                "value": max(-1.0, min(1.0, float(v) / 100.0)), "yin": 0}
               for i, v in enumerate(online_seg)]
        sm = emotion_summary(cur, emo)
        lines.append("## 六、全书情感走向（基于故事情节）")
        lines.append("")
        lines.append("> 依据覆盖全书各阶段的取样，由 %s 按「开端 → 铺垫 → 发展 → "
                     "高潮 → 转折 → 结局」逐段还原情节与情绪，而不是只看开头和结尾。"
                     % glm_display_name())
        lines.append("")
        # 是否跌宕起伏：这是用户第 1 条需求的核心结论
        arc = emo.get("online_arc") or res.get("online_arc")
        if arc:
            lines.append("### 是否跌宕起伏")
            lines.append("")
            lines.append("**%s**" % (arc.get("ups_downs") or "—"))
            if arc.get("shape"):
                lines.append("")
                lines.append("- 弧线形状：%s" % arc["shape"])
            if arc.get("comment"):
                lines.append("- 判断依据：%s" % arc["comment"])
            tps = arc.get("turning_points") or []
            if tps:
                lines.append("- 关键转折点：")
                for tp in tps[:6]:
                    lines.append("  - %s：%s（情绪 %+.0f → %+.0f）"
                                 % (tp.get("at") or "某处",
                                    tp.get("event") or "",
                                    tp.get("from", 0), tp.get("to", 0)))
            lines.append("")
        # 逐段情节 → 情绪对照表
        meta = emo.get("online_sentiment_meta") or []
        lines.append("### 逐段情节与情绪")
        lines.append("")
        lines.append("| 段 | 情节阶段 | 情绪值 | 这一段发生了什么 | 基调 |")
        lines.append("| ---: | --- | ---: | --- | --- |")
        for i, v in enumerate(online_seg):
            m = meta[i] if i < len(meta) else {}
            stage = (m.get("stage") or ("第 %d 段" % (i + 1)))
            plot = (m.get("plot") or "—").replace("|", "／")
            mood = (m.get("mood") or "—").replace("|", "／")
            lines.append("| %d | %s | %+d | %s | %s |"
                         % (i + 1, stage, v, plot[:60], mood[:12]))
        lines.append("")
        lines.append("### 曲线统计")
        lines.append("")
        lines.append("- 情感区间：%s 个（按情节阶段划分，覆盖全书）" % fmt_int(len(cur)))
        if sm:
            lines.append("- 全篇基调：%s（区间均值 %+.2f，标准差 %.2f）"
                         % (sm["base"], sm["avg"], sm["std"]))
            lines.append("- 最高点：第 %s 段（%+.2f）"
                         % (fmt_int(sm["high"]["start"]), sm["high"]["value"]))
            lines.append("- 最低点：第 %s 段（%+.2f）"
                         % (fmt_int(sm["low"]["start"]), sm["low"]["value"]))
            lines.append("- 波动幅度：%.2f · 走向：%s" % (sm["span"], sm["trend_word"]))
        yy_items = emo.get("yin_list") or []
        if yy_items and emo.get("yin_online"):
            lines.append("- 阴阳句：逐字校验后保留 %d 句（在线通读 + 本地启发式补充，"
                         "按可疑程度排序，详见软件界面）" % len(yy_items))
            for it in yy_items[:5]:
                lines.append("  - 「%s」（%s）"
                             % (_trim(it.get("text", ""), 60),
                                (it.get("reason") or "").split("/")[0]))
        else:
            lines.append("- 阴阳句：（在线模式未检出，详见软件界面）")
        lines.append("")
    elif emo.get("sent_count", 0) >= 2:
        win = suggest_window(emo["sent_count"])
        cur = emotion_curve(emo, win, EMO_STEP_DEFAULT)
        sm = emotion_summary(cur, emo)
        lines.append("## 六、情感曲线")
        lines.append("")
        lines.append("- 分析句数：%s 句%s"
                     % (fmt_int(emo["sent_count"]),
                        "（超长文本已截断）" if emo["sent_truncated"] else ""))
        lines.append("- 滑窗设置：窗口 %d 句 / 步长 %d 句（界面上可自行调整）"
                     % (win, EMO_STEP_DEFAULT))
        lines.append("- 情感区间：%s 个 · 积极句 %s / 消极句 %s"
                     % (fmt_int(len(cur)), fmt_int(emo["pos_sent"]),
                        fmt_int(emo["neg_sent"])))
        if sm:
            lines.append("- 全篇基调：%s（区间均值 %+.2f，标准差 %.2f）"
                         % (sm["base"], sm["avg"], sm["std"]))
            lines.append("- 最高点：第 %s–%s 句（%+.2f）"
                         % (fmt_int(sm["high"]["start"]), fmt_int(sm["high"]["end"]),
                            sm["high"]["value"]))
            lines.append("- 最低点：第 %s–%s 句（%+.2f）"
                         % (fmt_int(sm["low"]["start"]), fmt_int(sm["low"]["end"]),
                            sm["low"]["value"]))
            lines.append("- 波动幅度：%.2f · 走向：%s" % (sm["span"], sm["trend_word"]))
        ratio = emo["yin_total"] / float(max(1, emo["sent_count"])) * 100
        lines.append("- 阴阳句：%d 句（占 %.2f%%）" % (emo["yin_total"], ratio))
        if emo["yin_list"]:
            lines.append("")
            for it in emo["yin_list"][:5]:
                lines.append("  - 第 %s 句［%s］：%s"
                         % (fmt_int(it["index"]), it["reason"],
                            _trim(it["text"], 70)))
        lines.append("")
    lines.append("")
    # 七、精彩度判断（精彩 / 不精彩）
    wonder = res.get("wonder")
    if wonder:
        lines.append("## 七、精彩度判断（精彩 / 不精彩）")
        lines.append("")
        lines.append("**精彩度 %.0f / 100 —— %s**" % (wonder["score"], wonder["level"]))
        lines.append("")
        lines.append("> %s" % wonder["comment"])
        lines.append("")
        if wonder.get("reasons"):
            for r in wonder["reasons"]:
                lines.append("- %s" % r)
            lines.append("")
        if wonder.get("online"):
            lines.append("> 本项精彩度由 %s 在线分析生成（非本地词典模型）。" % glm_display_name())
            lines.append("")
        else:
            if (wonder.get("water") or 0) >= 0.35:
                lines.append("> 注：本文复读严重，情感起伏 / 强度 / 节奏三项分数是被重复词句放大的，"
                             "不代表真实张力。")
                lines.append("")
            lines.append("| 维度 | 评分 |")
            lines.append("| --- | ---: |")
            for fk, fl in (("swing", "情感起伏度"), ("intensity", "情感强度"),
                            ("tension", "张力 / 冲突密度"), ("dialogue", "对话生动度"),
                            ("pacing", "节奏变化")):
                fr = wonder.get(fk)
                if fr is not None:
                    lines.append("| %s | %.0f |" % (fl, fr * 100))
            water = wonder.get("water") or 0.0
            if water > 0:
                lines.append("| 复读注水惩罚 | -%.0f%% |" % (water * 85))
            lines.append("")
        lines.append("> 精彩度衡量的是“读起来抓不抓人”，与综合评分（写得好不好）是两件事："
                     "抒情散文可能评分高但精彩度低，灌水网文可能反过来。")
        lines.append("")

    # 八、内容概览（人物 · 摘要）
    content = res.get("content")
    if content:
        lines.append("## 八、内容概览（人物 · 摘要）")
        lines.append("")
        if content.get("online"):
            lines.append("> 人物与摘要由 %s 在线分析生成，机器整理仅供参考。" % glm_display_name())
            lines.append("")
        gist = (content.get("gist") or "").strip()
        if gist:
            lines.append("**%s**" % gist)
            lines.append("")
        lines.append("### 主要人物（机器初稿 · 仅供参考）")
        lines.append("")
        chars = content.get("characters") or []
        if chars:
            for c in chars[:15]:
                if c.get("role"):
                    lines.append("- **%s**：%s" % (c["name"], c["role"]))
                else:
                    lines.append("- **%s**（对白归因 %d 次 · 全文提及 %d 次）"
                                 % (c["name"], c["speak"], c["mentions"]))
        else:
            lines.append("- 未能稳定抽取到人物（可能为散文 / 说明文，或人名不以常见姓氏开头）。")
        lines.append("")
        lines.append("### 全书摘要（%s · 机器初稿）"
                     % ("GLM 在线概括" if content.get("online") else "抽取式"))
        lines.append("")
        acts = [a for a in (content.get("acts") or []) if a.get("text")]
        if acts:
            for a in acts:
                lines.append("- **%s**：%s" % (a["label"], a["text"]))
        else:
            lines.append("（文本过短，未抽取摘要）")
        lines.append("")
    # 九、文学鉴赏维度（六维，离线 / 在线都给出）
    aspect_rows = res.get("aspects") or []
    if aspect_rows:
        lines.append("## 九、文学鉴赏维度（判断一本书好坏的补充视角）")
        lines.append("")
        asum = res.get("aspect_summary") or {}
        if asum.get("text"):
            lines.append("> %s" % asum["text"])
            lines.append("")
        online_any = any(x.get("online") for x in aspect_rows)
        lines.append("> 本组维度独立于上面的五维综合评分，不改变总分与等级；"
                     "%s。" % ("由 %s 通读全书后评分" % glm_display_name()
                               if online_any else "由本地启发式模型评分"))
        lines.append("")
        lines.append("| 维度 | 评分 | 等级 | 说明 |")
        lines.append("| --- | ---: | --- | --- |")
        for a in aspect_rows:
            lines.append("| %s | %.1f | %s | %s |"
                         % (a["name"], a["score"], a["level"],
                            (a.get("note") or "").replace("|", "／")[:80]))
        lines.append("")
        for a in aspect_rows:
            lines.append("### %s · %.1f 分（%s）" % (a["name"], a["score"], a["level"]))
            lines.append("")
            if a.get("note"):
                lines.append("%s" % a["note"])
                lines.append("")
            if a.get("online") and a.get("offline_score") is not None:
                lines.append("- 在线评分 %.1f / 离线启发式 %.1f"
                             % (a["score"], a["offline_score"]))
            for e in (a.get("evidence") or []):
                lines.append("- %s" % str(e).replace("|", "／"))
            lines.append("")
    # 十、评价角度地图（8 大类 / 40+ 指标，全部本地可算）
    amap = res.get("angles")
    if amap and amap.get("angles"):
        lines.append("## 十、评价角度地图（从哪些角度判断这本书）")
        lines.append("")
        lines.append("> %s" % amap.get("note", ""))
        lines.append("")
        if amap.get("online"):
            lines.append("这一节回答的问题是「这本书是从哪些角度被评价的」。共 **%d 个大角度 / "
                         "%d 个可解释指标**：**8 个角度的得分由 %s 通读全文后判断**"
                         "（读了全书各阶段的样本，能看出伏笔、反讽这类统计量抓不到的东西），"
                         "每个角度下的指标数值仍由本地统计给出，可按「口径」列复算。"
                         % (len(amap["angles"]), _angle_metric_total(amap),
                            glm_display_name()))
        else:
            lines.append("这一节回答的问题是「这本书是从哪些角度被评价的」。共 **%d 个大角度 / "
                         "%d 个可解释指标**，全部由本地统计模型算出，不联网、不上传原文。"
                         % (len(amap["angles"]), _angle_metric_total(amap)))
        lines.append("")
        lines.append("| 角度 | 得分 | 等级 | 权重 | 这个角度在评什么 |")
        lines.append("| --- | ---: | --- | ---: | --- |")
        for a in amap["angles"]:
            sc = a.get("score")
            lines.append("| %s | %s | %s | %.0f%% | %s |"
                         % (a["name"],
                            "%.1f" % (sc * 100) if sc is not None else "样本不足",
                            a["level"], a["weight"] * 100,
                            (a.get("desc") or "").replace("|", "／")))
        lines.append("")
        for a in amap["angles"]:
            sc = a.get("score")
            lines.append("### %s · %s（%s）%s"
                         % (a["name"],
                            "%.1f 分" % (sc * 100) if sc is not None else "样本不足",
                            a["level"],
                            " · AI 判断" if a.get("online") else ""))
            lines.append("")
            if a.get("note"):
                lines.append("%s" % a["note"])
                lines.append("")
            lines.append("| 指标 | 数值 | 得分 | 衡量什么 | 口径 | 出处 |")
            lines.append("| --- | ---: | ---: | --- | --- | --- |")
            for it in a.get("metrics") or []:
                lines.append("| %s | %s | %s | %s | %s | %s |"
                             % (it["name"], it["value_text"],
                                "%.0f" % (it["score"] * 100) if it["score"] is not None else "—",
                                (it.get("what") or "").replace("|", "／"),
                                (it.get("how") or "").replace("|", "／"),
                                (it.get("ref") or "").replace("|", "／")))
            lines.append("")
        lines.append("> 上表的「出处」列就是每个指标的公式来源（开源实现或公开论文）。"
                     "想核对某个数字可以直接按口径复算。")
        lines.append("")

    lines.append("---")
    lines.append("")
    if (res.get("content") or {}).get("online"):
        lines.append("本次分析（人物 / 摘要 / 精彩度 / 五维评分 / 全书情感走向 / 文学鉴赏维度 "
                     "/ 评价角度地图 / 阴阳句 / 诊断建议）由 %s 在线完成。" % glm_display_name())
    elif res.get("online_error"):
        lines.append("本次在线分析未成功（%s），结果由本地模型生成，可稍后重试。"
                     % res["online_error"])
    lines.append("由「书评官 BookJudge v%s」生成。评分基于文本统计特征的启发式模型，"
                 "不能替代人工审读，仅供选书与改稿参考。" % res["version"])
    return "\n".join(lines)


def _angle_metric_total(amap):
    n = 0
    for a in amap.get("angles") or []:
        n += len([i for i in (a.get("metrics") or [])])
    return n


def _level_word(ratio):
    if ratio >= 0.9:
        return "优秀"
    if ratio >= 0.78:
        return "良好"
    if ratio >= 0.65:
        return "中上"
    if ratio >= 0.5:
        return "一般"
    if ratio >= 0.36:
        return "较差"
    return "差"


