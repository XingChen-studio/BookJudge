# -*- coding: utf-8 -*-
"""核心分析编排：合并各引擎结果、调用在线分析、生成诊断建议。"""
from __future__ import annotations

import datetime
import multiprocessing
import os
import time

from . import angles as ANG, aspects as A, glm_client, metrics as MET
from .constants import (DIM_MAX, DIM_NAMES, DIM_ORDER, DIM_SHORT, GRADES,
                        VERSION, clamp, fmt_int)
from .content import summarize_text, _match_online_yinyang
from .emotion import (_analyze_emotion, emotion_curve, emotion_summary,
                      suggest_window, wonder_analysis)
from .report import build_report
from .scoring import (_basic_stats, _dim_cleanliness, _dim_originality,
                      _dim_readability, _dim_richness, _dim_structure)


def analyze_text(text, path="", encoding="", online=None, progress=None):
    """核心分析：返回结构化结果字典。
    online 参数：None=自动（能联网就走 GLM，失败退回本地）；
    False=强制本地（用于自检，避免联网延时）；True=优先在线（失败仍退回本地）。
    progress 参数：可选回调 progress(百分比0~100, 说明文字)，用于界面画进度条。
    人物 / 摘要 / 精彩度 / 维度得分 / 情感曲线：优先在线（GLM），
    无网络或调用失败时才退回本地词典模型与本地统计。"""
    import time
    t0 = time.time()

    def _say(pct, note=""):
        if progress is None:
            return
        try:
            progress(float(pct), note)
        except Exception:
            pass

    _say(1, "读取正文…")
    raw_text = text
    text = text.replace("\r\n", "\n").replace("\r", "\n")

    _say(4, "统计字数 / 句长 / 段落…")
    st = _basic_stats(text, raw_text)
    name = os.path.basename(path) if path else "示例文本"
    _say(9, "扫描情感与对话…")
    emo = _analyze_emotion(st)

    # 在线分析（人物 / 摘要 / 精彩度 / 维度得分 / 情感曲线 / 阴阳句 / 诊断）：优先 GLM
    content = None
    wonder = None
    online_used = False
    online_dims = None
    online_literary_type = None
    online_sent = None
    online_sent_meta = None
    online_arc = None
    online_yy = None
    online_diag = None
    online_aspects = None
    online_angles = None
    online_audience = None
    online_editorial = None
    if online is not False:
        def _glm_progress(pct, note=""):
            # 在线分析占 12% ~ 88%，本地统计已经用掉开头一段
            _say(12 + float(pct) * 0.76, note)

        glm = glm_client._try_glm(text, st, name, progress=_glm_progress,
                                  emo=emo)
        if not glm and glm_client.glm_enabled():
            raise glm_client.AIConnectionError(glm_client.AI_CONNECTION_FAILURE)
        if glm:
            content, wonder, online_used = glm
            online_dims = content.pop("online_dimensions", None)
            online_literary_type = content.pop("online_literary_type", None)
            online_sent = content.pop("online_sentiment", None)
            online_sent_meta = content.pop("online_sentiment_meta", None)
            online_arc = content.pop("online_arc", None)
            online_yy = content.pop("online_yinyang", None)
            online_diag = content.pop("online_diagnosis", None)
            online_aspects = content.pop("online_aspects", None)
            online_angles = content.pop("online_angles", None)
            online_audience = content.pop("online_audience", None)
            online_editorial = content.pop("online_editorial", None)
    if online_sent:
        emo["online_sentiment"] = online_sent
        emo["online_sentiment_meta"] = online_sent_meta or []
        emo["online_arc"] = online_arc
    # 在线阴阳句：逐字校验 + 模糊对齐 + 与本地启发式合并去重
    if online_yy is not None:
        local_yin = list(emo.get("yin_list") or [])
        emo["yin_list"] = _match_online_yinyang(
            online_yy, st.get("sent_list"), local_yin, text)
        emo["yin_total"] = len(emo["yin_list"])
        emo["yin_online"] = True
    _say(89, "整理人物与摘要…")
    if content is None:
        content = summarize_text(text)
    if wonder is None:
        wonder = wonder_analysis(text, emo, st)

    _say(91, "计算五维评分…")
    # 维度得分：默认本地统计模型；在线模式下用 GLM 评分覆盖
    dims = {}
    for key, fn in (("structure", _dim_structure),
                    ("richness", _dim_richness),
                    ("readability", _dim_readability),
                    ("cleanliness", _dim_cleanliness),
                    ("originality", _dim_originality)):
        ratio, detail = fn(text, st)
        dims[key] = {
            "key": key,
            "name": DIM_NAMES[key],
            "short": DIM_SHORT[key],
            "ratio": round(clamp(ratio), 4),
            "score": round(clamp(ratio) * DIM_MAX, 1),
            "max": DIM_MAX,
            "detail": detail,
        }
    # 在线维度覆盖：GLM 直接给出五维评分；失败或缺失的项继续沿用本地统计
    if online_dims:
        for key in DIM_ORDER:
            dv = online_dims.get(key)
            if not isinstance(dv, dict):
                continue
            try:
                sc = int(round(float(dv.get("score", 0))))
            except Exception:
                continue
            sc = max(0, min(100, sc))
            comment = (dv.get("comment") or "").strip()
            # 明细 = 多角度分析（角度名 / 评级 / 依据）+ 末行在线评分总评
            rows = []
            for av in (dv.get("aspects") or []):
                if not isinstance(av, dict):
                    continue
                an = (av.get("name") or "").strip()
                note = (av.get("note") or "").strip()
                if not an or not note:
                    continue
                lvl = (av.get("level") or "").strip() or "—"
                rows.append([an[:24], lvl[:8], note[:160]])
            rows.append(["GLM 在线评分", "%.0f" % sc, comment or "由 GLM 综合判断"])
            dims[key] = {
                "key": key,
                "name": DIM_NAMES[key],
                "short": DIM_SHORT[key],
                "ratio": round(clamp(sc / 100.0), 4),
                "score": round(clamp(sc / 100.0) * DIM_MAX, 1),
                "max": DIM_MAX,
                "detail": rows,
                "online": True,
            }

    total = round(sum(dims[k]["score"] for k in DIM_ORDER), 1)
    grade = None
    for g in GRADES:
        if total >= g[0]:
            grade = g
            break
    grade = grade or GRADES[-1]

    highlights, issues, suggestions = _diagnose(st, dims)
    # 在线诊断覆盖：GLM 直接给出的亮点 / 问题 / 建议（缺失的类别沿用本地）
    if online_diag:
        if online_diag.get("highlights"):
            highlights = online_diag["highlights"]
        if online_diag.get("issues"):
            issues = online_diag["issues"]
        if online_diag.get("suggestions"):
            suggestions = online_diag["suggestions"]
    content["online"] = online_used
    wonder["online"] = online_used

    _say(94, "分析鉴赏维度…")
    # 六个文学鉴赏维度：离线启发式打分，在线时用 GLM 通读结果覆盖
    A.set_named_characters(st, len(content.get("characters") or []))
    aspect_rows = A.analyze_aspects(text, st, emo)
    if online_aspects:
        aspect_rows = A.apply_online(aspect_rows, online_aspects)
    aspect_sum = A.summary(aspect_rows)

    # 八角度 / 五十项指标的「评价角度地图」：指标数值始终由本地统计算出
    # （可复算、可追溯），在线模式下八个角度的得分改由 AI 通读全文后判断。
    metrics = MET.collect_metrics(text, st, emo, content.get("characters") or [])
    angle_map = ANG.build_map(metrics, st, ai=online_angles)

    result = {
        "version": VERSION,
        "file": path,
        "name": name,
        "encoding": encoding,
        "stats": st,
        "emotion": emo,
        "content": content,
        "wonder": wonder,
        "dimensions": dims,
        "literary_type": online_literary_type,
        "total": total,
        "grade": {"code": grade[1], "title": grade[2], "color": grade[3], "comment": grade[4]},
        "highlights": highlights,
        "issues": issues,
        "suggestions": suggestions,
        "aspects": aspect_rows,
        "aspect_summary": aspect_sum,
        "metrics": metrics,
        "angles": angle_map,
        "online_arc": online_arc,
        "audience": online_audience,
        "editorial": online_editorial,
        "elapsed": round(time.time() - t0, 3),
        "analyzed_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    _say(97, "生成报告…")
    # GLM_LAST_ERROR 是进程级状态，直接落进报告会让「同一份文本、同一份
    # 结果」仅因在线开关不同而多出一行。把本次分析的在线状态固化下来，
    # 报告生成不再依赖随时可能被别的分析改写的模块变量。
    if online is False or online_used or not glm_client.GLM_LAST_ERROR:
        result["online_error"] = ""
    else:
        result["online_error"] = glm_client.GLM_LAST_ERROR
    if not result["online_error"]:
        glm_client.GLM_LAST_ERROR = ""
    result["report"] = build_report(result)
    _say(100, "完成")
    return result


def _analysis_worker_main(conn, text, path, encoding, online, model="",
                          ai_enabled=True):
    """子进程入口：只跑纯 Python 分析，不创建任何 Qt 对象。

    Qt 控件不是跨进程序列化的，所以主进程仍负责窗口、图表和动画；
    这里只把最耗 CPU 的统计 / 分词 / 报告算完，再用 pickle 回传 dict。
    进度通过 Pipe 发回，界面线程收到后再更新进度条。
    """
    try:
        # spawn 会重新导入模块，主进程里的开关不会自动继承。总开关关闭时
        # 这里必须同步关掉，否则长文本仍会发出在线请求。
        glm_client.set_glm_enabled(ai_enabled)
        def report(pct, note=""):
            try:
                conn.send(("progress", float(pct), str(note or "")))
            except Exception:
                pass

        if model:
            glm_client.set_glm_model(model)
        result = analyze_text(text, path=path, encoding=encoding,
                              online=online, progress=report)
        conn.send(("done", result, glm_client.GLM_LAST_ERROR))
    except BaseException as exc:
        try:
            if isinstance(exc, glm_client.AIConnectionError):
                conn.send(("ai_error", str(exc)))
            else:
                conn.send(("error", "%s: %s" % (type(exc).__name__, exc)))
        except Exception:
            pass
    finally:
        try:
            conn.close()
        except Exception:
            pass


_PROCESS_THRESHOLD = 120000     # 约 12 万字符以上才值得付一次进程启动成本


def supports_process_analysis(text):
    """长文本才分包；短文本线程更快，也不值得多起一个解释器。"""
    return len(text) >= _PROCESS_THRESHOLD


def _diagnose(st, dims):
    """生成亮点 / 问题 / 建议。"""
    highlights = []
    issues = []
    suggestions = []

    if dims["structure"]["ratio"] >= 0.85:
        highlights.append("章节或段落组织清晰，结构完整，阅读路径顺畅。")
    if dims["richness"]["ratio"] >= 0.85:
        highlights.append("用字用词丰富，不重复不单调，有文采。")
    if dims["readability"]["ratio"] >= 0.85:
        highlights.append("句子长短适中、标点有节奏，读起来轻松。")
    if dims["cleanliness"]["ratio"] >= 0.95:
        highlights.append("文本干净规范，未发现乱码、广告或标点滥用。")
    if dims["originality"]["ratio"] >= 0.92:
        highlights.append("内容原创度高，没有明显的复读与注水。")
    if st["dialogue_ratio"] >= 0.15:
        highlights.append("对话占比 %.0f%%，叙事生动、代入感强。" % (st["dialogue_ratio"] * 100))
    if 10 <= st["avg_sent"] <= 40 and st["sent_std"] >= 8:
        highlights.append("句式有变化（句长标准差 %.1f），行文不呆板。" % st["sent_std"])

    if dims["structure"]["ratio"] < 0.7:
        if st["cjk"] >= 5000 and st["chapters"] == 0:
            issues.append("整篇没有章节/小节标记，长文缺少结构骨架。")
            suggestions.append("按情节或主题切分为若干章，每章 2000~5000 字，并加上「第 N 章」标题。")
        if st["paragraphs"] < 3 and st["cjk"] > 2000:
            issues.append("全文几乎没有分段，形成一整面文字墙。")
            suggestions.append("按语义每 1~3 句分一段，段落控制在 100~300 字。")
        if st["long_para_ratio"] > 0.05:
            issues.append("存在超过 1000 字的超长段落（占 %.1f%%）。" % (st["long_para_ratio"] * 100))
            suggestions.append("拆分超长段落，让每段只承载一个意思。")

    if dims["richness"]["ratio"] < 0.7:
        issues.append("用字重复度偏高（不重复汉字 %s 个），词汇偏贫乏。" % fmt_int(st["distinct_cjk"]))
        suggestions.append("替换高频口语化用词，增加同义词与具体细节描写，"
                           "减少「他说」「然后」这类重复句式。")

    if dims["readability"]["ratio"] < 0.7:
        if st["avg_sent"] > 45:
            issues.append("平均句长 %.0f 字，长句过多，阅读吃力。" % st["avg_sent"])
            suggestions.append("把长句拆成 15~35 字的短句，一句一个信息点。")
        if st["avg_sent"] < 8 and st["cjk"] > 1000:
            issues.append("平均句长仅 %.0f 字，句子过于细碎。" % st["avg_sent"])
            suggestions.append("适当合并短句，用逗号连接有关联的动作与描写。")
        if st["punct_types"] < 6:
            issues.append("标点种类只有 %d 种，句式单调。" % st["punct_types"])
            suggestions.append("适当使用顿号、分号、破折号、省略号来调节节奏。")

    if dims["cleanliness"]["ratio"] < 0.85:
        issues.append("文本夹带杂物（乱码 / 广告 / 标点滥用），影响阅读体验。")
        suggestions.append("清理乱码与广告行；统一使用规范中文标点，感叹号最多连用一次。")
        suggestions.append("如疑似乱码，请在界面上手动指定文件编码后重新分析。")

    if dims["originality"]["ratio"] < 0.8:
        issues.append("存在重复内容（滑窗重复率高），有复读或凑字数痕迹。")
        suggestions.append("删减重复段落与复读句，用新信息替换注水内容。")

    if not highlights:
        highlights.append("未发现突出优点，各项指标均处于中下水平。")
    if not issues:
        issues.append("未发现明显缺陷。")
    if not suggestions:
        suggestions.append("整体质量已经不错，继续保持并打磨细节描写即可。")
    return highlights, issues, suggestions
