# -*- coding: utf-8 -*-
"""内容概览：章节切分、人物抽取、抽取式摘要（本地启发式）。"""
from __future__ import annotations

import collections
import math
import re

from .constants import (CJK_RE, CHAPTER_RE, _CHUNK_CHARS, _GENERIC_SUBJECTS,
                        _STOPWORDS, _SURNAMES, fmt_int)
from .scoring import _sentences

# ----------------------------------------------------------------------------
# 三（续）、内容概览引擎：章节 / 人物 / 抽取式摘要（本地启发式，零依赖）
# ----------------------------------------------------------------------------

# 超长文本（长篇/全本小说）的采样阈值：超过后按等距抽样，保证几十秒内出结果
_LONG_TEXT_CHARS = 600000
_SCORE_SENT_LIMIT = 14000


def _bigrams(s):
    """取相邻汉字二元组（仅统计同一处连续汉字段内，避免跨标点拼接）。"""
    runs = re.findall(r"[一-龥]+", s)
    out = []
    for run in runs:
        out.extend(run[i] + run[i + 1] for i in range(len(run) - 1))
    return out


def _split_chapters(text):
    """把正文切成若干"章"。有章节标记按标记切；否则按字数切块。"""
    lines = text.split("\n")
    marks = []
    for i, line in enumerate(lines):
        s = line.strip()
        if 1 <= len(s) <= 40 and CHAPTER_RE.match(s):
            marks.append((i, s))
    segments = []
    if len(marks) >= 2:
        for idx, (li, title) in enumerate(marks):
            end = marks[idx + 1][0] if idx + 1 < len(marks) else len(lines)
            body = "\n".join(lines[li:end])
            segments.append({"title": title, "text": body, "line": li})
    else:
        n = 1
        if len(text) > _CHUNK_CHARS:
            n = max(2, round(len(text) / _CHUNK_CHARS))
        if n == 1:
            segments.append({"title": "全文", "text": text, "line": 0})
        else:
            for k in range(n):
                body = text[k * _CHUNK_CHARS:(k + 1) * _CHUNK_CHARS]
                segments.append({"title": "第 %d 段" % (k + 1), "text": body, "line": 0})
    return segments


def _score_sentences(sentences):
    """用 TF-IDF 中心度给句子打分：既高频又跨章节独有（distinctive）的句子代表度最高，
    再叠加位置（开头章节权重略高）与长度归一，避免抽到口水句。"""
    tf = collections.Counter()
    for s in sentences:
        for b in _bigrams(s):
            if CJK_RE.match(b[0]) and not any(ch in _STOPWORDS for ch in b):
                tf[b] += 1
    # 把正文切成 ~25 块，统计每个二元组出现在多少块（df），得到 idf
    nb = max(1, min(25, len(sentences)))
    block_size = max(1, (len(sentences) + nb - 1) // nb)
    df = collections.Counter()
    for bi in range(nb):
        start = bi * block_size
        end = min(len(sentences), start + block_size)
        seen = set()
        for s in sentences[start:end]:
            for b in _bigrams(s):
                if CJK_RE.match(b[0]) and not any(ch in _STOPWORDS for ch in b):
                    seen.add(b)
        for b in seen:
            df[b] += 1
    idf = {b: math.log((nb + 1.0) / (c + 0.5)) for b, c in df.items()}
    n_sent = max(1, len(sentences))
    scores = []
    for idx, s in enumerate(sentences):
        if not s.strip():
            scores.append(0.0)
            continue
        wsum, cnt = 0.0, 0
        for b in _bigrams(s):
            if CJK_RE.match(b[0]) and not any(ch in _STOPWORDS for ch in b):
                wsum += tf[b] * idf.get(b, 0.0)
                cnt += 1
        L = len(s)
        length_factor = 1.0 if 14 <= L <= 110 else 0.5
        pos = 1.0 - 0.35 * (idx / float(max(1, n_sent - 1)))  # 开头略加权（lead bias）
        scores.append((wsum / max(1, cnt)) * pos * length_factor)
    return scores


def _clean_sent(s):
    """清洗抽出的句子：压空白、剥掉首尾残引号、去掉句首标点碎片。"""
    s = " ".join((s or "").split())
    s = s.replace('"', "")
    s = s.strip("　 \t\"“”'‘’")
    s = s.lstrip("，、；：。！？…—-·")
    return s.strip()



# ---- 人物抽取 --------------------------------------------------------------

# 人名末字几乎不会用到的字（动作 / 身体 / 助词 / 方位），用来剔除"高声""问话"这类假人名
_NAME_TAIL_BLOCK = set(
    "声手头眼口心身面脸上下来了着得地起开走跑看听闻问答道说笑叫喊骂嚷"
    "的之其们个只条张片些边处"
)

# 以姓氏字开头、但显然不是人名的常见词（高频误判的主要来源）
_NAME_BLACK = set("""
高兴 高原 高手 高度 高处 高大 高深 高个 高台 高墙 高呼
江湖 江南 江水 江面 江山 江边 江北 江河 江上 江中
白玉 白色 白云 白天 白发 白骨 白衣 白日 白眼 白气 白光 白净 白布
黄金 黄昏 黄沙 黄土 黄泉 黄色 黄光 黄毛
林中 林子 林木 林间 林边 林里 林外
方向 方才 方法 方式 方面 方圆 房间 房门 房子 房屋 房里 房外
石头 石块 石门 石板 石阶 石壁 石桥 石台
何处 何时 何必 何况 何等 何人 何止 何曾
马上 马路 马车 马蹄 马匹 马背
万一 万物 万般 万分 万丈
明白 明天 明日 明明 明年 明显
平静 平常 平生 平日 平淡 平稳 平缓
常常 常年 常年 常见
成为 成功 成人 成亲 成千
关系 关于 关心 关照 关门 关上
长江 长剑 长久 长处 长枪 长发
相信 相同 相对 相视 相遇 相望
安静 安全 安心 安稳 安排 安顿
冷冷 冷静 冷漠 冷淡 冷笑 冷眼
沙子 沙土 沙场 沙哑
花朵 花园 花瓣 花白
阿姨 阿爸 阿妈 阿婆 阿哥 阿妹
""".split())

_NAME_ANCHOR_RE = None


def _anchor_re():
    """候选名字的起点：百家姓单字，外加"阿X"这种口语称呼。"""
    global _NAME_ANCHOR_RE
    if _NAME_ANCHOR_RE is None:
        _NAME_ANCHOR_RE = re.compile(
            "[" + "".join(sorted(_SURNAMES)) + "阿]")
    return _NAME_ANCHOR_RE


# 常出现在人名前面的连词 / 介词，若紧跟着又一个姓氏字，说明真名从后一个字开始
_CONNECTIVE_HEADS = set("和与同跟对向给让被把从在是就也都又才便却但而及或如将已更最还只再")

# 紧贴在候选词两侧的程度副词，说明是"很厉害""非常强"里的普通词
_GLUE_ADVERBS = set("很太非常十分更最真")


def _name_ok(nm):
    """判断一个字符串像不像中文人名。"""
    if len(nm) < 2:
        return False
    if nm in _NAME_BLACK or nm in _GENERIC_SUBJECTS:
        return False
    if not all(CJK_RE.match(ch) for ch in nm):
        return False
    if any(ch in _STOPWORDS for ch in nm):
        return False
    if any(ch in _NAME_TAIL_BLOCK for ch in nm[1:]):
        return False
    if len(set(nm)) == 1:                  # 冷冷 / 慢慢 / 静静 这类叠词
        return False
    if nm[0] == "阿":                      # 阿禾 / 阿紫（"阿姨" 已在黑名单）
        return len(nm) == 2
    # "和苏牧白"：首字是连词、第二个字才是真正的姓，真名应从第二个字算起
    if nm[0] in _CONNECTIVE_HEADS and nm[1] in _SURNAMES:
        return False
    return True


def _names_in(win, allowed=None):
    """在窗口里按"最长优先、互不重叠"的方式找出所有像人名的词。
    allowed 给定时只在已知候选里找，避免把"名字 + 一个动词"当成三字名。"""
    out = []
    cursor = -1
    for m in _anchor_re().finditer(win):
        i = m.start()
        if i < cursor:
            continue
        for L in (3, 2):
            nm = win[i:i + L]
            if (len(nm) == L and _name_ok(nm)
                    and (allowed is None or nm in allowed)):
                out.append((i, nm))
                cursor = i + L
                break
    return out


def _clip_before(text, pos, span=26):
    """取 pos 之前同一句内的窗口（遇到句末标点截断）。"""
    win = text[max(0, pos - span):pos]
    cut = max(win.rfind(c) for c in "。！？!?…\n")
    return win[cut + 1:] if cut >= 0 else win


def _clip_after(text, pos, span=22):
    """取 pos 之后同一句内的窗口。"""
    win = text[pos:pos + span]
    cuts = [win.find(c) for c in "。！？!?…\n" if win.find(c) >= 0]
    return win[:min(cuts)] if cuts else win


def _last_name_in(win, allowed=None):
    """窗口里最靠后的一个像人名的词（中文归因多是"名字 + 说"）。"""
    names = _names_in(win, allowed)
    return names[-1][1] if names else None


def _first_name_in(win, allowed=None):
    """窗口里最靠前的一个像人名的词（"……" 张三说 这种后置归因）。"""
    names = _names_in(win, allowed)
    return names[0][1] if names else None


def _quote_spans(text):
    """返回所有成对引语的 (start, end) 区间。中英文引号混用也能正确配对。"""
    spans = []
    n = len(text)
    i = 0
    ascii_open = -1
    pairs = {"“": "”", "‘": "’", "「": "」", "『": "』"}
    while i < n:
        ch = text[i]
        if ch == '"':
            if ascii_open < 0:
                ascii_open = i
            else:
                spans.append((ascii_open, i))
                ascii_open = -1
            i += 1
            continue
        if ch in pairs:
            j = text.find(pairs[ch], i + 1)
            if j < 0:
                j = min(n - 1, i + 240)
            spans.append((i, j))
            i = j + 1
            continue
        i += 1
    return spans


def _speech_counts(text, allowed=None):
    """统计对白归因次数：每段引语找它的说话人（优先前置，其次后置）。"""
    speak = collections.Counter()
    for start, end in _quote_spans(text):
        nm = _last_name_in(_clip_before(text, start), allowed)
        if nm is None:
            nm = _first_name_in(_clip_after(text, end + 1, 20), allowed)
        if nm:
            speak[nm] += 1
    return speak


# 句读边界：人名作主语时通常紧跟在这些字符之后
_SUBJ_BOUNDARY = set("。！？…，、；：\n“”「」『』\"' \t,;:!?")


# ---- 人物抽取：jieba 词性标注优先，启发式兜底 ------------------------------
#
# 旧实现只靠「姓氏字 + 2~3 字滑窗」猜人名，命中率很低：普通词被当成名字
# （"天未亮""蓝布"），真名反而因为前后吞了标点被切碎。jieba 的 nr 词性
# 直接给出「人名」这一语言学判断，实测在示例文本里把 陈砚 / 阿禾 排到最前，
# 噪声词频次都是 1，用频次阈值即可滤净。jieba 未安装或结果为空时，
# 自动退回原来的启发式，保证零依赖环境下仍能工作。

_NAME_TAGS = ("nr", "nrfg", "nrt")     # 人名词性：nr=人名 / nrfg=名+名 / nrt=音译名

# 角色称谓：jieba 标成普通名词 n，但在叙事文本里往往就是「第三个人物」
# 只收「有明确身份」的称谓；老人 / 少年 / 女子 这类泛称已在 _GENERIC_SUBJECTS
# 里被当作普通名词，收进来只会让通用词冒充人物。
_ROLE_WORDS = set("""
船家 船夫 艄公 摆渡人 店小二 掌柜 店家 伙计 账房 师父 师傅 道长 和尚 僧人
书生 秀才 郎中 大夫 医者 巫师 祭司 长老 族长 首领 管家 侍卫 卫兵 侍女 丫鬟
樵夫 渔夫 猎户 马夫 车夫 说书人 更夫 捕快 仵作 掌柜娘子
""".split())

_JIEBA_READY = None                    # None=未尝试 / False=不可用 / module=可用


def _jieba_modules():
    """懒加载 jieba，失败返回 None（离线精简环境里可能没装）。"""
    global _JIEBA_READY
    if _JIEBA_READY is None:
        try:
            import jieba
            import jieba.analyse
            import jieba.posseg as pseg
            jieba.setLogLevel(60)          # 静音 "Building prefix dict…"
            _JIEBA_READY = (jieba, pseg, jieba.analyse)
        except Exception:
            _JIEBA_READY = False
    return _JIEBA_READY or None


def _tag_sample(text, limit=180000):
    """超长文本按块均匀取样再标注，避免一本 50 万字的小说卡住几十秒。"""
    if len(text) <= limit:
        return text
    n, parts = len(text), 5
    chunk = limit // parts
    out = []
    for i in range(parts):
        start = n * i // parts
        out.append(text[start:start + chunk])
    return "\n".join(out)


def _extract_characters_jieba(text):
    """用词性标注抽人名：nr 词性 + 角色称谓 + 对白归因。返回 None 表示不可用。"""
    mods = _jieba_modules()
    if not mods:
        return None
    pseg = mods[1]
    # 超长文本（> 60 万字）把标注样本从 18 万降到 12 万，词性标注是纯 CPU 大头
    sample = _tag_sample(text, 120000 if len(text) > _LONG_TEXT_CHARS else 180000)
    freq = collections.Counter()
    first_at = {}
    pos = 0
    for w, flag in pseg.cut(sample):
        at = pos
        pos += len(w)
        nm = w.strip()
        if not (2 <= len(nm) <= 4):
            continue
        if not all(CJK_RE.match(ch) for ch in nm):
            continue
        if flag in _NAME_TAGS or nm in _ROLE_WORDS:
            if nm in _GENERIC_SUBJECTS and nm not in _ROLE_WORDS:
                continue
            if nm in _NAME_BLACK or nm in _STOPWORDS:
                continue
            if any(ch in _NAME_TAIL_BLOCK for ch in nm[1:]):
                continue
            freq[nm] += 1
            first_at.setdefault(nm, at)
    if not freq:
        return []

    # 只把出现过的候选交给对白归因，避免 _names_in 再滑窗扫一遍全错
    allowed = set(freq)
    speak = _speech_counts(text, allowed)
    for nm in speak:
        if nm not in freq:
            freq[nm] = text.count(nm)
            first_at.setdefault(nm, text.find(nm))

    # 频次门槛：真名会反复出现；jieba 误标的普通词通常只出现一次。
    # 角色称谓（掌柜 / 船家 / 老人）本身就是人物，标准放宽到「说过话」即可。
    floor = 2 if len(text) < 4000 else 3
    stats = {}
    for nm, c in freq.items():
        s = speak.get(nm, 0)
        if nm in _ROLE_WORDS:
            # 只出现一次、又没给过台词的称谓多半是背景人物（"卖糖人的老汉"），跳过
            if c >= 2 or s >= 1:
                stats[nm] = (s, c)
            continue
        if c < floor and s < 1:
            continue
        stats[nm] = (s, c)
    if not stats:
        return []

    # 短名被长名吞掉时丢弃（"阿禾" ⊂ "阿禾的" 这类切分歧义）
    keep = []
    for nm in sorted(stats, key=lambda x: (-len(x), -stats[x][1])):
        if any(nm in other and stats[nm][1] - text.count(other) < 2
               for other in keep):
            continue
        keep.append(nm)

    scored = [(stats[nm][0] * 2.0 + stats[nm][1], nm, stats[nm][0], stats[nm][1])
              for nm in keep]
    scored.sort(reverse=True)
    return [{"name": nm, "speak": s, "mentions": c, "score": round(sc, 1)}
            for sc, nm, s, c in scored[:12]]


def _extract_characters_heuristic(text):
    """旧版启发式：候选频次 + 对白归因 + 主语位置校验。
    纯规则猜测，只在 jieba 不可用或没抽到人时兜底。"""
    # 1) 独立统计 2~3 字候选及其出现位置
    occ = collections.Counter()
    locs = collections.defaultdict(list)
    for m in _anchor_re().finditer(text):
        i = m.start()
        for L in (3, 2):
            nm = text[i:i + L]
            if len(nm) == L and _name_ok(nm):
                occ[nm] += 1
                locs[nm].append(i)

    # 2) 砍掉"名字 + 一个字"的伪三字名：
    #    若前三字出现次数还没前两字多，说明前两字才是名字（"陈砚一" < "陈砚"）
    for nm in [n for n in occ if len(n) == 3]:
        if occ.get(nm[:2], 0) > occ[nm]:
            del occ[nm]
            locs.pop(nm, None)

    speak = _speech_counts(text, set(occ))
    for nm in speak:
        if nm not in occ:
            occ[nm] = text.count(nm)

    # 3) 过滤：既不够高频、又没有对白证据的，多半是普通词
    floor = 2 if len(text) < 4000 else 3
    need = 3 if len(text) < 2000 else (5 if len(text) < 40000 else 6)
    stats = {}
    for nm, c in occ.items():
        s = speak.get(nm, 0)
        if s == 0 and c < need:
            continue
        if c < floor and s < 2:
            continue
        ps = locs.get(nm) or []
        if s == 0 and ps:
            # 被程度副词夹住的（"很厉害""非常强"）是普通词
            glued = 0
            subj = 0
            for i in ps:
                if i > 0 and text[i - 1] in _GLUE_ADVERBS:
                    glued += 1
                elif text[i + len(nm):i + len(nm) + 1] in _GLUE_ADVERBS:
                    glued += 1
                # 句首主语：人物通常紧跟句读出现，普通名词多跟在"的"后面
                if i == 0 or text[i - 1] in _SUBJ_BOUNDARY:
                    subj += 1
            if glued >= 0.6 * len(ps):
                continue
            if subj < 2 or subj < 0.3 * len(ps):
                continue
        stats[nm] = (s, c)

    # 3) 合并：短名几乎全部出现在长名里时丢弃（"林朝" ⊂ "林朝云"）
    keep = []
    for nm in sorted(stats, key=lambda x: (-len(x), -stats[x][1])):
        subsumed = False
        for other in keep:
            if nm in other and stats[nm][1] - text.count(other) < 2:
                subsumed = True
                break
        if not subsumed:
            keep.append(nm)

    # 4) 排序：对白归因权重高于单纯提及
    scored = []
    for nm in keep:
        s, c = stats[nm]
        scored.append((s * 2.0 + c, nm, s, c))
    scored.sort(reverse=True)
    return [{"name": nm, "speak": s, "mentions": c, "score": round(sc, 1)}
            for sc, nm, s, c in scored[:12]]


def _extract_characters(text):
    """抽取主要人物：优先 jieba 词性标注，没抽到再退回启发式。"""
    try:
        chars = _extract_characters_jieba(text)
    except Exception:
        chars = None
    if chars:
        return chars
    return _extract_characters_heuristic(text)


# ----------------------------------------------------------------------------
# 关键词 / 主题词（jieba TF-IDF，对应 GitHub 上 jieba.analyse 的标准用法）
# ----------------------------------------------------------------------------

# 只保留名词性与动名词词性，避免"非常""然后"这类高频虚词霸榜
_KW_TAGS = ("ns", "n", "nz", "nt", "vn", "an", "nr", "nrfg")
_KW_MAX = 6


def _kw_ok(w):
    """关键词过滤：2~6 个汉字、不是虚词、不是泛称、不在易误判词表里。"""
    if not w or not (2 <= len(w) <= _KW_MAX):
        return False
    if not all(CJK_RE.match(ch) for ch in w):
        return False
    if w in _STOPWORDS or w in _GENERIC_SUBJECTS or w in _NAME_BLACK:
        return False
    return not any(ch in _NAME_TAIL_BLOCK for ch in w[1:])


def keywords(text, top=12):
    """主题词：jieba.analyse TF-IDF（带词性过滤），失败退回名词频次。

    TF-IDF 会把只出现一次的切分歧义词（"上撒""条船"）顶上来，所以先用词频过一遍：
    优先取出现 2 次以上的词；不足 6 个时才用只出现一次的补位。
    """
    out, seen = [], set()
    mods = _jieba_modules()
    if mods and len(mods) > 2:
        sample = _tag_sample(text, limit=50000 if len(text) > _LONG_TEXT_CHARS else 90000)
        try:
            pairs = mods[2].extract_tags(sample, topK=top * 4,
                                         withWeight=True, allowPOS=_KW_TAGS)
        except Exception:
            pairs = []
        cnt = collections.Counter()
        for w, flag in mods[1].cut(sample):
            if flag in _KW_TAGS:
                cnt[w] += 1
        strong, weak = [], []
        for w, wt in pairs:
            w = (w or "").strip()
            if not _kw_ok(w) or w in seen:
                continue
            seen.add(w)
            item = {"word": w, "weight": round(float(wt), 3), "count": int(cnt.get(w, 0))}
            (strong if item["count"] >= 2 else weak).append(item)
        out = strong[:top]
        if len(out) < 6:
            out += weak[:6 - len(out)]
        out = out[:top]
    if not out and mods:
        # 兜底：纯名词频次（jieba 版本差异导致 analyse 不可用时）
        cnt = collections.Counter()
        for w, flag in mods[1].cut(_tag_sample(text, limit=60000)):
            if flag in _KW_TAGS and _kw_ok(w):
                cnt[w] += 1
        for w, c in cnt.most_common(top):
            if c >= 2:
                out.append({"word": w, "weight": round(float(c), 3)})
    return out


# 叙事 / 情节信号词：出现往往意味着"有事发生"，用来把摘要从抒情句拉回情节
_PLOT_WORDS = (
    "死", "杀", "救", "逃", "战", "追", "斩", "刺", "血", "伤", "亡", "逃", "奔",
    "离开", "决定", "发现", "遇见", "相遇", "背叛", "重逢", "失去", "得到", "成为",
    "复仇", "报仇", "牺牲", "分别", "离别", "归来", "秘密", "真相", "危险", "危机",
    "终于", "从此", "再也", "第一次", "最后", "唯一", "必须", "答应", "拒绝",
    "泪", "火光", "夜色", "雨", "颤抖", "沉默", "冷笑", "大吼", "惨叫",
)


def _ensure_period(s):
    """补全句末标点，避免拼接后糊成一片。"""
    if s and s[-1] in "。！？…—!?.”\"'）)」』":
        return s
    return s + "。"


def _plot_bonus(s, names):
    """在“词频中心度”之外叠加情节权重：有主角、有事件、不是纯对白。"""
    b = 0.0
    for nm in names:
        if nm in s:
            b += 0.9
    hits = sum(1 for w in _PLOT_WORDS if w in s)
    b += min(3, hits) * 0.45
    if s.startswith(("“", '"', "「", "『")):
        b -= 0.5                       # 纯对白句情节信息少
    if len(s) < 12:
        b -= 1.0
    if len(s) > 130:
        b -= 0.5
    return b


def _is_fragment(raw):
    """判断切出来的句子是不是落在了对白中间（引号没配对）。
    句首可能残留上一段对白的后引号，先剥掉再判断。"""
    raw = (raw or "").strip()
    lead = 0
    while lead < len(raw) and raw[lead] in "”’」』\"":
        lead += 1
    core = raw[lead:]
    if core.count("“") != core.count("”") or core.count("「") != core.count("」"):
        return True
    return core.count('"') % 2 == 1


_TAIL_SPEECH_RE = re.compile(
    r"[，,]?(?:低声|沉声|轻声|柔声|厉声|冷冷地|淡淡地|轻轻地|缓缓地|喃喃地|"
    r"又|才|便|就|也|却)?(?:说道|问道|笑道|答道|喊道|叫道|骂道|叹道|喃喃道|"
    r"道|说|问|答|喊|叫|嚷)\s*$")


def _trim_dialogue(s):
    """把卡在对白中间的句子改成纯叙述。
    "苏牧白缓缓站起身，冷冷地说道：你终于来了" -> "苏牧白缓缓站起身"。"""
    cut = s.rfind("：")
    if cut < 0:
        cut = s.rfind(":")
    for q in ("“", "「", "『"):
        cut = max(cut, s.rfind(q))
    if cut < 0:
        return s
    head = s[:cut].rstrip("，,、；;：: …—-")
    head = _TAIL_SPEECH_RE.sub("", head)
    return head.rstrip("，,、；;：: 地得的着了")


def _pick_acts(sentences, scores, names):
    """按「开端 / 发展 / 结局」三段各挑几句，拼成覆盖全书的简要概括。
    返回 (acts, flat)：acts 供界面分段展示，flat 是平铺句子（兼容旧逻辑）。"""
    total = len(sentences)
    if not total:
        return [], []
    n_acts = 3 if total >= 24 else 1
    per = 3 if total >= 24 else max(1, min(4, total // 4))
    labels = ["开端", "发展", "结局"] if n_acts == 3 else ["概要"]

    acts, flat = [], []
    for k in range(n_acts):
        a = int(total * k / float(n_acts))
        b = int(total * (k + 1) / float(n_acts))
        cand = []
        for i in range(a, b):
            s = _clean_sent(sentences[i])
            if s.endswith(("，", ",", "、", "；", "：", ":")):
                continue                      # 明显被切断的半句
            frag = _is_fragment(sentences[i])
            if frag:
                s = _trim_dialogue(s)         # 只留叙述部分
            if len(s) < 10:
                continue                      # 太短的多是碎片
            sc = scores[i] + _plot_bonus(s, names) - (0.6 if frag else 0.0)
            cand.append((sc, i, s))
        cand.sort(reverse=True)
        picked = sorted(cand[:per], key=lambda x: x[1])
        if not picked:
            continue
        texts = [_ensure_period(s) for _, _, s in picked]
        acts.append({"label": labels[k], "text": "".join(texts)})
        flat.extend(texts)
    return acts, flat


def _content_gist(text, chars):
    """一句基于真实统计的全书概述：字数、章数、核心人物。不做无依据的推断。"""
    n_chars = sum(1 for ch in text if CJK_RE.match(ch))
    segs = _split_chapters(text)
    has_ch = len(segs) >= 2 and segs[0]["title"] != "全文"
    bits = []
    if n_chars >= 1000:
        bits.append("约 %s 字" % fmt_int(n_chars))
    if has_ch:
        bits.append("共 %d 章" % len(segs))
    if not bits:
        return ""
    gist = "全书" + "、".join(bits)
    names = [c["name"] for c in chars[:3]]
    if len(names) >= 2:
        gist += "，主要围绕 %s 展开" % "、".join(names)
    elif names:
        gist += "，主要写 %s 的故事" % names[0]
    return gist + "。"


def summarize_text(text):
    """内容概览：主要人物 + 全书简要概括（开端 / 发展 / 结局）。本地启发式。"""
    # 先按行剔除章节标题，否则标题会黏进正文的第一句（"第二章 旧事 三日后……"）
    body = "\n".join(l for l in text.split("\n")
                     if not (1 <= len(l.strip()) <= 40
                             and CHAPTER_RE.match(l.strip())))
    sentences = _sentences(body)
    # 句子数过多时等距抽样再打分：TF-IDF 的复杂度是 O(句数 × 句长)，
    # 一本 800 万字全本有 30 万句，全量跑要 17 秒以上，抽样后 <1 秒且分段覆盖不变。
    if len(sentences) > _SCORE_SENT_LIMIT:
        step = len(sentences) / float(_SCORE_SENT_LIMIT)
        sentences = [sentences[int(i * step)] for i in range(_SCORE_SENT_LIMIT)]
    chars = _extract_characters(text)
    names = [c["name"] for c in chars[:6]]

    acts, flat = [], []
    if sentences:
        base = _score_sentences(sentences)
        clean = [_clean_sent(s) for s in sentences]
        scores = [base[i] + _plot_bonus(clean[i], names)
                  for i in range(len(sentences))]
        acts, flat = _pick_acts(sentences, scores, names)

    return {
        "characters": chars,
        "keywords": keywords(text),
        "gist": _content_gist(text, chars),
        "acts": acts,
        "overview": flat,
        "overview_text": "".join(flat),
    }


def _norm(s):
    """归一化：去空白、统一常见引号/省略号，便于模糊对齐。"""
    s = re.sub(r"\s+", "", s or "")
    return (s.replace(chr(0x201c), chr(0x300c)).replace(chr(0x201d), chr(0x300d))
             .replace(chr(0x2018), chr(0x2018)).replace(chr(0x2019), chr(0x2019))
             .replace("...", "…"))


def _similarity(a, b):
    """轻量相似度：字符 bigram Dice 系数，用于把 GLM 摘录对齐到本地分句。"""
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if len(a) < 2 or len(b) < 2:
        return 0.0
    ba = {a[i:i + 2] for i in range(len(a) - 1)}
    bb = {b[i:i + 2] for i in range(len(b) - 1)}
    inter = len(ba & bb)
    return 2.0 * inter / (len(ba) + len(bb))


def _match_online_yinyang(items, sent_list, local_list=None, full_text=None):
    """把 GLM 摘录的阴阳句对齐回本地分句序号，并与本地启发式结果合并去重。

    修复要点（针对「在线阴阳句判断不够准确」）：
    1) 逐字安全网：GLM 的 text 若不在正文里（幻觉/改写），直接丢弃；
       glm_client 已做一次校验，这里再用全文兜底一道。
    2) 三级对齐：精确包含 → bigram 模糊匹配（阈值 0.34）→ 未命中记 0。
       旧实现只要「双向包含」就命中，容易把短摘录错配到任意长句。
    3) 与本地词典检出的阴阳句合并：在线优先，本地补充 GLM 漏掉的，
       按归一化文本去重，避免同一句出现两次。
    4) 保留 type / explain / confidence / verified 字段供界面与报告展示。
    """
    items = items or []
    sents = sent_list or []
    norm = [_norm(x) for x in sents]
    flat_full = _norm(full_text or "")
    out = []
    seen = set()

    for i, it in enumerate(items):
        raw = (it.get("text") or "").strip()
        q = _norm(raw)
        if not q or len(q) < 4:
            continue
        # 安全网：必须能在全文（或本地分句集合）里逐字找到
        if flat_full:
            if q not in flat_full and not any(q in x for x in norm):
                continue
        idx, sim = 0, 0.0
        if q:
            # 第一级：精确 / 双向包含
            for j, sn in enumerate(norm):
                if not sn:
                    continue
                if q == sn or (len(q) >= 8 and (q in sn or sn in q)):
                    idx, sim = j + 1, 1.0
                    break
            # 第二级：bigram 模糊对齐
            if not idx:
                best, best_j = 0.0, 0
                # 注意：_bigrams() 返回的是 list，集合运算前必须转 set，
                # 否则 len(list & list) 会抛 TypeError（在线审读一旦命中
                # 阴阳句对齐就直接崩掉整次分析）。
                qb = set(_bigrams(q))
                for j, sn in enumerate(norm):
                    if not sn:
                        continue
                    sb = set(_bigrams(sn))
                    v = (2.0 * len(qb & sb) / (len(qb) + len(sb))) if qb and sb else 0.0
                    if v > best:
                        best, best_j = v, j + 1
                if best >= 0.34:
                    idx, sim = best_j, best
        typ = (it.get("type") or "").strip()
        reason = (it.get("reason") or typ or "阴阳句").strip()
        if it.get("explain"):
            reason += "/" + str(it["explain"])
        out.append({
            "index": idx,
            "text": raw,
            "strength": 10.0 - i * 0.1,
            "reason": reason,
            "type": typ,
            "explain": (it.get("explain") or "").strip(),
            "confidence": it.get("confidence", 0.8),
            "verified": bool(it.get("verified", False)),
            "match": round(sim, 2),
            "source": "在线通读",
        })
        seen.add(q[:24])

    # 合并本地启发式结果：GLM 没找到但本地词典命中的句子补进来
    for it in (local_list or []):
        q = _norm(it.get("text") or "")
        if not q or q[:24] in seen:
            continue
        seen.add(q[:24])
        out.append({
            "index": it.get("index", 0),
            "text": it.get("text") or "",
            "strength": float(it.get("strength", 5.0)),
            "reason": it.get("reason") or "本地词典检出",
            "type": "",
            "explain": "",
            "confidence": 0.5,
            "verified": True,
            "match": 1.0,
            "source": "本地启发式补充",
        })
    # 在线条目在前，本地补充在后；同来源内按置信度/强度降序
    out.sort(key=lambda d: (0 if d["source"] == "在线通读" else 1,
                            -float(d.get("confidence") or 0),
                            -d.get("strength", 0)))
    return out
