# -*- coding: utf-8 -*-
"""进度补间：把「离散上报的真实进度」变成「连续移动的填充条」。

设计要点
--------
* **不造假**。只在真实进度到达时改目标值；补间只负责把上一次画到的位置
  平滑挪过去，中间那段路是插值，不是猜出来的百分比。没有任何「定时器
  自己往上爬」的逻辑。
* **中途改道不回头**。补间途中又来新目标时，从当前已画到的位置
  （`_value`，每帧记录的实际值）接着走，而不是回到上一个目标重来，
  所以既不会回跳，也不会因为重置而停顿。
* **只增不减**。分析是在多线程里跑的，回报顺序偶有倒挂；目标值取 max，
  进度条不会往回跳。
* **时长按距离自适应**。走 2% 用 200ms，走 40% 用 600ms 左右：短距离
  不拖沓，长距离不瞬移。
"""
from __future__ import annotations

from PySide6.QtCore import QAbstractAnimation, QObject, QVariantAnimation, Signal

from . import theme as T


class ProgressTween(QObject):
    """驱动一个 0~100 的进度值，让它按缓出曲线追赶目标。"""

    changed = Signal(float)   # 当前应画到的位置（每帧）
    settled = Signal(float)   # 追上了目标

    def __init__(self, parent=None, lo=0.0, hi=100.0, min_ms=200, max_ms=620):
        super().__init__(parent)
        self._lo = float(lo)
        self._hi = float(hi)
        self._min_ms = int(min_ms)
        self._max_ms = max(self._min_ms, int(max_ms))
        self._value = self._lo
        self._target = self._lo
        # 发射闸门。QVariantAnimation 在**停止状态下**改 setEndValue 也会
        # 触发一次 valueChanged（抛出终值），如果直接透传，填充条会先闪到
        # 目标位置再弹回起点重走一遍。只有动画真的在跑（或刚跑完）才放行。
        self._live = False
        self._anim = QVariantAnimation(self)
        self._anim.valueChanged.connect(self._on_value)
        self._anim.finished.connect(self._on_finished)

    # -- 查询 ---------------------------------------------------------- #
    def value(self):
        """当前已画到的位置。"""
        return self._value

    def target(self):
        return self._target

    def is_running(self):
        return self._anim.state() == QAbstractAnimation.State.Running

    def stop(self):
        """停住补间，保留当前画到的位置（中断时用）。"""
        self._live = False
        self._anim.stop()
        self._target = self._value

    # -- 驱动 ---------------------------------------------------------- #
    def reset(self, value=None):
        """清空状态并直接落到某个位置（新一次分析开始时用）。"""
        self._live = False
        self._anim.stop()
        self._value = self._clamp(self._lo if value is None else value)
        self._target = self._value
        self.changed.emit(self._value)

    def set_target(self, value, duration=None, force=False):
        """收到一次真实进度。返回是否真的改变了目标。"""
        value = self._clamp(value)
        if not force and value <= self._target + 1e-6:
            return False
        self._target = value
        span = abs(value - self._value)
        if span < 0.05:
            self._live = False
            self._anim.stop()
            self._value = value
            self.changed.emit(self._value)
            self.settled.emit(self._value)
            return True
        dur = self._duration(span) if duration is None else int(duration)
        # 先关闸再停：停下来的这一刻 _value 就是当前画到的位置，
        # 新动画从它出发，于是「正在挪时来了新进度」是接着挪而不是重来。
        self._live = False
        self._anim.stop()
        self._anim.setStartValue(float(self._value))
        self._anim.setEndValue(float(value))
        self._anim.setDuration(max(1, dur))
        # 长距离用 soft 曲线：OutQuint 在 600ms 上前 300ms 就走完 97%，
        # 后半段看着像卡住；短距离用 OutQuint，起手就有反应。
        self._anim.setEasingCurve(T.ease_out_soft() if dur >= 420 else T.ease_out())
        self._live = True
        self._anim.start()
        return True

    # -- 内部 ---------------------------------------------------------- #
    def _clamp(self, v):
        try:
            v = float(v)
        except Exception:
            return self._value
        return max(self._lo, min(self._hi, v))

    def _duration(self, span):
        # 35 个百分点以上就给满时长；再长的距离也不会更慢，
        # 否则从 1% 跳到 88% 要等一秒钟，反而像卡住。
        ratio = min(1.0, span / 35.0)
        return int(round(self._min_ms + (self._max_ms - self._min_ms) * ratio))

    def _on_value(self, v):
        if not self._live:
            return
        self._value = float(v)
        self.changed.emit(self._value)

    def _on_finished(self):
        if not self._live:
            return
        self._live = False
        self._value = self._target
        self.changed.emit(self._value)
        self.settled.emit(self._value)
