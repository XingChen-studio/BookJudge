# -*- coding: utf-8 -*-
"""情感曲线、阴阳句识别与「精彩度」统计。"""
from __future__ import annotations

import math
import re

from .constants import DIALOG_RE, SENT_SPLIT_RE, clamp
from .scoring import _sentences, _shingle_dup_ratio

# ----------------------------------------------------------------------------
# 三·B、情感曲线（逐句情感值 + 阴阳句 + 滑窗折线）
# ----------------------------------------------------------------------------
#
# 思路：
#   1) 先把全文切成句子，对每一句算一个「情感值」（正数偏积极、负数偏消极）；
#   2) 同时按启发式规则标出「阴阳句」（字面褒义实则带刺、反问、褒贬混用）；
#   3) 用可调节的「窗口 / 步长」在句序列上滑动，取窗口内情感均值作为一点，
#      连成折线就是情感曲线。窗口越大越平滑（看大势），越小越灵敏（看起伏）。
#
# 说明：这是基于词典的统计结果，读不出反讽以外的深层语义，仅供参考。

EMO_WINDOW_DEFAULT = 100
EMO_STEP_DEFAULT = 1
EMO_SENT_CAP = 200000      # 超长文本最多分析的句子数（防止卡死）
EMO_YIN_STORE = 400        # 最多保留多少条阴阳句原文（计数不受此限）

_EMO_POS_RAW = """
高兴 开心 快乐 欢喜 喜悦 愉悦 欣喜:1.3 愉快 欢乐 欢欣:1.2 兴奋:1.2 激动:1.2 雀跃:1.3
甜蜜:1.3 甜美:1.3 幸福:1.5 美满:1.4 满足:1.1 欣慰:1.2 舒心 畅快 痛快 惬意:1.2 悠然
欣喜若狂:2 心花怒放:2 笑:0.7 微笑:1.1 大笑:1.2 笑容:1.1 笑声:1 欢笑:1.1 乐呵呵:1.3
笑眯眯:1.2 眉开眼笑:1.8 喜上眉梢:1.6 笑意:1.1 咧嘴:0.9 忍俊不禁:1.4 莞尔:1.1
爱:0.9 喜欢:1.2 喜爱:1.2 钟爱:1.4 疼爱:1.3 宠爱:1.3 偏爱:1 心爱:1.2 热爱:1.5 挚爱:1.5
深爱:1.5 相爱:1.3 恋爱:1.1 恋慕:1.4 倾心:1.4 心动:1.3 温柔:1.3 温暖:1.4 温情:1.3
温馨:1.4 体贴:1.3 关怀:1.2 关心:1.1 爱护:1.2 怜惜:1.2 疼惜:1.3 珍惜:1.3 眷恋:1.3
依恋:1.2 思念:1.1 想念:1.1 牵挂:1.1 柔情:1.3 蜜意:1.4 亲昵:1.2 亲密:1.2 相拥:1.3
拥抱:1.3 亲吻:1.3 牵手:1.2 依偎:1.4
很好:1.2 极好:1.6 美好:1.5 完美:1.6 优美:1.4 优秀:1.5 出色:1.5 精彩:1.6 精妙:1.6
绝妙:1.7 巧妙:1.3 美妙:1.5 奇妙:1.4 动人:1.5 感人:1.6 震撼:1.7 惊艳:1.7 赞叹:1.5
赞赏:1.4 赞美:1.4 称赞:1.3 夸赞:1.3 佩服:1.4 敬佩:1.5 敬仰:1.5 钦佩:1.5 崇拜:1.5
欣赏:1.3 卓越:1.6 杰出:1.6 非凡:1.6 出众:1.5 超群:1.5 精湛:1.6 纯熟:1.3 娴熟:1.3
细腻:1.3 精致:1.4 精美:1.4 独特:1.3 新颖:1.3 深刻:1.4 深邃:1.4 透彻:1.3 睿智:1.5
聪慧:1.5 聪明:1.3 智慧:1.4 机智:1.4 灵敏:1.2 伶俐:1.2 才华:1.4 才情:1.4 天赋:1.3
希望:1.2 期望:1.1 期待:1.2 盼望:1.3 渴望:1.5 向往:1.3 憧憬:1.4 梦想:1.2 理想:1.1
信念:1.3 信心:1.3 自信:1.4 坚定:1.4 勇敢:1.5 勇气:1.4 坚毅:1.5 坚强:1.5 顽强:1.5
不屈:1.5 执着:1.3 坚持:1.3 努力:1.2 奋斗:1.3 拼搏:1.3 上进:1.2 积极:1.4 乐观:1.5
开朗:1.4 豁达:1.4 坦然:1.3 从容:1.3 淡定:1.2 平静:1 安宁:1.3 宁静:1.3 祥和:1.4
和睦:1.4 和谐:1.4 融洽:1.3
美丽:1.4 漂亮:1.3 俊美:1.4 秀美:1.4 娇美:1.4 明艳:1.3 绚丽:1.4 绚烂:1.4 灿烂:1.5
明媚:1.4 清新:1.3 清丽:1.3 静美:1.3 壮观:1.4 壮丽:1.5 迷人:1.4 醉人:1.5 宜人:1.3
舒适:1.3 清爽:1.3 明朗:1.3 晴朗:1.2 阳光:1.4 光明:1.5 明亮:1.3 光辉:1.4 光芒:1.3
璀璨:1.6 辉煌:1.6 闪耀:1.3 闪烁:1.1 柔和:1.2
顺利:1.3 成功:1.5 胜利:1.5 成就:1.5 功绩:1.4 收获:1.3 成果:1.3 圆满:1.5 如意:1.4
遂心:1.4 顺心:1.3 幸运:1.4 运气:1 福气:1.4 吉祥:1.4 安康:1.4 平安:1.4 太平:1.2
顺遂:1.4 好转:1.3 康复:1.4 痊愈:1.4 苏醒:1.2 重生:1.6 新生:1.5 转机:1.4 机遇:1.3
契机:1.2
感动:1.6 感激:1.5 感谢:1.4 感恩:1.5 谢意:1.3 触动:1.2 泪目:1.5 热泪盈眶:2
轻盈:1.2 轻快:1.3 欢快:1.4 明快:1.3 爽朗:1.4 豪爽:1.4 洒脱:1.4 自由:1.4 自在:1.3
闲适:1.3 舒畅:1.4 舒展:1.2
值得:1.1 珍贵:1.5 宝贵:1.5 难得:1.3 稀有:1.2 有趣:1.3 有意思:1.2 好玩:1.2
逗趣:1.3 幽默:1.3 诙谐:1.3 风趣:1.3 俏皮:1.2 可爱:1.4 乖巧:1.3 懂事:1.3 善良:1.5
仁慈:1.4 慈悲:1.4 宽厚:1.4 宽容:1.4 大度:1.4 慷慨:1.4 仗义:1.4 正直:1.5 正义:1.4
公正:1.4 诚实:1.4 坦诚:1.4 真诚:1.5 真挚:1.5 诚恳:1.4 忠实:1.4 可靠:1.4
暖意:1.3 生机:1.4 活力:1.4 蓬勃:1.4 繁华:1.3 丰盛:1.3 富足:1.3 甘甜:1.3 香甜:1.3
芬芳:1.3 清香:1.3
松了口气:1.3 安心:1.4 放心:1.3 轻松:1.3 解脱:1.4 释然:1.5 振奋:1.5 鼓舞:1.4
心头一暖:1.6 嘴角上扬:1.4 眉眼弯弯:1.4 眉飞色舞:1.5 和颜悦色:1.4 心满意足:1.6
厉害:1.2 棒:1.3 高明:1.2 周到:1.1 公平:1 能干:1.2 热情:1.2 大方:1.2 客气:0.9
"""

_EMO_NEG_RAW = """
悲伤:1.5 悲哀:1.5 悲痛:1.7 伤心:1.5 心碎:1.8 难过:1.4 难受:1.4 痛苦:1.6 痛心:1.6
苦楚:1.5 苦涩:1.4 辛酸:1.5 酸楚:1.4 凄凉:1.5 凄惨:1.7 凄苦:1.5 悲凉:1.5 悲怆:1.6
黯然:1.3 惆怅:1.4 忧郁:1.4 忧愁:1.4 哀愁:1.5 哀伤:1.5 哀怨:1.4 哀叹:1.4 叹息:1.2
叹气:1.2 哽咽:1.5 呜咽:1.5 抽泣:1.5 哭泣:1.5 流泪:1.4 落泪:1.4 泪水:1.2 眼泪:1.2
哭:1.1 痛哭:1.7 号啕:1.6 泪流满面:1.8 泪如雨下:1.8 以泪洗面:1.8 欲哭无泪:1.8
黯淡:1.2 灰暗:1.3 阴郁:1.4 沉郁:1.3 压抑:1.4 沉重:1.3 沉痛:1.6 沉寂:1.2 死寂:1.4
绝望:1.9 失望:1.5 失落:1.4 落寞:1.4 寂寞:1.4 孤独:1.6 孤单:1.5 孤寂:1.5 冷清:1.3
萧索:1.4 萧条:1.4 荒凉:1.4 苍凉:1.5 苍茫:1.2 迷茫:1.4 茫然:1.3 迷惘:1.4 空虚:1.5
空洞:1.3 怅然:1.3 惘然:1.3
愤怒:1.7 愤慨:1.7 愤恨:1.7 气愤:1.5 生气:1.3 恼怒:1.5 恼火:1.4 发怒:1.5 大怒:1.6
暴怒:1.8 震怒:1.8 狂怒:1.8 怒火:1.7 怒气:1.5 恼羞成怒:1.9 咬牙切齿:1.9 义愤填膺:1.9
怨恨:1.6 怨气:1.5 怨言:1.3 抱怨:1.4 埋怨:1.4 记恨:1.6 怀恨:1.6 痛恨:1.7 憎恨:1.8
憎恶:1.8 厌恶:1.6 讨厌:1.4 嫌弃:1.4 嫌恶:1.5 反感:1.4 恶心:1.5 不齿:1.5 鄙视:1.6
蔑视:1.6 轻视:1.4 看不起:1.5 嘲讽:1.6 嘲笑:1.5 讥讽:1.6 讽刺:1.6 挖苦:1.6 奚落:1.6
讥笑:1.5 耻笑:1.5 侮辱:1.7 羞辱:1.7 辱骂:1.7 谩骂:1.7 咒骂:1.7
害怕:1.4 恐惧:1.7 惊慌:1.5 惊恐:1.6 惊吓:1.4 惶恐:1.6 恐慌:1.6 慌张:1.4 慌乱:1.4
紧张:1.3 焦虑:1.6 忧虑:1.5 担忧:1.4 担心:1.3 忧心:1.5 忐忑:1.5 不安:1.4 惶惑:1.4
惊悸:1.5 心悸:1.3 胆寒:1.6 胆怯:1.4 怯懦:1.5 畏惧:1.5 畏缩:1.4 畏怯:1.5 恐怖:1.7
可怕:1.4 骇人:1.7 惊悚:1.6 毛骨悚然:2 不寒而栗:2 心惊胆战:2 提心吊胆:1.9 战战兢兢:1.8
糟糕:1.5 差劲:1.5 恶劣:1.7 拙劣:1.6 低劣:1.6 粗劣:1.5 粗糙:1.2 粗陋:1.4 简陋:1.3
破旧:1.2 破败:1.4 残破:1.4 破烂:1.5 肮脏:1.7 污秽:1.7 丑陋:1.6 丑恶:1.7 难看:1.4
刺眼:1.3 刺耳:1.3 难听:1.4 乏味:1.4 无聊:1.3 枯燥:1.4 单调:1.2 平淡:0.9 空泛:1.3
冗余:1.2 累赘:1.4 拖沓:1.4 冗长:1.3 啰嗦:1.4 啰唆:1.4 混乱:1.5 杂乱:1.3 凌乱:1.3
紊乱:1.5 错乱:1.5 胡乱:1.3 荒谬:1.6 荒唐:1.6 荒诞:1.5 可笑:1.3 愚蠢:1.7 愚昧:1.7
笨拙:1.5 蠢笨:1.6 无知:1.5 浅薄:1.6 肤浅:1.6 幼稚:1.4 天真:0.8 轻浮:1.5 浮躁:1.5
轻率:1.5 鲁莽:1.5 冲动:1.2 草率:1.5 马虎:1.4 粗心:1.3 疏忽:1.4 失误:1.4 错误:1.4
失败:1.6 挫败:1.6 挫折:1.5 崩塌:1.7 崩溃:1.8 破灭:1.7 毁灭:1.9 消亡:1.6 灭亡:1.8
死亡:1.8 死去:1.7 死:1.2 逝去:1.5 逝世:1.6 丧命:1.8 殒命:1.8 尸体:1.7 鲜血:1.4
血迹:1.5 血腥:1.8 惨烈:1.7 惨痛:1.7 惨状:1.6 惨不忍睹:2 残忍:1.8 残酷:1.8 残暴:1.9
暴虐:1.9 暴行:1.8 暴力:1.7 凶残:1.8 凶狠:1.7 凶恶:1.8 凶暴:1.8 恶毒:1.8 狠毒:1.8
阴毒:1.8 毒辣:1.7 阴险:1.7 狡诈:1.7 奸诈:1.7 虚伪:1.6 虚假:1.5 伪装:1.4 欺骗:1.7
欺诈:1.7 谎言:1.6 背叛:1.8 出卖:1.7 陷害:1.8 算计:1.5 阴谋:1.6 诡计:1.6 圈套:1.6
陷阱:1.6
困难:1.2 艰难:1.4 艰险:1.5 艰辛:1.5 艰苦:1.4 困苦:1.5 窘迫:1.5 拮据:1.4 潦倒:1.6
落魄:1.6 沦落:1.6 沉沦:1.6 堕落:1.7 颓废:1.6 颓丧:1.5 消沉:1.5 萎靡:1.5 沮丧:1.6
气馁:1.5 灰心:1.5 泄气:1.4 无力:1.4 疲惫:1.5 疲倦:1.4 疲劳:1.4 困倦:1.3 乏力:1.4
虚弱:1.4 衰弱:1.5 憔悴:1.5 消瘦:1.3 苍白:1.2 病态:1.5 病痛:1.5 疾病:1.4 疼痛:1.5
剧痛:1.7 刺痛:1.5 灼痛:1.5 酸痛:1.3 麻木:1.3 眩晕:1.4 昏厥:1.6 昏迷:1.6
冲突:1.5 矛盾:1.4 争执:1.4 争吵:1.4 吵闹:1.3 打斗:1.5 打架:1.4 搏斗:1.5 厮杀:1.8
战斗:1.3 战争:1.6 战乱:1.7 动乱:1.7 骚乱:1.7 纷争:1.5 纠纷:1.5 恩怨:1.3 仇恨:1.8
仇怨:1.7 报仇:1.6 复仇:1.6 报复:1.6 杀:1.2 杀戮:1.9 屠杀:2 残杀:1.9 谋杀:1.9
杀害:1.8 惨案:1.8 悲剧:1.6 灾难:1.8 灾祸:1.8 祸患:1.7 祸害:1.7 危害:1.6 危险:1.5
危机:1.5 险境:1.5 困境:1.5 绝境:1.8 逆境:1.5 险恶:1.7 凶险:1.7
遗憾:1.4 可惜:1.3 惋惜:1.4 懊悔:1.6 后悔:1.6 悔恨:1.7 痛惜:1.6 无奈:1.4 无助:1.6
被迫:1.4 不得已:1.4 徒劳:1.5 白费:1.4 枉然:1.4 徒然:1.4 落空:1.4 泡影:1.5 幻灭:1.6
冷漠:1.6 冷淡:1.5 冷酷:1.7 冷血:1.8 冷冰冰:1.5 冰冷:1.3 冰凉:1.2 阴冷:1.5 阴森:1.6
阴沉:1.5 幽暗:1.3 昏暗:1.3 黑暗:1.6 漆黑:1.3 阴霾:1.5 沉闷:1.4 憋闷:1.5 窒息:1.7
烦:1.1 烦恼:1.4 烦躁:1.5 烦闷:1.4 心烦:1.4 焦躁:1.6 急躁:1.5 暴躁:1.7 郁闷:1.5
憋屈:1.6 委屈:1.5 冤枉:1.5 冤屈:1.6 苦闷:1.5
失去:1.5 丢失:1.3 丧失:1.6 遗失:1.3 遗弃:1.7 抛弃:1.7 丢弃:1.5 放弃:1.4 舍弃:1.5
离别:1.5 分离:1.5 分手:1.5 离散:1.5 散去:1.2 消散:1.3 消失:1.2 消逝:1.4 离去:1.3
离开:0.9 错过:1.4 错失:1.5
怀疑:1.3 猜疑:1.5 疑心:1.4 疑虑:1.4 困惑:1.4 疑惑:1.3 迷惑:1.3 诡异:1.5 怪异:1.4
奇怪:1.1 古怪:1.3 离奇:1.4 蹊跷:1.4 可疑:1.5
恨:1.3 痛:1.1 愁:1.2 忧:1.2 怒:1.3
冷笑:1.6 苦笑:1.5 冷哼:1.5 皱眉:1.2 蹙眉:1.2 沉默:0.8 颤抖:1.4 发抖:1.4 僵住:1.4
愣住:1.2 怔住:1.2 揪心:1.7 心口一紧:1.6 心头一沉:1.7 咬牙:1.4 咬唇:1.2 面无表情:1.3
冷冷:1.3 铁青:1.5 煞白:1.5 惨白:1.5 面如死灰:1.8 目眦欲裂:1.9
"""

# 否定词：出现在情感词前面时把情感翻转
NEGATORS = ("没有", "不是", "从未", "未曾", "未能", "无法", "难以", "不必", "并非",
            "不", "没", "无", "未", "非", "别", "莫", "勿", "否")

# 程度副词：放大 / 缩小情感强度
DEGREE_UP = {
    "极其": 2.0, "极度": 2.0, "极为": 1.9, "无比": 1.9, "万分": 1.9, "异常": 1.8,
    "非常": 1.7, "超级": 1.7, "太过": 1.7, "十分": 1.6, "尤为": 1.6, "过于": 1.6,
    "最": 1.6, "实在": 1.5, "格外": 1.5, "分外": 1.5, "尤其": 1.5, "太": 1.5,
    "着实": 1.5, "确实": 1.4, "相当": 1.4, "很": 1.4, "真的": 1.4, "好": 1.3,
    "更": 1.3, "真": 1.3, "挺": 1.2,
}
DEGREE_DOWN = {
    "不太": 0.4, "不很": 0.5, "不算": 0.4, "有点儿": 0.6, "有点": 0.6, "有些": 0.6,
    "稍微": 0.5, "稍稍": 0.5, "略微": 0.5, "微微": 0.6, "些许": 0.6, "一点": 0.6,
    "略": 0.5, "稍": 0.5,
}

# 阴阳句信号词。HI = 高置信（出现即强烈可疑），LO = 弱信号（需配合褒贬词才成立）
YIN_HI = ("好一个", "真有你的", "有你的", "可真是", "您可真", "可真", "真够",
          "不愧是", "敢情", "可以啊", "行啊", "好得很", "真不错", "不错啊",
          "挺好啊", "真是好", "好意思")
YIN_LO = ("呵呵", "是吗", "真的吗", "哦", "哟", "哼", "是吧", "对吧",
          "原来如此", "厉害了", "真厉害")
YIN_RHET = ("难道", "何尝", "岂能", "岂有", "岂敢", "怎么可能", "哪有", "哪儿有",
            "凭什么", "何必", "有何", "怎会", "何曾", "莫非", "难道说")
YIN_TURN = ("不过", "只是", "可惜", "倒是", "却是", "然而", "没想到", "谁知",
            "殊不知", "反倒", "反而", "偏偏")
YIN_PUNCT = ("？！", "!?", "?!", "！？", "？？", "。。")


def _parse_lexicon(raw, sign=1.0):
    """把 "词语:权重" 形式的文本解析成字典（省略权重默认为 1.0）。"""
    out = {}
    for tok in raw.split():
        word, _, val = tok.partition(":")
        try:
            w = float(val) if val else 1.0
        except ValueError:
            w = 1.0
        out[word] = sign * w
    return out


EMO_LEX = _parse_lexicon(_EMO_POS_RAW, 1.0)
EMO_LEX.update(_parse_lexicon(_EMO_NEG_RAW, -1.0))

EMO_INDEX = {}
for _w in EMO_LEX:
    EMO_INDEX.setdefault(_w[0], []).append(_w)
for _k in EMO_INDEX:
    EMO_INDEX[_k].sort(key=len, reverse=True)   # 长词优先，避免"痛苦"被切成"痛"


# 精彩度（engagement）相关词：张力 / 冲突 / 动作 / 悬念 / 高潮事件。
# 这些词越多，通常意味着情节越有张力、越"好看"，与情感正负无关。
_WONDER_TENSION = _parse_lexicon("""
战斗:1.4 战争:1.5 厮杀:1.6 杀戮:1.7 搏斗:1.5 打斗:1.4 决斗:1.6 交锋:1.5 冲突:1.5
矛盾:1.3 争执:1.3 争吵:1.3 较量:1.5 对决:1.6 决战:1.7 危机:1.5 险境:1.5 绝境:1.7
复仇:1.5 报仇:1.5 背叛:1.6 阴谋:1.5 诡计:1.5 陷阱:1.5 追杀:1.7 逃亡:1.5 突围:1.6
悬念:1.5 惊险:1.7 刺激:1.4 紧张:1.4 扣人心弦:1.8 惊心动魄:1.9 高潮:1.5 转折:1.3
反转:1.5 意外:1.3 突变:1.4 奇遇:1.3 历险:1.4 冒险:1.5 探险:1.4 危机四伏:1.7
热血:1.5 激昂:1.5 振奋:1.5 震撼:1.6 燃:1.3 痛快:1.3 爽快:1.4 酣畅:1.4
""", 1.0)
_WONDER_TENSION_RE = re.compile("|".join(
    sorted(_WONDER_TENSION, key=len, reverse=True)))


def _count_tension(text):
    return len(_WONDER_TENSION_RE.findall(text))


def wonder_analysis(text, emo, st):
    """判断一本书是否"精彩 / 不精彩"。
    精彩度 = 情感起伏 + 情感强度 + 张力冲突 + 对话生动 + 节奏变化，五维加权。
    返回 {score, level, tone, comment, reasons, swing, intensity, tension, dialogue, pacing}。
    """
    sent_count = emo.get("sent_count", 0)
    swing = intensity = tension = dialogue = pacing = 0.0
    if sent_count >= 2:
        win = suggest_window(sent_count)
        cur = emotion_curve(emo, win, EMO_STEP_DEFAULT)
        sm = emotion_summary(cur, emo) if cur else None
        if sm:
            swing = clamp(sm["std"] / 0.55)
            charge = math.sqrt(sm["avg"] ** 2 + sm["std"] ** 2)
            intensity = clamp(charge / 0.50)
    # 张力 / 冲突密度：每百句命中数
    hits = _count_tension(text)
    if sent_count >= 1:
        tension = clamp((hits / float(sent_count) * 100.0) / 6.0)
    dialogue = clamp(st.get("dialogue_ratio", 0.0) / 0.18)
    pacing = clamp(st.get("sent_std", 0.0) / 10.0)

    score = 100.0 * (0.28 * swing + 0.18 * intensity + 0.22 * tension
                      + 0.16 * dialogue + 0.16 * pacing)

    # 注水惩罚：靠复读同一批词堆出来的"情绪起伏"和"节奏变化"不算精彩。
    # 滑窗重复率越高、用字越贫乏，扣得越狠。
    try:
        shingle_dup, _ = _shingle_dup_ratio(text)
    except Exception:
        shingle_dup = 0.0
    water = clamp(shingle_dup / 0.10)          # 10% 以上重复视为重度注水
    if water > 0:
        score *= (1.0 - 0.85 * water)
    rich = (st["distinct_cjk"] / float(st["cjk"])) if st.get("cjk") else 1.0
    if st.get("cjk", 0) >= 300 and rich < 0.10:
        score *= clamp(0.55 + 4.5 * rich)      # 用字贫乏同样按注水处理

    score = round(max(0.0, min(100.0, score)), 1)

    if score >= 72:
        level, tone = "精彩", "good"
    elif score >= 56:
        level, tone = "较精彩", "accent"
    elif score >= 40:
        level, tone = "中规中矩", "mid"
    elif score >= 24:
        level, tone = "平缓克制", "low"
    else:
        level, tone = "沉闷 / 读不下去", "low"

    reasons = []
    watered = water >= 0.35          # 注水严重时，起伏/强度这些指标已被复读刷分，不可信
    if water >= 0.25:
        reasons.append("复读与注水明显，情绪和冲突是被重复放大的，实际张力很弱")
    if not watered:
        if swing >= 0.6:
            reasons.append("情感起伏明显，读来跌宕起伏、有张力")
        elif swing <= 0.25:
            reasons.append("情感起伏平缓，情绪推进较平")
        if tension >= 0.55:
            reasons.append("冲突 / 悬念密集，情节张力强")
        elif tension <= 0.15 and hits > 0:
            reasons.append("冲突与悬念偏少，更偏日常 / 抒情")
        if dialogue >= 0.55:
            reasons.append("对话占比高，叙事生动、代入感强")
        if pacing >= 0.5:
            reasons.append("句式长短变化大，节奏不呆板")
    if not reasons:
        reasons.append("各项指标较为均衡，整体观感中规中矩")
    comment = ("这是一本%s的作品——" % level) + (
        "情节有张力、情绪有波澜，容易让人读进去。"
        if tone == "good" else
        "值得一读，但算不上特别抓人。"
        if tone == "accent" else
        "平稳顺读，但缺一点让人心跳加速的高潮。"
        if tone == "mid" else
        "情绪与冲突都偏淡，读起来安静克制；想要跌宕起伏的话可能不够抓人。")
    if water >= 0.35:
        comment = ("大量内容在复读相同的词句，情绪与冲突是被重复堆出来的，"
                   "实际读起来会很闷 —— 先把注水删掉，再谈精不精彩。")
    return {
        "score": score, "level": level, "tone": tone, "comment": comment,
        "reasons": reasons, "swing": round(swing, 2), "intensity": round(intensity, 2),
        "tension": round(tension, 2), "dialogue": round(dialogue, 2),
        "pacing": round(pacing, 2), "water": round(water, 2),
    }


def _scan_emotion(s, lex, index):
    """通用情感扫描：最长匹配 + 否定/程度修正，返回净值。lex/index 可切换。"""
    total = 0.0
    i, n = 0, len(s)
    while i < n:
        cands = index.get(s[i])
        if not cands:
            i += 1
            continue
        word = None
        for w in cands:
            if s.startswith(w, i):
                word = w
                break
        if word is None:
            i += 1
            continue
        flipped, deg = _context_modifier(s, i)
        v = lex[word] * deg
        if flipped:
            v = -v * 0.85
        total += v
        i += len(word)
    return total


def _context_modifier(s, i):
    """看情感词前面 1~3 个字有没有否定词 / 程度副词，返回 (是否否定, 强度倍数)。"""
    pre = s[max(0, i - 3):i]
    if not pre:
        return False, 1.0
    for L in (3, 2, 1):                       # 先认"不太/有点"这类弱化词
        if len(pre) >= L and pre[-L:] in DEGREE_DOWN:
            return False, DEGREE_DOWN[pre[-L:]]
    for L in (3, 2, 1):
        if len(pre) >= L and pre[-L:] in NEGATORS:
            rest = pre[:-L]
            for M in (3, 2, 1):
                if len(rest) >= M and rest[-M:] in DEGREE_UP:
                    return True, DEGREE_UP[rest[-M:]]
            return True, 1.0
    for L in (3, 2, 1):
        if len(pre) >= L and pre[-L:] in DEGREE_UP:
            return False, DEGREE_UP[pre[-L:]]
    return False, 1.0


def _sentence_emotion(s):
    """算一句的情感值，返回 (分值, 正面词数, 负面词数)。"""
    total = 0.0
    pos = 0
    neg = 0
    i = 0
    n = len(s)
    while i < n:
        cands = EMO_INDEX.get(s[i])
        if not cands:
            i += 1
            continue
        word = None
        for w in cands:
            if s.startswith(w, i):
                word = w
                break
        if word is None:
            i += 1
            continue
        flipped, deg = _context_modifier(s, i)
        v = EMO_LEX[word] * deg
        if flipped:
            v = -v * 0.85                     # 否定后强度略打折
        total += v
        if v > 0:
            pos += 1
        elif v < 0:
            neg += 1
        i += len(word)
    return total, pos, neg


def _yinyang_check(s, pos, neg):
    """
    判断一句是不是「阴阳句」——字面褒义实则带刺、反问、褒贬混用。
    返回 (强度, 理由) 或 None。
    """
    if len(s) < 5:
        return None
    hi = any(w in s for w in YIN_HI)
    lo = any(w in s for w in YIN_LO)
    rhet = any(w in s for w in YIN_RHET)
    turn = any(w in s for w in YIN_TURN)
    punct = any(p in s for p in YIN_PUNCT)
    quoted = DIALOG_RE.search(s) is not None

    strength = 0.0
    reasons = []

    def add(v, why):
        """加分并记理由（理由去重，避免出现"明褒实贬/明褒实贬"）。"""
        nonlocal strength
        strength += v
        if why not in reasons:
            reasons.append(why)

    if hi:
        add(1.6, "明褒实贬" if pos else ("反语带刺" if neg else "反讽语气"))
    if lo and not hi:      # 已经有强信号时不再重复计一遍弱信号
        if pos:
            add(2.0, "明褒实贬")
        elif neg:
            add(1.6, "反语带刺")
        else:
            add(0.9, "语气反讽")
    if pos and rhet:
        add(1.5, "反问语气")
    if pos and neg and turn:
        add(1.6, "褒贬混用")
    if pos and neg and not (turn or hi or lo or rhet):
        add(0.6, "情感矛盾")
    if quoted and (hi or turn) and (pos or neg):
        add(0.4, "引号反差")
    if punct and (pos or neg) and len(reasons) <= 1:
        add(0.4, "标点反常")
    if strength < 1.5:
        return None
    return min(3.0, strength), "/".join(reasons[:2])


def _trim(s, n):
    """把句子压成一行并截断。"""
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= n else s[:n] + "…"


def _analyze_emotion(st):
    """逐句算情感值并标出阴阳句，结果供滑窗曲线复用。"""
    sents = st.get("sent_list") or []
    n = min(len(sents), EMO_SENT_CAP)
    scores = [0.0] * n
    flags = [0] * n
    yin = []
    yin_total = 0
    for i in range(n):
        s = sents[i]
        v, p, g = _sentence_emotion(s)
        scores[i] = v
        hit = _yinyang_check(s, p, g)
        if hit:
            flags[i] = 1
            yin_total += 1
            if len(yin) < EMO_YIN_STORE:
                yin.append({"index": i + 1, "text": _trim(s, 220),
                            "strength": hit[0], "reason": hit[1]})
    pos_sent = sum(1 for v in scores if v > 0.05)
    neg_sent = sum(1 for v in scores if v < -0.05)
    yin.sort(key=lambda d: (-d["strength"], d["index"]))
    return {
        "sent_scores": scores,
        "yin_flags": flags,
        "yin_total": yin_total,
        "yin_list": yin,
        "sent_count": n,
        "sent_truncated": len(sents) > n,
        "pos_sent": pos_sent,
        "neg_sent": neg_sent,
        "avg": (sum(scores) / float(n)) if n else 0.0,
    }


def suggest_window(sent_count, base=EMO_WINDOW_DEFAULT):
    """给一段文本挑个合适的默认窗口：句子太少时用 100 句窗口只会剩一个点。"""
    n = int(sent_count or 0)
    if n < 130:
        return max(5, min(base, n // 4))
    return base


def emotion_curve(emo, window=EMO_WINDOW_DEFAULT, step=EMO_STEP_DEFAULT):
    """
    用窗口在句序列上滑动，返回曲线点列表。
    每个点：{"start": 起始句号(从1计), "end": 结束句号, "value": 情感值, "yin": 阴阳句数}
    """
    scores = emo.get("sent_scores") or []
    flags = emo.get("yin_flags") or []
    n = len(scores)
    if n < 1:
        return []
    window = int(max(1, min(int(window), n)))
    step = int(max(1, int(step)))

    pre = [0.0] * (n + 1)                      # 前缀和：O(n) 而不是 O(n×窗口)
    for i, v in enumerate(scores):
        pre[i + 1] = pre[i] + v
    yp = None
    if flags:
        yp = [0] * (n + 1)
        for i, f in enumerate(flags):
            yp[i + 1] = yp[i] + f

    pts = []
    last = n - window
    s = 0
    while s <= last:
        e = s + window
        pts.append({
            "start": s + 1,
            "end": e,
            "value": (pre[e] - pre[s]) / float(window),
            "yin": (yp[e] - yp[s]) if yp else 0,
        })
        s += step
    return pts


def emotion_summary(curve, emo):
    """从曲线里提炼几个能一句话说清的结论。"""
    if not curve:
        return None
    vals = [p["value"] for p in curve]
    hi = max(curve, key=lambda p: p["value"])
    lo = min(curve, key=lambda p: p["value"])
    avg = sum(vals) / float(len(vals))
    mean = avg
    var = sum((v - mean) ** 2 for v in vals) / float(max(1, len(vals) - 1))
    std = math.sqrt(var)
    if avg > 0.15:
        base = "整体偏积极"
    elif avg < -0.15:
        base = "整体偏消极"
    else:
        base = "整体中性"
    trend = vals[-1] - vals[0]
    if trend > 0.3:
        trend_word = "由低走高（结局上扬）"
    elif trend < -0.3:
        trend_word = "由高走低（结局下沉）"
    else:
        trend_word = "首尾持平"
    return {
        "count": len(curve),
        "high": hi,
        "low": lo,
        "avg": avg,
        "std": std,
        "span": hi["value"] - lo["value"],
        "base": base,
        "trend": trend,
        "trend_word": trend_word,
    }


