# -*- coding: utf-8 -*-
"""五维评分引擎：结构 / 文采 / 可读 / 规范 / 原创。"""
from __future__ import annotations

import collections
import math
import re

from .constants import (CHAPTER_RE, CJK_RE, DIALOG_RE, LATIN_WORD_RE,
                        PUNCT_SET, REPEAT_PUNCT_RE, SENT_SPLIT_RE, SPAM_RE,
                        clamp, fmt_int, is_rare_char, lerp)

# ----------------------------------------------------------------------------
# 三、分析引擎
# ----------------------------------------------------------------------------

def _sentences(text):
    """粗略切句（中英文标点都算）。"""
    return [s.strip() for s in SENT_SPLIT_RE.split(text) if s.strip()]


def _shingle_dup_ratio(text, k=12, sample_limit=300000):
    """k 字滑窗重复率，用于检测注水 / 复读。超长文本抽样计算。"""
    t = re.sub(r"\s+", "", text)
    if len(t) > sample_limit:
        step = max(1, len(t) // 3)
        chunk = sample_limit // 3
        t = t[:chunk] + t[step:step + chunk] + t[2 * step:2 * step + chunk]
    if len(t) < k * 4:
        return 0.0, 0
    seen = set()
    dup = 0
    total = 0
    for i in range(len(t) - k):
        s = t[i:i + k]
        total += 1
        if s in seen:
            dup += 1
        else:
            seen.add(s)
    return (dup / float(total) if total else 0.0), total


def _basic_stats(text, raw_text):
    """文本概况统计。"""
    lines = [l.strip() for l in text.split("\n") if l.strip()]
    # 段落判定：中文 TXT 常见"一行一段"，英文/排过版的靠空行分段
    blocks = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    if lines:
        lens = sorted(len(l) for l in lines)
        median_len = lens[len(lens) // 2]
    else:
        median_len = 0
    if lines and median_len <= 120:
        paragraphs = lines
    else:
        paragraphs = blocks if blocks else lines
    sents = _sentences(text)

    cjk = sum(1 for ch in text if CJK_RE.match(ch))
    latin_words = LATIN_WORD_RE.findall(text)
    digits = sum(1 for ch in text if ch.isdigit())
    punct_chars = [ch for ch in text if ch in PUNCT_SET]
    distinct_cjk = len(set(ch for ch in text if CJK_RE.match(ch)))

    dialogue_chars = sum(len(m.group(0)) for m in DIALOG_RE.finditer(text))

    sent_lens = [len(s) for s in sents]
    para_lens = [len(p) for p in paragraphs]

    avg_sent = (sum(sent_lens) / float(len(sent_lens))) if sent_lens else 0.0
    if len(sent_lens) > 1:
        mean = avg_sent
        var = sum((x - mean) ** 2 for x in sent_lens) / float(len(sent_lens) - 1)
        sent_std = math.sqrt(var)
    else:
        sent_std = 0.0
    avg_para = (sum(para_lens) / float(len(para_lens))) if para_lens else 0.0

    chapters = [l for l in lines if len(l) <= 40 and CHAPTER_RE.match(l)]
    all_para_lens = [len(p) for p in re.split(r"\n", text) if p.strip()]

    return {
        "chars": len(raw_text),
        "chars_nospace": len(re.sub(r"\s", "", text)),
        "cjk": cjk,
        "distinct_cjk": distinct_cjk,
        "latin_words": len(latin_words),
        "distinct_latin": len(set(w.lower() for w in latin_words)),
        "digits": digits,
        "punct": len(punct_chars),
        "punct_types": len(set(punct_chars)),
        "para_list": paragraphs,
        "paragraphs": len(paragraphs),
        "lines": len(all_para_lens),
        "sentences": len(sents),
        "sent_lens": sent_lens,
        "avg_sent": avg_sent,
        "sent_std": sent_std,
        "max_sent": max(sent_lens) if sent_lens else 0,
        "avg_para": avg_para,
        "max_para": max(para_lens) if para_lens else 0,
        "long_para_ratio": (sum(1 for x in para_lens if x > 1000) / float(len(para_lens))
                            if para_lens else 0.0),
        "dialogue_ratio": (dialogue_chars / float(cjk) if cjk else 0.0),
        "chapters": len(chapters),
        "long_sent_ratio": (sum(1 for x in sent_lens if x > 60) / float(len(sent_lens))
                            if sent_lens else 0.0),
        "read_minutes": max(0.0, cjk / 400.0),
        "sent_list": sents,
    }


def _dim_structure(text, st):
    """维度一：结构完整度。看章节划分与段落组织。"""
    detail = []
    if st["cjk"] >= 5000:
        chapter_score = lerp(st["chapters"], 0, 10, 0.20, 1.0)
        if st["chapters"] == 0:
            detail.append(("章节 / 小节标记", "0 处",
                           "长篇文本没有任何章节划分，结构感较弱"))
        elif st["chapters"] < 3:
            detail.append(("章节 / 小节标记", "%d 处" % st["chapters"],
                           "章节偏少，建议按内容分段分章"))
        else:
            detail.append(("章节 / 小节标记", "%d 处" % st["chapters"],
                           "章节划分清晰，便于阅读与检索"))
    else:
        chapter_score = 0.88 if st["chapters"] >= 1 else 0.76
        detail.append(("章节 / 小节标记", "%d 处" % st["chapters"],
                       "短篇文本对章节要求不高" if st["chapters"] < 1
                       else "短篇但有分段标题，结构意识好"))

    if st["paragraphs"] <= 0:
        para_score = 0.15
        detail.append(("段落数", "0", "未识别到有效段落"))
    else:
        paras = st["para_list"]
        good = sum(1 for p in paras if 10 <= len(p) <= 500)
        para_score = clamp(good / float(len(paras)) * 1.05)
        if st["cjk"] > 2000 and st["paragraphs"] < 3:
            para_score *= 0.5
            detail.append(("段落数", fmt_int(st["paragraphs"]),
                           "整篇几乎没有分段，阅读负担重"))
        else:
            detail.append(("段落数", fmt_int(st["paragraphs"]),
                           "平均每段 %d 字" % round(st["avg_para"])))
        para_score = clamp(para_score - 0.5 * st["long_para_ratio"])
        if st["long_para_ratio"] > 0.05:
            detail.append(("超长段落（>1000 字）", "%.1f%%" % (st["long_para_ratio"] * 100),
                           "存在大段文字墙，建议拆分"))

    detail.append(("最长段落", fmt_int(st["max_para"]) + " 字", ""))
    detail.append(("平均段长", "%.0f 字" % st["avg_para"], ""))
    ratio = clamp(0.45 * chapter_score + 0.55 * para_score)
    return ratio, detail


def _dim_richness(text, st):
    """维度二：文采词汇。用字丰富度（Heaps 定律校正）+ 词语多样性。"""
    detail = []
    n = st["cjk"]
    d = st["distinct_cjk"]
    if n >= 30:
        # Heaps 定律：中文文本"不重复汉字数"随篇幅亚线性增长
        expected = min(55.1 * (n ** 0.294), 0.80 * n)
        heap_ratio = d / max(expected, 1.0)
        hanzi_score = clamp((heap_ratio - 0.40) / 0.70)
        detail.append(("不重复汉字数", fmt_int(d),
                       "篇幅校正后期望约 %s 字" % fmt_int(round(expected))))
        detail.append(("用字丰富度", "%.2f（1.00 为基准）" % heap_ratio,
                       "越高说明用词越不单调"))
    else:
        hanzi_score = 0.7
        heap_ratio = 1.0
        detail.append(("不重复汉字数", fmt_int(d), "文本过短，仅供参考"))

    if st["latin_words"] >= 200:
        ttr = st["distinct_latin"] / float(st["latin_words"])
        latin_score = clamp(lerp(ttr, 0.18, 0.45, 0.25, 1.0))
        detail.append(("西文词汇多样度 (TTR)", "%.2f" % ttr, "越高越不重复"))
        ratio = clamp(0.7 * hanzi_score + 0.3 * latin_score)
    else:
        ratio = hanzi_score

    detail.append(("数字占比", "%.2f%%" % (st["digits"] / float(max(st["chars"], 1)) * 100),
                   "" if st["digits"] / float(max(st["chars"], 1)) < 0.15
                   else "数字比例偏高，可能夹带表格/订单等非正文内容"))
    return clamp(ratio), detail


def _dim_readability(text, st):
    """维度三：可读易读。句长、长句比例、标点多样性。"""
    detail = []
    L = st["avg_sent"]
    if L <= 0:
        len_score = 0.2
    elif L < 6:
        len_score = 0.45
    elif L < 10:
        len_score = lerp(L, 6, 10, 0.45, 0.95)
    elif L <= 40:
        len_score = 1.0
    elif L <= 60:
        len_score = lerp(L, 40, 60, 1.0, 0.55)
    else:
        len_score = 0.35
    detail.append(("平均句长", "%.1f 字" % L,
                   "中文书面语 10~40 字较舒适" if 10 <= L <= 40 else
                   ("句子偏短碎" if 0 < L < 10 else "句子偏长，读起来吃力")))

    long_pen = clamp(st["long_sent_ratio"] * 2.2)
    detail.append(("超长句（>60 字）占比", "%.1f%%" % (st["long_sent_ratio"] * 100),
                   "长句过多会显著降低可读性" if long_pen > 0.3 else "长句控制得当"))

    pd = st["punct_types"]
    punct_score = clamp(lerp(pd, 3, 12, 0.3, 1.0))
    detail.append(("标点种类", "%d 种" % pd,
                   "标点单调，行文节奏平淡" if pd < 6 else "标点使用有变化"))

    if st["cjk"] > 3000:
        dr = st["dialogue_ratio"]
        if dr < 0.02:
            detail.append(("对话占比", "%.1f%%" % (dr * 100), "几乎没有对话，偏说明性文字"))
        else:
            detail.append(("对话占比", "%.1f%%" % (dr * 100), "对话推动了叙事节奏"))

    detail.append(("句长标准差", "%.1f" % st["sent_std"],
                   "句长有变化，节奏不呆板" if st["sent_std"] > 8 else "句式较为单一"))

    ratio = clamp(0.5 * len_score + 0.22 * (1.0 - long_pen) + 0.18 * punct_score
                  + 0.10 * clamp(st["sent_std"] / 20.0))
    return ratio, detail


def _dim_cleanliness(text, st):
    """维度四：文本规范。乱码、广告灌水、异常符号、标点滥用。"""
    detail = []
    n = max(len(text), 1)
    garble = text.count("\ufffd")
    ctrl = sum(1 for ch in text if ord(ch) < 32 and ch not in "\r\n\t")
    rare = sum(1 for ch in text if is_rare_char(ch))
    weird = 0
    for ch in text:
        if ch.isspace() or ch in PUNCT_SET:
            continue
        if CJK_RE.match(ch) or ch.isalnum():
            continue
        weird += 1
    spam = SPAM_RE.findall(text)
    runs = REPEAT_PUNCT_RE.findall(text)

    p = 0.0
    p += min(0.45, (garble + ctrl) / float(n) * 25.0)
    p += min(0.30, rare / float(n) * 12.0)
    per_10k = max(n / 10000.0, 0.5)
    p += min(0.35, len(spam) / per_10k * 0.05)
    p += min(0.15, len(runs) / per_10k * 0.04)
    p += min(0.20, weird / float(n) * 6.0)
    ratio = clamp(1.0 - min(1.0, p))

    detail.append(("乱码 / 替换符", fmt_int(garble + ctrl),
                   "存在乱码，编码可能识别错误" if (garble + ctrl) else "无乱码"))
    detail.append(("罕见/可疑字符", fmt_int(rare),
                   "偏高（常见于错误编码解码）" if rare / float(n) > 0.01 else "正常"))
    detail.append(("广告 / 网站推广痕迹", "%d 处" % len(spam),
                   "夹带推广信息，影响阅读体验" if spam else "未发现推广信息"))
    detail.append(("标点滥用（！！！/。。。。）", "%d 处" % len(runs),
                   "标点滥用较多" if runs else "标点使用规范"))
    detail.append(("异常符号占比", "%.3f%%" % (weird / float(n) * 100),
                   "异常符号偏多" if weird / float(n) > 0.01 else "正常"))
    return ratio, detail


def _dim_originality(text, st):
    """维度五：原创不注水。滑窗重复、复读句、重复段落。"""
    detail = []
    shingle_dup, total = _shingle_dup_ratio(text)

    norm_sents = []
    for s in _sentences(text):
        t = re.sub(r"[^\w\u4e00-\u9fff]", "", s)
        if len(t) >= 8:
            norm_sents.append(t)
    dup_sent = 0
    if norm_sents:
        counter = collections.Counter(norm_sents)
        dup_sent = sum(c - 1 for c in counter.values() if c > 1) / float(len(norm_sents))

    paras = [re.sub(r"\s+", "", p) for p in st["para_list"] if len(p.strip()) > 10]
    dup_para = 0.0
    if paras:
        pc = collections.Counter(paras)
        dup_para = sum(c - 1 for c in pc.values() if c > 1) / float(len(paras))

    pen = 0.0
    pen += min(0.55, shingle_dup * 8.0)
    pen += min(0.30, dup_sent * 1.5)
    pen += min(0.25, dup_para * 2.0)
    ratio = clamp(1.0 - min(1.0, pen))

    detail.append(("12 字滑窗重复率", "%.2f%%" % (shingle_dup * 100),
                   "重复明显，疑似复制粘贴/凑字数" if shingle_dup > 0.06 else "重复率正常"))
    detail.append(("复读句比例", "%.2f%%" % (dup_sent * 100),
                   "存在大量重复句子" if dup_sent > 0.08 else "句子基本不重复"))
    detail.append(("重复段落比例", "%.2f%%" % (dup_para * 100),
                   "有重复段落" if dup_para > 0.02 else "无重复段落"))
    detail.append(("滑窗样本量", fmt_int(total) + " 个", "超长文本按 30 万字抽样计算"))
    return ratio, detail


