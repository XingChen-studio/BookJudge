# -*- coding: utf-8 -*-
"""TXT 文本读取与编码自动识别。"""
from __future__ import annotations

from .constants import is_rare_char

# ----------------------------------------------------------------------------
# 二、文件读取（自动识别编码）
# ----------------------------------------------------------------------------

ENCODING_CHOICES = ["自动识别", "UTF-8", "GBK/GB18030", "Big5", "UTF-16", "Latin-1"]

_ENCODING_MAP = {
    "UTF-8": ("utf-8-sig", "utf-8"),
    "GBK/GB18030": ("gb18030", "gbk"),
    "Big5": ("big5", "big5hkscs"),
    "UTF-16": ("utf-16",),
    "Latin-1": ("latin-1",),
}


def _decode_penalty(text):
    """给一段解码结果打"垃圾分"，越低越像正确解码。"""
    if not text:
        return 1e9
    n = len(text)
    bad = text.count("\ufffd") * 60.0
    ctrl = sum(1 for ch in text if ord(ch) < 32 and ch not in "\r\n\t") * 25.0
    rare = sum(1 for ch in text[:200000] if is_rare_char(ch))
    rare = rare / float(min(n, 200000)) * 400.0
    return bad + ctrl + rare


def read_text_file(path, encoding="自动识别"):
    """读取文本文件，返回 (文本, 实际使用的编码)。"""
    with open(path, "rb") as fh:
        raw = fh.read()
    if not raw:
        return "", "空文件"

    if encoding and encoding != "自动识别":
        for enc in _ENCODING_MAP.get(encoding, (encoding,)):
            try:
                return raw.decode(enc), enc
            except (UnicodeDecodeError, LookupError):
                continue
        return raw.decode("utf-8", "replace"), "utf-8(replace)"

    # BOM 优先
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        try:
            return raw.decode("utf-16"), "utf-16"
        except UnicodeDecodeError:
            pass
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig"), "utf-8-sig"

    best = None
    for enc in ("utf-8", "gb18030", "big5", "cp1252", "latin-1"):
        try:
            text = raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
        pen = _decode_penalty(text)
        if pen <= 0.0:
            return text, enc
        if best is None or pen < best[0]:
            best = (pen, text, enc)
    if best is not None:
        return best[1], best[2]
    return raw.decode("utf-8", "replace"), "utf-8(replace)"


