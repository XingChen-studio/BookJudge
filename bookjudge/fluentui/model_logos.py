"""Model brand marks used by the review-model picker."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QIcon, QImage, QPainter, QPixmap


ASSET_DIR = Path(__file__).resolve().parent.parent / "assets" / "models"
LOGO_FILES = {"glm": "glm.png", "qwen": "qwen.png"}
_cache = {}


def provider_for(model):
    key = str(model or "").lower()
    return "glm" if key.startswith("glm-") else "qwen"


def logo_pixmap(model, size=16):
    """Return a high-DPI logo pixmap for GLM or Qwen."""
    provider = provider_for(model)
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


def logo_icon(model, size=16):
    return QIcon(logo_pixmap(model, size))


def logo_size(size=16):
    return QSize(size, size)


