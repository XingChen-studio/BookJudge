# -*- coding: utf-8 -*-
"""模型提供商注册表：谁提供模型、用哪把 Key、界面里选中的是哪几个。

设计要点
--------
* 落盘位置在用户配置目录（Windows 下是 %APPDATA%\BookJudge\providers.json），
  不写进源码目录，也不把 Key 提交进仓库。
* 每个提供商带 kind：zhipu / qwen / deepseek / local / custom。前几种是内置的
  （只需填 Key），custom 走 OpenAI 兼容协议（需要地址 + 协议 + 模型）。
* 「审读模型选项」只展示 selected 里的模型，最多 5 个——这是产品约束，
  不是界面偏好，所以上限在数据层就夹住，界面只是照着画。
* 本模块不 import glm_client，避免循环依赖；glm_client 反过来读这里。
"""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.request

MAX_SELECTED = 5

_LOCK = threading.RLock()

# 内置提供商的默认值。api_key 留空：真正的 Key 从注册表 / 环境变量来。
BUILTIN = {
    "zhipu": {
        "id": "zhipu",
        "name": "智谱 AI",
        "kind": "zhipu",
        "logo": "zhipu",
        "base": "https://open.bigmodel.cn/api/paas/v4",
        "protocol": "openai",
        # 不预置 Key：源码里不放任何真实密钥，用户自己在设置里填
        # （或用环境变量 GLM_API_KEY）。留空即未配置。
        "api_key": "",
        "builtin_models": [
            ("glm-5.3-flash", "GLM-5.3-Flash（新一代旗舰）", "GLM-5.3-Flash"),
            ("glm-4.7-flash", "GLM-4.7-Flash（写作/中文增强）", "GLM-4.7-Flash"),
            ("glm-4.5-flash", "GLM-4.5-Flash（均衡快速）", "GLM-4.5-Flash"),
            ("glm-4-flash-250414", "GLM-4-Flash-250414（轻量极速）", "GLM-4-Flash"),
        ],
        "env_key": "GLM_API_KEY",
    },
    "qwen": {
        "id": "qwen",
        "name": "阿里云百炼（千问）",
        "kind": "qwen",
        "logo": "qwen",
        "base": "https://cn-beijing.maas.qianwenaiapi.com/compatible-mode/v1",
        "protocol": "openai",
        # 同上：不预置 Key，由用户在设置里填写或用 DASHSCOPE_API_KEY。
        "api_key": "",
        "builtin_models": [
            ("qwen3.8-flash", "Qwen3.8-Flash（阿里云百炼）", "Qwen3.8-Flash"),
        ],
        "env_key": "DASHSCOPE_API_KEY",
    },
    "deepseek": {
        "id": "deepseek",
        "name": "DeepSeek",
        "kind": "deepseek",
        "logo": "deepseek",
        # OpenAI 兼容：/models 拉目录、/chat/completions 对话，都是这个前缀。
        "base": "https://api.deepseek.com",
        "protocol": "openai",
        "api_key": "",
        # 只列官方文档里在售的两个模型名；deepseek-v4-pro 适合长文精读。
        "builtin_models": [
            ("deepseek-flash", "DeepSeek-Flash（V4.1，快且便宜）", "DeepSeek-Flash"),
            ("deepseek-v4-pro", "DeepSeek-V4-Pro（长文精读）", "DeepSeek-V4-Pro"),
        ],
        "env_key": "DEEPSEEK_API_KEY",
    },
}

# 已经下线/不再作为内置项提供的提供商 id。注册表里如果还留着这些条目，
# 读盘时直接丢弃——否则它们会以「自定义提供商」的身份重新冒出来。
# 本地千问（llama.cpp）就是这种情况：它本质是用户自己加的 OpenAI 兼容服务，
# 需要的话按自定义提供商添加即可，不该占一个内置位、也没有品牌图标。
_RETIRED = {"local"}

_DEFAULT_SELECTED = ["glm-5.3-flash", "glm-4.7-flash", "glm-4.5-flash",
                     "glm-4-flash-250414", "qwen3.8-flash"]

# 缓存：界面每次重画侧栏都会问「现在有哪些模型」，不要每次都读盘。
_CACHE = None
_CACHE_PATH = None


def config_dir():
    """用户配置目录；Windows 用 APPDATA，其它平台用 ~/.config。"""
    if os.name == "nt":
        root = os.environ.get("APPDATA") or os.path.expanduser("~")
        return os.path.join(root, "BookJudge")
    return os.path.join(os.path.expanduser("~"), ".config", "bookjudge")


def config_path():
    return os.path.join(config_dir(), "providers.json")


def _blank_state():
    providers = []
    for key in ("zhipu", "qwen", "deepseek"):
        item = dict(BUILTIN[key])
        item["models"] = [{"id": mid, "name": full, "short": short}
                          for mid, full, short in item.pop("builtin_models")]
        item["enabled"] = True
        # 被用户删掉的模型 id：下次「获取可用模型」合并时跳过，删除才算数。
        item["hidden"] = []
        providers.append(item)
    return {"version": 1, "providers": providers, "selected": list(_DEFAULT_SELECTED)}


def _coerce_model(entry):
    """把上游返回的模型条目规整成 {id, name, short}。"""
    if isinstance(entry, str):
        mid = entry.strip()
        return {"id": mid, "name": mid, "short": mid} if mid else None
    if not isinstance(entry, dict):
        return None
    mid = str(entry.get("id") or entry.get("model") or "").strip()
    if not mid:
        return None
    name = str(entry.get("name") or entry.get("display_name") or mid).strip()
    short = str(entry.get("short") or name).strip()
    return {"id": mid, "name": name, "short": short[:24]}


def _normalize(state):
    """读回来的 JSON 可能被手改过：补齐缺失字段、夹住选中上限。"""
    base = _blank_state()
    if not isinstance(state, dict):
        return base
    saved = {p.get("id"): p for p in (state.get("providers") or [])
             if isinstance(p, dict) and p.get("id")}
    out = []
    seen = set()
    for item in base["providers"]:
        merged = dict(item)
        extra = saved.get(item["id"]) or {}
        merged.update({k: v for k, v in extra.items() if k in
                       ("api_key", "base", "protocol", "name", "enabled", "logo")})
        hidden = {str(m) for m in (extra.get("hidden") or []) if m}
        merged["hidden"] = sorted(hidden)
        # 内置模型永远在：它们带着整理好的中文名和简称。注册表里的目录
        # 只做「追加」，不能反过来把内置项顶掉——否则用户点一次
        # 「获取可用模型」，上游返回的裸 id 就会把名字和默认勾选一起冲走，
        # 侧栏只剩两项、再也回不来。删除靠 hidden 墓碑记录。
        models = [dict(m) for m in item["models"] if m["id"] not in hidden]
        taken = {m["id"] for m in models}
        for entry in (extra.get("models") or []):
            model = _coerce_model(entry)
            if not model or model["id"] in taken or model["id"] in hidden:
                continue
            models.append(model)
            taken.add(model["id"])
        merged["models"] = models
        out.append(merged)
        seen.add(merged["id"])
    for pid, extra in saved.items():
        if pid in seen or pid in _RETIRED or not isinstance(extra, dict):
            continue
        models = [m for m in (_coerce_model(e) for e in (extra.get("models") or [])) if m]
        out.append({
            "id": pid,
            "name": extra.get("name") or pid,
            "kind": extra.get("kind") or "custom",
            "logo": "",
            "base": extra.get("base") or "",
            "protocol": extra.get("protocol") or "openai",
            "api_key": extra.get("api_key") or "",
            "models": models,
            "enabled": bool(extra.get("enabled", True)),
            "hidden": [str(m) for m in (extra.get("hidden") or []) if m],
            "env_key": "",
        })
    known = {m["id"] for p in out for m in p["models"]}
    selected = []
    for mid in (state.get("selected") or []):
        if mid in known and mid not in selected:
            selected.append(mid)
    # 只在「键根本不存在」时补默认值（首次运行、旧版配置）。键存在却是空
    # 数组，那是用户自己在设置里把勾选全取消了，必须原样保留——否则空状态
    # 存不下来，主页永远显示不出「请前往设置添加模型」。
    if not selected and "selected" not in state:
        selected = [m for m in _DEFAULT_SELECTED if m in known]
    return {"version": 1, "providers": out, "selected": selected[:MAX_SELECTED]}


def load(force=False):
    """读取注册表（带缓存）。文件不存在或损坏时返回内置默认值。"""
    global _CACHE, _CACHE_PATH
    path = config_path()
    with _LOCK:
        if _CACHE is not None and not force and _CACHE_PATH == path:
            return _CACHE
        state = None
        try:
            with open(path, "r", encoding="utf-8") as fh:
                state = json.load(fh)
        except (OSError, ValueError):
            state = None
        _CACHE = _normalize(state)
        _CACHE_PATH = path
        return _CACHE


def save(state=None):
    """写回磁盘。写失败（只读目录等）不抛异常，界面照常可用。"""
    global _CACHE, _CACHE_PATH
    with _LOCK:
        data = _normalize(state if state is not None else load())
        _CACHE = data
        _CACHE_PATH = config_path()
        path = _CACHE_PATH
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(data, fh, ensure_ascii=False, indent=2)
            os.replace(tmp, path)
        except OSError:
            pass
        return data


def providers():
    return list(load()["providers"])


def provider(pid):
    for item in load()["providers"]:
        if item["id"] == pid:
            return item
    return None


def provider_for_model(model_id):
    """按模型 ID 反查它属于哪个提供商（界面与请求路由都要用）。"""
    for item in load()["providers"]:
        for model in item["models"]:
            if model["id"] == model_id:
                return item
    return None


def model_entries(only_selected=False):
    """[(model_id, short, full)]，顺序按提供商排列，稳定可复现。"""
    out = []
    state = load()
    chosen = set(state["selected"]) if only_selected else None
    seen = set()
    for item in state["providers"]:
        if not item.get("enabled", True):
            continue
        for model in item["models"]:
            if chosen is not None and model["id"] not in chosen:
                continue
            # 同一个模型 id 可能同时挂在两个提供商下（比如两个中转站都转发
            # glm-5）：侧栏只认第一次出现的那个，否则下拉框会出现同名两行。
            if model["id"] in seen:
                continue
            seen.add(model["id"])
            out.append((model["id"], model["short"], model["name"]))
    return out


def selected_models():
    return list(load()["selected"])


def set_selected(models):
    """设置侧栏展示的模型；超过 MAX_SELECTED 的部分直接截掉。"""
    state = load()
    known = {m["id"] for p in state["providers"] for m in p["models"]}
    picked = []
    for mid in models:
        if mid in known and mid not in picked:
            picked.append(mid)
    state["selected"] = picked[:MAX_SELECTED]
    return save(state)


def toggle_selected(model_id):
    """勾选/取消一个模型，返回 (成功, 说明)。第 6 个会被拒。"""
    current = selected_models()
    if model_id in current:
        current.remove(model_id)
        set_selected(current)
        return True, "已取消"
    if len(current) >= MAX_SELECTED:
        return False, "最多选择 %d 个模型" % MAX_SELECTED
    current.append(model_id)
    set_selected(current)
    return True, "已选择"


def api_key(pid):
    """Key 优先级：注册表里填的 > 环境变量 > 内置默认。"""
    item = provider(pid) or {}
    key = (item.get("api_key") or "").strip()
    if key:
        return key
    env = (item.get("env_key") or "").strip()
    if env:
        return (os.environ.get(env) or "").strip()
    return ""


def set_api_key(pid, key):
    state = load()
    for item in state["providers"]:
        if item["id"] == pid:
            item["api_key"] = (key or "").strip()
            break
    return save(state)


def set_base(pid, base):
    state = load()
    for item in state["providers"]:
        if item["id"] == pid:
            item["base"] = (base or "").strip().rstrip("/")
            break
    return save(state)


def set_models(pid, models):
    """把一次「获取可用模型」的结果并进本地目录。

    上游此刻返回的模型一律算数：早先被删掉的墓碑（hidden）只在本地上次
    拉取的结果里有效，用户重新点「获取可用模型」就是以上游为准，删除过
    的模型会回来。否则上游新增的模型一旦 id 撞上旧墓碑，就永远进不来，
    左栏的数字也就一直不动。
    """
    state = load()
    cleaned = []
    for entry in models or []:
        model = _coerce_model(entry)
        if model and model["id"] not in {m["id"] for m in cleaned}:
            cleaned.append(model)
    for item in state["providers"]:
        if item["id"] == pid:
            # 合并而不是覆盖：内置提供商带着整理好的中文名，直接换成上游
            # 的裸 id 会把名字和已勾选的模型一起弄丢（侧栏会突然只剩两项）。
            incoming = {m["id"] for m in cleaned}
            hidden = [m for m in (item.get("hidden") or [])
                      if m not in incoming]
            existing = [m for m in (item.get("models") or [])
                        if m["id"] not in set(hidden)]
            seen = {m["id"] for m in existing}
            for model in cleaned:
                if model["id"] in seen:
                    continue
                existing.append(model)
                seen.add(model["id"])
            item["models"] = existing
            item["hidden"] = hidden
            break
    # 模型目录变了：把已选中但已不存在的模型剔掉
    known = {m["id"] for p in state["providers"] for m in p["models"]}
    state["selected"] = [m for m in state["selected"] if m in known]
    return save(state)


def set_name(pid, name):
    """改显示名称（自定义提供商可以随便起名）。id 不动，侧栏与已选模型不受影响。"""
    state = load()
    clean = (name or "").strip()
    if not clean:
        return state
    for item in state["providers"]:
        if item["id"] == pid:
            item["name"] = clean
            break
    return save(state)


def remove_model(pid, model_id):
    """从某个提供商的模型目录里删掉一个模型（连带的勾选也一并清掉）。

    返回 (ok, 说明)。内置提供商只删本地目录里的这一条，下次「获取可用模型」
    会重新拉回来——这是上游的事实，不是本地能永久否定的东西。
    """
    state = load()
    target = next((p for p in state["providers"] if p["id"] == pid), None)
    if not target:
        return False, "没有这个提供商"
    before = len(target.get("models") or [])
    target["models"] = [m for m in (target.get("models") or [])
                        if m.get("id") != model_id]
    if len(target["models"]) == before:
        return False, "目录里没有这个模型"
    # 记进 hidden：让本地目录（含老版本留下的副本）立刻看不到它。
    # 注意这是本地墓碑，重新「获取可用模型」时上游返回就会覆盖它。
    hidden = list(target.get("hidden") or [])
    if model_id not in hidden:
        hidden.append(model_id)
    target["hidden"] = hidden
    state["selected"] = [m for m in state["selected"] if m != model_id]
    save(state)
    return True, "已删除 %s" % model_id


def add_custom(name, base, protocol, models, api_key_value="", pid=None):
    """新增/更新一个自定义提供商（OpenAI 兼容）。返回它的 id。"""
    state = load()
    pid = pid or _slug(name)
    existing = next((p for p in state["providers"] if p["id"] == pid), None)
    payload = {
        "id": pid,
        "name": name or pid,
        "kind": "custom",
        "logo": "",
        "base": (base or "").strip().rstrip("/"),
        "protocol": protocol or "openai",
        "api_key": (api_key_value or "").strip(),
        "models": [m for m in (_coerce_model(e) for e in (models or [])) if m],
        "enabled": True,
        "env_key": "",
    }
    if existing:
        existing.update(payload)
        existing["models"] = payload["models"] or existing.get("models") or []
    else:
        state["providers"].append(payload)
    return save(state), pid


def remove_provider(pid):
    """删掉自定义提供商；内置的三个只允许清空 Key，不允许删除。"""
    if pid in BUILTIN:
        return load(), False
    state = load()
    state["providers"] = [p for p in state["providers"] if p["id"] != pid]
    known = {m["id"] for p in state["providers"] for m in p["models"]}
    state["selected"] = [m for m in state["selected"] if m in known]
    return save(state), True


def _slug(name):
    base = "".join(ch.lower() if ch.isalnum() else "-" for ch in (name or "custom"))
    base = "-".join(part for part in base.split("-") if part) or "custom"
    used = {p["id"] for p in load()["providers"]}
    if base not in used:
        return base
    i = 2
    while "%s-%d" % (base, i) in used:
        i += 1
    return "%s-%d" % (base, i)


def endpoint(pid, suffix="/chat/completions"):
    item = provider(pid) or {}
    base = (item.get("base") or "").strip().rstrip("/")
    if not base:
        return ""
    if base.endswith(suffix):
        return base
    return base + suffix


def chat_endpoint(model_id):
    """模型 → 对话接口地址。找不到提供商时返回空串，由调用方回退。"""
    item = provider_for_model(model_id)
    if not item:
        return ""
    return endpoint(item["id"])


# ---------------------------------------------------------------------------
# 网络：拉模型列表 / 测连接
#
# 只用标准库，失败一律返回 (False, 人话)，界面拿这句话直接显示。
# ---------------------------------------------------------------------------
def _open(request, timeout):
    """本机地址绕开系统代理：127.0.0.1 走代理是连不上的。"""
    host = (request.full_url or "").split("//", 1)[-1].split("/", 1)[0]
    if host.startswith(("127.0.0.1", "localhost", "[::1]")):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        return opener.open(request, timeout=timeout)
    return urllib.request.urlopen(request, timeout=timeout)


def _is_local_url(url):
    """本机服务（llama.cpp、ollama、vLLM 之类）通常不需要 Key。"""
    host = (url or "").split("//", 1)[-1].split("/", 1)[0]
    return host.startswith(("127.0.0.1", "localhost", "[::1]", "0.0.0.0"))


def _error_text(exc):
    if isinstance(exc, urllib.error.HTTPError):
        detail = ""
        try:
            detail = exc.read().decode("utf-8", "replace")[:160]
        except Exception:
            detail = ""
        if exc.code in (401, 403):
            return "API Key 无效或没有权限（HTTP %d）" % exc.code
        if exc.code == 404:
            return "接口不存在（HTTP 404），检查 API 地址是否写全（一般要带 /v1）"
        return "HTTP %d %s" % (exc.code, detail.strip())
    if isinstance(exc, urllib.error.URLError):
        return "连不上：%s" % (exc.reason,)
    return str(exc) or exc.__class__.__name__


def fetch_models(pid, timeout=12):
    """从上游拉模型目录，返回 (ok, models, msg)。"""
    item = provider(pid)
    if not item:
        return False, [], "没有这个提供商"
    url = endpoint(pid, "/models")
    if not url:
        return False, [], "API 地址为空"
    headers = {"Accept": "application/json"}
    key = api_key(pid)
    if key:
        headers["Authorization"] = "Bearer " + key
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with _open(req, timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
    except Exception as exc:
        return False, [], _error_text(exc)
    try:
        obj = json.loads(raw)
    except ValueError:
        return False, [], "上游返回的不是 JSON"
    rows = obj.get("data") if isinstance(obj, dict) else obj
    if not isinstance(rows, list):
        return False, [], "上游返回的模型目录格式不认识"
    models = [m for m in (_coerce_model(e) for e in rows) if m]
    if not models:
        return False, [], "上游没有返回任何模型"
    return True, models, "获取到 %d 个模型" % len(models)


def test_connection(pid, model_id=None, timeout=15):
    """发一次极小的对话请求，验证 Key / 地址 / 模型是否真的可用。"""
    item = provider(pid)
    if not item:
        return False, "没有这个提供商"
    models = item.get("models") or []
    model = model_id or (models[0]["id"] if models else "")
    if not model:
        return False, "还没有模型，先获取模型目录"
    url = endpoint(pid, "/chat/completions")
    if not url:
        return False, "API 地址为空"
    key = api_key(pid)
    if not key and not _is_local_url(url):
        return False, "还没有填写 API Key"
    body = {
        "model": model,
        "messages": [{"role": "user", "content": "请只回复两个字：正常"}],
        "max_tokens": 16,
        "temperature": 0,
        "stream": False,
    }
    data = json.dumps(body).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    started = time.time()
    try:
        with _open(req, timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
    except Exception as exc:
        return False, _error_text(exc)
    elapsed = int((time.time() - started) * 1000)
    try:
        obj = json.loads(raw)
    except ValueError:
        return False, "响应不是 JSON，地址可能指向了网页而不是接口"
    choices = obj.get("choices") if isinstance(obj, dict) else None
    if not choices:
        err = ""
        if isinstance(obj, dict):
            err = ((obj.get("error") or {}).get("message")
                   if isinstance(obj.get("error"), dict) else obj.get("message")) or ""
        return False, "响应里没有 choices%s" % ("：" + str(err)[:80] if err else "")
    return True, "已连接 · %s（%d ms）" % (model, elapsed)


def reset_cache():
    global _CACHE, _CACHE_PATH
    with _LOCK:
        _CACHE = None
        _CACHE_PATH = None
