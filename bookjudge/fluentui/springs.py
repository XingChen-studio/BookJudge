"""Critically damped motion shared by Fluent UI transitions."""
from math import exp
import os

from PySide6.QtCore import QPointF, QEasingCurve


def reduced_motion():
    if os.environ.get("BOOKJUDGE_REDUCE_MOTION") == "1":
        return True
    if os.name == "nt":
        import ctypes
        enabled = ctypes.c_int(1)
        if ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(enabled), 0):
            return not enabled.value
    return False


def spring(t, velocity=0.0, rate=7.0):
    """Unit-step solution of x'' + 2ωx' + ω²(x-1)=0 (ζ=1)."""
    return 1.0 + (-1.0 + (velocity - rate) * t) * exp(-rate * t)


def progress(t, shape="out", velocity=0.0, bounce=0.0, rate=7.0):
    if t <= 0.0:
        return 0.0
    if t >= 1.0:
        return 1.0
    end = spring(1.0, velocity, rate)
    if shape == "inout":
        # Remap the spring's clock: accelerate into the sweep, then settle.
        t = t * t * (3.0 - 2.0 * t)
        rate = 2.3
        end = spring(1.0, velocity, rate)
    value = spring(t, velocity, rate) / end
    if shape == "in":
        return 1.0 - spring(1.0 - t, velocity, rate) / end
    if bounce and t > 0.55:
        # Separate short boundary impulse; the spring itself stays critically damped.
        u = (t - 0.55) / 0.45
        value += bounce * (u / 0.3) ** 2 * exp(2.0 - 2.0 * u / 0.3) * (1 - u * u)
    return value


def curve(shape="out", velocity=0.0, bounce=0.0, rate=7.0):
    """Represent a sampled spring in Qt without a Python callback per tick."""
    result = QEasingCurve(QEasingCurve.BezierSpline)
    f = lambda t: progress(t, shape, velocity, bounce, rate)
    step = 0.25
    eps = 0.0001
    for i in range(4):
        a, b = i * step, (i + 1) * step
        ya, yb = f(a), f(b)
        da = (f(a + eps) - f(a)) / eps
        db = (f(b) - f(b - eps)) / eps
        result.addCubicBezierSegment(QPointF(a + step / 3, ya + da * step / 3),
                                     QPointF(b - step / 3, yb - db * step / 3),
                                     QPointF(b, yb))
    return result
