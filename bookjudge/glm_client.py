# -*- coding: utf-8 -*-
"""在线审读：智谱 GLM、阿里云百炼千问与 DeepSeek。"""
from __future__ import annotations

import json
import os
import re
import threading
import time

from . import constants as C
from . import providers as _PROV
from .angles import ANGLE_ORDER
from .aspects import ASPECT_ORDER
from .constants import CJK_RE, DIM_ORDER, fmt_int
from .content import _extract_characters, _split_chapters

# ----------------------------------------------------------------------------
# 一·B、在线分析（智谱开放平台 · GLM-4.7-Flash / GLM-5.3-Flash）
# ----------------------------------------------------------------------------
#
# 设计：人物 / 全书摘要 / 精彩度 / 情感曲线 这四项优先走 GLM 在线分析；
# 只有「无网络 / 调用失败」时才退回本地词典模型与本地情感统计。
#
# 调用方式：优先使用官方 zai-sdk（ZhipuAiClient，需 pip install zai-sdk，
# 见同目录 requirements.txt 与「一键安装依赖.bat」）；若未安装 zai-sdk，
# 则自动回退到内置 urllib 直连（零第三方依赖，保证程序开箱可用）。
#
# 联网状态用模块级 GLM_AVAILABLE 记录：None=尚未探明 / True=在线 / False=离线。
# 一旦某次调用失败就置为 False，避免后续反复超时；界面上的「重连」按钮会把它
# 重置回 None 重新尝试。

# API Key 一律不写进源码：优先读设置窗口保存的注册表，其次读环境变量
# GLM_API_KEY。两者都没有时留空，界面会提示去设置里填写。
GLM_API_KEY = os.environ.get("GLM_API_KEY", "")
GLM_MODEL = "glm-5.3-flash"          # 默认模型（新一代旗舰；可在界面中切换）
QWEN_MODEL = "qwen3.8-flash"
QWEN_ENDPOINT = "https://cn-beijing.maas.qianwenaiapi.com/compatible-mode/v1/chat/completions"
LOCAL_QWEN_MODEL = "local-qwen3.6"
LOCAL_QWEN_ENDPOINT = "http://127.0.0.1:8080/v1/chat/completions"
# 菜单标识与推理服务注册的模型 ID 分开，换 GGUF 时可用环境变量覆盖。
LOCAL_QWEN_DEFAULT_ID = r"models\Qwen3.6-35B-A3B-Uncensored-HauhauCS-Aggressive-IQ2_M.gguf"
# 模型目录不再写死在这里：设置窗口里勾选的提供商与模型存在 providers.json，
# 这里只做一次镜像，让老的调用方（GLM_MODEL_CHOICES / GLM_MODEL_NAMES）继续可用。
GLM_MODEL_CHOICES = []
GLM_MODEL_NAMES = {}
GLM_MODEL_SHORT = {}
GLM_NAME_TO_ID = {}
GLM_SHORT_TO_ID = {}


def sync_models():
    """把 providers 注册表镜像成模块级目录；设置窗口改完模型后调用。"""
    global GLM_MODEL, GLM_MODEL_CHOICES, GLM_MODEL_NAMES, GLM_MODEL_SHORT
    global GLM_NAME_TO_ID, GLM_SHORT_TO_ID
    broken = False
    try:
        # 只镜像「设置里勾选用于审读」的模型：侧栏下拉框就只出现这几项。
        entries = _PROV.model_entries(only_selected=True)
    except Exception:
        entries = []
        broken = True
    # 只有「注册表读不出来」才退回内置三家的默认值。用户主动把勾选全取消
    # 是一个合法状态，要让它真的空着，主页才能提示去设置里添加模型。
    if not entries and broken:
        entries = [(LOCAL_QWEN_MODEL, "本地千问3.6", "本地千问3.6"),
                   (QWEN_MODEL, "Qwen3.8-Flash", "Qwen3.8-Flash（阿里云百炼）"),
                   ("glm-5.3-flash", "GLM-5.3-Flash", "GLM-5.3-Flash（新一代旗舰）")]
    GLM_MODEL_CHOICES = [mid for mid, _short, _full in entries]
    GLM_MODEL_SHORT = {mid: short for mid, short, _full in entries}
    GLM_MODEL_NAMES = {mid: full for mid, _short, full in entries}
    GLM_NAME_TO_ID = {full: mid for mid, full in GLM_MODEL_NAMES.items()}
    GLM_SHORT_TO_ID = {short: mid for mid, short in GLM_MODEL_SHORT.items()}
    if GLM_MODEL not in GLM_MODEL_CHOICES and GLM_MODEL_CHOICES:
        # 原来选的模型被取消勾选/删掉了：落到目录里的第一个，别让请求打到不存在的模型
        GLM_MODEL = GLM_MODEL_CHOICES[0]
# 支持并默认开启「深度思考」的模型：本程序要求直接输出 JSON，
# 对这些模型显式传 thinking={"type":"disabled"} 关闭推理（更快、JSON 更稳）。
# glm-4-flash-250414 本身没有推理能力，无需传该参数。
_GLM_THINK_OFF = {"glm-4.7-flash", "glm-4.5-flash"}

# 「始终思考」的模型：官方接口明确拒绝 thinking={"type":"disabled"}
# （HTTP 400 / code 1210：该模型始终思考，请使用 low、high 或 max），
# 只能改用 reasoning_effort 把推理压到最低档。实测 low 档推理 token 为 0，
# 正文直接输出，速度与「关闭思考」等效。
_GLM_ALWAYS_THINK = {"glm-5.3-flash"}


def _think_params():
    """返回该模型应当附带的推理控制参数（合并进请求体 / SDK kwargs）。"""
    if _is_deepseek(GLM_MODEL):
        # DeepSeek 思考模式默认开启、effort 默认 high：审读只要最终 JSON，
        # 思维链既拖慢速度又占输出配额，这里显式关掉（官方 OpenAI 格式写法）。
        return {"thinking": {"type": "disabled"}}
    if GLM_MODEL in _GLM_ALWAYS_THINK:
        return {"reasoning_effort": "low"}
    if GLM_MODEL in _GLM_THINK_OFF:
        return {"thinking": {"type": "disabled"}}
    return {}


def glm_display_name():
    """当前模型的展示名（用于界面与报告）。"""
    return GLM_MODEL_NAMES.get(GLM_MODEL, GLM_MODEL)


def glm_short_name(model=None):
    """当前模型的短名（侧栏下拉框用）。"""
    m = GLM_MODEL if model is None else model
    return GLM_MODEL_SHORT.get(m, GLM_MODEL_NAMES.get(m, m))


def set_glm_model(name):
    """切换在线分析所用模型，并重置可用性以便重新探明。"""
    global GLM_MODEL, GLM_AVAILABLE, GLM_LAST_ERROR
    if name in GLM_MODEL_CHOICES:
        GLM_MODEL = name
        GLM_AVAILABLE = None
        GLM_LAST_ERROR = ""


def glm_enabled():
    """在线审读总开关：False 时全程序只走本地统计，连探测都不发。"""
    return GLM_ENABLED


def set_glm_enabled(on):
    """打开/关闭在线审读。关闭后立即把状态标记为「本地」，但保留钥匙与模型。"""
    global GLM_ENABLED, GLM_LAST_ERROR
    GLM_ENABLED = bool(on)
    GLM_LAST_ERROR = "" if GLM_ENABLED else "已关闭在线审读（本地模式）"
    return GLM_ENABLED


# 启动时就把注册表镜像成模块级目录：一打开就是正确的模型列表。
try:
    sync_models()
except Exception:
    pass


GLM_ENDPOINT = "https://open.bigmodel.cn/api/paas/v4/chat/completions"
GLM_ENABLED = True                   # 总开关：False=只用本地统计，不发任何请求
GLM_AVAILABLE = None                 # None=未探明 / True=在线 / False=离线
GLM_LAST_ERROR = ""                  # 最近一次在线分析失败的原因（供界面/报告展示）
_GLM_MAX_CHARS = 70000               # 单次送入模型的正文上限（约 50K token，留足余量）
_GLM_HTTP_TIMEOUT = 150              # 单次调用超时（秒）

# —— 分段通读（map-reduce）参数 ——
# 旧实现把全书压成 7 万字一次性塞给模型，几十万字的书只看得到 1% 的正文，
# 结论必然是臆测。新实现按「分段通读 → 汇总」两步走：
#   · 每段 24000 字连续正文（够模型看清一段完整情节与人物关系）；
#   · 最多取 20 段，超出时在全书中等距抽样，保证覆盖从头到尾；
#   · 每段的笔记很小，最后用一次汇总请求合成全书结论。
# 这样长书实际进入模型的正文从 7 万字提升到 48 万字，且分布均匀。
_GLM_CHUNK_CHARS = int(os.environ.get("GLM_CHUNK_CHARS") or 24000)
_GLM_MAX_CHUNKS = int(os.environ.get("GLM_MAX_CHUNKS") or 0)   # 0=按全书长度自适应
_GLM_MAX_CHUNKS_CAP = 48             # 自适应上限：再多就只是刷接口，边际收益极低
_GLM_CHUNK_WORKERS = int(os.environ.get("GLM_CHUNK_WORKERS") or 6)  # 并发通读段数
_GLM_CHUNK_RETRY = 2                 # 单段最多尝试次数（失败就跳过该段）
# 汇总请求要一次性输出全书结论（人物/摘要/情感弧/五维/阴阳句/诊断/角度），
# 4096 token 经常在半路被截断导致 JSON 解析失败，这里给足配额。
_GLM_MERGE_TOKENS = int(os.environ.get("GLM_MERGE_TOKENS") or 8192)

_GLM_PROMPT = (
    "你是专业的文学编辑与书评人。用户会提供一本小说的正文，"
    "若正文很长，会按时间顺序等分为若干段、每段各取一段连续样本，"
    "并用【第 N 段 / 共 M 段】标注它在全书中的位置——"
    "你必须依据这些覆盖全书各阶段的样本，还原整本书的故事情节走向，"
    "而不是只看开头和结尾。请完成八件事，"
    "并只输出一个严格的 JSON 对象（不要任何额外说明、不要使用 Markdown 代码块）：\n"
    "{\n"
    '  "characters": [{"name": "人物姓名", "role": "一句话定位，如主角/反派/挚友，最多12字"}],\n'
    '  "summary": "全书主要内容的简要概括，3~6句话，覆盖主要情节走向与人物命运",\n'
    '  "plot_acts": [\n'
    '    {"label": "开端/发展/高潮/结局 之一", "text": "这一阶段具体发生了什么：谁做了什么、'
    '局面怎么变化、结局如何收束，80~200字，必须写出具体情节而不是概括评价"}\n'
    '  ],\n'
    '  "key_points": ["内容要点1", "内容要点2", "内容要点3", "内容要点4", "内容要点5"],\n'
    '  "audience": {\n'
    '    "summary": "一句话说清这本书最适合谁读，30~60字",\n'
    '    "fit": [{"name": "读者人群名（如通勤碎片时间读者/慢热文学读者）", '
    '"score": 0到100的整数, "reason": "为什么这类人会喜欢，结合书里的具体特征，40~90字"}],\n'
    '    "avoid": ["这类人可能会不适应：具体原因，30~80字"],\n'
    '    "profile": {"threshold": 0到100的整数, "plot": 0到100的整数, '
    '"emotion": 0到100的整数, "length": 0到100的整数}\n'
    '  },\n'
    '  "wonder": {"score": 0到100的整数, "level": "精彩/较精彩/中规中矩/平缓克制/沉闷 之一", '
    '"comment": "一句话总体评价", "reasons": ["理由1","理由2","理由3"]},\n'
    '  "sentiment": [\n'
    '    {"stage": "开端", "value": -100到100的整数, "plot": "这一阶段发生了什么（结合原文，≤40字）", '
    '"mood": "这一阶段的情绪基调（≤12字）"},\n'
    '    {"stage": "铺垫/发展/高潮/转折/结局 之一", "value": 整数, "plot": "...", "mood": "..."}\n'
    '  ],\n'
    '  "arc": {"ups_downs": "跌宕起伏/平缓推进/一路下沉/一路昂扬/先抑后扬/先扬后抑 之一", '
    '"shape": "用一句话描述整条情感弧线的形状", '
    '"comment": "结合情节说明为什么是这样的走向，≤80字", '
    '"turning_points": [{"stage_index": 转折后阶段在sentiment中的序号（从1开始）, "at": "哪个情节处", "event": "发生什么转折", '
    '"from": 转折前情绪值, "to": 转折后情绪值}]},\n'
    '  "dimensions": {\n'
    '    "structure": {"score": 0到100的整数, "comment": "一句话总评，≤20字", '
    '"aspects": [{"name": "分析角度名", "level": "优秀/良好/一般/薄弱 之一", '
    '"note": "该角度的具体分析与打分依据，结合原文展开"}]},\n'
    '    "richness": {"score": 0到100的整数, "comment": "一句话总评，≤20字", '
    '"aspects": [{"name": "分析角度名", "level": "优秀/良好/一般/薄弱 之一", '
    '"note": "该角度的具体分析与打分依据，结合原文展开"}]},\n'
    '    "readability": {"score": 0到100的整数, "comment": "一句话总评，≤20字", '
    '"aspects": [{"name": "分析角度名", "level": "优秀/良好/一般/薄弱 之一", '
    '"note": "该角度的具体分析与打分依据，结合原文展开"}]},\n'
    '    "cleanliness": {"score": 0到100的整数, "comment": "一句话总评，≤20字", '
    '"aspects": [{"name": "分析角度名", "level": "优秀/良好/一般/薄弱 之一", '
    '"note": "该角度的具体分析与打分依据，结合原文展开"}]},\n'
    '    "originality": {"score": 0到100的整数, "comment": "一句话总评，≤20字", '
    '"aspects": [{"name": "分析角度名", "level": "优秀/良好/一般/薄弱 之一", '
    '"note": "该角度的具体分析与打分依据，结合原文展开"}]}\n'
    '  },\n'
    '  "aspects": {\n'
    '    "tension": {"score": 0到100, "level": "优秀/良好/一般/偏弱/薄弱 之一", '
    '"note": "结合全书的情节张力评价", "evidence": ["依据1","依据2"]},\n'
    '    "character": {"score": 0到100, "level": "…", "note": "人物塑造评价", "evidence": ["…"]},\n'
    '    "scene": {"score": 0到100, "level": "…", "note": "场景质感评价", "evidence": ["…"]},\n'
    '    "theme": {"score": 0到100, "level": "…", "note": "主题立意评价", "evidence": ["…"]},\n'
    '    "resonance": {"score": 0到100, "level": "…", "note": "情感共鸣评价", "evidence": ["…"]},\n'
    '    "pacing": {"score": 0到100, "level": "…", "note": "叙事节奏评价", "evidence": ["…"]}\n'
    '  },\n'
    '  "yin_yang": {"list": [{"text": "从原文逐字摘录的原句，≤80字", '
    '"type": "明褒实贬/反问带刺/褒贬混用/语气表里不一 之一", '
    '"reason": "一句话归类", '
    '"explain": "结合上下文说明为什么这句话是阴阳句", '
    '"confidence": 0到1的小数}], "self_check": "是否逐条核对过 text 确实出现在原文中"},\n'
    '  "diagnosis": {"highlights": ["亮点1","亮点2","亮点3"], '
    '"issues": ["问题1","问题2","问题3"], "suggestions": ["建议1","建议2","建议3"]},\n'
    '  "angles": {\n'
    '    "lexical": {"score": 0~100, "comment": "词汇丰富度的判断依据，≤60字"},\n'
    '    "syntax": {"score": 0~100, "comment": "句法复杂度的判断依据，≤60字"},\n'
    '    "structure": {"score": 0~100, "comment": "篇章结构的判断依据，≤60字"},\n'
    '    "narrative": {"score": 0~100, "comment": "叙事手法的判断依据，≤60字"},\n'
    '    "rhetoric": {"score": 0~100, "comment": "修辞表现的判断依据，≤60字"},\n'
    '    "emotion": {"score": 0~100, "comment": "情感张力的判断依据，≤60字"},\n'
    '    "difficulty": {"score": 0~100, "comment": "易读性的判断依据，≤60字"},\n'
    '    "hygiene": {"score": 0~100, "comment": "语言规范的判断依据，≤60字"}\n'
    "  }\n"
    "}\n"
    "要求：\n"
    "1) characters 只列文中真实出现的主要角色，最多 8 个，按重要度排序；\n"
    "2) summary 用简体中文、客观，覆盖开端—发展—高潮—结局；\n"
    "3) wonder.score 综合情节张力、情感起伏、可读性判断：精彩给 70+，"
    "较精彩 56~69，中规中矩 40~55，平缓克制 24~39，沉闷 <24；\n"
    "4) sentiment 必须给出 6~24 个【按情节阶段顺序排列】的对象，"
    "stage 用 开端/铺垫/发展/高潮/转折/结局（可重复、可细分），"
    "value 为该阶段整体情绪（-100~100，正数=积极温暖喜悦，负数=压抑悲伤紧张），"
    "plot 必须结合原文写出这一阶段具体发生了什么，mood 写情绪基调；"
    "各阶段 value 要真实反映情节带来的起伏，禁止全部相同或只做机械渐变，"
    "必须能看出哪里上扬、哪里下坠、哪里反转；"
    "arc 要据此判断整本书是否跌宕起伏，并列出关键转折点；\n"
    "5) dimensions 五个键分别表示 结构完整度/文采词汇/可读易读/文本规范/原创不注水；"
    "每个键的 score 为 0~100 整数，aspects 为 2~4 个分析角度，"
    "note 必须结合原文具体展开，说清楚分数怎么得出来的；\n"
    "6) aspects 六个键是额外的文学鉴赏维度：情节张力/人物塑造/场景质感/主题立意/"
    "情感共鸣/叙事节奏。每项给 0~100 分与等级，note 要结合全书内容给出理由，"
    "evidence 给 1~3 条具体依据（可引用原文短句），六个键都必须给出；\n"
    "7) yin_yang.list 找文中「阴阳句」（明褒实贬、反问带刺、褒贬混用、语气表里不一）。"
    "【最重要】text 必须是原文中一字不差出现过的原句或原句连续片段，"
    "绝对不允许改写、润色、概括或凭空编造；输出前逐条自检 text 是否真的在正文里，"
    "对不上的条目直接删掉；每条给 type / reason / explain / confidence，"
    "confidence 低于 0.6 的不要列出；最多 10 条，按可疑程度排序，没有就给空数组；\n"
    "8) diagnosis 站在资深编辑角度给出亮点/问题/建议各 2~4 条，要具体、可执行；\n"
    "9) angles 八个键是「评价角度地图」：lexical=词汇丰富度、syntax=句法复杂度、"
    "structure=篇章结构、narrative=叙事手法、rhetoric=修辞表现、"
    "emotion=情感张力、difficulty=易读性、hygiene=语言规范。"
    "每项 score 为 0~100 整数（越大越好，易读性也是越易读分越高），"
    "comment 必须结合正文的具体证据说明这个分数是怎么得出的，禁止只写「不错」「一般」；"
    "八个键都必须给出，不能省略、不能返回空对象；\n"
    "10) plot_acts 是「结构推进」：按开端/发展/高潮/结局的顺序，"
    "给出 3~6 段，每段 label 用阶段名（可加小标题，如「开端·雪夜来客」），"
    "text 必须写出该阶段的具体情节——谁、在哪里、做了什么、局面如何变化，"
    "80~200 字，禁止只写「故事由此展开」这类空话，也禁止把 summary 拆句复制过来；"
    "全书明显分成更多阶段时可给到 6 段，短篇最少给 3 段；\n"
    "11) key_points 是「内容要点」：5~8 条，每条 15~45 字，"
    "分别覆盖核心冲突、关键转折、人物关系、主题落点等不同侧面，"
    "彼此不重复，也不要与 plot_acts 的句子雷同；\n"
    "12) audience 是「适合人群」：summary 一句话点明这本书写给谁；"
    "fit 给 4~6 类读者，name 用具体的读者画像（不要写「所有人」「读者」这种空词），"
    "score 为该人群的匹配度（0~100 整数，要有区分度，不要全部 90+），"
    "reason 必须引用书里的具体特征（节奏、语言、情绪浓度、篇幅、题材）说明为什么适合；"
    "avoid 给 2~4 条「可能不适合」的具体原因，同样要落到书的特征上；"
    "profile 四个 0~100 的整数分别表示 阅读门槛/情节浓度/情感浓度/篇幅负担，"
    "数值要能和你给出的 fit/avoid 互相印证；\n"
    "13) 必须返回合法 JSON，字段名与上面完全一致。"
)


def glm_mode():
    """返回当前联网状态：online / local / auto（尚未探明）。"""
    if not GLM_ENABLED:
        return "off"
    if GLM_AVAILABLE is True:
        return "online"
    if GLM_AVAILABLE is False:
        return "local"
    return "auto"


def glm_status_text():
    """给界面看的一句话状态：是否开启、是否连通、模型是谁。"""
    if not GLM_ENABLED:
        return "已关闭 · 仅本地统计"
    model = glm_display_name()
    if GLM_AVAILABLE is True:
        return "已连接 · %s" % model
    if GLM_AVAILABLE is False:
        return "未连接 · %s" % (GLM_LAST_ERROR or "鉴权失败")
    return "未探明 · %s" % model


def glm_status_word():
    """只回状态词，不带模型名。

    侧栏的下拉框已经写着当前模型，状态行再重复一遍「未探明 · GLM-5.3-Flash
    （新一代旗舰）」会挤成两行、还把橙色的警示色刷满整个侧栏底部——那行橙字
    其实是全侧栏最抢眼的东西，读起来像出错。这里只留状态本身。
    """
    if not GLM_ENABLED:
        return "已关闭 · 仅本地统计"
    if GLM_AVAILABLE is True:
        return "已连接"
    if GLM_AVAILABLE is False:
        return "未连通 · " + ((GLM_LAST_ERROR or "鉴权失败").strip()[:20])
    return "尚未连通"


def _is_deepseek(model):
    """模型是否走 DeepSeek（内置 deepseek 提供商，或自定义但地址指向它）。"""
    prov = _provider_of(model) or {}
    return prov.get("kind") == "deepseek"


def _provider_of(model):
    """模型属于哪个提供商；注册表读不出来时返回 None（走老的常量分支）。"""
    try:
        return _PROV.provider_for_model(model)
    except Exception:
        return None


def _model_api_key(model):
    """Key 一律来自 providers 注册表（界面里填的 > 环境变量 > 内置默认）。"""
    prov = _provider_of(model)
    if prov:
        try:
            return _PROV.api_key(prov["id"])
        except Exception:
            pass
    if model == QWEN_MODEL:
        return os.environ.get("DASHSCOPE_API_KEY", "").strip()
    return GLM_API_KEY


def _missing_key_message(model):
    prov = _provider_of(model)
    if prov:
        return "未配置 %s 的 API Key" % (prov.get("name") or prov["id"])
    return ("未配置 DASHSCOPE_API_KEY（阿里云百炼）" if model == QWEN_MODEL
            else "未配置 GLM_API_KEY")


def probe_glm(timeout=12):
    """发一次极小的请求，验证 key/网络/模型是否真的可用。

    与 _try_glm 的区别：不重试、不搬运正文、只回一句「你好」，
    因此可以在界面上点一下就测，几十毫秒到几秒内给出结论。
    返回 (ok: bool, msg: str)，并同步更新 GLM_AVAILABLE / GLM_LAST_ERROR。
    """
    global GLM_AVAILABLE, GLM_LAST_ERROR
    if not GLM_ENABLED:
        GLM_LAST_ERROR = "已关闭在线审读（本地模式）"
        return False, GLM_LAST_ERROR
    if GLM_MODEL != LOCAL_QWEN_MODEL and not _model_api_key(GLM_MODEL):
        GLM_AVAILABLE = False
        GLM_LAST_ERROR = _missing_key_message(GLM_MODEL)
        return False, GLM_LAST_ERROR
    try:
        out = _glm_ask("你是一个连接测试助手。", "请只回复两个字：正常",
                       max_tokens=16, timeout=timeout)
    except _GlmAuthError as exc:
        GLM_AVAILABLE = False
        GLM_LAST_ERROR = str(exc)
        return False, GLM_LAST_ERROR
    except Exception as exc:
        GLM_AVAILABLE = None
        GLM_LAST_ERROR = str(exc) or exc.__class__.__name__
        return False, GLM_LAST_ERROR
    if out is None:
        GLM_AVAILABLE = None
        GLM_LAST_ERROR = "服务无响应"
        return False, GLM_LAST_ERROR
    GLM_AVAILABLE = True
    GLM_LAST_ERROR = ""
    return True, "已连接 · %s" % glm_display_name()


def _glm_sample(text, segments=16):
    """取送模型的正文样本：全书分段均匀取样，保证情感弧线覆盖整本书。

    旧实现只取「开头 55% + 结尾 45%」，整段中部情节被丢掉，模型只能凭
    开头和结尾臆测情绪走向，这正是「在线情感曲线不准确、看不到跌宕起伏」
    的根因。新实现把全书等分为 segments 段，每段各取一份连续样本，
    用「【第 N 段 / 共 M 段】」标注位置，模型据此按情节阶段给出情绪值。
    段落边界尽量落在换行/句号处，避免把一句话拦腰截断。
    """
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    n = len(text)
    cap = _GLM_MAX_CHARS
    if n <= cap:
        return text
    per = max(1, cap // segments)
    parts = []
    for i in range(segments):
        start = n * i // segments
        end = n * (i + 1) // segments
        if end <= start:
            continue
        chunk = text[start:start + per]
        # 尽量在标点/换行处收尾，减少半句
        cut = max(chunk.rfind("\n"), chunk.rfind("。"),
                  chunk.rfind("！"), chunk.rfind("？"), chunk.rfind("…"))
        if cut > per // 2:
            chunk = chunk[:cut + 1]
        parts.append("【第 %d 段 / 共 %d 段｜全文进度约 %d%%】%s" %
                     (i + 1, segments, (start * 100 // n), chunk.strip()))
    return ("以下为全书按时间顺序等分为 %d 段的连续取样（不是只取开头和结尾），"
            "请据此还原整本书的情节推进与情绪起伏：\n\n" % segments
            + "\n\n".join(parts))


class _GlmTransientError(RuntimeError):
    """智谱侧临时故障（限流 429 / 服务端 5xx / 网络抖动 / 偶发解析失败）。
    稍后重试通常能恢复，不应让本会话永久离线。"""


class _GlmAuthError(RuntimeError):
    """鉴权硬故障（401 / 403）：Key 无效或无权限，本会话重试无益，转本地。"""


# 官方 zai-sdk 客户端（懒加载并缓存，避免未安装时 import 报错）
_GLM_CLIENT = None


def _glm_client():
    """返回（并缓存）一个 ZhipuAiClient 实例；未安装 zai-sdk 时抛 ImportError。"""
    global _GLM_CLIENT
    if _GLM_CLIENT is None:
        from zai import ZhipuAiClient
        _GLM_CLIENT = ZhipuAiClient(api_key=_model_api_key(GLM_MODEL) or GLM_API_KEY)
    return _GLM_CLIENT


# 本机 llama.cpp 当前上下文为 16384；同时限制输入并预留正常的 JSON 输出。
_LOCAL_QWEN_INPUT_LIMIT = 15000
_LOCAL_QWEN_CONTEXT = 16384
_LOCAL_QWEN_TEMPLATE_RESERVE = 256
_LOCAL_QWEN_CHUNK_CHARS = 10000


def _fit_local_qwen_input(system, user, max_tokens, count_tokens):
    """超限时保留正文/笔记的头尾；系统提示词始终完整。"""
    limit = min(_LOCAL_QWEN_INPUT_LIMIT,
                _LOCAL_QWEN_CONTEXT - max_tokens) - _LOCAL_QWEN_TEMPLATE_RESERVE
    room = limit - count_tokens(system)
    if room <= 0:
        raise ValueError("本地千问的系统提示词已超过输入预算")
    if count_tokens(user) <= room:
        return user

    marker = "\n\n【中间部分因本地模型输入预算而省略】\n\n"
    best, lo, hi = "", 0, len(user) - 1
    while lo <= hi:
        keep = (lo + hi) // 2
        head = (keep + 1) // 2
        tail = keep - head
        candidate = user[:head] + marker + (user[-tail:] if tail else "")
        if count_tokens(candidate) <= room:
            best, lo = candidate, keep + 1
        else:
            hi = keep - 1
    return best


def _local_qwen_token_counter(open_request, timeout):
    """优先用本机 GGUF 的分词器；接口不兼容时改用保守的 UTF-8 字节上界。"""
    import urllib.request

    def count(text):
        req = urllib.request.Request(
            LOCAL_QWEN_ENDPOINT.split("/v1/", 1)[0] + "/tokenize",
            data=json.dumps({"content": text, "add_special": False},
                            ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST")
        with open_request(req, timeout=min(3, timeout)) as resp:
            tokens = json.loads(resp.read())["tokens"]
        if not isinstance(tokens, list) or (text and not tokens):
            raise ValueError("无效的本地分词响应")
        return len(tokens)

    return count


def _glm_ask_urllib(system, user, max_tokens=1800, timeout=_GLM_HTTP_TIMEOUT):
    """本地千问、百炼兼容接口及智谱直连。"""
    import urllib.request, urllib.error
    model = GLM_MODEL
    prov = _provider_of(model) or {}
    kind = prov.get("kind") or ""
    qwen = model == QWEN_MODEL or kind == "qwen"
    local = model == LOCAL_QWEN_MODEL or kind == "local"
    api_key = "" if local else _model_api_key(model)
    if not local and not api_key:
        raise _GlmAuthError(_missing_key_message(model))
    body = {
        "model": ((os.environ.get("LOCAL_QWEN_MODEL_ID", "").strip() or LOCAL_QWEN_DEFAULT_ID)
                  if local else model),
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "max_tokens": max_tokens,
        "temperature": 0.3,
        "stream": False,
    }
    # 审读只消费最终 JSON；百炼关闭思考即可走非流式接口。
    if local:
        body["chat_template_kwargs"] = {"enable_thinking": False}
    else:
        body.update({"enable_thinking": False} if qwen else _think_params())
    # 接口地址按提供商走：设置窗口里改过 API 地址时立刻生效（自定义提供商全靠这条）。
    endpoint = ""
    if prov.get("id"):
        try:
            endpoint = _PROV.endpoint(prov["id"], "/chat/completions")
        except Exception:
            endpoint = ""
    if not endpoint:
        endpoint = LOCAL_QWEN_ENDPOINT if local else (QWEN_ENDPOINT if qwen else GLM_ENDPOINT)
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = "Bearer " + api_key
    # 本机推理直连，不受系统 HTTP 代理影响；也不跟随重定向发送正文。
    if local:
        class _NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                return None

        open_request = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), _NoRedirect()).open
        try:
            fitted = _fit_local_qwen_input(system, user, max_tokens,
                                          _local_qwen_token_counter(open_request, timeout))
        except (OSError, ValueError, KeyError, TypeError):
            fitted = _fit_local_qwen_input(system, user, max_tokens,
                                          lambda text: len(text.encode("utf-8")))
        body["messages"][1]["content"] = fitted
    else:
        open_request = urllib.request.urlopen
    payload = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(endpoint, data=payload, headers=headers, method="POST")
    try:
        with open_request(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        if not local and exc.code in (401, 403):
            raise _GlmAuthError("API Key 无效或无权访问该模型（HTTP %d）" % exc.code)
        # 429 / 5xx / 其它状态码都按临时故障处理，稍后重试通常能恢复
        provider = (prov.get("name") or ("本地千问3.6" if local else
                                         ("阿里云百炼" if qwen else
                                          ("DeepSeek" if _is_deepseek(model)
                                           else "智谱"))))
        raise _GlmTransientError("%s请求失败（HTTP %d）" % (provider, exc.code))
    except Exception as exc:                       # 网络错误 / 超时
        raise _GlmTransientError("网络请求失败：%s" % exc)
    try:
        obj = json.loads(raw)
        msg = (obj.get("choices") or [{}])[0].get("message") or {}
        content = msg.get("content")
        if not content and not (qwen or local):
            content = msg.get("reasoning_content")   # 个别模型正文在思考字段里
        if not content:
            raise ValueError("模型返回内容为空（可能输出被截断或仍在推理）")
        return content
    except _GlmTransientError:
        raise
    except Exception as exc:
        raise _GlmTransientError("响应解析失败：%s" % exc)


def _glm_ask(system, user, max_tokens=1800, timeout=_GLM_HTTP_TIMEOUT):
    """对 GLM 发起一次非流式对话请求，返回模型文本。
    优先使用官方 zai-sdk（ZhipuAiClient，需 pip install zai-sdk）；
    若未安装 zai-sdk，则自动回退到内置 urllib 直连（零第三方依赖）。
    抛出 _GlmTransientError 表示可重试的临时故障；其它异常为硬故障。"""
    # 自定义提供商只保证 OpenAI 兼容协议：一律走 urllib 直连，不塞给智谱 SDK。
    prov = _provider_of(GLM_MODEL) or {}
    if (prov.get("kind") in ("custom", "deepseek")
            or GLM_MODEL in (QWEN_MODEL, LOCAL_QWEN_MODEL)):
        return _glm_ask_urllib(system, user, max_tokens, timeout)
    if not _model_api_key(GLM_MODEL):
        raise _GlmAuthError(_missing_key_message(GLM_MODEL))

    # ---- 优先：官方 zai-sdk ----
    def _sdk_create(**extra):
        client = _glm_client()
        kwargs = dict(model=GLM_MODEL,
                      messages=[{"role": "system", "content": system},
                                {"role": "user", "content": user}],
                      max_tokens=max_tokens,
                      temperature=0.3,
                      stream=False,
                      timeout=timeout)
        kwargs.update(extra)
        return client.chat.completions.create(**kwargs)

    try:
        try:
            # 部分模型默认开启深度思考：响应变慢，甚至把输出配额全花在思考上
            # 导致正文为空。本程序要求直接输出 JSON，对这些模型显式关闭推理。
            resp = _sdk_create(**_think_params())
        except TypeError:
            # SDK 版本较旧不认识 thinking 参数：去掉后重试一次
            resp = _sdk_create()
        msg = resp.choices[0].message
        content = getattr(msg, "content", None)
        if not content:
            # 个别模型把正文放进 reasoning_content；能拿到就用，避免误判失败
            content = getattr(msg, "reasoning_content", None)
        if not content:
            raise _GlmTransientError(
                "模型返回内容为空（可能输出被截断或仍在推理），稍后重试")
        return content
    except ImportError:
        # 没有安装 zai-sdk：自动回退到内置 urllib 直连
        return _glm_ask_urllib(system, user, max_tokens, timeout)
    except _GlmTransientError:
        raise
    except Exception as exc:
        # 把 SDK 抛出的异常映射成我们的错误类型，统一重试 / 回退策略
        code = getattr(exc, "status_code", None)
        if code in (401, 403):
            raise _GlmAuthError("API Key 无效或无权访问该模型（HTTP %d）" % code)
        if code in (429, 500, 502, 503, 504):
            raise _GlmTransientError("智谱服务暂忙（HTTP %d）" % code)
        # 连接错误 / 超时 / 其它：都按临时故障，稍后重试通常能恢复
        raise _GlmTransientError("网络/调用失败：%s" % exc)


AI_CONNECTION_FAILURE = "分析失败，无法连接至AI，请重试。"


class AIConnectionError(RuntimeError):
    """An analysis request exhausted its connection retry budget."""


def _ask_for_analysis(system, user, max_tokens, timeout):
    for attempt in range(6):
        try:
            return _glm_ask(system, user, max_tokens=max_tokens, timeout=timeout)
        except _GlmTransientError as exc:
            if attempt == 5:
                raise AIConnectionError(AI_CONNECTION_FAILURE) from exc
            time.sleep(min(2 ** attempt, 8))


def _run_parallel(tasks, workers=None):
    """并发执行一组无参函数，返回与输入同序的 [(成功, 结果, 异常)]。

    汇总拆分与笔记归并都要「几个互不依赖的请求同时发」，这里统一处理：
    单项抛异常不影响其它项，调用方按异常类型决定是重试还是放弃。
    写的是各自的下标，不需要加锁。
    """
    n = len(tasks)
    out = [(False, None, None) for _ in range(n)]
    if n <= 0:
        return out
    if n == 1:
        try:
            out[0] = (True, tasks[0](), None)
        except Exception as exc:
            out[0] = (False, None, exc)
        return out
    workers = 1 if GLM_MODEL == LOCAL_QWEN_MODEL else max(1, min(int(workers or n), n))
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(fn) for fn in tasks]
        for i, fut in enumerate(futures):
            try:
                out[i] = (True, fut.result(), None)
            except Exception as exc:
                out[i] = (False, None, exc)
    return out


def _extract_json(text):
    """从模型回复里抠出 JSON 对象。

    模型偶尔会：套 ```json 代码块、前后加解释、或者因为 max_tokens 用完把
    JSON 截断在半路。这里依次尝试：整段直解 → raw_decode 取第一个完整对象 →
    逐级补右括号修复截断（宁可少几个字段，也别让整次分析白跑）。
    """
    if not text:
        return None
    s = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", s, re.S)
    if fence:
        s = fence.group(1).strip()
    start = s.find("{")
    if start < 0:
        return None
    body = s[start:]
    end = body.rfind("}")
    if end > 0:
        try:
            return json.loads(body[:end + 1])
        except Exception:
            pass
    # raw_decode：忽略 JSON 后面跟的说明文字
    try:
        obj, _ = json.JSONDecoder().raw_decode(body)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass
    # 截断修复：从尾部逐段砍掉残缺内容，再补齐括号
    cut = body.rstrip()
    for _ in range(80):
        cut = cut.rstrip().rstrip(",")
        repaired = _close_json(cut)
        if repaired is not None:
            return repaired
        # 砍掉最后一个不完整的值
        pos = max(cut.rfind(","), cut.rfind("{"), cut.rfind("["))
        if pos <= 0:
            break
        cut = cut[:pos]
    return None


def _close_json(s):
    """给被截断的 JSON 补上缺失的右括号，能解析就返回对象，否则 None。"""
    if not s or not s.lstrip().startswith("{"):
        return None
    stack, in_str, esc = [], False, False
    for ch in s:
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            stack.append("}" if ch == "{" else "]")
        elif ch in "}]":
            if stack and stack[-1] == ch:
                stack.pop()
    tail = s
    if in_str:
        tail += '"'
    if tail.rstrip().endswith(":"):
        tail += " null"
    tail += "".join(reversed(stack))
    try:
        obj = json.loads(tail)
    except Exception:
        return None
    return obj if isinstance(obj, dict) else None


def _verbatim_in(needle, flat_hay):
    """判断阴阳句摘录是否逐字出现在正文中（去空白后比对）。

    允许模型截取原句的连续片段；要求片段长度 >= 6 字，避免个别常用词
    误命中。对含省略号的概括式「摘录」直接判否。
    """
    if not needle or len(needle) < 6:
        return False
    if "…" in needle or "..." in needle:
        return False
    return needle in flat_hay


def _infer_arc(vals):
    """模型没给 arc 时，从情绪序列本地推断是否跌宕起伏 + 转折点。"""
    n = len(vals)
    diffs = [vals[i + 1] - vals[i] for i in range(n - 1)]
    swings = [abs(d) for d in diffs]
    big = sum(1 for d in swings if d >= 25)
    span = max(vals) - min(vals)
    sign_changes = sum(1 for i in range(1, len(diffs))
                       if (diffs[i - 1] > 0) != (diffs[i] > 0)
                       and diffs[i] != 0)
    if span >= 70 and (big >= 3 or sign_changes >= 3):
        word = "跌宕起伏"
        shape = "多次大幅上扬与下坠，情绪随情节反复反转"
    elif span >= 45 or big >= 2:
        word = "有明显起伏"
        shape = "整体有波澜，存在若干情绪转折点"
    elif all(d >= -8 for d in diffs):
        word = "一路昂扬"
        shape = "情绪总体持续走高"
    elif all(d <= 8 for d in diffs):
        word = "一路下沉"
        shape = "情绪总体持续走低"
    else:
        word = "平缓推进"
        shape = "情绪变化幅度较小，走势相对平稳"
    tps = []
    for i, d in enumerate(diffs):
        if abs(d) >= 25:
            tps.append({"stage_index": i + 2,
                        "at": "第 %d → %d 段" % (i + 1, i + 2),
                        "event": "情绪由 %+d 变为 %+d" % (vals[i], vals[i + 1]),
                        "from": float(vals[i]), "to": float(vals[i + 1])})
        if len(tps) >= 6:
            break
    return {"ups_downs": word, "shape": shape,
            "comment": "根据 %d 个情节阶段的情绪值（极差 %d）推断" % (n, span),
            "turning_points": tps, "inferred": True}


def _local_char_stats(text):
    """本地统计每个人物的 (提及次数, 台词句数)，用于回填在线返回的人物。

    在线模型只给姓名与定位，不数次数；直接显示 0 会让界面看起来像坏了。
    这里用与离线模式完全相同的抽取器数一遍，结果按姓名建表。
    """
    table = {}
    try:
        chars = _extract_characters(text)
    except Exception:
        return table
    for c in chars or []:
        nm = (c.get("name") or "").strip()
        if nm:
            table[nm] = (int(c.get("mentions") or 0), int(c.get("speak") or 0))
    return table


def _lookup_char(table, nm):
    """在本地统计表里找这个人物：先精确同名，再允许「阿禾」⊂「阿禾姑娘」这类包含。"""
    if nm in table:
        return table[nm]
    for k, v in table.items():
        if len(k) >= 2 and (k in nm or nm in k):
            return v
    return None


def _split_sentences(text, max_len=200):
    """把一段文字切成句子，用于 summary 兜底分段。"""
    parts = re.split(r"(?<=[。！？!?；;])", text or "")
    out = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        while len(p) > max_len:
            out.append(p[:max_len])
            p = p[max_len:]
        if p:
            out.append(p)
    return out


def _acts_from_glm(raw, summary, text):
    """「结构推进」：优先用模型给的分段，缺失时把 summary 切成 3 段兜底。

    在线模式早先只写一句「全书概要」，内容页因此只有一行；这里要求模型按
    开端/发展/高潮/结局给出 3~6 段，每段都要写清具体情节。
    """
    acts = []
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict):
                label = str(item.get("label") or "").strip()
                body = str(item.get("text") or "").strip()
            else:
                label, body = "", str(item or "").strip()
            if not body:
                continue
            acts.append({"label": (label or "情节")[:24], "text": body[:600]})
            if len(acts) >= 6:
                break
    if acts:
        return acts
    # —— 兜底 1：把 summary 按句群切成 3 段 ——
    sents = _split_sentences(summary)
    if len(sents) >= 3:
        n = len(sents)
        cuts = [0, n // 3, (2 * n) // 3, n]
        labels = ("开端", "发展", "结局") if n < 12 else ("开端", "发展", "高潮与结局")
        out = []
        for i in range(3):
            body = "".join(sents[cuts[i]:cuts[i + 1]]).strip()
            if body:
                out.append({"label": labels[i], "text": body[:600]})
        if len(out) >= 2:
            return out
    # —— 兜底 2：按正文前 / 中 / 后各取一小段，至少让三张卡不是空的 ——
    body = (text or "").strip()
    if len(body) >= 300:
        seg = min(600, len(body) // 3)
        third = len(body) // 3
        picks = (
            ("开端", body[:seg]),
            ("发展", body[third:third + seg]),
            ("结局", body[-seg:]),
        )
        out = []
        for label, chunk in picks:
            chunk = chunk.strip().replace("\n", " ")
            if chunk:
                out.append({"label": label, "text": chunk[:600]})
        if out:
            return out
    return [{"label": "全书概要", "text": summary[:600]}] if summary else []


def _points_from_glm(raw, summary):
    """「内容要点」：优先用模型给的条目，缺失时把 summary 拆成短句。"""
    points = []
    if isinstance(raw, list):
        for item in raw:
            s = str(item or "").strip()
            if not s:
                continue
            if len(s) > 120:
                s = s[:118] + "…"
            points.append(s)
            if len(points) >= 8:
                break
    if points:
        return points
    sents = [s for s in _split_sentences(summary) if s]
    long_sents = [s for s in sents if len(s) >= 8]
    # 太短的句子当要点没信息量；但过滤后只剩一条时，退回全部句子，
    # 否则「内容要点」卡里只有孤零零一行。
    return (long_sents if len(long_sents) >= 2 else sents)[:6]


def _audience_from_glm(raw):
    """「适合人群」：把模型输出整理成 SuitPage 直接可用的结构。"""
    if not isinstance(raw, dict):
        return None

    def _pct(v, default=None):
        try:
            f = float(v)
        except (TypeError, ValueError):
            return default
        if f != f:
            return default
        return round(max(0.0, min(100.0, f)), 1)

    fit = []
    for item in (raw.get("fit") or []):
        if isinstance(item, dict):
            name = str(item.get("name") or "").strip()
            reason = str(item.get("reason") or "").strip()
            score = _pct(item.get("score"), None)
        else:
            name, reason, score = str(item or "").strip(), "", None
        if not name:
            continue
        fit.append({"name": name[:24], "score": score, "reason": reason[:300]})
        if len(fit) >= 8:
            break
    avoid = []
    for item in (raw.get("avoid") or []):
        # 模型有时会把 avoid 写成对象数组（{name, score, reason}），
        # 直接 str(item) 会把整段 dict repr 显示到界面上，这里统一成一句话。
        if isinstance(item, dict):
            nm = str(item.get("name") or "").strip()
            rs = str(item.get("reason") or "").strip()
            if nm and rs:
                s = "「%s」%s" % (nm[:20], rs)
            else:
                s = nm or rs
        else:
            s = str(item or "").strip()
        if s:
            avoid.append(s[:300])
        if len(avoid) >= 6:
            break
    prof_raw = raw.get("profile") or {}
    profile = {}
    if isinstance(prof_raw, dict):
        for key in ("threshold", "plot", "emotion", "length"):
            v = _pct(prof_raw.get(key), None)
            if v is not None:
                profile[key] = v
    summary = str(raw.get("summary") or "").strip()[:300]
    if not (summary or fit or avoid or profile):
        return None
    return {"summary": summary, "fit": fit, "avoid": avoid,
            "profile": profile, "online": True}


_PROTAGONIST_AXES = (
    ("inner", "内在构造", "欲望与动机、真实需要与欲望的落差、反常行为的心理逻辑、选择的代价"),
    ("arc", "变化与轨迹", "转变的推力、节点与代价；信念是否真的改变；是否靠主角光环逃避后果"),
    ("portrayal", "人物呈现", "压力下的行动优先于自述；对白声纹、反复细节、留白是否有可推测的线索"),
    ("relationships", "人物与作品", "主题载体还是传声筒、选择推动情节还是被情节摆布、配角独立目标与镜像对照"),
    ("reader", "读者体验", "区分喜欢与理解，考察记忆点、自我投射、道德复杂度与选择的后果"),
    ("genre", "题材与叙述视角", "按文类调整判断重点，考虑叙述者的局限、隐瞒和不可靠性"),
)


def _protagonist_from_glm(raw):
    """将有依据的主角分析按固定维度排序，过滤缺项或畸形值。"""
    if not isinstance(raw, dict) or not isinstance(raw.get("aspects"), dict):
        return None

    def clean(value):
        return " ".join(value.split()) if isinstance(value, str) else ""

    name = clean(raw.get("name"))
    if not name or len(name) > 60:
        return None
    rows = []
    for key, label, _ in _PROTAGONIST_AXES:
        row = raw["aspects"].get(key)
        if not isinstance(row, dict):
            continue
        analysis = clean(row.get("analysis"))
        evidence = clean(row.get("evidence"))
        if analysis and evidence:
            rows.append({"label": label, "analysis": analysis, "evidence": evidence})
    if not rows:
        return None
    return {"name": name, "summary": clean(raw.get("summary")), "rows": rows}


def _content_from_glm(text, st, data):
    """把 GLM 返回的结构整理成本程序 content 字段所需的格式。"""
    characters = []
    unverified = []
    local_stats = _local_char_stats(text)
    for c in (data.get("characters") or []):
        if not isinstance(c, dict):
            continue
        nm = (c.get("name") or "").strip()
        if not nm or not all(CJK_RE.match(ch) for ch in nm):
            continue
        hit = _lookup_char(local_stats, nm)
        if hit:
            mentions, speak = hit
        else:
            # 本地没抽到这个人物（模型可能用了别名或记错了名字）：
            # 先按字面出现次数兜底，0 次的先挂起，后面若一个都对不上再启用。
            mentions, speak = text.count(nm), 0
        row = {
            "name": nm,
            "role": (c.get("role") or "").strip(),
            "speak": speak, "mentions": mentions,
            "score": round(speak * 2.0 + mentions, 1),
        }
        if mentions <= 0 and speak <= 0:
            unverified.append(row)
            continue
        characters.append(row)
        if len(characters) >= 8:
            break
    # 模型给的名字在正文里一次都没出现、本地也没抽到 → 判定为幻觉，丢掉；
    # 但若全军覆没（大文本里 jieba 只抽样了部分段落），保留原样以便界面有内容。
    if not characters:
        characters = unverified[:8]
    # 顺序保持模型给出的重要度排序（下方 gist 会取前三个当主要人物）
    n_chars = st.get("cjk", 0)
    segs = _split_chapters(text)
    has_ch = len(segs) >= 2 and segs[0].get("title") != "全文"
    bits = []
    if n_chars >= 1000:
        bits.append("约 %s 字" % fmt_int(n_chars))
    if has_ch:
        bits.append("共 %d 章" % len(segs))
    gist = "全书" + "、".join(bits) if bits else ""
    if gist:
        names = [c["name"] for c in characters[:3]]
        if len(names) >= 2:
            gist += "，主要围绕 %s 展开" % "、".join(names)
        elif names:
            gist += "，主要写 %s 的故事" % names[0]
        gist += "。"
    summary = (data.get("summary") or "").strip()
    acts = _acts_from_glm(data.get("plot_acts"), summary, text)
    key_points = _points_from_glm(data.get("key_points"), summary)
    online_audience = _audience_from_glm(data.get("audience"))
    online_editorial = data.get("editorial_review") if isinstance(data.get("editorial_review"), dict) else None
    if online_editorial is not None:
        online_editorial = dict(online_editorial)
        online_editorial["online"] = True
    # 在线情感弧线：GLM 按情节阶段给出的情绪值（范围 -100~100）。
    # 新格式是 [{"stage","value","plot","mood"}, ...]；同时兼容旧版纯整数数组。
    online_sentiment = None
    online_sentiment_meta = None
    online_arc = None
    seg = data.get("sentiment")
    if isinstance(seg, list) and len(seg) >= 4:
        vals, meta = [], []
        try:
            for x in seg:
                if isinstance(x, dict):
                    v = max(-100, min(100, int(round(float(x.get("value", 0))))))
                    vals.append(v)
                    meta.append({
                        "stage": str(x.get("stage") or "").strip()[:16],
                        "plot": str(x.get("plot") or "").strip()[:120],
                        "mood": str(x.get("mood") or "").strip()[:24],
                    })
                else:
                    vals.append(max(-100, min(100, int(round(float(x))))))
                    meta.append({"stage": "", "plot": "", "mood": ""})
            online_sentiment = vals
            online_sentiment_meta = meta
        except Exception:
            online_sentiment = None
            online_sentiment_meta = None
    # 全书情感走向结论：是否跌宕起伏、弧线形状、关键转折点
    arc = data.get("arc")
    if isinstance(arc, dict):
        tps = []
        for tp in (arc.get("turning_points") or []):
            if not isinstance(tp, dict):
                continue
            try:
                fv = float(tp.get("from", 0))
                tv = float(tp.get("to", 0))
            except (TypeError, ValueError):
                continue
            point = {"at": str(tp.get("at") or "").strip()[:40],
                     "event": str(tp.get("event") or "").strip()[:120],
                     "from": fv, "to": tv}
            index = tp.get("stage_index")
            if type(index) is int and 1 <= index <= len(online_sentiment or []):
                point["stage_index"] = index
            tps.append(point)
        online_arc = {
            "ups_downs": str(arc.get("ups_downs") or "").strip()[:24],
            "shape": str(arc.get("shape") or "").strip()[:120],
            "comment": str(arc.get("comment") or "").strip()[:200],
            "turning_points": tps[:8],
        }
        if not (online_arc["ups_downs"] or online_arc["shape"]
                or online_arc["comment"] or tps):
            online_arc = None
    # 若模型没给 arc，就从情绪值本地推断一个，保证「是否跌宕起伏」始终有结论
    if online_arc is None and online_sentiment and len(online_sentiment) >= 4:
        online_arc = _infer_arc(online_sentiment)
    # 在线维度得分：GLM 直接给出的五维评分（structure/richness/readability/
    # cleanliness/originality），每项含 score(0~100)、总评 comment 与多角度 aspects
    online_dimensions = None
    dmap = data.get("dimensions")
    if isinstance(dmap, dict):
        parsed = {}
        for key in DIM_ORDER:
            dv = dmap.get(key)
            if not isinstance(dv, dict):
                continue
            try:
                sc = int(round(float(dv.get("score", 0))))
            except Exception:
                continue
            sc = max(0, min(100, sc))
            comment = (dv.get("comment") or "").strip()
            aspects = []
            for av in (dv.get("aspects") or []):
                if not isinstance(av, dict):
                    continue
                an = (av.get("name") or "").strip()
                note = (av.get("note") or "").strip()
                if not an or not note:
                    continue
                aspects.append({"name": an[:24],
                                "level": (av.get("level") or "").strip()[:8],
                                "note": note[:160]})
                if len(aspects) >= 4:
                    break
            parsed[key] = {"score": sc, "comment": comment, "aspects": aspects}
        if parsed:
            online_dimensions = parsed
    literary_type = None
    raw_type = data.get("literary_type")
    if isinstance(raw_type, dict):
        labels = {"通俗作品倾向", "高雅文学倾向", "兼具特征", "证据不足"}
        label = str(raw_type.get("label") or "").strip()
        summary = str(raw_type.get("summary") or "").strip()[:240]
        evidence = [str(x).strip()[:180] for x in (raw_type.get("evidence") or []) if str(x).strip()][:3]
        counterpoint = str(raw_type.get("counterpoint") or "").strip()[:180]
        try:
            confidence = max(0, min(100, int(round(float(raw_type.get("confidence", 0))))))
        except (TypeError, ValueError):
            confidence = 0
        signals = {}
        raw_signals = raw_type.get("signals") or {}
        if isinstance(raw_signals, dict):
            for key in ("character_complexity", "motive_depth", "value_challenge", "human_social_insight"):
                try:
                    signals[key] = max(0, min(100, int(round(float(raw_signals.get(key, 0))))))
                except (TypeError, ValueError):
                    continue
        if label in labels and (summary or evidence):
            literary_type = {"label":label,"confidence":confidence,"summary":summary,
                             "evidence":evidence,"counterpoint":counterpoint,"signals":signals}
    # 在线阴阳句：GLM 摘录的原句 + 类型 + 说明 + 置信度。
    # 关键修复：只保留 text 确实逐字出现在正文里的条目，剔除模型幻觉/改写。
    online_yinyang = None
    yy = data.get("yin_yang")
    if isinstance(yy, dict):
        items = []
        seen = set()
        flat = re.sub(r"\s+", "", text or "")
        for it in (yy.get("list") or []):
            if not isinstance(it, dict):
                continue
            txt = (it.get("text") or "").strip()
            if not txt:
                continue
            try:
                conf = float(it.get("confidence", 0.7))
            except (TypeError, ValueError):
                conf = 0.7
            if conf < 0.6:
                continue                      # 低置信度直接丢弃
            key = re.sub(r"\s+", "", txt)
            if key in seen or len(key) < 4:
                continue
            if not _verbatim_in(key, flat):  # 逐字校验，剔除改写/编造
                continue
            seen.add(key)
            typ = (it.get("type") or "").strip()[:20]
            reason = (it.get("reason") or typ or "阴阳句").strip()[:20]
            items.append({"text": txt[:200],
                          "type": typ,
                          "reason": reason,
                          "explain": (it.get("explain") or "").strip()[:120],
                          "confidence": round(max(0.0, min(1.0, conf)), 2),
                          "verified": True})
            if len(items) >= 10:
                break
        online_yinyang = items
    # 在线诊断：亮点 / 问题 / 建议
    online_diagnosis = None
    dg = data.get("diagnosis")
    if isinstance(dg, dict):
        def _strs(v, cap=4):
            out = []
            for x in (v or []):
                if isinstance(x, str) and x.strip():
                    out.append(x.strip()[:200])
                if len(out) >= cap:
                    break
            return out
        hl = _strs(dg.get("highlights"))
        isu = _strs(dg.get("issues"))
        sug = _strs(dg.get("suggestions"))
        if hl or isu or sug:
            online_diagnosis = {"highlights": hl, "issues": isu,
                                "suggestions": sug}
    # 在线六维文学鉴赏：GLM 通读全书后给出的补充评分
    online_aspects = None
    amap = data.get("aspects")
    if isinstance(amap, dict):
        parsed = {}
        for key in ASPECT_ORDER:
            av = amap.get(key)
            if not isinstance(av, dict):
                continue
            try:
                sc = float(av.get("score", 0))
            except (TypeError, ValueError):
                continue
            ev = [str(x).strip()[:200] for x in (av.get("evidence") or [])
                  if str(x).strip()][:3]
            parsed[key] = {
                "score": round(max(0.0, min(100.0, sc)), 1),
                "level": str(av.get("level") or "").strip()[:8],
                "note": str(av.get("note") or "").strip()[:200],
                "evidence": ev,
            }
        if parsed:
            online_aspects = parsed
    # 在线角度地图：八个角度全部由 AI 通读全文后判断（不再只看本地统计量）
    online_angles = None
    av = data.get("angles")
    if isinstance(av, dict):
        parsed = {}
        for key in ANGLE_ORDER:
            node = av.get(key)
            if isinstance(node, dict):
                raw = node.get("score", node.get("rating"))
                comment = str(node.get("comment") or node.get("note") or "").strip()[:200]
            elif isinstance(node, bool) or node is None:
                continue
            elif isinstance(node, (int, float, str)):
                raw, comment = node, ""
            else:
                continue
            if isinstance(raw, str):
                mm = re.search(r"-?\d+(?:\.\d+)?", raw)
                if not mm:
                    continue
                raw = float(mm.group())
            try:
                sc = float(raw)
            except (TypeError, ValueError):
                continue
            if sc != sc:                        # NaN
                continue
            parsed[key] = {"score": round(max(0.0, min(100.0, sc)), 1),
                           "comment": comment}
        if parsed:
            online_angles = parsed
    return {
        "characters": characters,
        "gist": gist,
        "acts": acts,
        "overview": key_points or [summary],
        "overview_text": summary,
        "protagonist": _protagonist_from_glm(data.get("protagonist")),
        "online": True,
        "online_audience": online_audience,
        "online_editorial": online_editorial,
        "online_sentiment": online_sentiment,
        "online_sentiment_meta": online_sentiment_meta,
        "online_arc": online_arc,
        "online_dimensions": online_dimensions,
        "online_literary_type": literary_type,
        "online_yinyang": online_yinyang,
        "online_diagnosis": online_diagnosis,
        "online_aspects": online_aspects,
        "online_angles": online_angles,
    }


def _local_wonder(text, st, emo=None):
    """用本地统计算出故事感体检的五项指标（在线模式的细分指标靠它补全）。

    与 emotion.wonder_analysis 的口径完全一致，但只取指标、不取总评，
    避免和模型的判断打架。emo 由调用方传入（analyzer 已经算过一遍），
    不传时现算一次。
    """
    try:
        from .emotion import _analyze_emotion, wonder_analysis
        if emo is None:
            emo = _analyze_emotion(st)
        w = wonder_analysis(text, emo, st)
        return {k: w.get(k) for k in
                ("swing", "intensity", "tension", "dialogue", "pacing", "water")}
    except Exception:
        return {}


def _wonder_from_glm(data, local=None):
    """把 GLM 返回的 wonder 字段整理成 wonder 分析所需的格式。

    local 是本地统计算出的同一套指标（swing/intensity/tension/dialogue/
    pacing/water）。在线模式下模型只给「好不好」的总评，五个细分指标仍由
    本地统计算出——否则「故事感体检」卡片会整排显示「—」。
    """
    w = data.get("wonder") or {}
    try:
        score = int(w.get("score", 0))
    except Exception:
        score = 0
    score = max(0, min(100, score))
    level = (w.get("level") or "").strip()
    if level not in ("精彩", "较精彩", "中规中矩", "平缓克制", "沉闷"):
        level = "中规中矩" if score >= 40 else "平缓克制"
    tone = {"精彩": "good", "较精彩": "accent", "中规中矩": "mid",
            "平缓克制": "low", "沉闷": "low"}.get(level, "mid")
    comment = (w.get("comment") or "").strip()
    if not comment:
        comment = "这是一本%s的作品——整体观感中规中矩。" % level
    reasons = w.get("reasons") or []
    if not isinstance(reasons, list):
        reasons = [str(reasons)]
    reasons = [str(r).strip() for r in reasons if str(r).strip()][:6]
    local = local or {}
    out = {
        "score": score, "level": level, "tone": tone, "comment": comment,
        "reasons": reasons,
        "swing": local.get("swing"), "intensity": local.get("intensity"),
        "tension": local.get("tension"), "dialogue": local.get("dialogue"),
        "pacing": local.get("pacing"), "water": local.get("water", 0.0),
        "online": True, "source": glm_display_name(),
    }
    # 本地指标算不出来时（极短文本），明确写 0.0 而不是 None，
    # 界面就不会再出现整排「—」。
    for k in ("swing", "intensity", "tension", "dialogue", "pacing", "water"):
        if out.get(k) is None:
            out[k] = 0.0
    return out



# ----------------------------------------------------------------------------
# 分段通读（map-reduce）
# ----------------------------------------------------------------------------
# 一段笔记只描述「这一段里发生了什么」，不做全书评分——模型此时看不到全书，
# 给出的分数没有意义。全书结论统一放到最后的汇总请求里做。
_GLM_CHUNK_PROMPT = (
    "你是专业的文学编辑，正在**逐段通读**一本小说。"
    "用户会给你其中连续的一段正文，以及它在全书中的位置。"
    "只针对这一段做记录，不要评价全书，也不要猜测你没看到的情节。"
    "只输出一个严格的 JSON 对象（不要任何额外说明、不要 Markdown 代码块）：\n"
    "{\n"
    '  "events": ["这一段里按顺序发生的关键事件，3~6 条，每条≤40字"],\n'
    '  "characters": [{"name": "人物姓名", "role": "一句话定位，≤12字", '
    '"act": "这一段里他做了什么，≤40字"}],\n'
    '  "mood": 这一段整体情绪值（-100~100 的整数，正=积极温暖喜悦，负=压抑悲伤紧张）,\n'
    '  "mood_word": "情绪基调，≤12字",\n'
    '  "tension": 这一段的情节张力（0~100 的整数，越冲突悬念越强越高）,\n'
    '  "character_evidence": ["记录核心人物的关键抉择及后果、真实动机线索、对白特征、反复细节或人物对照，最多3条，每条≤55字"],\n'
    '  "wonder_hint": "这一段精彩或平淡之处，≤60字",\n'
    '  "yin_yang": [{"text": "从本段正文逐字摘录的原句，≤60字", '
    '"type": "明褒实贬/反问带刺/褒贬混用/语气表里不一 之一", '
    '"reason": "一句话归类", "confidence": 0到1的小数}]\n'
    "}\n"
    "要求：\n"
    "1) 只写这一段里真实出现的内容，人名照抄原文，不要用「主角」这类代称；\n"
    "2) yin_yang 的 text 必须逐字出现在本段正文里，不允许改写或概括，"
    "没有就给空数组，最多 4 条，confidence 低于 0.6 的不要写；\n"
    "3) 必须返回合法 JSON，字段名与上面完全一致。"
)

# 汇总提示词：在原全书提示词前追加「你会收到分段笔记」的说明，其余输出格式不变，
# 这样下游 _content_from_glm / _wonder_from_glm 完全不用改。
_GLM_MERGE_PROMPT = (
    "你是专业的文学编辑与书评人。用户刚刚把一本小说按时间顺序**分段通读**完，"
    "现在把每一段的笔记按顺序交给你——这些笔记覆盖了全书从开头到结尾的关键情节、"
    "人物动向、情绪值与张力，是全书的事实依据。"
    "请**只依据这些笔记**（笔记里引用的原文摘录可以直接使用）还原整本书的情节走向，"
    "完成下面八件事，"
    "并只输出一个严格的 JSON 对象（不要任何额外说明、不要使用 Markdown 代码块）：\n"
    + _GLM_PROMPT.split("\n", 1)[1]
)


# ---------------------------------------------------------------------------
# 汇总拆分：把原来那一次 8000+ token 的巨型请求拆成三路并发
# ---------------------------------------------------------------------------
# 原来的 `_glm_merge` 让模型在一次回复里吐完人物、摘要、结构推进、要点、人群、
# 精彩度、情感弧、五维、六鉴赏、阴阳句、诊断、八角度 —— 光生成就要 8000 token。
# 按 40~60 tok/s 算，那一次调用本身就要 2~3 分钟，是整条链路上最大的瓶颈。
#
# 现在按「内容 / 评分 / 文本细节」三组切开，三路同时发。每组的输出配额都在
# 3000 token 以内，并发跑下来墙上时间由最长的那一组决定（约 60~80 秒），
# 而不是三组之和。三组互不依赖，也不需要谁先谁后。
_HEAD = ("你是专业的文学编辑与书评人。用户刚刚把一本小说按时间顺序**分段通读**完，"
         "现在把每一段的笔记按顺序交给你——这些笔记覆盖了全书从开头到结尾的关键情节、"
         "人物动向、情绪值与张力，是全书的事实依据。"
         "请**只依据这些笔记**（笔记里引用的原文摘录可以直接使用）回答下面的问题，"
         "并只输出一个严格的 JSON 对象（不要任何额外说明、不要使用 Markdown 代码块）：\n")

_PROTAGONIST_GUIDE = (
    "4) protagonist 聚焦贯穿主要冲突、其选择影响结局的主角；群像只选有充分依据的一位代表，"
    "无明确主角或材料不足则给 null。第一人称叙事不要自动把叙述者等同于主角。\n"
    "5) aspects 的可用键与判断重点：\n"
    + "\n".join("   %s（%s）：%s" % axis for axis in _PROTAGONIST_AXES) + "\n"
    "6) 每项 analysis 用 1~2 句给出具体判断；evidence 用一句写明实际情节、行动、对白或细节。"
    "推断要注明，证据不足就省略该项，不编造引文或章号。不要把讨喜当成功、阴暗当深刻，"
    "也不要用现实道德直接评定写作成败；注意作品是否呈现了选择的后果。\n"
    "7) 文学小说侧重心理、语言、矛盾和留白；类型小说侧重动机、情节能动性和可信成长；"
    "成长小说重节点推力和成本，历史题材重时代感，群像重声纹与独立目标，青少年作品重认知真实、避免说教。"
)

# 组一：人物 + 全书摘要 + 主角分析
_MERGE_PROMPT_STORY = _HEAD + (
    "{\n"
    '  "characters": [{"name": "人物姓名", "role": "一句话定位，如主角/反派/挚友，最多12字"}],\n'
    '  "summary": "全书主要内容的简要概括，3~6句话，覆盖主要情节走向与人物命运",\n'
    '  "protagonist": {"name": "主角姓名或原文称谓", "summary": "一句话概括最关键的矛盾",\n'
    '    "aspects": {"inner": {"analysis": "分析结论", "evidence": "具体文本依据"}}}\n'
    "}\n"
    "要求：\n"
    "1) characters 只列文中真实出现的主要角色，最多 8 个，按重要度排序；\n"
    "2) summary 用简体中文、客观，覆盖开端—发展—高潮—结局；\n"
    "3) 必须返回合法 JSON，字段名与上面完全一致；aspects 依下列六个键填写。\n"
    + _PROTAGONIST_GUIDE
)

# 组二：结构推进（开端/发展/高潮/结局逐段）
_MERGE_PROMPT_PLOT = _HEAD + (
    "{\n"
    '  "plot_acts": [\n'
    '    {"label": "开端/发展/高潮/结局 之一", "text": "这一阶段具体发生了什么：谁做了什么、'
    '局面怎么变化、结局如何收束，80~200字，必须写出具体情节而不是概括评价"}\n'
    "  ],\n"
    '  "key_points": ["内容要点1", "内容要点2", "内容要点3", "内容要点4", "内容要点5"]\n'
    "}\n"
    "要求：\n"
    "1) plot_acts 是「结构推进」：按开端/发展/高潮/结局的顺序给出 3~6 段，"
    "每段 label 用阶段名（可加小标题，如「开端·雪夜来客」），"
    "text 必须写出该阶段的具体情节——谁、在哪里、做了什么、局面如何变化，"
    "80~200 字，禁止只写「故事由此展开」这类空话；\n"
    "2) key_points 是「内容要点」：5~8 条，每条 15~45 字，"
    "分别覆盖核心冲突、关键转折、人物关系、主题落点等不同侧面，"
    "彼此不重复，也不要与 plot_acts 的句子雷同；\n"
    "3) 必须返回合法 JSON，字段名与上面完全一致。"
)

# 组三：适合人群
_MERGE_PROMPT_AUDIENCE = _HEAD + (
    "{\n"
    '  "audience": {\n'
    '    "summary": "一句话说清这本书最适合谁读，30~60字",\n'
    '    "fit": [{"name": "读者人群名（如通勤碎片时间读者/慢热文学读者）", '
    '"score": 0到100的整数, "reason": "为什么这类人会喜欢，结合书里的具体特征，40~90字"}],\n'
    '    "avoid": ["这类人可能会不适应：具体原因，30~80字"],\n'
    '    "profile": {"threshold": 0到100的整数, "plot": 0到100的整数, '
    '"emotion": 0到100的整数, "length": 0到100的整数}\n'
    "  },\n"
    '  "editorial_review": {\n'
    '    "headline": "编辑总评 · 这是不是一本好书？",\n'
    '    "verdict": "一句话结论（如：这是一本有条件推荐的作品），不超过40字",\n'
    '    "strength": "最成功之处是什么，引用书里的具体情节或手法说明，100~180字",\n'
    '    "weakness": "最影响阅读的是什么，同样落到具体情节上，100~180字",\n'
    '    "bottom_line": "尽管存在不足，核心是否仍然成立；适合哪类读者、不建议哪类读者首选，100~180字"\n'
    "  }\n"
    "}\n"
    "要求：\n"
    "1) audience.summary 一句话点明这本书写给谁；"
    "audience.fit 给 4~6 类读者，name 用具体的读者画像（不要写「所有人」「读者」这种空词），"
    "audience.score 为该人群的匹配度（0~100 整数，要有区分度，不要全部 90+），"
    "audience.reason 必须引用书里的具体特征（节奏、语言、情绪浓度、篇幅、题材）说明为什么适合；"
    "audience.avoid 给 2~4 条「可能不适合」的具体原因，同样要落到书的特征上；"
    "audience.profile 四个 0~100 的整数分别表示 阅读门槛/情节浓度/情感浓度/篇幅负担，"
    "数值要能和你给出的 audience.fit/audience.avoid 互相印证；\n"
    "2) editorial_review 是一份完整编辑总评：verdict 先给出明确判断；"
    "strength 说明全书最成功之处，必须落到具体情节、人物关系或叙事手法；"
    "weakness 说明最影响阅读的短板，也必须给出具体情节或文本表现；"
    "bottom_line 给出阅读决策：哪些读者可以直接读，哪些适合先试读或另选，说明适用条件。"
    "不要复述 verdict，也不要重复 strength 或 weakness 中的评价、举例或情节。"
    "四个字段都必须给出，避免只讲空泛形容词；\n"
    "3) 必须返回合法 JSON，字段名与上面完全一致。"
)

# 组四：五维评分（结构/文采/可读/规范/原创）
_MERGE_PROMPT_SCORE = _HEAD + (
    "{\n"
    '  "dimensions": {\n'
    '    "structure": {"score": 0到100的整数, "comment": "一句话总评，≤20字", '
    '"aspects": [{"name": "分析角度名", "level": "优秀/良好/一般/薄弱 之一", '
    '"note": "该角度的具体分析与打分依据，结合原文展开"}]},\n'
    '    "richness": {"score": 0到100的整数, "comment": "一句话总评，≤20字", '
    '"aspects": [{"name": "分析角度名", "level": "优秀/良好/一般/薄弱 之一", '
    '"note": "该角度的具体分析与打分依据，结合原文展开"}]},\n'
    '    "readability": {"score": 0到100的整数, "comment": "一句话总评，≤20字", '
    '"aspects": [{"name": "分析角度名", "level": "优秀/良好/一般/薄弱 之一", '
    '"note": "该角度的具体分析与打分依据，结合原文展开"}]},\n'
    '    "cleanliness": {"score": 0到100的整数, "comment": "一句话总评，≤20字", '
    '"aspects": [{"name": "分析角度名", "level": "优秀/良好/一般/薄弱 之一", '
    '"note": "该角度的具体分析与打分依据，结合原文展开"}]},\n'
    '    "originality": {"score": 0到100的整数, "comment": "一句话总评，≤20字", '
    '"aspects": [{"name": "分析角度名", "level": "优秀/良好/一般/薄弱 之一", '
    '"note": "该角度的具体分析与打分依据，结合原文展开"}]}\n'
    "  }\n"
    '  ,\n'
    '  "literary_type": {"label":"通俗作品倾向/高雅文学倾向/兼具特征/证据不足", '
    '"confidence":0到100整数, "summary":"结论≤100字", "evidence":["依据1","依据2"], '
    '"counterpoint":"另一侧特征或判断边界≤80字", '
    '"signals":{"character_complexity":0到100,"motive_depth":0到100,'
    '"value_challenge":0到100,"human_social_insight":0到100}},\n'

    "}\n"
    "要求：dimensions 五个键分别表示 结构完整度/文采词汇/可读易读/文本规范/原创不注水；"
    "每个键的 score 为 0~100 整数，aspects 为 2~4 个分析角度，"
    "note 必须结合原文具体展开，说清楚分数怎么得出来的。"
    "literary_type 判断作品呈现方式，不评作品好坏，不把类型等同价值高低；通俗作品可以优秀。"
    "区分正邪二元、类型化人物与道德心理复杂、行为有经历处境动因、叙事展现变化过程的人物；"
    "综合人物复杂性、动因过程、价值观冲击、人生人性社会复杂性，也考虑题材、反讽与多义性。"
    "必须给正文证据；证据不足选证据不足。label 四选一；confidence 与四项 signals 0~100；"
    "evidence 1~3条，counterpoint 说明另一侧信号或判断边界。"
)

# 组五：六项文学鉴赏
_MERGE_PROMPT_ASPECT = _HEAD + (
    "{\n"
    '  "aspects": {\n'
    '    "tension": {"score": 0到100, "level": "优秀/良好/一般/偏弱/薄弱 之一", '
    '"note": "结合全书的情节张力评价", "evidence": ["依据1","依据2"]},\n'
    '    "character": {"score": 0到100, "level": "…", "note": "人物塑造评价", "evidence": ["…"]},\n'
    '    "scene": {"score": 0到100, "level": "…", "note": "场景质感评价", "evidence": ["…"]},\n'
    '    "theme": {"score": 0到100, "level": "…", "note": "主题立意评价", "evidence": ["…"]},\n'
    '    "resonance": {"score": 0到100, "level": "…", "note": "情感共鸣评价", "evidence": ["…"]},\n'
    '    "pacing": {"score": 0到100, "level": "…", "note": "叙事节奏评价", "evidence": ["…"]}\n'
    "  }\n"
    "}\n"
    "要求：aspects 六个键是文学鉴赏维度：情节张力/人物塑造/场景质感/主题立意/"
    "情感共鸣/叙事节奏。每项给 0~100 分与等级，note 要结合全书内容给出理由，"
    "evidence 给 1~3 条具体依据（可引用原文短句），六个键都必须给出。"
)

# 组三：八角度地图（每项只要一句依据，输出很短）
_MERGE_PROMPT_ANGLES = _HEAD + (
    "{\n"
    '  "angles": {\n'
    '    "lexical": {"score": 0~100, "comment": "词汇丰富度的判断依据，≤60字"},\n'
    '    "syntax": {"score": 0~100, "comment": "句法复杂度的判断依据，≤60字"},\n'
    '    "structure": {"score": 0~100, "comment": "篇章结构的判断依据，≤60字"},\n'
    '    "narrative": {"score": 0~100, "comment": "叙事手法的判断依据，≤60字"},\n'
    '    "rhetoric": {"score": 0~100, "comment": "修辞表现的判断依据，≤60字"},\n'
    '    "emotion": {"score": 0~100, "comment": "情感张力的判断依据，≤60字"},\n'
    '    "difficulty": {"score": 0~100, "comment": "易读性的判断依据，≤60字"},\n'
    '    "hygiene": {"score": 0~100, "comment": "语言规范的判断依据，≤60字"}\n'
    "  }\n"
    "}\n"
    "要求：angles 八个键是「评价角度地图」：lexical=词汇丰富度、syntax=句法复杂度、"
    "structure=篇章结构、narrative=叙事手法、rhetoric=修辞表现、"
    "emotion=情感张力、difficulty=易读性、hygiene=语言规范。"
    "每项 score 为 0~100 整数（越大越好，易读性也是越易读分越高），"
    "comment 必须结合正文的具体证据说明这个分数是怎么得出的，禁止只写「不错」「一般」；"
    "八个键都必须给出，不能省略、不能返回空对象。"
)

# 组三：情感弧线、精彩度、阴阳句、诊断
_MERGE_PROMPT_VERDICT = _HEAD + (
    "{\n"
    '  "wonder": {"score": 0到100的整数, "level": "精彩/较精彩/中规中矩/平缓克制/沉闷 之一", '
    '"comment": "一句话总体评价", "reasons": ["理由1","理由2","理由3"]},\n'
    '  "diagnosis": {"highlights": ["亮点1","亮点2","亮点3"], '
    '"issues": ["问题1","问题2","问题3"], "suggestions": ["建议1","建议2","建议3"]}\n'
    "}\n"
    "要求：\n"
    "1) wonder.score 综合情节张力、情感起伏、可读性判断：精彩给 70+，"
    "较精彩 56~69，中规中矩 40~55，平缓克制 24~39，沉闷 <24；\n"
    "2) diagnosis 站在资深编辑角度给出亮点/问题/建议各 2~4 条，要具体、可执行，"
    "每条 15~40 字；\n"
    "3) 必须返回合法 JSON，字段名与上面完全一致。"
)

# 情感弧线单独一组：它是全书输出量最大的一块（6~24 个阶段 + 转折点），
# 和 wonder/diagnosis 混在一起会让这一组变成最慢的瓶颈。
_MERGE_PROMPT_ARC = _HEAD + (
    "{\n"
    '  "sentiment": [\n'
    '    {"stage": "开端", "value": -100到100的整数, "plot": "这一阶段发生了什么（结合原文，≤40字）", '
    '"mood": "这一阶段的情绪基调（≤12字）"},\n'
    '    {"stage": "铺垫/发展/高潮/转折/结局 之一", "value": 整数, "plot": "...", "mood": "..."}\n'
    "  ],\n"
    '  "arc": {"ups_downs": "跌宕起伏/平缓推进/一路下沉/一路昂扬/先抑后扬/先扬后抑 之一", '
    '"shape": "用一句话描述整条情感弧线的形状", '
    '"comment": "结合情节说明为什么是这样的走向，≤80字", '
    '"turning_points": [{"stage_index": 转折后阶段在sentiment中的序号（从1开始）, "at": "哪个情节处", "event": "发生什么转折", '
    '"from": 转折前情绪值, "to": 转折后情绪值}]},\n'
    '  "yin_yang": {"list": [{"text": "笔记里逐字摘录的原句，≤80字", '
    '"type": "明褒实贬/反问带刺/褒贬混用/语气表里不一 之一", '
    '"reason": "一句话归类", '
    '"explain": "结合上下文说明为什么这句话是阴阳句", '
    '"confidence": 0到1的小数}], "self_check": "是否逐条核对过 text 确实出现在笔记中"}\n'
    "}\n"
    "要求：\n"
    "1) sentiment 必须给出 6~24 个【按情节阶段顺序排列】的对象，"
    "stage 用 开端/铺垫/发展/高潮/转折/结局（可重复、可细分），"
    "value 为该阶段整体情绪（-100~100，正数=积极温暖喜悦，负数=压抑悲伤紧张），"
    "plot 必须结合原文写出这一阶段具体发生了什么，mood 写情绪基调；"
    "各阶段 value 要真实反映情节带来的起伏，禁止全部相同或只做机械渐变，"
    "必须能看出哪里上扬、哪里下坠、哪里反转；"
    "arc 要据此判断整本书是否跌宕起伏，并列出关键转折点；\n"
    "2) yin_yang.list 找「阴阳句」（明褒实贬、反问带刺、褒贬混用、语气表里不一）。"
    "【最重要】text 必须一字不差地出现在给你的笔记里，绝对不允许改写、润色、概括"
    "或凭空编造；输出前逐条自检，对不上的条目直接删掉；"
    "每条给 type / reason / explain / confidence，confidence 低于 0.6 的不要列出；"
    "最多 10 条，按可疑程度排序，没有就给空数组；\n"
    "3) 必须返回合法 JSON，字段名与上面完全一致。"
)


def _chunk_size():
    size = max(2000, _GLM_CHUNK_CHARS)
    return min(size, _LOCAL_QWEN_CHUNK_CHARS) if GLM_MODEL == LOCAL_QWEN_MODEL else size


def _chunk_budget(n_chars):
    """按全书长度决定这次通读分几段（覆盖优先，段数随长度增长但设上限）。

    · ≤ 48 万字：原文首尾相接全读（24000 字 / 段）；
    · 更长的书：段数从 20 起按长度递增，最多 _GLM_MAX_CHUNKS_CAP 段，
      并在全书中等距取起点，保证开头 / 中段 / 结尾都有覆盖。
    环境变量 GLM_MAX_CHUNKS 可强制指定段数。
    """
    if _GLM_MAX_CHUNKS:
        return max(1, int(_GLM_MAX_CHUNKS))
    size = _chunk_size()
    count = (max(0, int(n_chars)) + size - 1) // size
    if count <= 20:
        return max(1, count)
    # 每多 40 万字加一段，直到上限：800 万字 → 40 段（≈96 万字正文入模型）
    full_coverage = 20 * size if GLM_MODEL == LOCAL_QWEN_MODEL else 480000
    return min(_GLM_MAX_CHUNKS_CAP, 20 + int((n_chars - full_coverage) // 400000))


def _glm_chunks(text):
    """把全文切成按时间顺序的连续块，返回 [(序号, 总数, 起始位置, 正文)]。

    段数不超过 _GLM_MAX_CHUNKS 时首尾相接、一段不漏；超过时在全书中等距取
    起点，保证开头、中段、结尾都有覆盖，而不是只取开头一小截。
    """
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    n = len(text)
    size = _chunk_size()
    if n <= size:
        return [(1, 1, 0, text)]
    count = (n + size - 1) // size
    m = _chunk_budget(n)
    if count <= m:
        starts = [i * size for i in range(count)]
    else:
        step = (n - size) / float(m - 1)
        starts = [int(round(i * step)) for i in range(m)]
    out = []
    total = len(starts)
    for i, s in enumerate(starts):
        chunk = text[s:s + size]
        # 尽量在换行或句末收尾，避免把一句话拦腰截断
        cut = max(chunk.rfind("\n"), chunk.rfind("。"),
                  chunk.rfind("！"), chunk.rfind("？"), chunk.rfind("…"))
        if cut > size // 2:
            chunk = chunk[:cut + 1]
        body = chunk.strip()
        if body:
            out.append((i + 1, total, s, body))
    return out or [(1, 1, 0, text)]


def _glm_chunk_note(name, body, index, total, start, text_len):
    """让模型通读一段正文，返回这一段的笔记 dict（失败抛异常）。"""
    head = "【第 %d 段 / 共 %d 段｜原文进度约 %d%%】" % (
        index, total, int(start * 100 / max(1, text_len)))
    user = "书名：%s\n%s\n\n正文：\n%s" % (name or "未命名文本", head, body)
    out = _ask_for_analysis(_GLM_CHUNK_PROMPT, user, max_tokens=1750,
                   timeout=_GLM_HTTP_TIMEOUT)
    data = _extract_json(out)
    if not isinstance(data, dict):
        raise ValueError("段落笔记未解析出 JSON")
    return data


# 多层汇总：段数很多时先把笔记按时间顺序分组压成「中期笔记」，
# 再交给最终汇总。否则 40 段笔记一次塞进去既容易超上下文，也容易丢中间内容。
_GLM_FOLD_PROMPT = (
    "你是专业的文学编辑。用户会给你一本小说中**连续若干段**的通读笔记，"
    "按时间顺序排列。请把它们压缩成一份更短的阶段性笔记，"
    "保留关键情节链条、人物动向、情绪与张力的变化，丢掉重复信息。"
    "只输出一个严格的 JSON 对象（不要任何额外说明、不要 Markdown 代码块）：\n"
    "{\n"
    '  "events": ["按顺序的关键事件，4~8 条，每条≤40字"],\n'
    '  "characters": [{"name": "人物姓名", "role": "一句话定位，≤12字", '
    '"act": "这一阶段他做了什么，≤40字"}],\n'
    '  "mood": 这一阶段整体情绪值（-100~100 的整数）,\n'
    '  "mood_word": "情绪基调，≤12字",\n'
    '  "tension": 这一阶段的情节张力（0~100 的整数）,\n'
    '  "character_evidence": ["从原笔记保留能支撑人物判断的具体事例，优先保留转变的节点与代价、对白和反复细节，最多6条，每条≤55字"],\n'
    '  "wonder_hint": "这一阶段精彩或平淡之处，≤60字",\n'
    '  "yin_yang": [{"text": "笔记里逐字摘录的原句，≤60字", '
    '"type": "明褒实贬/反问带刺/褒贬混用/语气表里不一 之一", '
    '"reason": "一句话归类", "confidence": 0到1的小数}]\n'
    "}\n"
    "要求：人名照抄笔记里的写法；没有的信息就省略，不要编造；必须返回合法 JSON。"
)


def _notes_text(notes, head):
    """把一组笔记序列化成请求正文（每份都带位置标注）。"""
    blocks = []
    for i, note in enumerate(notes):
        try:
            dumped = json.dumps(note, ensure_ascii=False)
        except Exception:
            dumped = str(note)
        blocks.append("%s（%d / %d）\n%s" % (head, i + 1, len(notes), dumped))
    return "\n\n".join(blocks)


def _glm_fold(notes, name, part, parts):
    """把一组连续段落笔记压成一份阶段性笔记（失败抛异常）。"""
    user = ("书名：%s\n这是全书第 %d / %d 个阶段（按时间顺序，覆盖全书 %d%%~%d%%）：\n\n%s"
            % (name or "未命名文本", part, parts,
               int((part - 1) * 100 / parts), int(part * 100 / parts),
               _notes_text(notes, "【本阶段第 %d 段笔记】")))
    out = _ask_for_analysis(_GLM_FOLD_PROMPT, user, max_tokens=2200,
                   timeout=_GLM_HTTP_TIMEOUT)
    data = _extract_json(out)
    if not isinstance(data, dict):
        raise ValueError("阶段笔记未解析出 JSON")
    return data


def _fold_notes(notes, name, report=None):
    """段数过多时按时间顺序分层压缩，返回压缩后的笔记列表。

    · ≤ 16 段：直接返回，不额外花请求；
    · 更多：按时间顺序每 10 段一组压成一份阶段笔记，直到能一次汇总。
    各组之间互不依赖，**并发压缩**——40 段要压 4 组，串行是 4 次往返，
    并发只花最慢那一组的时间。
    失败时保留原始笔记继续（宁可多给模型一些内容，也不要丢情节）。
    """
    groups = 10
    guard = 0
    while len(notes) > 16 and guard < 3:
        guard += 1
        parts = (len(notes) + groups - 1) // groups
        batches = [notes[k * groups:(k + 1) * groups] for k in range(parts)]
        if report:
            report(86, ("正在逐组归并 %d 组笔记…" if GLM_MODEL == LOCAL_QWEN_MODEL
                        else "正在并发归并 %d 组笔记…") % parts)

        def _one(k):
            return _glm_fold(batches[k], name, k + 1, parts)

        results = _run_parallel([lambda k=k: _one(k) for k in range(parts)],
                                workers=min(4, parts))
        folded = []
        done = 0
        for k, (ok, out, exc) in enumerate(results):
            if isinstance(exc, (_GlmAuthError, AIConnectionError)):
                raise exc
            if ok and isinstance(out, dict):
                folded.append(out)
            else:
                folded.extend(batches[k])   # 这一步失败就把原始笔记留下
            done += 1
            if report:
                report(86 + 6.0 * done / max(1, parts),
                       "已归并 %d / %d 组…" % (done, parts))
        notes = folded
    return notes


# 全文直读（不分段）时的三组提示词：字段与上面三组一致，只是把「笔记」
# 换成「正文」——短文本没有段落笔记，模型看到的就是原文本身。
_SINGLE_HEAD = _GLM_PROMPT.split("\n", 1)[0] + "\n"
_SINGLE_PROMPT_STORY = _SINGLE_HEAD + _MERGE_PROMPT_STORY.split("\n", 1)[1]
_SINGLE_PROMPT_PLOT = _SINGLE_HEAD + _MERGE_PROMPT_PLOT.split("\n", 1)[1]
_SINGLE_PROMPT_AUDIENCE = _SINGLE_HEAD + _MERGE_PROMPT_AUDIENCE.split("\n", 1)[1]
_SINGLE_PROMPT_SCORE = _SINGLE_HEAD + _MERGE_PROMPT_SCORE.split("\n", 1)[1]
_SINGLE_PROMPT_ASPECT = _SINGLE_HEAD + _MERGE_PROMPT_ASPECT.split("\n", 1)[1]
_SINGLE_PROMPT_ANGLES = _SINGLE_HEAD + _MERGE_PROMPT_ANGLES.split("\n", 1)[1]
_SINGLE_PROMPT_VERDICT = (
    _SINGLE_HEAD + _MERGE_PROMPT_VERDICT.split("\n", 1)[1]
)
_SINGLE_PROMPT_ARC = (
    _SINGLE_HEAD + _MERGE_PROMPT_ARC.split("\n", 1)[1]
).replace("笔记里逐字摘录", "正文里逐字摘录").replace(
    "给你的笔记里", "给你的正文里").replace(
    "确实出现在笔记中", "确实出现在正文中")

# 汇总/直读共用的分组表：(组名, 提示词, 输出配额)
# 各组互不依赖、同时发出。原来那一次 8192 token 的巨型请求被切成八组后，
# 墙上时间由最慢的一组决定，而不是各组之和。
# 拆分依据：实测单组耗时 ≈ 0.0103 秒/输出字 + 固定开销。
# 情感弧线（sentiment + arc + yin_yang）原本和 wonder/diagnosis 挤在一组，
# 那一组要输出 3000+ 字，是整条链路唯一的瓶颈；拆开后最长一组约 2000 字。
# **顺序即派发顺序**：并发上限低于组数时，最慢的一组必须排在最前面。
_MERGE_GROUPS = (
    ("弧线", _MERGE_PROMPT_ARC, 3000),
    ("推进", _MERGE_PROMPT_PLOT, 3000),
    ("五维", _MERGE_PROMPT_SCORE, 3000),
    ("人群", _MERGE_PROMPT_AUDIENCE, 3400),
    ("判定", _MERGE_PROMPT_VERDICT, 1800),
    ("鉴赏", _MERGE_PROMPT_ASPECT, 2400),
    ("人物", _MERGE_PROMPT_STORY, 3000),
    ("角度", _MERGE_PROMPT_ANGLES, 1800),
)
_SINGLE_GROUPS = (
    ("弧线", _SINGLE_PROMPT_ARC, 3000),
    ("推进", _SINGLE_PROMPT_PLOT, 3000),
    ("五维", _SINGLE_PROMPT_SCORE, 3000),
    ("人群", _SINGLE_PROMPT_AUDIENCE, 3400),
    ("判定", _SINGLE_PROMPT_VERDICT, 1800),
    ("鉴赏", _SINGLE_PROMPT_ASPECT, 2400),
    ("人物", _SINGLE_PROMPT_STORY, 3000),
    ("角度", _SINGLE_PROMPT_ANGLES, 1800),
)

# 并发上限：必须 ≥ 组数。少一个 worker 就意味着最慢的组要等第一批跑完才
# 开始，墙上时间白白翻一倍（实测 8 组 7 路 = 32.0s，8 路 = 17s 左右）。
# 逐组实测最慢 15.7s，所以理论上限就是「最慢一组 + 分段通读」。
# 免费档真吃到 429 时由组内重试兜底，不会让整次分析失败。
_GROUP_WORKERS = 8
# 单组失败重试次数（组内重试，不影响其它组）
_GROUP_RETRY = 2


def _ask_groups(groups, user, report=None, stage="汇总", pct=92, span=6.0):
    """按分组表并发提问并合并成一个大 dict。

    每组独立重试（_GROUP_RETRY 次），任一组最终失败只丢掉它自己的字段，
    其余照常返回；只有鉴权硬故障才向上抛，让调用方切到永久离线。

    report 每完成一组回调一次（pct → pct+span），因为并发阶段是最长的
    一段静默期，没有中间进度时界面会停在同一个数字上十几秒。
    """
    n = len(groups)
    if report:
        report(pct, ("正在逐项%s（共 %d 项）…" if GLM_MODEL == LOCAL_QWEN_MODEL
                     else "正在并发%s（%d 路）…") % (stage, n))

    def _one(prompt, tokens):
        last = None
        for attempt in range(_GROUP_RETRY):
            try:
                return _ask_for_analysis(prompt, user, max_tokens=tokens,
                                timeout=_GLM_HTTP_TIMEOUT)
            except (_GlmAuthError, AIConnectionError):
                raise
            except Exception as exc:
                last = exc
                if attempt + 1 < _GROUP_RETRY:
                    time.sleep(1.2 * (attempt + 1))
        raise last

    results = [None] * n
    done = [0]
    lock = threading.Lock()

    def _task(i, prompt, tokens):
        try:
            res = (True, _one(prompt, tokens), None)
        except Exception as exc:
            res = (False, None, exc)
        results[i] = res
        with lock:
            done[0] += 1
            k = done[0]
        if report:
            label = groups[i][0]
            try:
                report(pct + span * k / float(n),
                       "%s完成 %d / %d（%s）…" % (stage, k, n, label))
            except Exception:
                pass
        return res

    _run_parallel(
        [lambda i=i, p=p, t=t: _task(i, p, t) for i, (_k, p, t) in enumerate(groups)],
        workers=min(_GROUP_WORKERS, n))

    data = {}
    errors = []
    for (label, _p, _t), res in zip(groups, results):
        if res is None:
            errors.append("%s组：未返回" % label)
            continue
        ok, out, exc = res
        if ok:
            try:
                parsed = _extract_json(out)
            except Exception as sub:
                parsed, exc = None, sub
            if isinstance(parsed, dict):
                data.update(parsed)
                continue
            exc = exc or ValueError("未能解析出 JSON")
        if isinstance(exc, (_GlmAuthError, AIConnectionError)):
            raise exc
        errors.append("%s组：%s" % (label, exc))

    if errors:
        print("[GLM] %s有 %d/%d 组失败：%s"
              % (stage, len(errors), n, "；".join(errors)))
    return data, errors


def _glm_merge(notes, name, report=None):
    """把各段笔记汇总成全书结论 JSON（失败抛异常）。

    拆成多路并发（人物 / 推进 / 人群 / 五维 / 鉴赏 / 角度 / 判定）。各组字段
    互不重叠，最后合并成一个 dict 交给 `_content_from_glm`，对它来说和以前
    一次拿到的没区别。任一组失败只丢它自己的字段，由下游各自回退本地统计。
    """
    blocks = []
    for i, note in enumerate(notes):
        try:
            dumped = json.dumps(note, ensure_ascii=False)
        except Exception:
            dumped = str(note)
        blocks.append("【第 %d 段笔记 / 共 %d 段】\n%s"
                      % (i + 1, len(notes), dumped))
    user = ("书名：%s\n\n下面是按时间顺序分段通读全书得到的 %d 份段落笔记，"
            "合起来覆盖了全书内容：\n\n%s"
            % (name or "未命名文本", len(notes), "\n\n".join(blocks)))

    data, errors = _ask_groups(_MERGE_GROUPS, user, report=report,
                               stage="汇总 %d 段笔记" % len(notes), pct=92)
    if not data:
        raise _GlmTransientError(
            "汇总全部失败（%s）" % ("；".join(errors) or "无结果"))
    return data


def _glm_single(text, name, report=None):
    """短文本 / 兜底路径：一次请求直接分析整篇正文。

    同样拆成多路并发。旧实现是一次 8192 token 的巨型请求，光生成就要
    两三分钟；拆开后墙上时间由最慢的一组决定。
    """
    user = "文件名：%s\n\n正文：\n%s" % (name or "未命名文本", text)
    data, errors = _ask_groups(_SINGLE_GROUPS, user, report=report,
                               stage="通读全文", pct=40)
    if not data:
        raise ValueError("未能从模型回复中解析出 JSON")
    return data


_AUTH_FAILED = object()          # 哨兵：鉴权硬故障，本会话不必再试


def _read_chunks(chunks, name, text_len, report):
    """并发通读所有分段，按原文顺序返回笔记列表（鉴权失败返回 _AUTH_FAILED）。

    段数不多时按段数开线程；单段失败按 _GLM_CHUNK_RETRY 退避重试，
    仍失败就跳过该段——少一段笔记不影响全书结论，但不会让整次分析白跑。
    """
    total = len(chunks)
    span = 83.0 / float(max(1, total))             # 2% → 85% 留给分段通读
    done = [0]
    lock = threading.Lock()
    auth_failed = []
    connection_errors = []
    results = [None] * total

    def _work(pos, item):
        idx, tot, start, body = item
        if auth_failed or connection_errors:
            return
        for attempt in range(_GLM_CHUNK_RETRY):
            try:
                results[pos] = _glm_chunk_note(name, body, idx, tot, start, text_len)
                break
            except _GlmAuthError as exc:
                global GLM_AVAILABLE, GLM_LAST_ERROR
                GLM_AVAILABLE = False
                GLM_LAST_ERROR = str(exc)
                with lock:
                    auth_failed.append(str(exc))
                return
            except AIConnectionError as exc:
                with lock:
                    connection_errors.append(exc)
                return
            except _GlmTransientError as exc:
                with lock:
                    GLM_LAST_ERROR = str(exc)
                if attempt + 1 < _GLM_CHUNK_RETRY:
                    time.sleep(2 * (attempt + 1))
            except Exception as exc:
                with lock:
                    GLM_LAST_ERROR = str(exc) or exc.__class__.__name__
                break
        with lock:
            done[0] += 1
            finished = done[0]
        report(2 + span * finished,
               "已通读 %d / %d 段（%s）" % (finished, total,
                   "逐段处理" if workers == 1 else "并发 %d 路" % workers))

    report(2, "开始分段通读（共 %d 段）…" % total)
    workers = (1 if GLM_MODEL == LOCAL_QWEN_MODEL else
               max(1, min(int(_GLM_CHUNK_WORKERS or 1), total)))
    if workers == 1:
        for pos, item in enumerate(chunks):
            _work(pos, item)
    else:
        from concurrent.futures import ThreadPoolExecutor, as_completed
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(_work, pos, item)
                       for pos, item in enumerate(chunks)]
            for f in as_completed(futures):
                try:
                    f.result()
                except Exception:
                    pass
    if connection_errors:
        raise connection_errors[0]
    if auth_failed:
        return _AUTH_FAILED
    return [n for n in results if n]


def _try_glm(text, st, name="", progress=None, emo=None):
    """用 GLM 完成人物 / 摘要 / 精彩度 / 维度 / 阴阳句 / 诊断分析。
    成功返回 (content, wonder, True)；失败返回 None（调用方退回本地）。

    长文本走「分段通读 → 汇总」两步：先把全书切成若干段连续正文逐段通读，
    再把段落笔记汇总成全书结论。这样几十万字的书不会只剩开头一小截被看到。

    progress(百分比, 说明) 可选：分段通读时回报真实进度，供界面画进度条。
    遇到 429/5xx/网络抖动等临时故障时按指数退避重试，单段失败就跳过该段
    （少一段笔记不影响全书结论），并保留「自动」状态以便下次再试；
    只有鉴权等硬故障才把本会话切到永久离线。"""
    global GLM_AVAILABLE, GLM_LAST_ERROR
    if not GLM_ENABLED:
        GLM_LAST_ERROR = "已关闭在线审读（本地模式）"
        return None
    if GLM_MODEL != LOCAL_QWEN_MODEL and not _model_api_key(GLM_MODEL):
        GLM_LAST_ERROR = _missing_key_message(GLM_MODEL)
        return None
    if GLM_AVAILABLE is False:
        return None

    def _report(pct, note=""):
        if progress is None:
            return
        try:
            progress(float(pct), note)
        except Exception:
            pass

    def _done(data):
        global GLM_AVAILABLE, GLM_LAST_ERROR
        GLM_AVAILABLE = True
        GLM_LAST_ERROR = ""
        return (_content_from_glm(text, st, data),
                _wonder_from_glm(data, _local_wonder(text, st, emo)), True)

    chunks = _glm_chunks(text)
    total = len(chunks)
    last_err = ""

    # —— 短文本：一段就够，单请求直接出全书结论 ——
    if total <= 1:
        _report(35, "正在通读全文…")
        for attempt in range(4):                   # 临时故障退避重试：2s / 5s / 10s
            try:
                data = _glm_single(_glm_sample(text), name, report=_report)
                _report(92, "正在整理结论…")
                return _done(data)
            except AIConnectionError:
                raise
            except _GlmAuthError as exc:
                GLM_AVAILABLE = False
                GLM_LAST_ERROR = str(exc)
                return None
            except _GlmTransientError as exc:
                GLM_AVAILABLE = None
                last_err = str(exc)
                if attempt < 3:
                    import time as _gt
                    _gt.sleep((2, 5, 10)[attempt])
                    continue
            except Exception as exc:
                GLM_AVAILABLE = None
                last_err = str(exc) or exc.__class__.__name__
                break
        if last_err:
            GLM_LAST_ERROR = last_err
            print("[GLM] 在线分析失败，已回退本地：%s" % last_err)
        return None

    # —— 长文本：逐段通读（map）——
    # 并发跑：一本 800 万字的书要通读 40 段，串行是 40 次往返（十几分钟）；
    # 4 路并发把墙上时间压到 1/4，段序仍按原文顺序回填，结论不受影响。
    notes = _read_chunks(chunks, name, len(text), _report)
    if notes is _AUTH_FAILED:
        return None

    if not notes:
        # 一段都没读下来：退回旧的一次性采样分析，至少给个结论
        _report(88, "分段通读失败，改为整体分析…")
        try:
            return _done(_glm_single(_glm_sample(text), name, report=_report))
        except AIConnectionError:
            raise
        except Exception as exc:
            last_err = str(exc) or exc.__class__.__name__
        GLM_LAST_ERROR = last_err
        print("[GLM] 在线分析失败，已回退本地：%s" % last_err)
        return None

    # —— 段数过多时先分层归并（fold），避免汇总请求塞爆上下文 ——
    if len(notes) > 16:
        _report(86, "正在归并 %d 段笔记…" % len(notes))
        try:
            notes = _fold_notes(notes, name, _report)
        except _GlmAuthError as exc:
            GLM_AVAILABLE = False
            GLM_LAST_ERROR = str(exc)
            return None

    # —— 汇总成全书结论（reduce）——
    # 进度只许前进：_glm_merge 内部会按组完成情况把 92 → 98 逐格推进，
    # 这里再报一次 92 会让进度条往回跳。
    _report(92, "正在汇总 %d 段笔记…" % len(notes))
    for attempt in range(4):
        try:
            data = _glm_merge(notes, name, report=_report)
            return _done(data)
        except AIConnectionError:
            raise
        except _GlmAuthError as exc:
            GLM_AVAILABLE = False
            GLM_LAST_ERROR = str(exc)
            return None
        except _GlmTransientError as exc:
            GLM_AVAILABLE = None
            last_err = str(exc)
            if attempt < 3:
                import time as _gt
                _gt.sleep((2, 5, 10)[attempt])
                continue
        except Exception as exc:
            GLM_AVAILABLE = None
            last_err = str(exc) or exc.__class__.__name__
            break
    # 汇总失败：用段落笔记拼成一份「骨架版」结论，别让整次在线分析白跑
    _report(94, "汇总失败，改用段落笔记合成结论…")
    try:
        return _done(_notes_fallback(notes, st, name))
    except Exception as exc:
        last_err = last_err or (str(exc) or exc.__class__.__name__)
    GLM_LAST_ERROR = last_err
    print("[GLM] 在线分析失败，已回退本地：%s" % last_err)
    return None


def _notes_fallback(notes, st, name):
    """汇总请求失败时的兜底：直接用段落笔记拼出一个全书结论 JSON。

    只做结构性拼装（情绪序列取每段 mood、张力取平均），不臆造情节；
    维度 / 角度这些需要整体判断的字段留空，由本地统计模型接管。
    """
    vals, meta, names = [], [], []
    seen = set()
    tension = []
    yin = []
    for note in notes:
        try:
            v = int(round(float(note.get("mood", 0))))
        except (TypeError, ValueError):
            v = 0
        vals.append(max(-100, min(100, v)))
        meta.append({"stage": str(note.get("mood_word") or "").strip()[:16],
                     "plot": "；".join(str(e) for e in (note.get("events") or [])[:2])[:120],
                     "mood": str(note.get("mood_word") or "").strip()[:24]})
        try:
            tension.append(float(note.get("tension", 0)))
        except (TypeError, ValueError):
            pass
        for c in (note.get("characters") or []):
            if not isinstance(c, dict):
                continue
            nm = str(c.get("name") or "").strip()
            if not nm or nm in seen:
                continue
            seen.add(nm)
            names.append({"name": nm, "role": str(c.get("role") or "").strip()[:12]})
        for it in (note.get("yin_yang") or []):
            if isinstance(it, dict) and str(it.get("text") or "").strip():
                yin.append(it)
    avg_t = sum(tension) / len(tension) if tension else 0.0
    data = {
        "characters": names[:8],
        "summary": "（分段通读汇总失败，以下结论由各段笔记拼合）"
                   "全书共通读 %d 段，情绪均值 %d，段落平均张力 %.0f。"
                   % (len(notes), int(sum(vals) / max(1, len(vals))), avg_t),
        "wonder": {"score": int(max(0, min(100, avg_t))),
                   "level": "", "comment": "", "reasons": []},
        "sentiment": [dict(v, value=vals[i]) for i, v in enumerate(meta)],
        "yin_yang": {"list": yin[:10]},
    }
    return data

