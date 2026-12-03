# -*- coding: utf-8 -*-
"""自绘 tkinter 控件：圆角按钮、卡片、下拉、标签、进度条、图表等。"""
from __future__ import annotations

import math
import tkinter as tk
from tkinter import ttk
from tkinter import font as tkfont

from .theme import _level_key, _mix, _round_rect

class FlatButton(tk.Canvas):
    """圆角扁平按钮，带悬停 / 按下 / 禁用 / 焦点状态。"""

    def __init__(self, master, text, command, theme, kind="ghost",
                 bg=None, font=None, pad_x=18, pad_y=9, min_width=0,
                 radius=10):
        self.theme = theme
        self.kind = kind
        self.command = command
        self.enabled = True
        self.radius = radius
        ff = font or (theme["font"], 10)
        fobj = tkfont.Font(font=ff)
        w = max(min_width, fobj.measure(text) + 2 * pad_x)
        h = fobj.metrics("linespace") + 2 * pad_y
        self._bg = bg or theme["bg"]
        tk.Canvas.__init__(self, master, width=w, height=h, bd=0,
                           highlightthickness=0, bg=self._bg, takefocus=1)
        self._cw, self._ch = w, h
        self._state = "normal"
        self._focused = False
        self._shape = _round_rect(self, 0.5, 0.5, w - 0.5, h - 0.5, radius,
                                  fill=self._fill(), outline=self._outline(),
                                  width=1)
        self._text = self.create_text(w / 2.0, h / 2.0 + 0.5, text=text,
                                      fill=self._fg(), font=ff)
        self.bind("<Enter>", lambda e: self._hover(True))
        self.bind("<Leave>", lambda e: self._hover(False))
        self.bind("<Button-1>", lambda e: self._press())
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<FocusIn>", lambda e: self._focus(True))
        self.bind("<FocusOut>", lambda e: self._focus(False))
        self.bind("<Return>", lambda e: self.command() if self.enabled and self.command else None)
        self.bind("<space>", lambda e: self.command() if self.enabled and self.command else None)

    # ---- 配色 ----
    def _fill(self):
        t = self.theme
        if not self.enabled:
            return t["surface_alt"]
        if self.kind == "primary":
            return {"hover": t["accent_hover"], "press": t["accent_press"]} \
                .get(self._state, t["accent"])
        if self.kind == "quiet":
            return {"hover": t["accent_soft"], "press": t["track"]} \
                .get(self._state, t["surface"])
        return {"hover": t["accent_soft"], "press": t["track"]} \
            .get(self._state, t["surface"])

    def _outline(self):
        t = self.theme
        if not self.enabled:
            return t["border"]
        if self.kind == "primary":
            return self._fill()
        if self.kind == "quiet":
            return t["accent"] if self._focused else t["surface"]
        if self._focused:
            return t["accent"]
        return t["accent_border"] if self._state == "hover" else t["border"]

    def _fg(self):
        t = self.theme
        if not self.enabled:
            return t["faint"]
        if self.kind == "primary":
            return t["on_accent"]
        if self.kind == "quiet":
            return t["accent_text"] if self._state == "hover" else t["accent"]
        return t["body"]

    def _repaint(self):
        self.itemconfigure(self._shape, fill=self._fill(),
                           outline=self._outline())
        self.itemconfigure(self._text, fill=self._fg())

    # ---- 事件 ----
    def _hover(self, flag):
        if not self.enabled:
            return
        self._state = "hover" if flag else "normal"
        self.configure(cursor="hand2" if flag else "")
        self._repaint()

    def _focus(self, flag):
        self._focused = bool(flag)
        self._repaint()

    def _press(self):
        if not self.enabled:
            return
        self.focus_set()
        self._state = "press"
        self._repaint()

    def _release(self, _ev):
        if not self.enabled:
            return
        self._state = "hover"
        self._repaint()
        if self.command:
            self.command()

    def set_enabled(self, flag):
        self.enabled = bool(flag)
        self._state = "normal"
        self.configure(cursor="hand2" if flag else "arrow")
        self._repaint()

    def set_text(self, text):
        self.itemconfigure(self._text, text=text)

class Card(tk.Canvas):
    """圆角卡片容器，内容放进 self.body。"""

    def __init__(self, master, theme, radius=16, padding=22, bg=None,
                 width=200, height=200):
        self.theme = theme
        self.radius = radius
        self.padding = padding
        tk.Canvas.__init__(self, master, bd=0, highlightthickness=0,
                           bg=bg or theme["bg"], width=width, height=height)
        self.body = tk.Frame(self, bg=theme["surface"])
        self._win = self.create_window(padding, padding, window=self.body,
                                       anchor="nw")
        self._shape = None
        self.bind("<Configure>", self._on_configure)

    def _on_configure(self, ev):
        if self._shape:
            self.delete(self._shape)
        self._shape = _round_rect(self, 0.5, 0.5, ev.width - 0.5,
                                  ev.height - 0.5, self.radius,
                                  fill=self.theme["surface"],
                                  outline=self.theme["border"], width=1)
        self.tag_lower(self._shape)
        self.itemconfigure(self._win,
                           width=max(1, ev.width - 2 * self.padding),
                           height=max(1, ev.height - 2 * self.padding))

class RoundBox(tk.Canvas):
    """圆角输入容器，内容放进 self.body。"""

    def __init__(self, master, theme, radius=10, height=38, fill=None,
                 outline=None, bg=None, pad_x=14, width=0):
        self.theme = theme
        self.radius = radius
        self._fill = fill or theme["surface_alt"]
        self._outline = theme["border"] if outline is None else outline
        extra = {} if not width else {"width": width}
        tk.Canvas.__init__(self, master, height=height, bd=0,
                           highlightthickness=0,
                           bg=bg or theme["surface"], **extra)
        self.body = tk.Frame(self, bg=self._fill)
        self._pad_x = pad_x
        self._win = self.create_window(pad_x, height / 2.0,
                                       window=self.body, anchor="w")
        self._shape = None
        self._ch = height
        self.bind("<Configure>", self._on_configure)

    def _on_configure(self, ev):
        if self._shape:
            self.delete(self._shape)
        self._shape = _round_rect(self, 0.5, 0.5, ev.width - 0.5,
                                  ev.height - 0.5, self.radius,
                                  fill=self._fill, outline=self._outline,
                                  width=1)
        self.tag_lower(self._shape)
        self.itemconfigure(self._win, width=max(1, ev.width - 2 * self._pad_x))

class SelectBox(tk.Canvas):
    """圆角下拉选择器（自绘，外观完全可控）。"""

    def __init__(self, master, theme, values, variable, width, height,
                 font, bg=None, on_change=None):
        self.theme = theme
        self.values = list(values)
        self.variable = variable
        self.on_change = on_change
        self._font = font
        self._hover = False
        tk.Canvas.__init__(self, master, width=width, height=height, bd=0,
                           highlightthickness=0, bg=bg or theme["surface"])
        self._cw, self._ch = width, height
        self._shape = _round_rect(self, 0.5, 0.5, width - 0.5, height - 0.5,
                                  9, fill=theme["surface_alt"],
                                  outline=theme["border"], width=1)
        self._label = self.create_text(13, height / 2.0,
                                       text=variable.get(), anchor="w",
                                       font=font, fill=theme["body"])
        cx = width - 16
        cy = height / 2.0
        self._chev = self.create_line(cx - 4, cy - 2, cx, cy + 2, cx + 4, cy - 2,
                                      fill=theme["dim"], width=2,
                                      capstyle="round", joinstyle="round")
        self.bind("<Button-1>", self._popup)
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.variable.trace_add("write", lambda *a: self.refresh())

    def _set_hover(self, flag):
        self._hover = flag
        self.configure(cursor="hand2" if flag else "")
        self.itemconfigure(self._shape,
                           fill=self.theme["accent_soft"] if flag
                           else self.theme["surface_alt"],
                           outline=self.theme["accent_border"] if flag
                           else self.theme["border"])

    def refresh(self):
        val = self.variable.get()
        self.itemconfigure(self._label, text=val)
        try:
            if tkfont.Font(font=self._font).measure(val) > self._cw - 40:
                self.itemconfigure(self._label, text=val[:6] + "…")
        except Exception:
            pass

    def _popup(self, ev):
        m = tk.Menu(self, tearoff=0, font=self.theme.get("menu_font"))
        for v in self.values:
            m.add_command(label=v, command=lambda v=v: self._pick(v))
        try:
            m.tk_popup(ev.x_root, ev.y_root + 6)
        finally:
            m.grab_release()

    def _pick(self, value):
        self.variable.set(value)
        self.refresh()
        if self.on_change:
            self.on_change(value)

class SegmentToggle(tk.Canvas):
    """分段式切换（浅色 / 深色主题）。"""

    def __init__(self, master, theme, values, command, width=154, height=32,
                 bg=None, font=None):
        self.theme = theme
        self.values = list(values)
        self.command = command
        self.index = 0
        tk.Canvas.__init__(self, master, width=width, height=height, bd=0,
                           highlightthickness=0, bg=bg or theme["surface"])
        self._cw, self._ch = width, height
        self.bind("<Configure>", lambda e: self.redraw())
        self.bind("<Button-1>", self._click)
        self.bind("<Enter>", lambda e: self.configure(cursor="hand2"))
        self.bind("<Leave>", lambda e: self.configure(cursor=""))
        self._font = font
        self.redraw()

    def set_index(self, i):
        self.index = i
        self.redraw()

    def _seg_w(self):
        return (self._cw - 6) / float(len(self.values))

    def redraw(self):
        t = self.theme
        w = self._cw
        h = self._ch
        self.delete("all")
        _round_rect(self, 0, 0, w, h, 10, fill=t["segment"], outline="")
        sw = self._seg_w()
        _round_rect(self, 3 + self.index * sw, 3,
                    3 + (self.index + 1) * sw, h - 3, 8,
                    fill=t["segment_on"],
                    outline=t["border"] if not t["dark"] else t["border"],
                    width=1)
        for i, v in enumerate(self.values):
            self.create_text(3 + sw * (i + 0.5), h / 2.0 + 0.5, text=v,
                             font=self._font,
                             fill=t["text"] if i == self.index else t["dim"])

    def _click(self, ev):
        i = int(ev.x / self._seg_w())
        i = max(0, min(len(self.values) - 1, i))
        if i != self.index:
            self.index = i
            self.redraw()
            self.command(self.values[i])

class TabButton(tk.Canvas):
    """下划线式标签按钮。"""

    def __init__(self, master, text, command, theme, font=None, bg=None,
                 height=42):
        self.theme = theme
        self.command = command
        self.active = False
        self.hover = False
        ff = font or (theme["font"], 10)
        fobj = tkfont.Font(font=ff)
        w = fobj.measure(text)
        tk.Canvas.__init__(self, master, width=w, height=height, bd=0,
                           highlightthickness=0, bg=bg or theme["surface"])
        self._cw, self._ch = w, height
        self._bar_w = 0.0          # 下划线当前宽度（用于切换动画）
        self._bar = self.create_rectangle(w * 0.5, height - 2, w * 0.5, height,
                                          fill=theme["surface"], outline="")
        self._text = self.create_text(w / 2.0, height / 2.0 - 2, text=text,
                                      font=ff, fill=theme["dim"])
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<Button-1>", lambda e: self.command())

    def _set_hover(self, flag):
        self.hover = flag
        self.configure(cursor="hand2" if flag else "")
        self._repaint()

    def set_active(self, flag):
        """切换激活态：下划线从中心向外生长 / 收回（220ms 缓动）。"""
        flag = bool(flag)
        if flag == self.active:
            return
        self.active = flag
        from . import anim
        start = self._bar_w
        target = float(self._cw) if flag else 0.0

        def frame(v, done):
            self._bar_w = target if done else start + (target - start) * v
            self._repaint()

        anim.Tween(self, 220, frame, easing="out",
                   key=("tabbar", id(self))).start()

    def _repaint(self):
        t = self.theme
        w = self._cw
        half = max(0.0, self._bar_w) / 2.0
        try:
            self.coords(self._bar, w / 2.0 - half, self._ch - 2,
                        w / 2.0 + half, self._ch)
        except tk.TclError:
            pass
        if self.active:
            bar = t["accent"]
        elif self.hover:
            bar = t["dot"]
        else:
            bar = t["surface"]
        self.itemconfigure(self._bar, fill=bar)
        self.itemconfigure(self._text,  # noqa: E128
                           fill=t["text"] if (self.active or self.hover)
                           else t["dim"])

class ScoreBar(tk.Canvas):
    """圆角进度条（带从 0 生长到目标值的动画）。"""

    def __init__(self, master, theme, height=8, bg=None):
        self.theme = theme
        self.h = height
        self.ratio = 0.0
        self._target = 0.0
        self._animating = False
        self.color = theme["dim"]
        tk.Canvas.__init__(self, master, height=height, bd=0,
                           highlightthickness=0, bg=bg or theme["surface"])
        self.bind("<Configure>", lambda e: self.redraw())

    def set(self, ratio, color, animate=True):
        self.color = color
        self._target = max(0.0, min(1.0, ratio))
        if not animate:
            self.ratio = self._target
            self._animating = False
            self.redraw()
            return
        if not self._animating:
            self._animating = True
            self._animate_step()

    def _animate_step(self):
        try:
            target = self._target
            cur = self.ratio
            if abs(target - cur) < 0.01:
                self.ratio = target
                self.redraw()
                self._animating = False
                return
            self.ratio = cur + (target - cur) * 0.25
            self.redraw()
            self.after(16, self._animate_step)
        except Exception:
            self._animating = False

    def redraw(self):
        self.delete("all")
        w = self.winfo_width()
        h = self.h
        if w <= 2:
            return
        r = h / 2.0
        _round_rect(self, 0, 0, w, h, r, fill=self.theme["track"], outline="")
        if self.ratio > 0.005:
            fw = max(h, w * self.ratio)
            _round_rect(self, 0, 0, fw, h, r, fill=self.color, outline="")

class ScrollArea(tk.Frame):
    """带滚动条的容器，内容放进 self.inner。"""

    def __init__(self, master, theme, pad_x=0):
        self.theme = theme
        tk.Frame.__init__(self, master, bg=theme["surface"])
        self.canvas = tk.Canvas(self, bg=theme["surface"], bd=0,
                                highlightthickness=0, takefocus=0)
        self.vs = ttk.Scrollbar(self, orient="vertical",
                                style="Thin.Vertical.TScrollbar",
                                command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.vs.set)
        self.vs.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=theme["surface"])
        self._pad = pad_x
        self._win = self.canvas.create_window((pad_x, 0), window=self.inner,
                                              anchor="nw")
        self.inner.bind("<Configure>", self._sync)
        self.canvas.bind("<Configure>", self._resize)
        self.bind_wheel(self.canvas)
        self.bind_wheel(self.inner)

    def _sync(self, _ev=None):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _resize(self, ev):
        self.canvas.itemconfigure(self._win,
                                  width=max(1, ev.width - 2 * self._pad))
        self._sync()

    def wheel(self, event):
        self.canvas.yview_scroll(int(-1 * (event.delta / 120.0)), "units")

    def bind_wheel(self, widget):
        widget.bind("<MouseWheel>", self.wheel, add="+")
        for ch in widget.winfo_children():
            self.bind_wheel(ch)

    def bind_wheel_all(self):
        """内容重建后重新绑定滚轮（子控件会吞掉事件）。"""
        try:
            self.bind_wheel(self.canvas)
            self.bind_wheel(self.inner)
        except tk.TclError:
            pass

    def clear(self):
        for ch in self.inner.winfo_children():
            ch.destroy()
        self.canvas.yview_moveto(0.0)

    def scroll_top(self):
        """等布局稳定后再回到顶部（面板重排后滚动位置会漂移）。"""
        def go():
            try:
                self.canvas.yview_moveto(0.0)
            except tk.TclError:
                pass
        self.after_idle(go)
        self.after(120, go)

class ThinSlider(tk.Canvas):
    """细长圆角滑块（自绘，风格与界面其余控件一致）。"""

    def __init__(self, master, theme, lo, hi, value, width, command=None,
                 on_release=None, bg=None, height=26):
        self.theme = theme
        self.lo, self.hi = lo, hi
        self.value = max(lo, min(hi, value))
        self.command = command
        self.on_release = on_release
        self._hover = False
        self._drag = False
        tk.Canvas.__init__(self, master, width=width, height=height, bd=0,
                           highlightthickness=0,
                           bg=bg or theme["surface"])
        self._cw, self._ch = width, height
        self.bind("<Configure>", lambda e: self._redraw())
        self.bind("<Button-1>", self._click)
        self.bind("<B1-Motion>", self._click)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self._redraw()

    def set_value(self, v):
        self.value = max(self.lo, min(self.hi, int(v)))
        self._redraw()

    def _redraw(self):
        t = self.theme
        self.delete("all")
        x0, x1 = 9, self._cw - 9
        if x1 <= x0:
            return
        cy = self._ch / 2.0
        th = 6
        _round_rect(self, x0, cy - th / 2.0, x1, cy + th / 2.0, th / 2.0,
                    fill=t["track"], outline="")
        ratio = (self.value - self.lo) / float(max(1, self.hi - self.lo))
        kx = x0 + (x1 - x0) * max(0.0, min(1.0, ratio))
        if kx > x0 + 1:
            _round_rect(self, x0, cy - th / 2.0, kx, cy + th / 2.0,
                        th / 2.0, fill=t["accent"], outline="")
        r = 8 if (self._hover or self._drag) else 7
        self.create_oval(kx - r, cy - r, kx + r, cy + r, fill=t["surface"],
                         outline=t["accent_hover"] if (self._hover or self._drag)
                         else t["accent"], width=2)

    def _set_hover(self, flag):
        self._hover = flag
        self.configure(cursor="hand2" if flag else "")
        self._redraw()

    def _pos_to_value(self, x):
        x0, x1 = 9, self._cw - 9
        r = max(0.0, min(1.0, (x - x0) / float(max(1, x1 - x0))))
        return int(round(self.lo + (self.hi - self.lo) * r))

    def _click(self, ev):
        self._drag = True
        v = self._pos_to_value(ev.x)
        if v != self.value:
            self.value = v
            self._redraw()
            if self.command:
                self.command(v)

    def _release(self, _ev):
        self._drag = False
        self._redraw()
        if self.on_release:
            self.on_release()

class EmotionChart(tk.Canvas):
    """
    情感折线图：上方是情感曲线（零线以上暖色 = 积极，以下冷色 = 消极），
    下方是阴阳句密度条。鼠标悬停可看任意区间的数值。
    """

    MAXPTS = 420          # 绘制时最多取多少个采样点
    PAD_L, PAD_R, PAD_T = 54, 18, 16
    XLAB_H, YIN_H, PAD_B = 18, 18, 10

    def __init__(self, master, theme, fonts, px, bg=None, height=300):
        self.theme = theme
        self.fonts = fonts
        self.px = px
        self.points = []
        self._geom = None
        self._samp = []
        self._hover_items = []
        self.hint = ""
        self.xlabel_kind = "sent"        # "sent"=按句 / "seg"=按段（在线情感弧线）
        self._reveal = 1.0                # 曲线绘制动画进度（1.0=完整）
        tk.Canvas.__init__(self, master, bd=0, highlightthickness=0,
                           bg=bg or theme["surface"], height=height)
        self.bind("<Configure>", lambda e: self.draw())
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", lambda e: self._clear_hover())

    def set_data(self, points, hint="", xlabel_kind="sent", animate=False):
        self.points = points or []
        self.hint = hint
        self.xlabel_kind = xlabel_kind
        self._clear_hover()
        if animate and len(self.points) >= 2 and self.winfo_width() > 80:
            self._reveal = 0.0
            self.draw()
            self._anim_reveal()
        else:
            self._reveal = 1.0
            self.draw()

    def _anim_reveal(self):
        if not self.winfo_exists():
            return
        if self._reveal >= 1.0:
            self._reveal = 1.0
            self.draw()
            return
        self._reveal = min(1.0, self._reveal + 0.10)
        self.draw()
        if self._reveal < 1.0:
            self.after(22, self._anim_reveal)

    # ---------- 采样 ----------
    def _build_samples(self):
        n = len(self.points)
        if n <= self.MAXPTS:
            idx = list(range(n))
        else:
            stride = int(math.ceil(n / float(self.MAXPTS)))
            idx = list(range(0, n, stride))
            if (n - 1) not in idx:
                idx.append(n - 1)
            idx.append(max(range(n), key=lambda i: self.points[i]["value"]))
            idx.append(min(range(n), key=lambda i: self.points[i]["value"]))
            idx = sorted(set(idx))
        self._samp = [(i, self.points[i]) for i in idx]

    # ---------- 绘制 ----------
    def draw(self):
        self.delete("all")
        self._hover_items = []
        t = self.theme
        px = self.px
        W = self.winfo_width()
        H = self.winfo_height()
        if W <= 80 or H <= 90:
            return
        if len(self.points) < 2:
            self.create_text(
                W / 2.0, H / 2.0,
                text=self.hint or "句数太少，画不出曲线 —— 请把窗口大小调小一些",
                fill=t["dim"], font=self.fonts["body"])
            return

        L = px(self.PAD_L)
        R = W - px(self.PAD_R)
        T = px(self.PAD_T)
        bottom = H - px(self.PAD_B)
        yin_b = bottom
        yin_t = bottom - px(self.YIN_H)
        xlab_b = yin_t - px(9)
        plot_b = xlab_b - px(self.XLAB_H) - px(2)
        plot_t = T
        if R - L < 60 or plot_b - plot_t < 50:
            return

        self._build_samples()
        n = len(self.points)
        vals = [p["value"] for p in self.points]
        reveal = max(0.0, min(1.0, getattr(self, "_reveal", 1.0)))
        nd = max(1, int(round(len(self._samp) * reveal)))
        sd = self._samp[:nd]
        vals_s = [p["value"] for i, p in sd]
        vmin, vmax = min(vals), max(vals)
        span = vmax - vmin
        if span < 0.6:                       # 太平的曲线也要给一点起伏感
            mid = (vmax + vmin) / 2.0
            vmin, vmax = mid - 0.3, mid + 0.3
            span = vmax - vmin
        pad = span * 0.12
        vmin -= pad
        vmax += pad
        if vmin > -0.04:
            vmin = -0.04
        if vmax < 0.04:
            vmax = 0.04

        def y_of(v):
            return plot_b - (v - vmin) / float(vmax - vmin) * (plot_b - plot_t)

        def x_of(i):
            return L + (R - L) * (i / float(n - 1))

        y0 = y_of(0.0)
        self._geom = {"L": L, "R": R, "T": plot_t, "B": plot_b, "y0": y0,
                      "vmin": vmin, "vmax": vmax,
                      "yin_t": yin_t, "yin_b": yin_b}

        # ---- 网格与刻度 ----
        for k in range(5):
            vv = vmin + (vmax - vmin) * k / 4.0
            yy = y_of(vv)
            self.create_line(L, yy, R, yy, fill=t["hairline"])
            self.create_text(L - px(8), yy, text="%+.2f" % vv, anchor="e",
                             fill=t["dim2"], font=self.fonts["small"])
        self.create_line(L, y0, R, y0, fill=t["border"], dash=(3, 3))
        self.create_line(L, plot_t, L, plot_b, fill=t["hairline"])

        pos_c = t["warm"] if "warm" in t else t["bad"]
        neg_c = t["cool"] if "cool" in t else t["mid"]
        pos_fill = _mix(t["surface"], pos_c, 0.30 if t["dark"] else 0.13)
        neg_fill = _mix(t["surface"], neg_c, 0.30 if t["dark"] else 0.13)

        pts_xy = [(x_of(i), y_of(p["value"])) for i, p in sd]

        # ---- 曲线下方填色（按正负分段）----
        runs = []
        cur = [pts_xy[0]]
        cur_up = pts_xy[0][1] <= y0
        for k in range(1, len(pts_xy)):
            up = pts_xy[k][1] <= y0
            cur.append(pts_xy[k])
            if up != cur_up:
                runs.append((cur_up, cur))
                cur = [pts_xy[k]]
                cur_up = up
        runs.append((cur_up, cur))
        for up, run in runs:
            if len(run) < 2:
                continue
            poly = list(run) + [(run[-1][0], y0), (run[0][0], y0)]
            self.create_polygon(poly, fill=pos_fill if up else neg_fill,
                                outline="")

        # ---- 曲线本体（逐段按正负上色）----
        for k in range(len(pts_xy) - 1):
            mid_v = (sd[k][1]["value"] +
                     sd[k + 1][1]["value"]) / 2.0
            self.create_line(pts_xy[k][0], pts_xy[k][1],
                             pts_xy[k + 1][0], pts_xy[k + 1][1],
                             fill=pos_c if mid_v >= 0 else neg_c,
                             width=px(2), capstyle="round")

        # ---- 最高 / 最低点 ----
        imax = max(range(nd), key=lambda i: vals_s[i])
        imin = min(range(nd), key=lambda i: vals_s[i])
        for idx, tag in ((imax, "最高"), (imin, "最低")):
            x = x_of(idx)
            y = y_of(vals[idx])
            c = pos_c if vals[idx] >= 0 else neg_c
            self.create_oval(x - px(3.5), y - px(3.5), x + px(3.5),
                             y + px(3.5), fill=t["surface"], outline=c,
                             width=px(2))
            text = "%s %+.2f" % (tag, vals[idx])
            tw = tkfont.Font(font=self.fonts["small_b"]).measure(text)
            ty = y - px(15)
            if ty < plot_t + px(10):
                ty = y + px(16)
            bx = min(max(x, L + tw / 2.0 + px(4)), R - tw / 2.0 - px(4))
            # 底衬：曲线穿过标签时仍然读得清
            self.create_rectangle(bx - tw / 2.0 - px(5), ty - px(8),
                                  bx + tw / 2.0 + px(5), ty + px(8),
                                  fill=t["surface"], outline="")
            self.create_text(bx, ty, text=text, fill=t["body"],
                             font=self.fonts["small_b"])

        # ---- 横轴刻度 ----
        for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
            idx = int(round(frac * (n - 1)))
            x = x_of(idx)
            anchor = "w" if frac == 0.0 else ("e" if frac == 1.0 else "center")
            self.create_text(x, xlab_b - px(2),
                             text=("第%d段" if self.xlabel_kind == "seg"
                                   else "第%d句") % self.points[idx]["start"],
                             anchor=anchor, fill=t["dim2"],
                             font=self.fonts["small"])

        # ---- 阴阳句密度条 ----
        max_yin = max(1, max(p["yin"] for p in self.points))
        yp = [(x_of(i), yin_b - (p["yin"] / float(max_yin)) * (yin_b - yin_t - px(2)))
              for i, p in self._samp]
        if len(yp) >= 2:
            warn_fill = _mix(t["surface"], t["warn"], 0.26 if t["dark"] else 0.18)
            warn_line = t["warn"] if not t["dark"] else _mix(t["warn"], t["surface"], 0.35)
            self.create_polygon(list(yp) + [(yp[-1][0], yin_b), (yp[0][0], yin_b)],
                                fill=warn_fill, outline="")
            for k in range(len(yp) - 1):
                self.create_line(yp[k][0], yp[k][1], yp[k + 1][0], yp[k + 1][1],
                                 fill=warn_line, width=px(1.4))
        self.create_line(L, yin_b, R, yin_b, fill=t["hairline"])
        self.create_text(L - px(8), (yin_t + yin_b) / 2.0, text="阴阳",
                         anchor="e", fill=t["dim2"], font=self.fonts["small"])

    # ---------- 悬停 ----------
    def _clear_hover(self):
        for item in self._hover_items:
            try:
                self.delete(item)
            except tk.TclError:
                pass
        self._hover_items = []

    def _on_motion(self, ev):
        if not self.points or not self._geom or not self._samp:
            return
        g = self._geom
        if not (g["L"] - 6 <= ev.x <= g["R"] + 6):
            self._clear_hover()
            return
        self._clear_hover()
        t = self.theme
        px = self.px
        x = min(max(ev.x, g["L"]), g["R"])
        best = min(range(len(self._samp)),
                   key=lambda k: abs(self._geom_map(k) - x))
        idx, pt = self._samp[best]
        px_pos = self._geom_map(best)
        y = self._y_of_value(pt["value"])

        self._hover_items.append(
            self.create_line(px_pos, g["T"], px_pos, g["B"],
                             fill=t["accent"], dash=(2, 3)))
        self._hover_items.append(
            self.create_oval(px_pos - px(4), y - px(4), px_pos + px(4),
                             y + px(4), fill=t["surface"],
                             outline=t["accent"], width=px(2)))

        if self.xlabel_kind == "seg":
            l1 = "第 %d 段" % pt["start"]
        else:
            l1 = "第 %d – %d 句" % (pt["start"], pt["end"])
        l2 = "情感 %+.2f · 阴阳 %d 句" % (pt["value"], pt["yin"])
        f1 = self.fonts["small_b"]
        f2 = self.fonts["small"]
        w1 = tkfont.Font(font=f1).measure(l1)
        w2 = tkfont.Font(font=f2).measure(l2)
        bw = max(w1, w2) + px(22)
        bh = px(46)
        bx = px_pos + px(12)
        if bx + bw > g["R"]:
            bx = px_pos - px(12) - bw
        bx = max(g["L"], bx)
        by = g["T"] + px(6)
        self._hover_items.append(
            _round_rect(self, bx, by, bx + bw, by + bh, px(8),
                        fill=t["surface"], outline=t["accent_border"], width=1))
        self._hover_items.append(
            self.create_text(bx + px(11), by + px(14), text=l1, anchor="w",
                             fill=t["text"], font=f1))
        self._hover_items.append(
            self.create_text(bx + px(11), by + px(31), text=l2, anchor="w",
                             fill=t["dim"], font=f2))

    def _geom_map(self, k):
        """采样点 k 对应的横坐标。"""
        g = self._geom
        n = len(self.points)
        i = self._samp[k][0]
        return g["L"] + (g["R"] - g["L"]) * (i / float(n - 1))

    def _y_of_value(self, v):
        g = self._geom
        return g["B"] - (v - g["vmin"]) / float(g["vmax"] - g["vmin"]) \
            * (g["B"] - g["T"])


class AngleRadar(tk.Canvas):
    """八角度雷达图：带生长动画 + 悬停高亮。

    与评分卡的雷达不同，这张图是「角度地图」页的主角：
    轴多（8 个）、有网格、有数值环、悬停能读出角度名与分数。
    """

    def __init__(self, master, theme, fonts, px, bg=None, height=300):
        self.theme = theme
        self.fonts = fonts
        self.px = px
        self.axes = []            # [(short, value01, full_name)]
        self._grow = 1.0          # 生长动画进度
        self._hover = -1
        self._labels = []         # 标签 (item_id, idx)
        tk.Canvas.__init__(self, master, bd=0, highlightthickness=0,
                           bg=bg or theme["surface"], height=height)
        self.bind("<Configure>", lambda e: self.draw())
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", self._on_leave)

    # -- 数据 --
    def set_data(self, axes, animate=True):
        """axes: [(short, value 0~1, full_name), ...]"""
        self.axes = list(axes or [])
        self._hover = -1
        if animate and self.axes:
            from . import anim
            self._grow = 0.0
            self.draw()
            anim.Tween(self, 520, lambda p, d: self._grow_to(p, d),
                       easing="back", key=("radar", id(self))).start()
        else:
            self._grow = 1.0
            self.draw()

    def _grow_to(self, p, done):
        self._grow = p
        self.draw()
        if done:
            self._grow = 1.0
            self.draw()

    # -- 几何 --
    def _geom(self):
        w = self.winfo_width()
        h = self.winfo_height()
        n = len(self.axes)
        if n < 3 or w <= 40 or h <= 40:
            return None
        cx, cy = w / 2.0, h / 2.0
        # 轴标签画在环外（名称 + 分数两行），留白小了底部会被裁掉
        R = min(w, h) / 2.0 - self.px(52)
        if R < self.px(24):
            return None
        return w, h, cx, cy, R, n

    def _pt(self, i, k, g):
        import math
        w, h, cx, cy, R, n = g
        a = -math.pi / 2.0 + 2.0 * math.pi * i / n
        return cx + R * k * math.cos(a), cy + R * k * math.sin(a)

    # -- 绘制 --
    def draw(self):
        t = self.theme
        px = self.px
        c = self
        c.delete("all")
        g = self._geom()
        if g is None:
            c.create_text(c.winfo_width() / 2.0, c.winfo_height() / 2.0,
                          text="样本不足，暂不绘制角度图",
                          fill=t["dim2"], font=self.fonts["body"])
            self._labels = []
            return
        w, h, cx, cy, R, n = g

        # 1) 同心网格（4 层）
        for k in (0.25, 0.5, 0.75, 1.0):
            coords = []
            for i in range(n):
                x, y = self._pt(i, k, g)
                coords.extend([x, y])
            c.create_polygon(coords, outline=t["hairline"], fill="", width=1)
        # 2) 轴线
        for i in range(n):
            x, y = self._pt(i, 1.0, g)
            c.create_line(cx, cy, x, y, fill=t["hairline"])

        # 3) 数据多边形（按生长进度缩放）
        prog = max(0.0, min(1.0, self._grow))
        coords = []
        pts = []
        for i, (short, v, full) in enumerate(self.axes):
            vv = max(0.045, min(1.0, float(v or 0.0))) * prog
            x, y = self._pt(i, vv, g)
            coords.extend([x, y])
            pts.append((x, y, i, vv))
        if len(coords) >= 6:
            fill = _mix(t["surface"], t["accent"],
                              0.30 if t["dark"] else 0.13)
            c.create_polygon(coords, outline=t["accent"], fill=fill, width=2)
        for x, y, i, vv in pts:
            hot = (i == self._hover)
            r = px(4.6) if hot else px(3.4)
            col = t["accent_hover"] if hot else t["accent"]
            c.create_oval(x - r, y - r, x + r, y + r,
                          fill=t["surface"], outline=col,
                          width=2 if hot else 1.6)

        # 4) 轴标签（外侧）
        self._labels = []
        lr = R + px(24)
        import math as _m
        for i, (short, v, full) in enumerate(self.axes):
            a = -_m.pi / 2.0 + 2.0 * _m.pi * i / n
            lx = cx + lr * _m.cos(a)
            ly = cy + lr * _m.sin(a)
            lvl = _level_key(float(v or 0.0))
            col = t[{"ok": "ok", "mid": "mid", "warn": "warn",
                     "bad": "bad"}[lvl]]
            if i == self._hover:
                col = t["text"]
            tid = c.create_text(lx, ly - px(6), text=short, fill=col,
                                font=self.fonts["small_b"] if i == self._hover
                                else self.fonts["small"], anchor="center")
            c.create_text(lx, ly + px(8),
                          text="%.0f" % (float(v or 0.0) * 100),
                          fill=t["dim"], font=self.fonts["small"],
                          anchor="center")
            self._labels.append((tid, i))

        # 5) 中心摘要
        if self._hover >= 0:
            short, v, full = self.axes[self._hover]
            c.create_text(cx, cy - px(8), text=full, fill=t["text"],
                          font=self.fonts["small_b"], anchor="center")
            c.create_text(cx, cy + px(8), text="%.1f" % (float(v or 0) * 100),
                          fill=t["accent"], font=self.fonts["small"],
                          anchor="center")

    # -- 悬停 --
    def _on_motion(self, ev):
        g = self._geom()
        if g is None:
            return
        w, h, cx, cy, R, n = g
        import math as _m
        dx = ev.x - cx
        dy = ev.y - cy
        if dx * dx + dy * dy > (R + self.px(40)) ** 2:
            if self._hover != -1:
                self._hover = -1
                self.draw()
            return
        ang = _m.atan2(dy, dx) + _m.pi / 2.0
        if ang < 0:
            ang += 2.0 * _m.pi
        idx = int(round(ang / (2.0 * _m.pi / n))) % n
        if idx != self._hover:
            self._hover = idx
            self.draw()

    def _on_leave(self, ev):
        if self._hover != -1:
            self._hover = -1
            self.draw()


class StackedBar(tk.Canvas):
    """权重分布条：把 8 个角度的权重画成一条彩带（带生长动画）。

    items: [(label, ratio 0~1, color), ...]
    """

    def __init__(self, master, theme, px, height=10, bg=None, labels=False):
        self.theme = theme
        self.px = px
        self.h = height
        self.items = []
        self.labels = labels      # True 时在色带下方画每段的名称
        self._grow = 1.0
        self._hover = -1
        self._segs = []
        tk.Canvas.__init__(self, master, height=height, bd=0,
                           highlightthickness=0, bg=bg or theme["surface"])
        self.bind("<Configure>", lambda e: self.draw())
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", lambda e: self._set_hover(-1))

    def set_data(self, items, animate=True):
        self.items = list(items or [])
        self._hover = -1
        if animate and self.items:
            from . import anim
            self._grow = 0.0
            self.draw()
            anim.Tween(self, 620,
                       lambda p, d: self._grow_to(p, d), easing="out",
                       key=("stacked", id(self))).start()
        else:
            self._grow = 1.0
            self.draw()

    def _grow_to(self, p, done):
        self._grow = p
        self.draw()

    def draw(self):
        t = self.theme
        c = self
        c.delete("all")
        self._segs = []
        w = c.winfo_width()
        h = self.h
        if w <= 2 or not self.items:
            return
        total = sum(max(0.0, float(v)) for _l, v, _c in self.items) or 1.0
        # 顶部留一条给悬停提示用；开了 labels 时底部再留一条给角度名
        top = self.px(11) if h >= self.px(18) else 0
        bottom = self.px(13) if self.labels else 0
        bh = max(self.px(6), h - top - bottom)
        r = bh / 2.0
        x = 0.0
        prog = max(0.0, min(1.0, self._grow))
        avail = w * prog
        gap = self.px(2)
        for i, (label, value, color) in enumerate(self.items):
            seg = w * (max(0.0, float(value)) / total)
            x2 = min(avail, x + seg)
            if x2 - x > 0.6:
                # 段间留一条细缝，让 8 段权重各自成块、不糊成一条
                left = x if i == 0 else x + gap / 2.0
                right = x2 if i == len(self.items) - 1 else x2 - gap / 2.0
                if right - left > 0.8:
                    rad = min(r, (right - left) / 2.0)
                    _round_rect(c, left, top, right, top + bh, rad,
                                fill=color, outline="")
                    self._segs.append((x, x2, i))
            x += seg
        # 悬停：画出角度名
        if self._hover >= 0 and prog >= 0.999:
            label, value, color = self.items[self._hover]
            x0, x1, _i = self._segs[self._hover] if self._hover < len(self._segs) \
                else (0, 0, self._hover)
            tx = max(self.px(30), min(w - self.px(30), (x0 + x1) / 2.0))
            c.create_text(tx, top - self.px(2),
                          text="%s %.0f%%" % (label, value * 100),
                          fill=t["text"], font=(t["font"], 8), anchor="s")
        # 每段下方的角度短名，让色带和八个角度对得上号
        if self.labels and prog >= 0.999 and bottom:
            for x0, x1, i in self._segs:
                if x1 - x0 < self.px(34):
                    continue
                label = self.items[i][0]
                c.create_text((x0 + x1) / 2.0, top + bh + self.px(2),
                              text=label, fill=t["faint"],
                              font=(t["font"], 8), anchor="n")

    def _on_motion(self, ev):
        idx = -1
        for x0, x1, i in self._segs:
            if x0 <= ev.x <= x1:
                idx = i
                break
        self._set_hover(idx)

    def _set_hover(self, idx):
        if idx == self._hover:
            return
        self._hover = idx
        self.configure(cursor="hand2" if idx >= 0 else "")
        self.draw()


class ScoreRing(tk.Canvas):
    """环形总分：弧线从 0 扫到目标值，中心数字同步滚动。"""

    def __init__(self, master, theme, fonts, px, size=150, bg=None):
        self.theme = theme
        self.fonts = fonts
        self.px = px
        self.size = size
        self.value = 0.0          # 0~100
        self.color = theme["accent"]
        self.caption = ""
        self.sub = ""
        self._shown = 0.0
        tk.Canvas.__init__(self, master, width=size, height=size, bd=0,
                           highlightthickness=0, bg=bg or theme["surface"])

    def set_value(self, value, color=None, caption="", sub="", animate=True):
        self.color = color or self.theme["accent"]
        self.caption = caption
        self.sub = sub
        target = max(0.0, min(100.0, float(value or 0.0)))
        if not animate:
            self.value = target
            self._shown = target
            self.draw()
            return
        start = self._shown
        self.value = target

        def frame(p, done):
            self._shown = target if done else start + (target - start) * p
            self.draw()

        from . import anim
        anim.Tween(self, 760, frame, easing="out",
                   key=("ring", id(self))).start()

    def draw(self):
        t = self.theme
        c = self
        c.delete("all")
        px = self.px
        w = h = self.size
        pad = px(9)
        x0, y0, x1, y1 = pad, pad, w - pad, h - pad
        width = max(px(8), int(w * 0.075))
        # 底圈
        c.create_oval(x0, y0, x1, y1, outline=t["track"], width=width)
        # 值圈（从 -90° 开始顺时针）
        frac = max(0.0, min(1.0, self._shown / 100.0))
        if frac > 0.001:
            c.create_arc(x0, y0, x1, y1, start=90, extent=-359.99 * frac,
                         style="arc", outline=self.color, width=width)
        # 中心文字
        c.create_text(w / 2.0, h / 2.0 - px(6),
                      text="%.1f" % self._shown, fill=self.color,
                      font=self.fonts["score"], anchor="center")
        c.create_text(w / 2.0, h / 2.0 + px(20), text=self.caption,
                      fill=t["dim"], font=self.fonts["small"], anchor="center")
        if self.sub:
            c.create_text(w / 2.0, h / 2.0 + px(38), text=self.sub,
                          fill=t["faint"], font=self.fonts["small"],
                          anchor="center")


class MetricRow(tk.Frame):
    """指标一行：名称 / 数值 / 迷你得分条 / 得分。

    悬停时整行底色微微抬起（surface_alt → sel），并显示口径提示。
    """

    def __init__(self, master, theme, px, item, stripe=False, on_click=None,
                 sub=None, wrap=None, animate=False):
        self.theme = theme
        self.item = item
        self.on_click = on_click
        bg = theme["surface_alt"] if stripe else theme["surface"]
        tk.Frame.__init__(self, master, bg=bg)
        self._bg = bg
        self._hover = False

        name = item.get("name") or ""
        self.lbl_name = tk.Label(self, text=name, bg=bg, fg=theme["body"],
                                 font=(theme["font"], 9), anchor="w")
        self.lbl_name.grid(row=0, column=0, sticky="w",
                           padx=(px(2), px(12)), pady=px(4))
        self.lbl_val = tk.Label(self, text=item.get("value_text") or "—",
                                bg=bg, fg=theme["text"],
                                font=(theme["font"], 9, "bold"), anchor="w")
        self.lbl_val.grid(row=0, column=1, sticky="w",
                          padx=(0, px(10)), pady=px(4))
        # 得分条固定宽度，靠右与分数挨着；中间留弹性空白，避免长条拉满整行
        holder = tk.Frame(self, bg=bg, width=px(110), height=px(8))
        holder.grid(row=0, column=3, sticky="e", padx=(0, px(10)),
                    pady=px(4))
        holder.grid_propagate(False)
        holder.pack_propagate(False)
        self.bar = ScoreBar(holder, theme, height=px(5), bg=bg)
        self.bar.pack(fill="x", expand=True)
        sc = item.get("score")
        col = theme["dim2"] if sc is None else theme[_level_key(sc)]
        self.lbl_sc = tk.Label(self, text=("—" if sc is None else "%.0f" % (sc * 100)),
                               bg=bg, fg=col, font=(theme["font"], 9, "bold"),
                               width=3, anchor="e")
        self.lbl_sc.grid(row=0, column=4, sticky="e", padx=(0, px(4)),
                         pady=px(4))
        self.grid_columnconfigure(0, minsize=px(160))
        self.grid_columnconfigure(1, minsize=px(110))
        self.grid_columnconfigure(2, weight=1)
        self.grid_columnconfigure(3, minsize=px(110))
        bar_bg = bg
        self.bar.configure(bg=bar_bg)
        self.bar.set(sc if sc is not None else 0.0,
                     col if sc is not None else theme["faint"],
                     animate=animate)

        self.lbl_sub = None
        if sub:
            self.lbl_sub = tk.Label(self, text=sub, bg=bg, fg=theme["dim2"],
                                    font=(theme["font"], 8), anchor="w",
                                    justify="left",
                                    wraplength=wrap or px(560))
            self.lbl_sub.grid(row=1, column=0, columnspan=5, sticky="w",
                              padx=(px(2), px(4)), pady=(0, px(6)))

        for w_ in (self, self.lbl_name, self.lbl_val, self.lbl_sc):
            w_.bind("<Enter>", self._enter)
            w_.bind("<Leave>", self._leave)
            if on_click:
                w_.bind("<Button-1>", lambda e: on_click(item))
        if self.lbl_sub is not None:
            self.lbl_sub.bind("<Enter>", self._enter)
            self.lbl_sub.bind("<Leave>", self._leave)

    def _paint(self, bg):
        self.configure(bg=bg)
        for w_ in (self.lbl_name, self.lbl_val, self.lbl_sc):
            w_.configure(bg=bg)
        if getattr(self, "lbl_sub", None) is not None:
            self.lbl_sub.configure(bg=bg)
        self.bar.configure(bg=bg)
        self.bar.redraw()

    def _enter(self, _ev=None):
        if self._hover:
            return
        self._hover = True
        self._paint(self.theme["sel"] if not self.theme["dark"]
                    else self.theme["surface_alt"])
        self.lbl_name.configure(fg=self.theme["text"])
        self.configure(cursor="hand2" if self.on_click else "")

    def _leave(self, _ev=None):
        if not self._hover:
            return
        self._hover = False
        self._paint(self._bg)
        self.lbl_name.configure(fg=self.theme["body"])

