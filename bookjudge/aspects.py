# -*- coding: utf-8 -*-
"""文学鉴赏维度：在原有「五维评分」之外，补充六个判断一本书好坏的维度。

设计目标
--------
- 离线（本地启发式）：不依赖网络，仅用统计与词典给出可解释的打分；
- 在线（GLM）：由模型通读全书后给出分数、等级与依据，覆盖离线结果；
- 结果放在 res["aspects"]，与五维 total / grade 完全解耦，
  不改动原有评分体系，保证向后兼容。

六个维度：情节张力 / 人物塑造 / 场景质感 / 主题立意 / 情感共鸣 / 叙事节奏。
每个维度输出 {"key","name","score" 0-100,"level","note","online" bool,
             "metrics": {名称: 数值}, "evidence": [依据行]}。
"""
from __future__ import annotations

import re

from .constants import CJK_RE, clamp

# 维度定义：key -> (显示名, 简短说明)
ASPECT_DEFS = [
    ("tension",     "情节张力",   "矛盾与悬念的推进、起伏与高潮是否到位"),
    ("character",   "人物塑造",   "角色是否立体、有辨识度、有成长弧光"),
    ("scene",       "场景质感",   "环境、动作、细节描写是否让读者有画面感"),
    ("theme",       "主题立意",   "是否有超越情节的思想内核与价值表达"),
    ("resonance",   "情感共鸣",   "能否调动读者情绪、引发代入与共情"),
    ("pacing",      "叙事节奏",   "详略、张弛、快慢是否得当，不拖沓不仓促"),
]
ASPECT_ORDER = [k for k, _, _ in ASPECT_DEFS]
ASPECT_NAMES = {k: n for k, n, _ in ASPECT_DEFS}
ASPECT_DESC = {k: d for k, _, d in ASPECT_DEFS}

# ---- 词典（全部为原文即可命中的字面词，不含 \u 转义）----
_TENSION_WORDS = (
    "突然", "忽然", "竟", "居然", "没想到", "不料", "谁知", "危机", "险些",
    "危急", "紧张", "悬念", "真相", "秘密", "阴谋", "背叛", "追杀", "逃亡",
    "失踪", "死亡", "牺牲", "决战", "反转", "震惊", "逼迫", "威胁", "挣扎",
    "矛盾", "冲突", "对峙", "赌上", "最后", "终于", "却", "然而", "但是"
)
_EMO_WORDS = (
    "爱", "恨", "悲", "喜", "哭", "笑", "痛", "怕", "念", "思", "孤独",
    "温暖", "心酸", "感动", "心疼", "舍不得", "遗憾", "愧疚", "幸福", "绝望",
    "希望", "颤抖", "泪水", "拥抱", "沉默", "想念", "牵挂", "欣慰", "心碎"
)
_THEME_WORDS = (
    "命运", "自由", "尊严", "信仰", "牺牲", "成长", "救赎", "选择", "责任",
    "孤独", "爱与", "善恶", "人性", "生死", "意义", "价值", "执着", "宽容",
    "正义", "希望", "代价", "记忆", "时间", "家国", "平凡", "初心", "和解"
)
_SCENE_WORDS = (
    "阳光", "月光", "风", "雨", "雪", "雾", "夜色", "晨光", "街道", "窗",
    "气味", "声音", "温度", "颜色", "光影", "脚步", "呼吸", "手指", "眼神",
    "空气中", "远处", "寂静", "斑驳", "泛着", "飘", "照", "映", "吹", "落"
)
_CHARACTER_WORDS = (
    "他说", "她说", "心想", "想起", "记得", "犹豫", "决定", "终于明白",
    "不愿", "舍不得", "第一次", "从此", "变了", "学会", "沉默", "望着", "转身"
)
_TURN_WORDS = ("但是", "然而", "却", "没想到", "突然", "忽然", "终于", "其实",
               "原来", "直到", "不料", "谁知", "反而", "竟", "居然")


def _level(score):
    """0-100 -> 等级词。"""
    if score >= 85:
        return "优秀"
    if score >= 70:
        return "良好"
    if score >= 55:
        return "一般"
    if score >= 40:
        return "偏弱"
    return "薄弱"


def _count(text, words):
    return sum(text.count(w) for w in words)


def _ratio(x, lo, hi):
    """把 x 从 [lo,hi] 线性映射到 0..1 并截断。"""
    if hi <= lo:
        return 0.0
    return clamp((x - lo) / (hi - lo))


def _safe_div(a, b):
    return a / b if b else 0.0


def analyze_aspects(text, st, emo):
    """离线启发式：返回六个鉴赏维度的结果列表。

    所有输入均来自已有的 stats / emotion，不重复做重计算，
    因此大文本（70 万字）也能在毫秒级完成。
    """
    text = text or ""
    st = st or {}
    emo = emo or {}
    sents = st.get("sent_list") or []
    n_sent = max(1, st.get("sentences", 0) or len(sents) or 1)
    cjk = max(1, st.get("cjk", 0) or 1)
    per_k = 1000.0 / cjk  # 每千字归一化基准

    # 通用统计量
    sent_lens = [len(s) for s in sents] or [0]
    avg_sent = _safe_div(sum(sent_lens), len(sent_lens))
    if len(sent_lens) >= 2:
        mean = avg_sent
        var = _safe_div(sum((x - mean) ** 2 for x in sent_lens), len(sent_lens))
        sent_std = var ** 0.5
    else:
        sent_std = 0.0
    dialog = float(st.get("dialogue_ratio", 0) or 0)
    chapters = int(st.get("chapters", 0) or 0)
    distinct = int(st.get("distinct_cjk", 0) or 0)
    richness = _safe_div(distinct, cjk)

    # 情感弧线（离线）：用本地分句情绪的标准差衡量起伏
    scores = emo.get("sent_scores") or []
    if len(scores) >= 2:
        m = _safe_div(sum(scores), len(scores))
        emo_std = (_safe_div(sum((x - m) ** 2 for x in scores), len(scores))) ** 0.5
        emo_span = max(scores) - min(scores)
    else:
        emo_std, emo_span = 0.0, 0.0
    turn_cnt = _count(text, _TURN_WORDS)
    tension_cnt = _count(text, _TENSION_WORDS)
    emo_cnt = _count(text, _EMO_WORDS)
    theme_cnt = _count(text, _THEME_WORDS)
    scene_cnt = _count(text, _SCENE_WORDS)
    char_cnt = _count(text, _CHARACTER_WORDS)
    yin_total = int(emo.get("yin_total", 0) or 0)

    # ---------- 1. 情节张力 ----------
    # 冲突/转折词密度 + 情感起伏 + 章节数共同决定，避免长文单纯靠字数刷分
    t_density = tension_cnt * per_k
    turn_density = turn_cnt * per_k
    t_score = (
        46 * _ratio(t_density, 0.5, 9.0) +
        24 * _ratio(turn_density, 0.3, 6.0) +
        18 * _ratio(emo_std, 4.0, 30.0) +
        12 * _ratio(min(chapters, 40), 1.0, 18.0)
    )
    t_score += 6 * _ratio(yin_total, 0, 8)  # 反讽/潜台词也是张力的一种
    t_score = round(max(0.0, min(100.0, t_score)), 1)
    t_ev = []
    t_ev.append("冲突/悬念词 %d 处（每千字 %.1f）" % (tension_cnt, t_density))
    t_ev.append("转折词 %d 处（每千字 %.1f）" % (turn_cnt, turn_density))
    t_ev.append("情绪波动标准差 %.1f、极差 %.1f" % (emo_std, emo_span))
    t_ev.append("可识别章节 %d 个" % chapters)
    if t_density < 1.5:
        t_ev.append("冲突事件偏少，情节可能较为平缓")
    elif t_density > 6:
        t_ev.append("矛盾与悬念密集，推进感强")

    # ---------- 2. 人物塑造 ----------
    # 对话占比 + 人物动作/心理词 + 角色名（来自 content 的人物数）
    named = st.get("_aspect_named_chars", 0) or 0
    c_score = (
        34 * _ratio(dialog, 0.02, 0.30) +
        30 * _ratio(char_cnt * per_k, 0.3, 7.0) +
        20 * _ratio(named, 1, 8) +
        16 * _ratio(richness, 0.10, 0.42)
    )
    c_score = round(max(0.0, min(100.0, c_score)), 1)
    c_ev = []
    c_ev.append("对话占比 %.1f%%" % (dialog * 100))
    c_ev.append("心理/动作描写词 %d 处" % char_cnt)
    if named:
        c_ev.append("可识别主要角色约 %d 人" % named)
    c_ev.append("用字丰富度 %.1f%%" % (richness * 100))

    # ---------- 3. 场景质感 ----------
    # 感官/环境词密度，且需要一定比例的描写性长句做支撑
    long_desc = sum(1 for x in sent_lens if x >= avg_sent * 1.4 and x >= 25)
    s_density = scene_cnt * per_k
    s_score = (
        58 * _ratio(s_density, 0.8, 14.0) +
        24 * _ratio(_safe_div(long_desc, n_sent), 0.02, 0.24) +
        18 * _ratio(avg_sent, 14.0, 42.0)
    )
    s_score = round(max(0.0, min(100.0, s_score)), 1)
    s_ev = []
    s_ev.append("感官/环境词 %d 处（每千字 %.1f）" % (scene_cnt, s_density))
    s_ev.append("描写性长句 %d 句（占比 %.1f%%）" %
               (long_desc, _safe_div(long_desc, n_sent) * 100))
    s_ev.append("平均句长 %.1f 字" % avg_sent)

    # ---------- 4. 主题立意 ----------
    # 主题词密度 + 议论/反思句 + 用字深度；主题需要「反复出现」而非一次性
    theme_kinds = sum(1 for w in set(_THEME_WORDS) if w in text)
    reflect = sum(1 for s in sents if any(w in s for w in
                 ("其实", "所谓", "原来", "人生", "世界", "从来", "终究", "不过", "也许")))
    th_density = theme_cnt * per_k
    th_score = (
        40 * _ratio(th_density, 0.3, 6.0) +
        28 * _ratio(theme_kinds, 1, 12) +
        20 * _ratio(reflect * per_k, 0.1, 3.0) +
        12 * _ratio(dialog, 0.02, 0.30)
    )
    th_score = round(max(0.0, min(100.0, th_score)), 1)
    th_ev = []
    th_ev.append("主题相关词 %d 处、覆盖 %d 类命题" % (theme_cnt, theme_kinds))
    th_ev.append("议论/反思句 %d 句" % reflect)
    th_ev.append("主题词每千字 %.1f" % th_density)

    # ---------- 5. 情感共鸣 ----------
    # 情感词密度 + 情绪起伏 + 阴阳潜台词 + 正负情绪句占比
    e_density = emo_cnt * per_k
    pos = int(emo.get("pos_sent", 0) or 0)
    neg = int(emo.get("neg_sent", 0) or 0)
    emo_sent_ratio = _safe_div(pos + neg, n_sent)
    e_score = (
        38 * _ratio(e_density, 0.5, 10.0) +
        24 * _ratio(emo_sent_ratio, 0.03, 0.45) +
        22 * _ratio(emo_std, 4.0, 30.0) +
        16 * _ratio(dialog, 0.02, 0.30)
    )
    e_score += 6 * _ratio(yin_total, 0, 8)
    e_score = round(max(0.0, min(100.0, e_score)), 1)
    e_ev = []
    e_ev.append("情感词 %d 处（每千字 %.1f）" % (emo_cnt, e_density))
    e_ev.append("带情绪句子占比 %.1f%%（正 %d / 负 %d）" %
               (emo_sent_ratio * 100, pos, neg))
    e_ev.append("情绪波动标准差 %.1f" % emo_std)

    # ---------- 6. 叙事节奏 ----------
    # 句长方差（张弛）+ 段落与章节结构 + 对话穿插；过高/过低的平均句长都扣分
    pace_band = 1.0 - min(1.0, abs(avg_sent - 26.0) / 26.0)  # 26 字左右最舒服
    p_score = (
        30 * _ratio(sent_std, 4.0, 26.0) +
        22 * pace_band +
        20 * _ratio(dialog, 0.02, 0.30) +
        16 * _ratio(min(chapters, 40), 1.0, 18.0) +
        12 * _ratio(_safe_div(st.get("paragraphs", 0) or 0, n_sent), 0.05, 0.5)
    )
    # 超长句过多会拖慢节奏
    long_ratio = float(st.get("long_sent_ratio", 0) or 0)
    if long_ratio > 0.35:
        p_score -= 12 * min(1.0, (long_ratio - 0.35) / 0.4)
    p_score = round(max(0.0, min(100.0, p_score)), 1)
    p_ev = []
    p_ev.append("句长标准差 %.1f、平均句长 %.1f 字" % (sent_std, avg_sent))
    p_ev.append("对话占比 %.1f%%（对话穿插可调节节奏）" % (dialog * 100))
    p_ev.append("长句占比 %.1f%%" % (long_ratio * 100))
    p_ev.append("章节 %d 个、段落 %d 段" %
               (chapters, st.get("paragraphs", 0) or 0))

    rows = []
    rows.append(_row("tension", t_score, t_ev,
                     {"conflict_per_k": round(t_density, 2),
                      "turn_per_k": round(turn_density, 2),
                      "emo_std": round(emo_std, 2),
                      "chapters": chapters}))
    rows.append(_row("character", c_score, c_ev,
                     {"dialogue_ratio": round(dialog, 3),
                      "char_words": char_cnt, "named_chars": named}))
    rows.append(_row("scene", s_score, s_ev,
                     {"scene_per_k": round(s_density, 2),
                      "desc_long_sents": long_desc,
                      "avg_sent": round(avg_sent, 1)}))
    rows.append(_row("theme", th_score, th_ev,
                     {"theme_per_k": round(th_density, 2),
                      "theme_kinds": theme_kinds, "reflect_sents": reflect}))
    rows.append(_row("resonance", e_score, e_ev,
                     {"emotion_per_k": round(e_density, 2),
                      "emo_sent_ratio": round(emo_sent_ratio, 3),
                      "emo_std": round(emo_std, 2)}))
    rows.append(_row("pacing", p_score, p_ev,
                     {"sent_std": round(sent_std, 2),
                      "long_sent_ratio": round(long_ratio, 3),
                      "chapters": chapters}))
    return rows


def _row(key, score, evidence, metrics):
    note = _default_note(key, score)
    return {
        "key": key,
        "name": ASPECT_NAMES[key],
        "desc": ASPECT_DESC[key],
        "score": score,
        "level": _level(score),
        "note": note,
        "metrics": metrics,
        "evidence": evidence,
        "online": False,
    }


def _default_note(key, score):
    hi = {
        "tension": "矛盾推进有力、悬念与起伏兼备",
        "character": "人物言行与心理有辨识度，形象较立体",
        "scene": "感官细节丰富，画面感与代入感较强",
        "theme": "有贯穿全书的思想命题，不止于讲故事",
        "resonance": "情绪调动充分，容易引发读者共情",
        "pacing": "详略张弛得当，阅读节奏流畅",
    }
    lo = {
        "tension": "冲突与转折偏少，情节起伏或显平缓",
        "character": "人物对话与心理刻画较薄，立体感不足",
        "scene": "环境与细节描写偏少，画面感较弱",
        "theme": "主题词零散，思想内核不够清晰",
        "resonance": "情感表达偏克制，共鸣点较少",
        "pacing": "句长与结构变化有限，节奏略显单一",
    }
    mid = "表现中规中矩，仍有提升空间"
    if score >= 70:
        return hi[key]
    if score < 45:
        return lo[key]
    return mid


def apply_online(rows, online):
    """用 GLM 给出的六维评分覆盖离线结果（保留离线 evidence 作对照）。

    online 结构：{key: {"score":0-100,"level":..,"note":..,"evidence":[..]}}
    返回新的 rows 列表；缺失的维度沿用离线结果。
    """
    if not isinstance(online, dict):
        return rows
    out = []
    for r in rows:
        ov = online.get(r["key"])
        if not isinstance(ov, dict):
            out.append(r)
            continue
        try:
            sc = float(ov.get("score", 0))
        except (TypeError, ValueError):
            out.append(r)
            continue
        sc = round(max(0.0, min(100.0, sc)), 1)
        ev = [str(x).strip()[:200] for x in (ov.get("evidence") or [])
              if str(x).strip()]
        nr = dict(r)
        nr["score"] = sc
        nr["level"] = (ov.get("level") or _level(sc)).strip()[:8]
        nr["note"] = (ov.get("note") or r["note"]).strip()[:200]
        nr["offline_score"] = r["score"]
        nr["offline_evidence"] = r["evidence"]
        nr["evidence"] = ev or r["evidence"]
        nr["online"] = True
        out.append(nr)
    return out


def summary(rows):
    """给报告/界面用的一句话总览 + 平均分。"""
    if not rows:
        return {"avg": 0.0, "best": "", "worst": "", "text": "暂无鉴赏维度数据"}
    avg = round(_safe_div(sum(r["score"] for r in rows), len(rows)), 1)
    best = max(rows, key=lambda r: r["score"])
    worst = min(rows, key=lambda r: r["score"])
    online = any(r.get("online") for r in rows)
    tag = "在线通读" if online else "离线启发式"
    text = ("%s综合 %.1f 分；最强：%s（%.1f），最弱：%s（%.1f）" %
            (tag, avg, best["name"], best["score"],
             worst["name"], worst["score"]))
    return {"avg": avg, "best": best["name"], "worst": worst["name"],
            "online": online, "text": text}


def set_named_characters(st, n):
    """把 content 模块识别到的人物数回填给 stats，供人物塑造维度使用。
    用一个下划线前缀的键，避免污染既有 stats 字段。
    """
    try:
        st["_aspect_named_chars"] = int(n or 0)
    except (TypeError, ValueError):
        st["_aspect_named_chars"] = 0
