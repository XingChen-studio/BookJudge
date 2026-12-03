# -*- coding: utf-8 -*-
"""轻量动画工具：缓动函数 + 通用补间器。

为什么不用第三方库：
    tkinter 自带 after() 就能做 60fps 的补间，引入动画库只会增加安装负担。
    这里只提供「纯函数」缓动 + 一个可复用的 Tween 驱动，
    所有控件都靠 itemconfig / coords 局部重绘，不 delete("all")，不会闪。
"""
from __future__ import annotations


# ----------------------------------------------------------------------------
# 一、缓动函数（输入输出都是 0~1）
# ----------------------------------------------------------------------------

def linear(t):
    return t


def ease_out_cubic(t):
    """快进慢出。适合「生长 / 填充」类动画，观感最稳。"""
    p = 1.0 - t
    return 1.0 - p * p * p


def ease_in_cubic(t):
    return t * t * t


def ease_in_out_cubic(t):
    if t < 0.5:
        return 4.0 * t * t * t
    p = -2.0 * t + 2.0
    return 1.0 - p * p * p / 2.0


def ease_out_back(t, back=1.70158):
    """末尾轻微过头再回弹，适合分数、徽章出现。"""
    p = t - 1.0
    return 1.0 + (back + 1.0) * p * p * p + back * p * p


def ease_out_elastic(t):
    if t in (0.0, 1.0):
        return t
    p = t - 1.0
    return 1.0 + (2.0 ** (10.0 * p)) * _sin((p * 10.0 - 0.75) * 2.0943951)


def _sin(x):
    import math
    return math.sin(x)


EASINGS = {
    "linear": linear,
    "out": ease_out_cubic,
    "in": ease_in_cubic,
    "in_out": ease_in_out_cubic,
    "back": ease_out_back,
    "elastic": ease_out_elastic,
}


def get_easing(name):
    return EASINGS.get(name, ease_out_cubic)


# ----------------------------------------------------------------------------
# 二、补间驱动
# ----------------------------------------------------------------------------

class Tween(object):
    """把 0→1 的进度按 16ms 一帧推进，并回调 (进度, 是否结束)。

    用法：
        tw = Tween(widget, 420, lambda p, done: redraw(p), easing="out")
        tw.start()

    特性：
        - 同一控件同 key 只保留一个补间（重复 start 会替换，不会叠加）；
        - 窗口销毁后自动停止（回调里吞掉 TclError），不会刷屏报错。
    """

    _REG = {}

    def __init__(self, widget, duration=400, on_frame=None, easing="out",
                 key=None, interval=None):
        self.widget = widget
        self.duration = max(1, int(duration))
        self.on_frame = on_frame
        self.ease = get_easing(easing)
        self.key = key or ("tween", id(widget), id(on_frame))
        self.interval = interval or 16
        self._after_id = None
        self._start_ms = 0
        self._running = False

    # -- 生命周期 --
    def start(self, delay=0):
        self.cancel()
        Tween._REG[self.key] = self
        self._running = True
        if delay:
            self._after_id = self.widget.after(delay, self._tick_first)
        else:
            self._tick_first()
        return self

    def cancel(self):
        self._running = False
        if self._after_id is not None:
            try:
                self.widget.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None
        if Tween._REG.get(self.key) is self:
            Tween._REG.pop(self.key, None)

    @property
    def running(self):
        return self._running

    # -- 内部 --
    def _now(self):
        try:
            return int(self.widget.tk.call("clock", "milliseconds"))
        except Exception:
            return 0

    def _tick_first(self):
        self._start_ms = self._now()
        self._emit(0.0)

    def _emit(self, t):
        t = max(0.0, min(1.0, t))
        try:
            v = self.ease(t)
        except Exception:
            v = t
        done = t >= 1.0
        try:
            if self.on_frame:
                self.on_frame(v, done)
        except Exception:
            self.cancel()
            return
        if done:
            self._running = False
            if Tween._REG.get(self.key) is self:
                Tween._REG.pop(self.key, None)
            self._after_id = None
            return
        try:
            self._after_id = self.widget.after(self.interval, self._tick)
        except Exception:
            self.cancel()

    def _tick(self):
        if not self._running:
            return
        el = self._now() - self._start_ms
        self._emit(el / float(self.duration))


def stop_all(widget):
    """窗口销毁前统一收尾，避免 after 回调打到已销毁控件上。"""
    for key, tw in list(Tween._REG.items()):
        if tw.widget is widget:
            tw.cancel()


# ----------------------------------------------------------------------------
# 三、滚动揭示：让列表项逐条淡入（用 fg 颜色插值模拟）
# ----------------------------------------------------------------------------

def fade_in_labels(widget, labels, colors, duration=340, stagger=26):
    """给一组 (label, 目标前景色) 做错峰淡入。

    labels  控件列表
    colors  与 labels 等长的目标颜色列表
    颜色从控件当前 bg 混向目标色，视觉上就是「淡入」。
    """
    from . import theme as _theme
    pairs = []
    for lbl, target in zip(labels, colors):
        try:
            start = lbl.cget("bg")
        except Exception:
            start = target
        pairs.append((lbl, start, target))

    def frame(p, done):
        for i, (lbl, start, target) in enumerate(pairs):
            # 每条延后 stagger 毫秒：把整体进度换算成本条自己的进度
            local = (p * duration - i * stagger) / float(max(1, duration - i * stagger))
            local = max(0.0, min(1.0, local))
            try:
                lbl.configure(fg=_theme._mix(start, target, local))
            except Exception:
                pass

    return Tween(widget, duration + stagger * max(0, len(pairs) - 1),
                 frame, easing="linear", key=("fade", id(widget))).start()
