# -*- coding: utf-8 -*-
"""量化指标引擎（纯标准库，完全离线）。

这里的每个指标都可以追溯到一篇文献或一个成熟开源实现的口径：

词汇丰富度
    - TTR / Herdan's C / Honoré's R / Yule's K / Simpson's D
      → LexicalRichness (MIT, https://github.com/LSYS/LexicalRichness)
    - MTLD（阈值 0.72）→ McCarthy & Jarvis (2010)
    - 字级 Shannon 熵 / Zipf 斜率 → AlphaReadabilityChinese 2.0 的 lexical_richness 口径

句法复杂度
    - 句长分布熵、分句密度、修饰语链条长度（"的"链）

篇章结构
    - 章节长度变异系数 CV、相邻句凝聚度（字 bigram 余弦）
      → ARC 2.0 的 cohesion

叙事学
    - 视角一致性、时间跨度标记密度、引语说话人归属
      → BookNLP (MIT) 的 speaker attribution 思路

修辞
    - 比喻/排比/反复/设问/反问/成语密度

阅读难度
    - 3500 常用字覆盖率、二三级字占比、生僻字比例、平均笔画、中文 Dale-Chall
      → 《通用规范汉字表》(2013)

冗余注水
    - gzip 压缩率、n-gram 重复、词频 Zipf 斜率

情感
    - 六种情感弧拟合（Reagan et al. 2016, EPJ Data Science）

设计原则：
    1. 全部 O(n) 单遍扫描，长文本按 sample_limit 抽样，绝不卡死 GUI；
    2. 每个指标返回 {"value": 数值, "n": 有效样本量}，无有效样本时 value=None；
    3. 不 import 第三方库；词表/字表以纯文本放在 bookjudge/data/ 下，缺失时自动降级。
"""
from __future__ import annotations

import gzip
import io
import math
import os
import re
from collections import Counter

# ----------------------------------------------------------------------------
# 一、数据表加载（带缓存，缺失时静默降级）
# ----------------------------------------------------------------------------

_DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")

_CACHE = {}

_CJK_CHAR_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")


def _load_text(name):
    """读 data/ 下的纯文本表，失败返回空字符串（表缺失则相关指标自动跳过）。"""
    if name in _CACHE:
        return _CACHE[name]
    txt = ""
    path = os.path.join(_DATA_DIR, name)
    try:
        with io.open(path, "r", encoding="utf-8") as f:
            txt = f.read()
    except Exception:
        txt = ""
    _CACHE[name] = txt
    return txt


def level1_chars():
    """《通用规范汉字表》一级字表（3500 常用字）。"""
    if "l1" not in _CACHE:
        _CACHE["l1"] = frozenset(_load_text("chars_level1.txt"))
    return _CACHE["l1"]


def level2_chars():
    """二级字表（3000 字）。"""
    if "l2" not in _CACHE:
        _CACHE["l2"] = frozenset(_load_text("chars_level2.txt"))
    return _CACHE["l2"]


def idiom_set():
    """四字成语集合（29502 条，来自 chinese-xinhua）。"""
    if "idioms" not in _CACHE:
        raw = _load_text("idioms.txt")
        _CACHE["idioms"] = frozenset(x.strip() for x in raw.split("\n") if len(x.strip()) == 4)
    return _CACHE["idioms"]


def data_available():
    """返回各数据表是否加载成功，用于界面提示。"""
    return {
        "level1": len(level1_chars()),
        "level2": len(level2_chars()),
        "idioms": len(idiom_set()),
    }


# ----------------------------------------------------------------------------
# 二、小工具
# ----------------------------------------------------------------------------

def _safe_div(a, b, default=0.0):
    return (a / float(b)) if b else default


def _entropy(counts):
    """Shannon 熵（bit）与归一化熵。"""
    total = float(sum(counts))
    if total <= 0 or len(counts) < 2:
        return 0.0, 0.0
    h = 0.0
    for c in counts:
        if c > 0:
            p = c / total
            h -= p * math.log(p, 2)
    mx = math.log(len(counts), 2)
    return h, _safe_div(h, mx)


def _cv(values):
    """变异系数 σ/μ。"""
    if len(values) < 2:
        return 0.0
    mean = sum(values) / float(len(values))
    if mean <= 0:
        return 0.0
    var = sum((x - mean) ** 2 for x in values) / float(len(values) - 1)
    return math.sqrt(var) / mean


def _pearson(xs, ys):
    n = min(len(xs), len(ys))
    if n < 3:
        return 0.0
    xs, ys = xs[:n], ys[:n]
    mx = sum(xs) / float(n)
    my = sum(ys) / float(n)
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    dx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    dy = math.sqrt(sum((y - my) ** 2 for y in ys))
    if dx <= 0 or dy <= 0:
        return 0.0
    return max(-1.0, min(1.0, num / (dx * dy)))


def _resample(values, k):
    """把序列线性重采样到 k 个点。"""
    n = len(values)
    if n == 0:
        return []
    if n == k:
        return list(values)
    out = []
    for i in range(k):
        pos = i * (n - 1) / float(max(k - 1, 1))
        lo = int(math.floor(pos))
        hi = min(lo + 1, n - 1)
        frac = pos - lo
        out.append(values[lo] * (1 - frac) + values[hi] * frac)
    return out


# ----------------------------------------------------------------------------
# 三、词汇丰富度（需要 token 序列）
# ----------------------------------------------------------------------------

def _mtld_one(tokens, threshold=0.72):
    factors = 0.0
    types = set()
    count = 0
    for tk in tokens:
        count += 1
        types.add(tk)
        if count and (len(types) / float(count)) < threshold:
            factors += 1.0
            types = set()
            count = 0
    if count > 0:
        factors += (1.0 - len(types) / float(count)) / (1.0 - threshold)
    return _safe_div(len(tokens), factors)


def _yule_k(tokens):
    n = len(tokens)
    if n < 2:
        return 0.0
    freq = Counter(tokens)
    hist = Counter(freq.values())
    s = sum((i ** 2) * v for i, v in hist.items())
    return 10000.0 * (s - n) / float(n * n)


def _simpson_d(tokens):
    n = len(tokens)
    if n < 2:
        return 0.0
    freq = Counter(tokens)
    num = sum(c * (c - 1) for c in freq.values())
    return _safe_div(num, n * (n - 1))


def _msttr(tokens, window=50):
    """MSTTR：按固定窗口（50 字）切段求 TTR 再平均，抵消篇幅对 TTR 的影响。"""
    w = len(tokens)
    if w < window * 2:
        return None
    ttrs = []
    for i in range(0, w - window + 1, window):
        seg = tokens[i:i + window]
        ttrs.append(len(set(seg)) / float(window))
    if not ttrs:
        return None
    return sum(ttrs) / float(len(ttrs))


def _maas(tokens):
    """Maas a² = (ln N − ln V) / ln²N —— 越小说明词汇越分散（LexicalRichness）。"""
    n = len(tokens)
    if n < 50:
        return None
    v = len(set(tokens))
    if v < 2:
        return 0.0
    ln = math.log(n)
    if ln <= 0:
        return None
    return (ln - math.log(v)) / (ln * ln)


def lexical_metrics(tokens, limit=200000):
    """词汇丰富度：TTR 家族 + MTLD + MSTTR + Maas + Yule's K + Simpson's D。

    tokens 可以是「词」也可以是「字」——两种口径的绝对值不可互比，
    调用方需在展示时说明口径。
    """
    toks = tokens[:limit]
    w = len(toks)
    if w < 30:
        return {"ttr": None, "herdan": None, "honore": None, "msttr": None,
                "maas": None, "yule_k": None, "simpson_d": None,
                "mtld": None, "n": w}
    t = len(set(toks))
    ttr = _safe_div(t, w)
    return {
        "ttr": ttr,
        # Herdan's C：比裸 TTR 稳定，长文本可用
        "herdan": _safe_div(math.log(t), math.log(w)) if t > 1 else 0.0,
        # Honoré's R：文本越长越稳，适合长篇
        "honore": 100.0 * math.log(w) / (1.0 - ttr) if ttr < 1.0 else 0.0,
        "yule_k": _yule_k(toks),
        "simpson_d": _simpson_d(toks),
        # MTLD：对长度最不敏感，长篇首选
        "mtld": (_mtld_one(toks) + _mtld_one(toks[::-1])) / 2.0,
        # MSTTR / Maas：LexicalRichness 里另外两个「抗长度」口径
        "msttr": _msttr(toks),
        "maas": _maas(toks),
        "n": w,
    }


def char_entropy(text, limit=200000):
    """字级 Shannon 熵（bit）与归一化熵 —— 无需分词。"""
    chars = [ch for ch in text[:limit] if _CJK_CHAR_RE.match(ch)]
    if len(chars) < 30:
        return {"entropy": None, "entropy_norm": None, "n": len(chars)}
    h, hn = _entropy(Counter(chars).values())
    return {"entropy": h, "entropy_norm": hn, "n": len(chars)}


def zipf_slope(tokens, limit=200000):
    """词频 Zipf 斜率：log(rank) 对 log(freq) 的线性回归斜率，健康文本约 -1。"""
    toks = tokens[:limit]
    if len(toks) < 100:
        return {"zipf_slope": None, "zipf_r2": None, "n": len(toks)}
    freq = Counter(toks)
    top = freq.most_common(min(len(freq), 5000))
    xs = [math.log(i + 1) for i in range(len(top))]
    ys = [math.log(c) for _, c in top]
    n = len(xs)
    mx = sum(xs) / float(n)
    my = sum(ys) / float(n)
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx <= 0:
        return {"zipf_slope": None, "zipf_r2": None, "n": len(toks)}
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    slope = sxy / sxx
    intercept = my - slope * mx
    ss_tot = sum((y - my) ** 2 for y in ys)
    ss_res = sum((y - (slope * x + intercept)) ** 2 for x, y in zip(xs, ys))
    r2 = 1.0 - _safe_div(ss_res, ss_tot) if ss_tot > 0 else 0.0
    return {"zipf_slope": slope, "zipf_r2": r2, "n": len(toks)}


# ----------------------------------------------------------------------------
# 四、句法复杂度
# ----------------------------------------------------------------------------

_CLAUSE_PUNCT = "，,、；;：:"


def syntax_metrics(st, text):
    """句法复杂度：句长分布熵、分句密度、修饰链长度。"""
    lens = st.get("sent_lens") or []
    out = {"sent_entropy": None, "sent_entropy_norm": None,
           "clause_per_sent": None, "modifier_chain": None,
           "sent_cv": None}
    if len(lens) >= 10:
        # 句长按 5 字分箱后算熵，反映句式长短是否多样
        bins = Counter(min(int(x / 5), 24) for x in lens)
        h, hn = _entropy(bins.values())
        out["sent_entropy"] = h
        out["sent_entropy_norm"] = hn
        out["sent_cv"] = _cv(lens)
    sents = st.get("sent_list") or []
    if sents:
        sample = sents[:20000]
        clause = sum(1 + sum(1 for ch in s if ch in _CLAUSE_PUNCT) for s in sample)
        out["clause_per_sent"] = _safe_div(clause, len(sample))
    cjk = max(st.get("cjk", 0), 1)
    # "的"链：连续出现多个"的"的句子，说明修饰语层层叠加
    text_cap = text[:300000]
    chain = 0
    run = 0
    for ch in text_cap:
        if ch == "的":
            run += 1
            if run >= 2:
                chain += 1
        else:
            run = 0
    out["modifier_chain"] = _safe_div(chain, cjk) * 1000.0
    return out


# ----------------------------------------------------------------------------
# 五、篇章结构
# ----------------------------------------------------------------------------

def _bigram_vec(s):
    s = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]", "", s)
    if len(s) < 2:
        return Counter([s]) if s else Counter()
    return Counter(s[i:i + 2] for i in range(len(s) - 1))


def _cos(a, b):
    if not a or not b:
        return 0.0
    dot = 0
    for k, v in a.items():
        w = b.get(k)
        if w:
            dot += v * w
    na = math.sqrt(sum(v * v for v in a.values()))
    nb = math.sqrt(sum(v * v for v in b.values()))
    return _safe_div(dot, na * nb)


def cohesion(sents, limit=600):
    """相邻句凝聚度：字 bigram 余弦相似度的均值（ARC 2.0 的 cohesion 字级近似）。"""
    ss = [s for s in sents[:limit] if len(s) >= 4]
    if len(ss) < 5:
        return {"cohesion": None, "n": len(ss)}
    sims = []
    prev = _bigram_vec(ss[0])
    for s in ss[1:]:
        cur = _bigram_vec(s)
        sims.append(_cos(prev, cur))
        prev = cur
    # 去除稀疏的零值，只留"真正连得上"的邻接对
    live = [x for x in sims if x > 0.01]
    return {"cohesion": (sum(live) / float(len(live)) if live else 0.0),
            "cohesion_ratio": _safe_div(len(live), len(sims)),
            "n": len(sims)}


def chapter_metrics(text, limit=400000):
    """章节长度均衡度：各章字数序列的变异系数。"""
    from .constants import CHAPTER_RE
    lines = text[:limit].split("\n")
    marks = [i for i, l in enumerate(lines) if len(l.strip()) <= 40 and CHAPTER_RE.match(l.strip())]
    if len(marks) < 3:
        return {"chapter_cv": None, "chapter_balance": None, "n_chapters": len(marks)}
    sizes = []
    for a, b in zip(marks, marks[1:]):
        seg = "".join(lines[a:b])
        sizes.append(len(_CJK_CHAR_RE.findall(seg)))
    sizes = [s for s in sizes if s > 0]
    if len(sizes) < 2:
        return {"chapter_cv": None, "chapter_balance": None, "n_chapters": len(marks)}
    cv = _cv(sizes)
    # 均衡度：CV=0 得 1.0，CV>=1.2 得 0
    return {"chapter_cv": cv,
            "chapter_balance": max(0.0, min(1.0, 1.0 - cv / 1.2)),
            "n_chapters": len(marks)}


def paragraph_metrics(st):
    """段落长度熵。"""
    paras = st.get("para_list") or []
    if len(paras) < 10:
        return {"para_entropy": None, "para_entropy_norm": None, "n": len(paras)}
    bins = Counter(min(int(len(p) / 50), 30) for p in paras)
    h, hn = _entropy(bins.values())
    return {"para_entropy": h, "para_entropy_norm": hn, "n": len(paras)}


# ----------------------------------------------------------------------------
# 六、叙事学指标
# ----------------------------------------------------------------------------

_TIME_WORDS = (
    "次日", "翌日", "三天后", "数日后", "多年后", "片刻", "良久", "须臾",
    "转眼", "霎时", "霎时间", "此时", "彼时", "从前", "后来", "当初", "如今",
    "翌年", "半晌", "俄顷", "旋即", "少顷", "未几", "须臾间", "弹指间",
    "一炷香", "一袋烟", "隔日", "隔天", "当夜", "当天", "天亮", "入夜",
    "黄昏", "黎明", "清早", "傍晚", "深夜", "午夜", "子时", "次日清晨",
)
_VIEW_FIRST = ("我", "我们", "咱们", "咱")
_VIEW_THIRD = ("他", "她", "他们", "她们", "其")

_QUOTE_RE = re.compile(r"[“\"『「]([^”\"』」]{1,300})[”\"』」]")


def perspective_metrics(text, limit=400000):
    """视角一致性：分章统计第一人称 vs 第三人称代词，取主视角一致率。"""
    from .constants import CHAPTER_RE
    body = text[:limit]
    lines = body.split("\n")
    marks = [i for i, l in enumerate(lines) if len(l.strip()) <= 40 and CHAPTER_RE.match(l.strip())]
    if len(marks) < 4:
        # 无章节时退化成"按 5000 字分块"
        blocks = [body[i:i + 5000] for i in range(0, len(body), 5000)]
    else:
        blocks = ["".join(lines[a:b]) for a, b in zip(marks, marks[1:])]
        blocks = [b for b in blocks if len(b) >= 200]
    if len(blocks) < 2:
        return {"perspective_consistency": None, "perspective_flips": None,
                "n_blocks": len(blocks)}

    views = []
    for b in blocks:
        f = sum(b.count(w) for w in _VIEW_FIRST)
        t = sum(b.count(w) for w in _VIEW_THIRD)
        if f + t < 5:
            continue
        views.append("1" if f > t * 1.15 else ("3" if t > f * 1.15 else "mix"))
    if len(views) < 2:
        return {"perspective_consistency": None, "perspective_flips": None,
                "n_blocks": len(views)}
    dominant = Counter(views).most_common(1)[0][1]
    flips = sum(1 for a, b in zip(views, views[1:]) if a != b)
    return {
        "perspective_consistency": dominant / float(len(views)),
        "perspective_flips": flips,
        "n_blocks": len(views),
        "dominant": Counter(views).most_common(1)[0][0],
    }


def timespan_metrics(text):
    """时间跨度标记词密度（每千字）。"""
    cjk = max(len(_CJK_CHAR_RE.findall(text[:400000])), 1)
    cap = text[:400000]
    hits = sum(cap.count(w) for w in _TIME_WORDS)
    return {"timespan_density": hits / float(cjk) * 1000.0, "timespan_hits": hits}


def speech_metrics(text, characters):
    """引语说话人归属：统计每个角色的台词分布（BookNLP speaker attribution 的规则近似）。"""
    if not characters:
        return {"speech_total": 0, "speech_ratio": 0.0, "speech_by_char": []}
    names = [c.get("name") if isinstance(c, dict) else str(c) for c in characters]
    names = [n for n in names if n and len(n) >= 2][:24]
    if not names:
        return {"speech_total": 0, "speech_ratio": 0.0, "speech_by_char": []}
    cap = text[:400000]
    by = Counter()
    total = 0
    for m in _QUOTE_RE.finditer(cap):
        total += 1
        start = max(0, m.start() - 30)
        window = cap[start:m.end() + 30]
        best = None
        best_pos = -1
        for n in names:
            p = window.rfind(n)
            if p > best_pos:
                best_pos = p
                best = n
        if best:
            by[best] += 1
    rows = [{"name": k, "count": v} for k, v in by.most_common(10)]
    return {"speech_total": total,
            "speech_attributed": sum(by.values()),
            "speech_ratio": _safe_div(sum(by.values()), total),
            "speech_by_char": rows}


# ----------------------------------------------------------------------------
# 七、修辞指标
# ----------------------------------------------------------------------------

_SIMILE_MARKS = ("像", "好像", "如同", "仿佛", "宛如", "犹如", "好似", "恰似",
                 "宛若", "恍若", "似的", "一般无二", "好比", "一如")
_RHET_Q = ("难道", "岂", "何尝", "莫非", "怎不", "焉能", "岂不", "何曾")
_ASK_MARKS = ("吗", "呢", "么", "不成")


def rhetoric_metrics(st, text):
    """修辞：比喻 / 排比 / 反复 / 设问 / 反问 / 成语密度。"""
    cap = text[:400000]
    cjk = max(st.get("cjk", 0), 1)
    per_k = 1000.0 / cjk

    simile = sum(cap.count(w) for w in _SIMILE_MARKS)

    # 排比：连续 >=3 句，长度接近且句首两字相同（或句中都带同一结构标记）
    sents = (st.get("sent_list") or [])[:8000]
    parallel = 0
    i = 0
    while i + 2 < len(sents):
        win = sents[i:i + 3]
        lens = [len(s) for s in win]
        if min(lens) >= 4 and (max(lens) - min(lens)) <= 3:
            heads = set(s[:2] for s in win)
            marks = set()
            for s in win:
                for mk in ("是", "像", "为了", "不", "总", "都"):
                    if mk in s:
                        marks.add(mk)
            if len(heads) == 1 or len(marks) >= 1:
                parallel += 1
                i += 3
                continue
        i += 1

    # 反复：3-gram 重复率（先剔除高频虚词，避免"的了的"误报）
    clean = re.sub(r"[的了着过是在有和与就都也还而且这那你我他她它们]", "", cap)
    grams = [clean[i:i + 3] for i in range(0, max(len(clean) - 2, 0))]
    rep = 0.0
    if len(grams) >= 200:
        c = Counter(grams)
        rep = _safe_div(sum(v - 1 for v in c.values() if v > 1), len(grams))

    # 设问：句末问号 + 疑问词
    asked = sum(1 for s in sents if s.endswith(("？", "?")) and any(w in s for w in _ASK_MARKS))
    # 反问：反问词 + 问号
    retort = sum(1 for s in sents if s.endswith(("？", "?")) and any(w in s for w in _RHET_Q))

    # 成语：4-gram 命中成语表
    ids = idiom_set()
    idiom_hits = 0
    if ids:
        pure = re.sub(r"[^\u4e00-\u9fff]", "", cap)
        for i in range(0, max(len(pure) - 3, 0)):
            if pure[i:i + 4] in ids:
                idiom_hits += 1

    return {
        "simile_density": simile * per_k,
        "parallel_count": parallel,
        "parallel_density": parallel * per_k,
        "repeat_ratio": rep,
        "question_asked": asked,
        "question_retort": retort,
        "idiom_hits": idiom_hits,
        "idiom_density": idiom_hits * per_k,
    }


# ----------------------------------------------------------------------------
# 八、阅读难度（需要《通用规范汉字表》）
# ----------------------------------------------------------------------------

def difficulty_metrics(text, limit=400000):
    """常用字覆盖率、生僻字比例、平均笔画代理、中文 Dale-Chall。"""
    chars = _CJK_CHAR_RE.findall(text[:limit])
    n = len(chars)
    if n < 50:
        return {"l1_cover": None, "l2_ratio": None, "rare_ratio": None,
                "dale_chall": None, "n": n}
    l1 = level1_chars()
    l2 = level2_chars()
    if not l1:
        return {"l1_cover": None, "l2_ratio": None, "rare_ratio": None,
                "dale_chall": None, "n": n}
    cnt = Counter(chars)
    in_l1 = sum(c for ch, c in cnt.items() if ch in l1)
    in_l2 = sum(c for ch, c in cnt.items() if ch in l2 and ch not in l1)
    if l2:
        rare = sum(c for ch, c in cnt.items() if ch not in l1 and ch not in l2)
    else:
        rare = max(0, n - in_l1 - in_l2)
    cover = _safe_div(in_l1, n)
    # 中文 Dale-Chall 改造：音节→词长不适用，改用常用字覆盖率作 PDW
    pdw = (1.0 - cover) * 100.0
    return {
        "l1_cover": cover,
        "l2_ratio": _safe_div(in_l2, n),
        "rare_ratio": _safe_div(rare, n),
        "dale_chall": 0.1579 * pdw + 3.6365,
        # 数字密度：数据/年份/编号堆积会打断阅读节奏
        "digit_density": _safe_div(sum(1 for ch in text[:limit] if ch.isdigit()), n) * 1000.0,
        "n": n,
    }


# ----------------------------------------------------------------------------
# 九、冗余 / 注水
# ----------------------------------------------------------------------------

def redundancy_metrics(text, limit=300000):
    """gzip 压缩率：越低越重复。对"注水"比 n-gram 更抗改写。"""
    body = text[:limit]
    if len(body) < 500:
        return {"gzip_ratio": None, "n": len(body)}
    try:
        raw = body.encode("utf-8")
        comp = gzip.compress(raw, 6)
        return {"gzip_ratio": _safe_div(len(comp), len(raw)), "n": len(body)}
    except Exception:
        return {"gzip_ratio": None, "n": len(body)}


# ----------------------------------------------------------------------------
# 十、情感弧型（Reagan et al. 2016 六种基本形状）
# ----------------------------------------------------------------------------

ARC_TEMPLATES = [
    ("rags_to_riches", "白手起家型（持续上升）",
     lambda t: t),
    ("tragedy", "悲剧型（持续下降）",
     lambda t: 1.0 - t),
    ("man_in_a_hole", "绝境逢生型（V 形：降-升）",
     lambda t: abs(2.0 * t - 1.0)),
    ("icarus", "伊卡洛斯型（倒 V：升-降）",
     lambda t: 1.0 - abs(2.0 * t - 1.0)),
    ("cinderella", "灰姑娘型（升-降-升）",
     lambda t: (1.0 - abs(2.0 * t - 1.0)) if t < 0.5 else abs(2.0 * t - 1.0)),
    ("oedipus", "俄狄浦斯型（降-升-降）",
     lambda t: abs(2.0 * t - 1.0) if t < 0.5 else (1.0 - abs(2.0 * t - 1.0))),
]

ARC_POINTS = 50


def fit_arc(values):
    """把情感序列拟合到六种基本弧型，返回最佳匹配与全部相关系数。

    values: [-1, 1] 区间的情感值序列（任意长度）。
    """
    if not values or len(values) < 8:
        return {"best": None, "best_name": "", "best_r": 0.0, "all": [],
                "shape": "", "n": len(values or [])}
    ys = _resample([float(v) for v in values], ARC_POINTS)
    # 归一化到 [0,1]，便于与模板做 Pearson 相关
    lo, hi = min(ys), max(ys)
    span = hi - lo
    if span < 1e-6:
        return {"best": None, "best_name": "", "best_r": 0.0, "all": [],
                "shape": "情感几乎无起伏", "n": len(values)}
    zs = [(y - lo) / span for y in ys]
    ts = [i / float(ARC_POINTS - 1) for i in range(ARC_POINTS)]

    scored = []
    for key, name, fn in ARC_TEMPLATES:
        tmpl = [fn(t) for t in ts]
        r = _pearson(zs, tmpl)
        scored.append({"key": key, "name": name, "r": r})
    scored.sort(key=lambda x: -x["r"])
    best = scored[0]
    return {
        "best": best["key"],
        "best_name": best["name"],
        "best_r": best["r"],
        "all": scored,
        "shape": "%s（吻合度 r=%.2f）" % (best["name"], best["r"]),
        "swing": span,
        "n": len(values),
    }


# ----------------------------------------------------------------------------
# 十一、总入口
# ----------------------------------------------------------------------------

def emotion_metrics(emo, st=None):
    """情感张力组：振幅 / 波动 / 弧线吻合度 / 阴阳句密度。

    这组完全依赖 emotion.py 的逐句结果，不需要额外扫描。
    """
    if not emo:
        return {"emo_swing": None, "emo_std": None, "arc_fit": None,
                "yin_density": None, "arc": None}
    scores = [float(x) for x in (emo.get("sent_scores") or [])]
    out = {"emo_swing": None, "emo_std": None, "arc_fit": None,
           "yin_density": None}
    if len(scores) >= 8:
        lo, hi = min(scores), max(scores)
        # 情感值天然落在 [-1,1]，用 2.0 的跨度归一化，跨度越大越跌宕
        out["emo_swing"] = min(1.0, (hi - lo) / 2.0)
        m = sum(scores) / float(len(scores))
        var = sum((x - m) ** 2 for x in scores) / float(len(scores))
        out["emo_std"] = math.sqrt(var)
        arc = fit_arc(scores)
        out["arc"] = arc
        out["arc_fit"] = max(0.0, min(1.0, float(arc.get("best_r") or 0.0)))
    cjk = max(int((st or {}).get("cjk") or 0), 1)
    yin = int(emo.get("yin_total") or 0)
    if cjk >= 100:
        out["yin_density"] = yin / float(cjk) * 1000.0
    return out


# ----------------------------------------------------------------------------
# 十一、补充指标（v2.0：把「评价角度」从 36 个补到 50 个）
# ----------------------------------------------------------------------------

def sent_start_entropy(st):
    """句首两字分布熵：句式是否多样（开头全是「他/她/我」说明句式单调）。"""
    sents = (st.get("sent_list") or [])[:20000]
    heads = [s[:2] for s in sents if len(s) >= 4]
    if len(heads) < 30:
        return {"sent_start_entropy_norm": None, "n": len(heads)}
    h, hn = _entropy(Counter(heads).values())
    return {"sent_start_entropy_norm": hn, "n": len(heads)}


def clause_len_cv(st):
    """分句长度变异系数：长短小句交错才读得顺。"""
    sents = (st.get("sent_list") or [])[:8000]
    lens = []
    for s in sents:
        cur = 0
        for ch in s:
            if ch in _CLAUSE_PUNCT:
                if cur:
                    lens.append(cur)
                cur = 0
            else:
                cur += 1
        if cur:
            lens.append(cur)
    if len(lens) < 30:
        return {"clause_len_cv": None, "n": len(lens)}
    return {"clause_len_cv": _cv(lens), "clause_len_avg": sum(lens) / float(len(lens)),
            "n": len(lens)}


def short_para_ratio(st):
    """碎段占比：短于 15 字的段落比例。网文式「一句一段」过多会显得碎。"""
    paras = st.get("para_list") or []
    if len(paras) < 10:
        return {"short_para_ratio": None, "n": len(paras)}
    tiny = sum(1 for p in paras if len(p) < 15)
    return {"short_para_ratio": tiny / float(len(paras)), "n": len(paras)}


def emphatic_metrics(st):
    """感叹句密度与台词长度：情绪外放程度、对话是否啰嗦。"""
    sents = (st.get("sent_list") or [])[:8000]
    cjk = max(st.get("cjk", 0), 1)
    per_k = 1000.0 / cjk
    bang = sum(1 for s in sents if s.endswith(("！", "!")))
    return {"emphatic_density": bang * per_k, "emphatic_count": bang}


def quote_metrics(text):
    """引语长度与台词总量（配合 speech_metrics 看对话质感）。"""
    cap = text[:400000]
    quotes = [m.group(1) for m in _QUOTE_RE.finditer(cap)]
    if not quotes:
        return {"quote_len_avg": None, "quote_count": 0}
    lens = [len(q) for q in quotes]
    return {"quote_len_avg": sum(lens) / float(len(lens)),
            "quote_count": len(quotes)}


def rhetoric_variety(st, text):
    """修辞手法种类数：比喻/排比/反问/设问/感叹/成语 里用到了几种。"""
    sents = (st.get("sent_list") or [])[:8000]
    cap = text[:400000]
    hits = 0
    if any(w in cap for w in _SIMILE_MARKS):
        hits += 1
    if any(s.endswith(("？", "?")) and any(w in s for w in _RHET_Q) for s in sents):
        hits += 1
    if any(s.endswith(("？", "?")) and any(w in s for w in _ASK_MARKS) for s in sents):
        hits += 1
    if any(s.endswith(("！", "!")) for s in sents):
        hits += 1
    ids = idiom_set()
    if ids:
        pure = re.sub(r"[^\u4e00-\u9fff]", "", cap[:120000])
        if any(pure[i:i + 4] in ids for i in range(min(len(pure) - 3, 60000))):
            hits += 1
    return {"rhetoric_variety": hits}


def emo_dynamics(emo):
    """情感动力学：相邻句变化幅度（波动频率）与线性趋势斜率。"""
    scores = [float(x) for x in ((emo or {}).get("sent_scores") or [])]
    if len(scores) < 12:
        return {"emo_volatility": None, "emo_trend": None}
    diffs = [abs(b - a) for a, b in zip(scores, scores[1:])]
    vol = sum(diffs) / float(len(diffs))
    n = len(scores)
    xs = [i / float(n - 1) for i in range(n)]
    mx = sum(xs) / n
    my = sum(scores) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    slope = (sum((x - mx) * (y - my) for x, y in zip(xs, scores)) / sxx) if sxx else 0.0
    return {"emo_volatility": vol, "emo_trend": slope,
            "emo_trend_abs": abs(slope)}


def script_metrics(text, st):
    """文字混排与规范：外文词占比、广告残留、标点滥用。"""
    from .constants import REPEAT_PUNCT_RE, SPAM_RE
    cap = text[:400000]
    cjk = max(st.get("cjk", 0), 1)
    per_k = 1000.0 / cjk
    latin = sum(len(w) for w in re.findall(r"[A-Za-z]+", cap))
    return {
        "latin_ratio": latin / float(cjk + latin) if (cjk + latin) else 0.0,
        "spam_hits": len(SPAM_RE.findall(cap)),
        "repeat_punct_density": len(REPEAT_PUNCT_RE.findall(cap)) * per_k,
    }


def collect_metrics(text, st, emo=None, characters=None):
    """一次性算齐全部扩展指标。

    返回扁平 dict，键名即指标 key，值分两类：
        - 标量（float/int）：可直接展示
        - dict：含 value/n 等细节（此处统一展开成标量 + 旁边的 n 键）
    """
    out = {}
    cjk_chars = [ch for ch in text[:200000] if _CJK_CHAR_RE.match(ch)]

    # 字级（无需分词，永远可用）
    out.update(char_entropy(text))
    # 给 angles.py 一个统一前缀，避免 entropy_norm 这种过泛的名字撞车
    out["char_entropy_norm"] = out.get("entropy_norm")
    lex_char = lexical_metrics(cjk_chars)
    out["char_ttr"] = lex_char["ttr"]
    out["char_mtld"] = lex_char["mtld"]
    out["char_yule_k"] = lex_char["yule_k"]
    out["char_simpson_d"] = lex_char["simpson_d"]
    out["char_msttr"] = lex_char["msttr"]
    out["char_maas"] = lex_char["maas"]
    out.update(zipf_slope(cjk_chars))

    out.update(syntax_metrics(st, text))
    out.update(sent_start_entropy(st))
    out.update(clause_len_cv(st))
    out.update(cohesion(st.get("sent_list") or []))
    out.update(chapter_metrics(text))
    out.update(paragraph_metrics(st))
    out.update(short_para_ratio(st))
    out.update(perspective_metrics(text))
    out.update(timespan_metrics(text))
    out.update(rhetoric_metrics(st, text))
    out.update(emphatic_metrics(st))
    out.update(quote_metrics(text))
    out.update(rhetoric_variety(st, text))
    out.update(difficulty_metrics(text))
    out.update(redundancy_metrics(text))
    out.update(speech_metrics(text, characters or []))
    out.update(script_metrics(text, st))
    out.update(emotion_metrics(emo, st))
    out.update(emo_dynamics(emo))

    return out
