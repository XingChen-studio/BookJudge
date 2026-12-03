# -*- coding: utf-8 -*-
"""评价角度地图：8 大类 / 50 个可解释指标的定义、参照系与打分。

这个模块只做三件事：
    1. 定义「从哪些角度评价」——数据结构本身就是给用户看的角度清单；
    2. 给每个指标一个参照区间（把冷冰冰的数字变成「优秀/一般/偏弱」）；
    3. 把指标聚合成 8 个角度分，并给出证据与一句话结论。

为什么单独成文件：
    界面（ui/angles_page）与报告（report）共用同一份定义，
    以后加指标只改这里，界面与报告自动同步，不会两边不一致。
"""
from __future__ import annotations

import math
import re

from . import metrics as M

# ----------------------------------------------------------------------------
# 一、指标规格
# ----------------------------------------------------------------------------
#
# 每个规格字段：
#   key       metrics.collect_metrics() 返回的键（或 st 里的键）
#   name      中文名
#   unit      "" / "%" / "字" / "个" / "次"
#   fmt       显示格式（Python format，作用于 value；unit=="%" 时先 *100）
#   lo, hi    线性参照区间：lo 分以下 = 0 分，hi 分以上 = 1 分
#   invert    True 表示数值越小越好
#   band      梯形参照区间 (差→好, 好→好, 好→差) 用于「不能太长也不能太短」的指标
#   what      这个指标在说什么（人话）
#   how       怎么算出来的（公式/口径）
#   ref       文献或开源实现出处
# ----------------------------------------------------------------------------

SPECS = {}

def _spec(**kw):
    SPECS[kw["key"]] = kw
    return kw


# ---- 1 词汇丰富度 ----
_spec(key="char_entropy_norm", name="用字熵（归一化）", unit="", fmt="{:.2f}",
      lo=0.55, hi=0.88,
      what="衡量用字有多分散。数值越高，说明作者调用的字越杂、越不单调。",
      how="H = -Σ p(字)·log₂p(字)，再除以 log₂(不同字数) 归一化。",
      ref="AlphaReadabilityChinese 2.0 的 lexical_richness 字级近似")
_spec(key="char_ttr", name="字种比 TTR", unit="", fmt="{:.3f}",
      lo=0.10, hi=0.42,
      what="不同汉字数 ÷ 总汉字数。短篇天然偏高，只适合同长度作品互相比较。",
      how="types / tokens（按字切分）。",
      ref="Chotlos 1944 / LexicalRichness")
_spec(min_n=300, key="char_mtld", name="词汇多样度 MTLD", unit="", fmt="{:.1f}",
      lo=40.0, hi=140.0,
      what="每消耗一段「词汇多样性」就要推进多少字。对篇幅不敏感，长篇最可靠。",
      how="正向 + 逆向各算一次，取平均；阈值 0.72。",
      ref="McCarthy & Jarvis 2010 / LexicalRichness")
_spec(min_n=300, key="char_yule_k", name="Yule's K（越低越好）", unit="", fmt="{:.0f}",
      lo=60.0, hi=520.0, invert=True,
      what="词汇集中度。数值高说明反复用同几个字，读起来会显得贫乏。",
      how="K = 10⁴·(Σ i²·Vᵢ − N) / N²，Vᵢ = 出现 i 次的字种数。",
      ref="Yule 1944 / LexicalRichness")
_spec(min_n=300, key="zipf_slope", name="Zipf 斜率（接近 −1 最好）", unit="", fmt="{:+.2f}",
      band=(-1.7, -1.3, -0.7, -0.35),
      what="词频分布的陡峭程度。健康的中文文本落在 −1 附近；过平说明用词过散，过陡说明重复严重。",
      how="log(rank) 对 log(freq) 做线性回归取斜率。",
      ref="Zipf 定律 / textacy")


# ---- 2 句法复杂度 ----
_spec(key="avg_sent", name="平均句长", unit="字", fmt="{:.1f}",
      band=(8.0, 14.0, 34.0, 55.0),
      what="中文书面语 14~34 字一句最舒服。太短显得碎，太长读者要回读。",
      how="总字数 ÷ 句子数。",
      ref="中文可读性通行经验值")
_spec(key="sent_cv", name="句长变异系数", unit="", fmt="{:.2f}",
      lo=0.30, hi=0.85,
      what="句子长短的变化幅度。有长有短才有节奏；全都一样长读起来像公文。",
      how="σ(句长) ÷ μ(句长)。",
      ref="文体学通行指标")
_spec(min_n=300, key="sent_entropy_norm", name="句长分布熵", unit="", fmt="{:.2f}",
      lo=0.45, hi=0.85,
      what="句长分布的混乱程度，是「句式是否多样」的量化。",
      how="句长按 5 字分箱后求 Shannon 熵并归一化。",
      ref="ARC 2.0 syntactic_richness 的近似")
_spec(key="clause_per_sent", name="每句小句数", unit="个", fmt="{:.2f}",
      band=(1.0, 1.6, 3.6, 6.0),
      what="一句话里包含几个小句（逗号顿号切分）。1.6~3.6 是叙事文的正常区间。",
      how="(标点切分后的小句数) ÷ 句子数。",
      ref="分句密度（从句密度代理）")
_spec(key="modifier_chain", name="「的」链密度", unit="次/千字", fmt="{:.2f}",
      lo=0.2, hi=2.6, invert=True,
      what="连续多个「的」说明修饰语层层叠加，是长难句的典型特征。越低越好读。",
      how="连续出现 ≥2 个「的」的次数 ÷ 汉字数 × 1000。",
      ref="中文长句复杂度经验指标")


# ---- 3 篇章结构 ----
_spec(min_n=4000, key="chapter_balance", name="章节长度均衡度", unit="", fmt="{:.2f}",
      lo=0.30, hi=0.85,
      what="各章字数是否均匀。忽长忽短会让读者感觉节奏失控。",
      how="1 − CV(各章字数)/1.2，下限 0。",
      ref="结构均衡度（本文实现）")
_spec(min_n=300, key="para_entropy_norm", name="段落长度分布熵", unit="", fmt="{:.2f}",
      lo=0.40, hi=0.85,
      what="段落长短是否有变化。全是均质的小段会显得平。",
      how="段长按 50 字分箱后求 Shannon 熵并归一化。",
      ref="篇章结构指标")
_spec(key="avg_para", name="平均段长", unit="字", fmt="{:.0f}",
      band=(20.0, 40.0, 220.0, 420.0),
      what="40~220 字一段比较适合屏幕阅读。太短信息不成块，太长就是文字墙。",
      how="总字数 ÷ 段落数。",
      ref="中文排版经验值")
_spec(key="long_para_ratio", name="超长段落占比", unit="%", fmt="{:.1f}",
      lo=0.02, hi=0.30, invert=True,
      what="超过 1000 字的段落占比。越高越像「文字墙」。",
      how="长段落数 ÷ 段落数。",
      ref="本文实现")
_spec(min_n=300, key="cohesion", name="相邻句凝聚度", unit="", fmt="{:.2f}",
      lo=0.04, hi=0.22,
      what="相邻两句在字面上有多连贯。过低像是把不相干的句子硬拼在一起。",
      how="相邻句字 bigram 余弦相似度的均值。",
      ref="AlphaReadabilityChinese 2.0 的 cohesion")


# ---- 4 叙事手法 ----
_spec(key="dialogue_ratio", name="对话占比", unit="%", fmt="{:.1f}",
      band=(0.02, 0.15, 0.55, 0.75),
      what="引号内文字占全文比例。适度的对话让叙事有现场感，过多则显得像剧本。",
      how="引号内字符数 ÷ 汉字数。",
      ref="BookNLP 的 dialogue/narration 比例")
_spec(min_n=6000, key="perspective_consistency", name="视角一致率", unit="%", fmt="{:.1f}",
      lo=0.55, hi=0.92,
      what="各章主视角是否稳定。视角混乱是新手作者最常见的问题之一。",
      how="主视角相同的章数 ÷ 有视角的章数。",
      ref="叙事学视角一致性（本文实现）")
_spec(min_n=6000, key="perspective_flips", name="视角切换次数", unit="次", fmt="{:.0f}",
      lo=2.0, hi=9.0, invert=True,
      what="相邻两章主视角发生变化的次数。过多会让读者跟丢人物。",
      how="相邻章主视角不同的计数。",
      ref="叙事学（本文实现）")
_spec(min_n=300, key="timespan_density", name="时间跨度词密度", unit="次/千字", fmt="{:.2f}",
      lo=0.4, hi=3.2,
      what="「次日、良久、多年后」这类时间标记的密度。是判断叙事是否推进的代理指标。",
      how="时间词命中数 ÷ 汉字数 × 1000。",
      ref="叙事推进标记（本文实现）")
_spec(min_n=300, key="speech_ratio", name="台词归属率", unit="%", fmt="{:.1f}",
      lo=0.30, hi=0.85,
      what="有多少句台词能找到「是谁说的」。越高说明对话写得越清楚。",
      how="能匹配到附近人名的引语数 ÷ 引语总数。",
      ref="BookNLP speaker attribution 的规则近似")


# ---- 5 修辞表现 ----
_spec(min_n=300, key="simile_density", name="比喻密度", unit="次/千字", fmt="{:.2f}",
      lo=0.3, hi=4.0,
      what="「像、仿佛、如同」这类比喻标记的密度。是最直观的文学性信号。",
      how="比喻词命中数 ÷ 汉字数 × 1000。",
      ref="修辞标记统计（本文实现）")
_spec(min_n=300, key="idiom_density", name="成语密度", unit="次/千字", fmt="{:.2f}",
      lo=0.3, hi=5.0,
      what="四字成语在文中出现的频率，衡量用语的凝练程度。",
      how="命中 29502 条成语表的次数 ÷ 汉字数 × 1000。",
      ref="chinese-xinhua idiom.json")
_spec(min_n=300, key="parallel_density", name="排比密度", unit="次/千字", fmt="{:.2f}",
      lo=0.1, hi=1.6,
      what="连续三句结构相近的排比段落密度，是气势的来源。",
      how="长度差 ≤3 字且句首两字相同的连续三句计一次。",
      ref="排比检测（本文实现）")
_spec(min_n=300, key="repeat_ratio", name="三字组重复率", unit="%", fmt="{:.2f}",
      lo=0.01, hi=0.12, invert=True,
      what="去掉虚词后三字片段的重复比例。偏高说明在反复用同一套措辞。",
      how="重复 3-gram 的冗余量 ÷ 总 3-gram 数。",
      ref="反复检测（本文实现）")
_spec(min_n=300, key="question_retort", name="反问句数", unit="句", fmt="{:.0f}",
      lo=1.0, hi=18.0,
      what="「难道、岂、何尝」配合问号的反问句数量，是情绪张力的信号。",
      how="含反问词且以问号结尾的句子计数。",
      ref="修辞统计（本文实现）")


# ---- 6 情感张力 ----
_spec(key="emo_swing", name="情感振幅", unit="", fmt="{:.2f}",
      lo=0.25, hi=0.90,
      what="全书情绪最高点和最低点的落差。落差大说明故事有起伏，不是一条直线。",
      how="情感曲线最大值 − 最小值（归一化到 0~1）。",
      ref="Reagan et al. 2016 情感弧")
_spec(key="emo_std", name="情绪波动标准差", unit="", fmt="{:.3f}",
      lo=0.05, hi=0.30,
      what="逐句情感值的离散程度，衡量情绪是否「一直在动」。",
      how="σ(逐句情感值)。",
      ref="情感曲线统计")
_spec(key="arc_fit", name="情感弧吻合度", unit="", fmt="{:.2f}",
      lo=0.35, hi=0.85,
      what="本书情感轨迹与六种经典故事弧型的最佳相关系数。越高说明结构越清晰。",
      how="argmax Pearson r（曲线 vs 6 种模板）。",
      ref="Reagan et al. 2016, EPJ Data Science")
_spec(min_n=300, key="yin_density", name="阴阳句密度", unit="次/千字", fmt="{:.2f}",
      lo=0.1, hi=2.5,
      what="字面褒义实则带刺、或褒贬混用的句子密度，是文风机锋的外显。",
      how="阴阳句数 ÷ 汉字数 × 1000。",
      ref="本文 emotion.py 的 _yinyang_check")


# ---- 7 阅读难度 ----
_spec(min_n=200, key="l1_cover", name="常用 3500 字覆盖率", unit="%", fmt="{:.2f}",
      lo=0.900, hi=0.995,
      what="用字有多少落在《通用规范汉字表》一级字表内。越高越好读、越不容易卡生字。",
      how="命中一级字表的字数 ÷ 汉字数。",
      ref="《通用规范汉字表》(2013) 一级字表 3500 字")
_spec(min_n=200, key="rare_ratio", name="生僻字比例", unit="%", fmt="{:.2f}",
      lo=0.001, hi=0.025, invert=True,
      what="不在一级、二级字表内的字占比。过高会明显拖慢阅读。",
      how="表外字数 ÷ 汉字数。",
      ref="《通用规范汉字表》(2013)")
_spec(min_n=200, key="l2_ratio", name="二级字占比", unit="%", fmt="{:.2f}",
      band=(0.002, 0.010, 0.060, 0.120),
      what="落在二级字表（3000 字）内的比例。适度偏高说明用字有文气，过高则显生硬。",
      how="仅命中二级字的字数 ÷ 汉字数。",
      ref="《通用规范汉字表》(2013)")
_spec(min_n=300, key="dale_chall", name="中文 Dale-Chall 难度", unit="", fmt="{:.2f}",
      lo=4.5, hi=8.0, invert=True,
      what="改造版 Dale-Chall 阅读难度。数值越低越浅白，越高越需要读者底子。",
      how="0.1579·(非常用字占比×100) + 3.6365。",
      ref="Dale-Chall 公式中文改造（音节→常用字）")


# ---- 8 语言规范 ----
_spec(min_n=5000, key="gzip_ratio", name="压缩率（越低越不注水）", unit="", fmt="{:.2f}",
      lo=0.28, hi=0.60, invert=True,
      what="文本被 gzip 压掉多少。注水文重复度高，压缩率会明显偏低。比 n-gram 更抗改写。",
      how="len(gzip(text)) ÷ len(text.encode())。",
      ref="信息论冗余度（本文实现）")
_spec(key="punct_types", name="标点种类", unit="种", fmt="{:.0f}",
      lo=4.0, hi=11.0,
      what="用过多少种标点。只有逗号句号的文本，节奏一定是平的。",
      how="去重后的标点字符种类数。",
      ref="标点多样性")
_spec(key="long_sent_ratio", name="超长句占比", unit="%", fmt="{:.1f}",
      lo=0.02, hi=0.18, invert=True,
      what="超过 60 字的句子比例。这类句子最消耗读者耐心。",
      how="长句数 ÷ 句子数。",
      ref="可读性通行阈值")


# ---- 补充口径（v2.0：把每个角度补到 5~7 个指标） ----
_spec(min_n=300, key="char_msttr", name="MSTTR（窗口字种比）", unit="", fmt="{:.3f}",
      lo=0.55, hi=0.86,
      what="把全文切成 50 字的窗口，分别算字种比再平均。比裸 TTR 稳，长短篇可互相比较。",
      how="每个 50 字窗口 types/tokens，再取所有窗口的均值。",
      ref="Johnson 1944 / LexicalRichness.msttr")
_spec(min_n=300, key="char_maas", name="Maas 词汇集中度（越低越好）", unit="", fmt="{:.3f}",
      lo=0.006, hi=0.042, invert=True,
      what="衡量词汇被少数高频字吃掉了多少。数值低说明用字面铺得开。",
      how="a² = (ln N − ln V) / (ln N)²，N 总字数、V 字种数。",
      ref="Maas 1951 / LexicalRichness")
_spec(min_n=200, key="sent_start_entropy_norm", name="句首用词熵", unit="", fmt="{:.2f}",
      lo=0.55, hi=0.92,
      what="句子开头有多雷同。开头老是「他/她/我」，读起来会非常单调。",
      how="每句取前两字，统计分布后求 Shannon 熵并归一化。",
      ref="句式多样性（本文实现）")
_spec(min_n=200, key="clause_len_cv", name="小句长度变异", unit="", fmt="{:.2f}",
      band=(0.20, 0.38, 0.95, 1.40),
      what="小句长短交错的程度。0.4~0.9 读起来最有呼吸感；过小是碎，过大是拖。",
      how="按逗号顿号切小句，σ(小句长) ÷ μ(小句长)。",
      ref="句法节奏（本文实现）")
_spec(min_n=200, key="short_para_ratio", name="碎段占比", unit="%", fmt="{:.1f}",
      band=(0.02, 0.08, 0.45, 0.72),
      what="短于 15 字的段落占多少。偶尔一句一段是节奏，通篇一句一段就是碎。",
      how="短段落数 ÷ 段落数。",
      ref="网络文学排版经验值（本文实现）")
_spec(min_n=200, key="quote_len_avg", name="台词平均长度", unit="字", fmt="{:.1f}",
      band=(3.0, 7.0, 30.0, 52.0),
      what="引号内台词的平均字数。7~30 字最像人话，太长就变成「角色念论文」。",
      how="所有引语字符数 ÷ 引语条数。",
      ref="BookNLP 对话统计（本文实现）")
_spec(min_n=300, key="rhetoric_variety", name="修辞种类数", unit="种", fmt="{:.0f}",
      lo=1.0, hi=5.0,
      what="比喻、反问、设问、感叹、成语里用到了几种。种类多说明作者手上的工具不止一把。",
      how="五类修辞各自命中即计 1，合计 0~5。",
      ref="修辞丰富度（本文实现）")
_spec(min_n=300, key="emphatic_density", name="感叹句密度", unit="次/千字", fmt="{:.2f}",
      lo=0.15, hi=6.0,
      what="感叹句的密度，衡量情绪是否敢于外放。完全没有会显得平，过密则像在喊。",
      how="以 ！结尾的句子数 ÷ 汉字数 × 1000。",
      ref="情绪强度（本文实现）")
_spec(min_n=300, key="emo_volatility", name="情绪抖动频率", unit="", fmt="{:.3f}",
      lo=0.005, hi=0.10,
      what="相邻两句情绪的落差均值。数值高说明情绪在快速切换，读者一直被牵着走。",
      how="mean(|e[i+1] − e[i]|)，e 为逐句情感值。",
      ref="Reagan et al. 2016 情感弧（逐句差分）")
_spec(min_n=300, key="emo_trend_abs", name="情绪趋势强度", unit="", fmt="{:.3f}",
      lo=0.01, hi=0.16,
      what="情绪曲线整体上扬或下坠的陡峭度。完全水平说明故事没有推力。",
      how="逐句情感值对句序做最小二乘回归，取斜率绝对值。",
      ref="Reagan et al. 2016 情感弧（线性趋势）")
_spec(min_n=300, key="digit_density", name="数字密度（越低越好）", unit="个/千字", fmt="{:.2f}",
      lo=0.3, hi=9.0, invert=True,
      what="数字字符的密度。年份、编号、数据堆在一起会打断叙事节奏。",
      how="数字字符数 ÷ 汉字数 × 1000。",
      ref="可读性经验指标（本文实现）")
_spec(min_n=300, key="spam_hits", name="广告残留（越少越好）", unit="处", fmt="{:.0f}",
      lo=0.0, hi=4.0, invert=True,
      what="「求月票」「加群」「公众号」这类站点广告词的出现次数。抓到就是硬伤。",
      how="用广告词表在全文做正则匹配计数。",
      ref="网文站点噪声词表（本文实现）")
_spec(min_n=300, key="repeat_punct_density", name="标点滥用（越少越好）", unit="处/千字",
      fmt="{:.2f}", lo=0.02, hi=1.6, invert=True,
      what="「！！！」「。。。」这类连续重复标点的密度。是廉价情绪的代名词。",
      how="连续 3 个以上同类标点的匹配数 ÷ 汉字数 × 1000。",
      ref="排版规范（本文实现）")
_spec(min_n=300, key="latin_ratio", name="外文混排（越少越好）", unit="%", fmt="{:.2f}",
      lo=0.002, hi=0.05, invert=True,
      what="正文里英文字母占多少。翻译腔或代码混入会破坏中文阅读流。",
      how="英文字母数 ÷ (汉字数 + 英文字母数)。",
      ref="文字规范（本文实现）")


# ----------------------------------------------------------------------------
# 二、角度定义（8 大类）
# ----------------------------------------------------------------------------

ANGLES = [
    {
        "key": "lexical",
        "name": "词汇丰富度",
        "short": "词汇",
        "desc": "作者手上有多少词、用得有多活。这是「文笔不单调」的底层指标。",
        "metrics": ["char_entropy_norm", "char_mtld", "char_yule_k",
                    "zipf_slope", "char_ttr", "char_msttr", "char_maas"],
        "weight": 0.16,
    },
    {
        "key": "syntax",
        "name": "句法复杂度",
        "short": "句法",
        "desc": "句子的长短、疏密与结构层次。长短交错才有节奏，一味拉长只会劝退读者。",
        "metrics": ["avg_sent", "sent_cv", "sent_entropy_norm",
                    "clause_per_sent", "modifier_chain",
                    "sent_start_entropy_norm", "clause_len_cv"],
        "weight": 0.14,
    },
    {
        "key": "structure",
        "name": "篇章结构",
        "short": "结构",
        "desc": "章节与段落怎么切分。结构清晰的文本，读者不容易在文字墙里迷路。",
        "metrics": ["chapter_balance", "avg_para", "long_para_ratio",
                    "para_entropy_norm", "cohesion", "short_para_ratio"],
        "weight": 0.12,
    },
    {
        "key": "narrative",
        "name": "叙事手法",
        "short": "叙事",
        "desc": "谁在看、谁在说、时间怎么推进。这一组直接决定「小说像不像小说」。",
        "metrics": ["dialogue_ratio", "perspective_consistency",
                    "perspective_flips", "timespan_density", "speech_ratio",
                    "quote_len_avg"],
        "weight": 0.14,
    },
    {
        "key": "rhetoric",
        "name": "修辞表现",
        "short": "修辞",
        "desc": "比喻、成语、排比、反问的运用密度。这是文学性最外显的一层。",
        "metrics": ["simile_density", "idiom_density", "parallel_density",
                    "repeat_ratio", "question_retort", "rhetoric_variety",
                    "emphatic_density"],
        "weight": 0.12,
    },
    {
        "key": "emotion",
        "name": "情感张力",
        "short": "情感",
        "desc": "情绪有没有起伏、弧线是否成形。一条直线的情感曲线通常意味着故事也没推进。",
        "metrics": ["emo_swing", "emo_std", "arc_fit", "yin_density",
                    "emo_volatility", "emo_trend_abs"],
        "weight": 0.12,
    },
    {
        "key": "difficulty",
        "name": "易读性",
        "short": "易读",
        "desc": "用字深浅与生僻程度。直接回答「这本书要什么水平才读得下去」，越易读分越高。",
        "metrics": ["l1_cover", "rare_ratio", "l2_ratio", "dale_chall",
                    "digit_density"],
        "weight": 0.10,
    },
    {
        "key": "hygiene",
        "name": "语言规范",
        "short": "规范",
        "desc": "有没有注水、标点是否乱用、句子是否冗长。这是「干不干净」的一组。",
        "metrics": ["gzip_ratio", "punct_types", "long_sent_ratio",
                    "spam_hits", "repeat_punct_density", "latin_ratio"],
        "weight": 0.10,
    },
]

ANGLE_ORDER = [a["key"] for a in ANGLES]
ANGLE_BY_KEY = {a["key"]: a for a in ANGLES}
ANGLES_BY_METRIC = {}
for _a in ANGLES:
    for _m in _a["metrics"]:
        ANGLES_BY_METRIC[_m] = _a["key"]


# ----------------------------------------------------------------------------
# 三、打分：把数值映射到 0~1
# ----------------------------------------------------------------------------

def _clamp01(x):
    return max(0.0, min(1.0, x))


def score_metric(spec, value):
    """把一个原始数值映射到 0~1 的得分；无有效值时返回 None。"""
    if value is None:
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if v != v or v in (float("inf"), float("-inf")):  # NaN / inf
        return None
    band = spec.get("band")
    if band:
        a, b, c, d = band
        if v <= a or v >= d:
            return 0.0
        if b <= v <= c:
            return 1.0
        if v < b:
            return _clamp01((v - a) / (b - a))
        return _clamp01((d - v) / (d - c))
    lo = spec.get("lo")
    hi = spec.get("hi")
    if lo is None or hi is None or hi == lo:
        return None
    s = _clamp01((v - lo) / (hi - lo))
    if spec.get("invert"):
        s = 1.0 - s
    return s


def level_of(s):
    """0~1 得分 → 中文等级。"""
    if s is None:
        return "无数据"
    if s >= 0.85:
        return "优秀"
    if s >= 0.70:
        return "良好"
    if s >= 0.55:
        return "一般"
    if s >= 0.40:
        return "偏弱"
    return "薄弱"


def format_value(spec, value):
    """按规格把数值格式化成人能读的字符串。"""
    if value is None:
        return "—"
    try:
        v = float(value)
    except (TypeError, ValueError):
        return str(value)
    if spec.get("unit") == "%":
        v *= 100.0
    try:
        s = spec.get("fmt", "{:.2f}").format(v)
    except Exception:
        s = "%.2f" % v
    return s + spec.get("unit", "")


# ----------------------------------------------------------------------------
# 四、聚合
# ----------------------------------------------------------------------------

def _read(m, key):
    """从指标字典里取值：优先 metrics，其次 stats。"""
    if isinstance(m, dict):
        if key in m:
            return m[key]
        st = m.get("_st")
        if isinstance(st, dict):
            return st.get(key)
    return None


def _cjk_count(m):
    """样本汉字数，用于 min_n 判定。"""
    if not isinstance(m, dict):
        return 0
    st = m.get("_st")
    if isinstance(st, dict):
        try:
            return int(st.get("cjk") or 0)
        except (TypeError, ValueError):
            return 0
    try:
        return int(m.get("cjk") or 0)
    except (TypeError, ValueError):
        return 0


def _ai_angle(node):
    """把 AI 返回的一个角度整理成 (0~1 得分 或 None, 一句话点评)。

    兼容 {"score": 0~100, "comment": "..."} 与直接给数字两种写法；
    分数越界会被夹到 0~100，非数字一律视为「AI 没给」。
    """
    if isinstance(node, dict):
        raw = node.get("score", node.get("rating"))
        comment = (node.get("comment") or node.get("note") or "").strip()
    elif isinstance(node, (int, float)):
        raw, comment = node, ""
    else:
        return None, ""
    if isinstance(raw, bool):
        return None, ""
    if isinstance(raw, str):
        m = re.search(r"-?\d+(?:\.\d+)?", raw)
        if not m:
            return None, ""
        raw = float(m.group())
    try:
        v = float(raw)
    except (TypeError, ValueError):
        return None, ""
    if v != v:                                   # NaN
        return None, ""
    return max(0.0, min(1.0, v / 100.0)), comment[:200]


def build_map(m, st=None, ai=None):
    """算出完整的「角度地图」结构，供界面与报告共用。

    m   metrics.collect_metrics() 的返回值
    ai  在线 AI 给出的角度评分 {key: {"score": 0~100, "comment": str}}；
        有值的角度以 AI 通读全文后的判断为准（该角度的指标明细仍保留本地
        统计结果，供用户对照「数字怎么来的」）
    返回:
        {
          "angles": [ {key,name,short,desc,score,level,note,weight,
                       metrics:[{key,name,value_text,raw,score,level,
                                 what,how,ref,invert}]} ],
          "score":  0~100 的角度总分,
          "best":   最强角度,
          "worst":  最弱角度,
          "radar":  [(short, score01)] × 8,
          "online": 是否有角度用了在线 AI 判断,
          "online_count": 用 AI 判断的角度个数,
        }
    """
    flat = dict(m or {})
    if st:
        # 让 _read 能拿到 st 里的键（avg_sent / punct_types 等）
        flat.setdefault("_st", st)
    ai = ai if isinstance(ai, dict) else {}

    cjk_n = _cjk_count(flat) or int((st or {}).get("cjk") or 0)
    out_angles = []
    ai_n = 0
    weighted = 0.0
    wsum = 0.0
    for a in ANGLES:
        items = []
        scores = []
        too_short = False
        ai_score, ai_comment = _ai_angle(ai.get(a["key"]))
        if ai_score is not None:
            ai_n += 1
        for mk in a["metrics"]:
            spec = SPECS.get(mk)
            if not spec:
                continue
            raw = _read(flat, mk)
            need = spec.get("min_n") or 0
            if need and cjk_n and cjk_n < need:
                raw = None
                too_short = True
            sc = score_metric(spec, raw)
            items.append({
                "key": mk,
                "name": spec["name"],
                "raw": raw,
                "value_text": format_value(spec, raw),
                "score": sc,
                "level": level_of(sc),
                "what": spec.get("what", ""),
                "how": spec.get("how", ""),
                "ref": spec.get("ref", ""),
                "invert": bool(spec.get("invert")),
            })
            if sc is not None:
                scores.append(sc)
        need_n = max(2, int(math.ceil(len(items) * 0.4)))
        if len(scores) >= need_n:
            ang_score = sum(scores) / float(len(scores))
        else:
            ang_score = None
        # 在线模式：该角度的最终得分以 AI 通读全文后的判断为准。
        # AI 读过全文，不受本地「样本字数 min_n」门槛限制，所以 partial 一并清掉。
        if ai_score is not None:
            ang_score = ai_score
            too_short = False
        out_angles.append({
            "key": a["key"],
            "name": a["name"],
            "short": a["short"],
            "desc": a["desc"],
            "weight": a["weight"],
            "score": ang_score,
            "level": level_of(ang_score),
            "note": ai_comment or _angle_note(a["key"], ang_score, items),
            "metrics": items,
            "partial": too_short,
            "online": ai_score is not None,
        })
        if ang_score is not None:
            weighted += ang_score * a["weight"]
            wsum += a["weight"]

    total = (weighted / wsum * 100.0) if wsum else 0.0
    scored = [x for x in out_angles if x["score"] is not None]
    best = max(scored, key=lambda x: x["score"]) if scored else None
    worst = min(scored, key=lambda x: x["score"]) if scored else None
    radar = [(x["short"], x["score"] if x["score"] is not None else 0.0)
             for x in out_angles]
    return {
        "angles": out_angles,
        "score": total,
        "best": best,
        "worst": worst,
        "radar": radar,
        "note": _summary_note(total, best, worst),
        "online": ai_n > 0,
        "online_count": ai_n,
    }


def _angle_note(key, score, items):
    """给每个角度一句面向作者的话。"""
    if score is None:
        return "样本不足，暂不评分。"
    lvl = level_of(score)
    weak = [i for i in items if i["score"] is not None and i["score"] < 0.5]
    weak.sort(key=lambda x: x["score"])
    if lvl in ("优秀", "良好"):
        if weak:
            return "整体%s；%s 还可以再打磨。" % (lvl, weak[0]["name"])
        return "这一项%s，是这本书的强项。" % lvl
    if weak:
        return "%s主要卡在「%s」（%s）。" % (lvl, weak[0]["name"], weak[0]["value_text"])
    return "这一项%s，可提升空间有限。" % lvl


def _summary_note(total, best, worst):
    if not best or not worst:
        return "样本不足，无法给出角度小结。"
    head = "角度总分 %.1f / 100。" % total
    if best["key"] == worst["key"]:
        return head + "各角度表现接近。"
    return head + "最强是「%s」（%.0f 分），最弱是「%s」（%.0f 分），可从后者入手改进。" % (
        best["name"], best["score"] * 100, worst["name"], worst["score"] * 100)


# ----------------------------------------------------------------------------
# 五、给「角度地图」页用的说明文本
# ----------------------------------------------------------------------------

def intro_text():
    """一句话解释这套角度是怎么来的。"""
    return ("全部由本地统计模型算出，不联网、不上传原文。每个指标都能追溯到"
            "公开的公式或开源实现（LexicalRichness、textstat、"
            "AlphaReadabilityChinese、BookNLP、Reagan et al. 2016 等），"
            "参照区间来自中文书面语的通行经验值。")


def metric_count():
    n = 0
    for a in ANGLES:
        n += len([k for k in a["metrics"] if k in SPECS])
    return n
