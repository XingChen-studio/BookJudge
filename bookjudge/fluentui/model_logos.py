"""Model brand marks used by the review-model picker."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QIcon, QImage, QPainter, QPixmap


ASSET_DIR = Path(__file__).resolve().parent.parent / "assets" / "models"
LOGO_FILES = {"glm": "glm.png", "qwen": "qwen.png", "deepseek": "deepseek.png"}
_cache = {}
_provider_cache = {}


def provider_for(model):
    """模型 → logo 资产键；自定义提供商返回 None（按需求「不显示 logo」）。"""
    try:
        from .. import providers as _PROV
        item = _PROV.provider_for_model(model) or {}
        if item.get("kind") == "custom":
            return None
    except Exception:
        pass
    key = str(model or "").lower()
    if key.startswith("deepseek"):
        return "deepseek"
    return "glm" if key.startswith("glm-") else "qwen"


def logo_pixmap(model, size=16):
    """Return a high-DPI logo pixmap for GLM or Qwen."""
    provider = provider_for(model)
    if not provider:
        return QPixmap()
    size = max(12, int(size))
    cache_key = (provider, size)
    if cache_key in _cache:
        return _cache[cache_key]

    path = ASSET_DIR / LOGO_FILES[provider]
    source = QImage(str(path))
    if source.isNull():
        return QPixmap()

    scale = 2
    pm = QPixmap(size * scale, size * scale)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    margin = 1.0 * scale
    target = QRectF(margin, margin, pm.width() - 2 * margin, pm.height() - 2 * margin)
    p.drawImage(target, source)
    p.end()
    pm.setDevicePixelRatio(scale)
    _cache[cache_key] = pm
    return pm


def provider_logo_pixmap(provider, size=24, dark=None):
    """按提供商键（glm / qwen）取品牌图标；没有资产的（如本地）返回空图。

    glm.png 是纯黑标，深色底上等于看不见——深色时反相成白色。
    """
    asset = {"zhipu": "glm", "glm": "glm", "qwen": "qwen",
             "deepseek": "deepseek"}.get(str(provider or ""))
    if not asset:
        return QPixmap()
    if dark is None:
        try:
            from . import theme as _T
            dark = _T.is_dark()
        except Exception:
            dark = False
    key = (asset, int(size), bool(dark))
    if key in _provider_cache:
        return _provider_cache[key]
    pm = logo_pixmap({"glm": "glm-x", "qwen": "qwen-x",
                      "deepseek": "deepseek-x"}[asset], size)
    if pm.isNull():
        return pm
    if dark and asset == "glm":
        img = pm.toImage().convertToFormat(QImage.Format_ARGB32)
        img.invertPixels(QImage.InvertRgb)
        pm = QPixmap.fromImage(img)
        pm.setDevicePixelRatio(pm.devicePixelRatio() or 2.0)
    _provider_cache[key] = pm
    return pm


def logo_icon(model, size=16):
    return QIcon(logo_pixmap(model, size))


def logo_size(size=16):
    return QSize(size, size)


