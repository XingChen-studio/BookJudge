# -*- coding: utf-8 -*-
"""主窗口 BookJudgeApp 与图形界面入口 main_gui()。"""
from __future__ import annotations

import math
import os
import queue
import threading
import tkinter as tk
import traceback
from tkinter import ttk, filedialog, messagebox
from tkinter import font as tkfont

from .. import constants as C
from .. import analyzer, emotion, fileio, glm_client, report
from .. import angles as ANG
from . import anim, theme, widgets

class BookJudgeApp(tk.Tk):
    def __init__(self):
        tk.Tk.__init__(self)
        try:
            self.ui = max(1.0, round(self.winfo_fpixels("1i") / 96.0, 2))
        except Exception:
            self.ui = 1.0
        self.theme_name = "浅色"
        self.theme = dict(theme.THEMES[self.theme_name])
        self.font = theme._pick_font()
        self.mono = theme._pick_mono()
        self.theme["font"] = self.font
        self.theme["menu_font"] = (self.font, 10)

        self.title(C.APP_TITLE)
        self.configure(bg=self.theme["bg"])
        self.geometry("%dx%d" % (self.px(1400), self.px(900)))
        self.minsize(self.px(1120), self.px(760))
        self._set_icon()

        self.result = None
        self.queue = queue.Queue()
        self.worker = None
        self.busy = False
        self.initial_file = BookJudgeApp.initial_file
        self.inited = False
        # 情感曲线参数（切换主题重建界面时保留用户设置）
        self.emo_window = emotion.EMO_WINDOW_DEFAULT
        self.emo_step = emotion.EMO_STEP_DEFAULT
        self.emo_curve = []
        self.emo_tuned = False      # 用户是否手动调过窗口 / 步长

        self._build_fonts()
        self._build_all()
        self.inited = True
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        if BookJudgeApp.initial_file:
            self.path_var.set(BookJudgeApp.initial_file)
            self.after(250, self.start_analysis)

    # ---------------- 小工具 ----------------
    def px(self, v):
        return int(round(v * self.ui))

    def _idle(self, fn, *args):
        """after_idle 的安全版。

        切换主题会 destroy 整棵控件树再重建，此时排队中的 idle 回调
        仍可能指向已经不存在的控件（TclError: bad window path name）。
        这里统一兜住这种「控件已走」的异常，避免切主题时刷一屏报错。
        """
        def run():
            try:
                fn(*args)
            except tk.TclError:
                pass
            except AttributeError:
                pass
        try:
            self.after_idle(run)
        except tk.TclError:
            pass

    def _set_icon(self):
        """程序图标：用 PhotoImage 现画一个，省掉外部资源文件。"""
        try:
            s = 64
            img = tk.PhotoImage(width=s, height=s)
            img.put(self.theme["bg"], to=(0, 0, s, s))
            img.put(self.theme["accent"], to=(4, 4, 60, 60))
            img.put(self.theme["bg"], to=(4, 4, 12, 12))
            img.put(self.theme["bg"], to=(52, 4, 60, 12))
            img.put(self.theme["bg"], to=(4, 52, 12, 60))
            img.put(self.theme["bg"], to=(52, 52, 60, 60))
            img.put("#ffffff", to=(20, 22, 30, 44))
            img.put("#ffffff", to=(34, 22, 44, 44))
            self.iconphoto(True, img)
            self._icon = img
        except Exception:
            pass

    def _build_fonts(self):
        f = self.font
        m = self.mono
        self.f_title = (f, 13, "bold")
        self.f_sub = (f, 9)
        self.f_kicker = (f, 9)
        self.f_score = (f, 40, "bold")
        self.f_grade_big = (f, 26, "bold")
        self.f_max = (f, 10)
        self.f_chip = (f, 10, "bold")
        self.f_verdict = (f, 10)
        self.f_stat_v = (f, 12, "bold")
        self.f_stat_l = (f, 8)
        self.f_dim = (f, 11, "bold")
        self.f_dim_score = (f, 12, "bold")
        self.f_body = (f, 9)
        self.f_bold = (f, 9, "bold")
        self.f_small = (f, 8)
        self.f_small_b = (f, 8, "bold")
        self.f_tab = (f, 10)
        self.f_h1 = (f, 12, "bold")
        self.f_h2 = (f, 11, "bold")
        self.f_para = (f, 10)
        self.f_wonder = (f, 36, "bold")
        self.f_mono = (m, 9)

    def _build_all(self):
        self._build_style()
        self._build_menu()
        self._build_ui()
        self._show_empty_state()

    # ---------------- ttk 样式 ----------------
    def _build_style(self):
        t = self.theme
        st = ttk.Style(self)
        try:
            st.theme_use("clam")
        except tk.TclError:
            pass
        st.configure(".", font=self.f_body, background=t["bg"],
                     foreground=t["text"])
        st.configure("Thin.Vertical.TScrollbar", gripcount=0, relief="flat",
                     borderwidth=0, arrowsize=self.px(12), width=self.px(10),
                     background=t["scroll"], troughcolor=t["scroll_track"],
                     bordercolor=t["scroll_track"], arrowcolor=t["dim"])
        st.map("Thin.Vertical.TScrollbar",
               background=[("active", t["accent"]), ("pressed", t["accent"])])
        st.configure("Accent.Horizontal.TProgressbar", thickness=self.px(5),
                     troughcolor=t["track"], background=t["accent"],
                     bordercolor=t["track"], lightcolor=t["accent"],
                     darkcolor=t["accent"])

    # ---------------- 菜单 ----------------
    def _build_menu(self):
        m = tk.Menu(self, font=self.theme["menu_font"])
        fm = tk.Menu(m, tearoff=0, font=self.theme["menu_font"])
        fm.add_command(label="打开 TXT 文件…", accelerator="Ctrl+O",
                       command=self.choose_file)
        fm.add_command(label="开始分析", accelerator="F5",
                       command=self.start_analysis)
        fm.add_separator()
        fm.add_command(label="导出分析报告…", accelerator="Ctrl+S",
                       command=self.export_report)
        fm.add_command(label="复制报告到剪贴板", command=self.copy_report)
        fm.add_separator()
        fm.add_command(label="退出", command=self.destroy)
        m.add_cascade(label="文件", menu=fm)

        vm = tk.Menu(m, tearoff=0, font=self.theme["menu_font"])
        vm.add_command(label="维度得分", accelerator="Ctrl+1",
                       command=lambda: self.select_tab("detail"))
        vm.add_command(label="角度地图", accelerator="Ctrl+2",
                       command=lambda: self.select_tab("angles"))
        vm.add_command(label="内容概览", accelerator="Ctrl+3",
                       command=lambda: self.select_tab("content"))
        vm.add_command(label="情感曲线", accelerator="Ctrl+4",
                       command=lambda: self.select_tab("emotion"))
        vm.add_command(label="诊断与建议", accelerator="Ctrl+5",
                       command=lambda: self.select_tab("diag"))
        vm.add_command(label="报告原文", accelerator="Ctrl+6",
                       command=lambda: self.select_tab("report"))
        vm.add_command(label="鉴赏维度", accelerator="Ctrl+7",
                       command=lambda: self.select_tab("aspects"))
        vm.add_separator()
        self.theme_var = tk.StringVar(value=self.theme_name)
        for name in theme.THEMES:
            vm.add_radiobutton(label="%s主题" % name, value=name,
                               variable=self.theme_var,
                               command=lambda n=name: self.switch_theme(n))
        m.add_cascade(label="视图", menu=vm)

        hm = tk.Menu(m, tearoff=0, font=self.theme["menu_font"])
        hm.add_command(label="评分说明", command=self.show_about)
        m.add_cascade(label="帮助", menu=hm)
        self.config(menu=m)

        self.bind("<Control-o>", lambda e: self.choose_file())
        self.bind("<Control-s>", lambda e: self.export_report())
        self.bind("<F5>", lambda e: self.start_analysis())
        for i, key in enumerate(
                ("detail", "angles", "content", "emotion", "diag", "report",
                 "aspects"), 1):
            self.bind("<Control-Key-%d>" % i,
                      lambda e, k=key: self.select_tab(k))

    # ---------------- 布局 ----------------
    def _build_ui(self):
        t = self.theme
        px = self.px
        outer = tk.Frame(self, bg=t["bg"])
        outer.pack(fill="both", expand=True)

        # ---- 顶部栏 ----
        bar = tk.Frame(outer, bg=t["surface"], height=px(64))
        bar.pack(fill="x")
        bar.pack_propagate(False)

        left = tk.Frame(bar, bg=t["surface"])
        left.pack(side="left", padx=(px(24), 0))
        self._logo = tk.Canvas(left, width=px(32), height=px(32), bd=0,
                               highlightthickness=0, bg=t["surface"])
        self._logo.pack(side="left")
        self._draw_logo()
        names = tk.Frame(left, bg=t["surface"])
        names.pack(side="left", padx=(px(12), 0))
        tk.Label(names, text="书评官 BookJudge", bg=t["surface"],
                 fg=t["text"], font=self.f_title).pack(anchor="w")
        tk.Label(names, text="TXT 文本质量分析器 · 五维评分 · 全书情感走向 · 六维鉴赏",
                 bg=t["surface"],
                 fg=t["dim"], font=self.f_sub).pack(anchor="w")

        self.seg = widgets.SegmentToggle(bar, t, list(theme.THEMES), self.switch_theme,
                                 width=px(154), height=px(32),
                                 font=self.f_body)
        self.seg.set_index(list(theme.THEMES).index(self.theme_name))
        self.seg.pack(side="right", padx=(0, px(24)))

        tk.Frame(outer, height=1, bg=t["border"]).pack(fill="x")

        # ---- 顶部流动高光装饰条 ----
        self._accent_token = getattr(self, "_accent_token", 0) + 1
        tok = self._accent_token
        self._accent = tk.Canvas(outer, height=px(3), bg=t["bg"],
                                 highlightthickness=0)
        self._accent.pack(fill="x")
        self._accent_phase = 0.0
        self._accent_tick(tok)

        # ---- 来源栏 ----
        src = widgets.Card(outer, t, radius=px(16), padding=px(13), bg=t["bg"],
                   width=px(600), height=px(64))
        src.pack(fill="x", padx=px(24), pady=(px(16), 0))
        sb = src.body

        self._fileicon = tk.Canvas(sb, width=px(18), height=px(18), bd=0,
                                   highlightthickness=0, bg=t["surface"])
        self._fileicon.pack(side="left", padx=(px(8), 0))
        self._draw_file_icon()

        self.path_var = tk.StringVar(value=(self.initial_file or ""))
        box = widgets.RoundBox(sb, t, radius=px(10), height=px(38), pad_x=px(13))
        box.pack(side="left", fill="x", expand=True, padx=(px(10), 0))
        self.entry = tk.Entry(box.body, textvariable=self.path_var,
                              font=self.f_body, bd=0, relief="flat",
                              bg=t["surface_alt"], fg=t["text"],
                              insertbackground=t["accent"],
                              highlightthickness=0)
        self.entry.pack(fill="x", pady=(px(3), px(3)))
        self.entry.bind("<Return>", lambda e: self.start_analysis())

        tk.Label(sb, text="编码", bg=t["surface"], fg=t["dim2"],
                 font=self.f_small).pack(side="left", padx=(px(14), px(6)))
        self.enc_var = tk.StringVar(value="自动识别")
        widgets.SelectBox(sb, t, fileio.ENCODING_CHOICES, self.enc_var, px(112), px(34),
                  self.f_body).pack(side="left")

        widgets.FlatButton(sb, "选择文件", self.choose_file, t, kind="ghost",
                   bg=t["surface"], font=self.f_body, pad_x=px(16),
                   pad_y=px(7), radius=px(10)
                   ).pack(side="left", padx=(px(10), px(8)))
        self.btn_run = widgets.FlatButton(sb, "开始分析", self.start_analysis, t,
                                  kind="primary", bg=t["surface"],
                                  font=self.f_bold, pad_x=px(20),
                                  pad_y=px(7), radius=px(10))
        self.btn_run.pack(side="left")

        # ---- 主体 ----
        body = tk.Frame(outer, bg=t["bg"])
        body.pack(fill="both", expand=True, padx=px(24), pady=px(16))

        leftcard = widgets.Card(body, t, radius=px(16), padding=px(22), bg=t["bg"],
                        width=px(400), height=px(560))
        leftcard.pack(side="left", fill="y")
        self._build_score_card(leftcard)

        rightwrap = tk.Frame(body, bg=t["bg"])
        rightwrap.pack(side="left", fill="both", expand=True, padx=(px(16), 0))
        rcard = widgets.Card(rightwrap, t, radius=px(16), padding=px(24), bg=t["bg"],
                     width=px(700), height=px(560))
        rcard.pack(fill="both", expand=True)
        self._build_report_panel(rcard)

        # ---- 状态栏 ----
        status = tk.Frame(outer, bg=t["bg"], height=px(30))
        status.pack(fill="x", padx=px(24))
        status.pack_propagate(False)
        self.status_var = tk.StringVar(value="就绪 · 请选择一个 TXT 文本")
        tk.Label(status, textvariable=self.status_var, bg=t["bg"],
                 fg=t["dim2"], font=self.f_small).pack(side="left")
        # 在线 / 离线模式指示 + 重连按钮
        self.mode_var = tk.StringVar(value="本地分析 · 离线优先")
        widgets.FlatButton(status, "↻ 重连", self._retry_online, t, kind="ghost",
                   bg=t["bg"], font=self.f_small, pad_x=px(8), pad_y=px(2),
                   radius=px(8)).pack(side="right", padx=(0, px(8)))
        self.mode_label = tk.Label(status, textvariable=self.mode_var,
                                   bg=t["bg"], fg=t["dim2"], font=self.f_small)
        self.mode_label.pack(side="right")
        # 模型选择（官方教程支持 glm-4.7-flash / glm-5.3-flash）
        self.model_var = tk.StringVar(value=glm_client.glm_display_name())
        self.model_combo = ttk.Combobox(
            status, textvariable=self.model_var,
            values=[glm_client.GLM_MODEL_NAMES[m] for m in glm_client.GLM_MODEL_CHOICES],
            state="readonly", width=26, font=self.f_small)
        self.model_combo.pack(side="right", padx=(0, px(8)))
        self.model_combo.bind("<<ComboboxSelected>>", self._on_model_change)
        self.progress = ttk.Progressbar(status, mode="indeterminate",
                                        style="Accent.Horizontal.TProgressbar",
                                        length=px(120))

    # ---------------- 图标 ----------------
    def _draw_logo(self):
        t = self.theme
        px = self.px
        c = self._logo
        c.delete("all")
        c.configure(bg=t["surface"])
        theme._round_rect(c, 0, 0, px(32), px(32), px(10), fill=t["accent"], outline="")
        c.create_polygon(px(9), px(13), px(15), px(11.4), px(15), px(22.2),
                         px(9), px(23.8), fill="#ffffff", outline="")
        c.create_polygon(px(17), px(11.4), px(23), px(13), px(23), px(23.8),
                         px(17), px(22.2), fill="#ffffff", outline="")

    def _draw_file_icon(self):
        t = self.theme
        px = self.px
        c = self._fileicon
        c.delete("all")
        c.configure(bg=t["surface"])
        c.create_polygon(px(4), px(1.5), px(11), px(1.5), px(15), px(5.5),
                         px(15), px(16.5), px(4), px(16.5),
                         fill="", outline=t["dim"], width=px(1.4))
        c.create_line(px(11), px(1.5), px(11), px(5.5), px(15), px(5.5),
                      fill=t["dim"], width=px(1.4))
        for i in range(3):
            y = px(8.5 + i * 3)
            c.create_line(px(7), y, px(12), y, fill=t["dim2"], width=px(1.2))

    # ---- 顶部流动高光 ----
    def _accent_tick(self, tok):
        if getattr(self, "_accent_token", 0) != tok:
            return
        c = getattr(self, "_accent", None)
        if c is None or not c.winfo_exists():
            return
        t = self.theme
        px = self.px
        W = c.winfo_width()
        H = c.winfo_height()
        if W <= 2:
            self.after(60, lambda: self._accent_tick(tok))
            return
        c.delete("all")
        step = 4
        ph = self._accent_phase
        for x in range(0, W, step):
            frac = x / float(W)
            col = theme._mix(t["surface"], t["accent"], (1.0 - frac) * 0.85)
            glow = max(0.0, 1.0 - abs(frac - ph) * 6.0)
            if glow > 0:
                col = theme._mix(col, t["accent_hover"], glow * 0.5)
            c.create_rectangle(x, 0, x + step, H, fill=col, outline="")
        self._accent_phase = (ph + 0.012) % 1.0
        self.after(60, lambda: self._accent_tick(tok))

    # ---------------- 左侧评分卡 ----------------
    def _build_score_card(self, card):
        t = self.theme
        px = self.px
        lb = card.body
        tk.Label(lb, text="阅读质量体检", bg=t["surface"], fg=t["dim"],
                 font=self.f_kicker).pack(anchor="w")

        row = tk.Frame(lb, bg=t["surface"])
        row.pack(anchor="w", pady=(px(6), 0))
        # 环形总分：弧线扫过 + 数字同步滚动，比纯数字更有"读数"感
        self.score_ring = widgets.ScoreRing(
            row, t, {"score": (self.font, 25, "bold"),
                     "small": self.f_small},
            px, size=px(138), bg=t["surface"])
        self.score_ring.pack(side="left")
        self.score_ring.set_value(0.0, color=t["dim2"], caption="综合评分",
                                  sub="满分 100", animate=False)
        self._score_row = row
        # 右侧：等级徽章 + 五维迷你条（评分卡的"一瞥区"）
        self.score_side = tk.Frame(row, bg=t["surface"])
        self.score_side.pack(side="left", fill="both", expand=True,
                             padx=(px(14), 0), pady=(px(8), 0))
        self.grade_big = tk.Label(self.score_side, text="—", bg=t["surface"],
                                  fg=t["dim2"], font=self.f_grade_big)
        self.grade_big.pack(anchor="w")
        self.grade_desc = tk.Label(self.score_side, text="", bg=t["surface"],
                                   fg=t["dim2"], font=self.f_small,
                                   anchor="w", justify="left",
                                   wraplength=px(150))
        self.grade_desc.pack(anchor="w", fill="x")
        # 分析中旋转指示（默认不挂载，start_analysis 时再 pack）
        self.spinner = tk.Canvas(row, width=px(40), height=px(40),
                                bg=t["surface"], highlightthickness=0)

        self.chip = tk.Canvas(lb, height=px(32), bd=0, highlightthickness=0,
                              bg=t["surface"])
        self.chip.pack(fill="x", pady=(px(12), 0))
        self.chip.bind("<Configure>", lambda e: self._draw_chip())

        self.verdict_label = tk.Label(
            lb, text="选择一本 TXT 文本，点「开始分析」查看五维评分与改进建议。",
            bg=t["surface"], fg=t["body"], font=self.f_verdict,
            justify="left", anchor="w", wraplength=px(340))
        self.verdict_label.pack(fill="x", pady=(px(14), 0))

        tk.Frame(lb, height=1, bg=t["hairline"]).pack(fill="x",
                                                      pady=(px(18), 0))

        stats = tk.Frame(lb, bg=t["surface"])
        stats.pack(fill="x", pady=(px(16), 0))
        self.stat_vals = {}
        self.stat_labels = {}
        for key, label in (("chars", "汉字"), ("paras", "段落"),
                           ("read", "预估阅读"), ("wonder", "精彩度")):
            col = tk.Frame(stats, bg=t["surface"])
            col.pack(side="left", expand=True, anchor="w")
            v = tk.Label(col, text="—", bg=t["surface"], fg=t["text"],
                         font=self.f_stat_v)
            v.pack(anchor="w")
            lb2 = tk.Label(col, text=label, bg=t["surface"], fg=t["dim2"],
                           font=self.f_stat_l)
            lb2.pack(anchor="w")
            self.stat_vals[key] = v
            self.stat_labels[key] = lb2

        tk.Label(lb, text="评分为文本统计特征估算，供选书与改稿参考。",
                 bg=t["surface"], fg=t["faint"], font=self.f_small,
                 justify="left", anchor="w", wraplength=px(340)
                 ).pack(side="bottom", fill="x", pady=(px(10), 0))

        self.radar = tk.Canvas(lb, bd=0, highlightthickness=0,
                               bg=t["surface"])
        self.radar.pack(fill="both", expand=True, pady=(px(12), 0))
        self.radar.bind("<Configure>", lambda e: self._draw_radar())

    # ---------------- 右侧报告面板 ----------------
    def _build_report_panel(self, card):
        t = self.theme
        px = self.px
        rb = card.body

        tabbar = tk.Frame(rb, bg=t["surface"], height=px(42))
        tabbar.pack(fill="x")
        tabbar.pack_propagate(False)
        self.tab_buttons = {}
        self.tab_keys = [("detail", "维度得分"), ("angles", "角度地图"),
                         ("content", "内容概览"), ("emotion", "情感曲线"),
                         ("diag", "诊断与建议"), ("report", "报告原文"),
                         ("aspects", "鉴赏维度")]
        for key, label in self.tab_keys:
            btn = widgets.TabButton(tabbar, label, (lambda k=key: self.select_tab(k)),
                            t, font=self.f_tab, bg=t["surface"],
                            height=px(42))
            btn.pack(side="left", padx=(0, px(26)))
            self.tab_buttons[key] = btn
        tk.Frame(rb, height=1, bg=t["hairline"]).pack(fill="x")

        holder = tk.Frame(rb, bg=t["surface"])
        holder.pack(fill="both", expand=True)
        self.pages = {}

        p1 = tk.Frame(holder, bg=t["surface"])
        self.pages["detail"] = p1
        self.detail_area = widgets.ScrollArea(p1, t)
        self.detail_area.pack(fill="both", expand=True, pady=(px(4), 0))

        pa = tk.Frame(holder, bg=t["surface"])
        self.pages["angles"] = pa
        self._build_angle_page(pa)

        p2 = tk.Frame(holder, bg=t["surface"])
        self.pages["emotion"] = p2
        self._build_emotion_page(p2)

        p3 = tk.Frame(holder, bg=t["surface"])
        self.pages["diag"] = p3
        self.diag_area = widgets.ScrollArea(p3, t)
        self.diag_area.pack(fill="both", expand=True, pady=(px(4), 0))

        p4 = tk.Frame(holder, bg=t["surface"])
        self.pages["report"] = p4
        wrap = tk.Frame(p4, bg=t["surface"])
        wrap.pack(fill="both", expand=True, pady=(px(14), 0))
        self.report = tk.Text(
            wrap, wrap="none", font=self.f_mono, bg=t["surface_alt"],
            fg=t["body"], relief="flat", bd=0, padx=px(14), pady=px(12),
            insertbackground=t["text"], selectbackground=t["sel"],
            selectforeground=t["text"], spacing1=px(2), spacing3=px(2),
            highlightthickness=0)
        vs = ttk.Scrollbar(wrap, orient="vertical",
                           style="Thin.Vertical.TScrollbar",
                           command=self.report.yview)
        self.report.configure(yscrollcommand=vs.set)
        vs.pack(side="right", fill="y", padx=(px(8), 0))
        self.report.pack(side="left", fill="both", expand=True)
        btns = tk.Frame(p4, bg=t["surface"])
        btns.pack(fill="x", pady=(px(12), 0))
        widgets.FlatButton(btns, "复制报告", self.copy_report, t, kind="ghost",
                   bg=t["surface"], font=self.f_body, pad_x=px(16),
                   pad_y=px(6), radius=px(10)).pack(side="left")
        widgets.FlatButton(btns, "导出为 Markdown", self.export_report, t,
                   kind="primary", bg=t["surface"], font=self.f_bold,
                   pad_x=px(16), pad_y=px(6), radius=px(10)
                   ).pack(side="left", padx=(px(8), 0))

        p5 = tk.Frame(holder, bg=t["surface"])
        self.pages["content"] = p5
        self._build_content_page(p5)

        p6 = tk.Frame(holder, bg=t["surface"])
        self.pages["aspects"] = p6
        self._build_aspect_page(p6)

        self.select_tab("detail")

    # ---------------- 绘制：徽章 / 雷达 ----------------
    def _grade_color(self, code):
        t = self.theme
        return t["grade"].get(code, t["dim"])

    def _grade_text_color(self, col):
        return col if self.theme["dark"] else theme._mix(col, "#000000", 0.24)

    def _draw_chip(self):
        t = self.theme
        px = self.px
        c = self.chip
        c.delete("all")
        w = c.winfo_width()
        h = px(32)
        if w <= 2:
            return
        if self.result:
            code = self.result["grade"]["code"]
            text = "%s 级 · %s" % (code, self.result["grade"]["title"])
            col = self._grade_color(code)
        else:
            text = "等待分析"
            col = t["dim2"]
        fobj = tkfont.Font(font=self.f_chip)
        tw = min(w, fobj.measure(text) + px(32))
        soft = theme._mix(t["surface"], col, 0.20 if t["dark"] else 0.13)
        border = theme._mix(t["surface"], col, 0.40 if t["dark"] else 0.34)
        theme._round_rect(c, 0.5, 0.5, tw - 0.5, h - 0.5, h / 2.0, fill=soft,
                    outline=border, width=1)
        c.create_text(px(16), h / 2.0 + 0.5, text=text, anchor="w",
                      font=self.f_chip, fill=self._grade_text_color(col))

    def _draw_radar(self):
        t = self.theme
        px = self.px
        c = self.radar
        c.delete("all")
        w = c.winfo_width()
        h = c.winfo_height()
        if w <= 24 or h <= 24:
            return
        n = len(C.DIM_ORDER)
        cx, cy = w / 2.0, h / 2.0
        R = min(w, h) / 2.0 - px(40)
        if R < px(20):
            return

        def pt(i, k):
            a = -math.pi / 2 + 2 * math.pi * i / n
            return cx + R * k * math.cos(a), cy + R * k * math.sin(a)

        for k in (0.25, 0.5, 0.75):
            coords = []
            for i in range(n):
                x, y = pt(i, k)
                coords.extend([x, y])
            c.create_polygon(coords, outline=t["hairline"], fill="",
                             width=1)
        coords = []
        for i in range(n):
            x, y = pt(i, 1.0)
            coords.extend([x, y])
        c.create_polygon(coords, outline=t["border"], fill="", width=1.2)
        for i in range(n):
            x, y = pt(i, 1.0)
            c.create_line(cx, cy, x, y, fill=t["hairline"])

        res = self.result
        vals = [res["dimensions"][k]["ratio"] for k in C.DIM_ORDER] if res else None
        lr = R + px(27)
        for i in range(n):
            a = -math.pi / 2 + 2 * math.pi * i / n
            lx = cx + lr * math.cos(a)
            ly = cy + lr * math.sin(a)
            tone = t[theme._level_key(vals[i])] if vals else t["dim2"]
            c.create_text(lx, ly - px(7), text=C.DIM_SHORT[C.DIM_ORDER[i]],
                          fill=tone, font=self.f_small_b, anchor="center")
            if vals:
                c.create_text(lx, ly + px(9),
                              text="%.1f" % res["dimensions"][C.DIM_ORDER[i]]["score"],
                              fill=t["dim"], font=self.f_small, anchor="center")

        if not vals:
            c.create_text(cx, cy, text="等待分析", fill=t["dim2"],
                          font=self.f_body)
            return
        color = self._grade_color(res["grade"]["code"])
        fill = theme._mix(t["surface"], color, 0.32 if t["dark"] else 0.12)
        grow = max(0.0, min(1.0, getattr(self, "_radar_grow", 1.0)))
        coords = []
        for i, v in enumerate(vals):
            x, y = pt(i, max(0.05, min(1.0, v)) * grow)
            coords.extend([x, y])
        c.create_polygon(coords, outline=color, fill=fill, width=2)
        for i, v in enumerate(vals):
            x, y = pt(i, max(0.05, min(1.0, v)) * grow)
            c.create_oval(x - px(3.5), y - px(3.5), x + px(3.5), y + px(3.5),
                          fill=t["surface"], outline=color, width=2)

    # ---------------- 标签页 / 主题 ----------------
    def select_tab(self, key):
        for k, frame in self.pages.items():
            placed = bool(frame.winfo_manager())   # 'pack' 或 ''，不依赖窗口是否可见
            if k == key:
                # 已经 pack 的页面不要重复 pack，否则会把滚动位置顶到底部
                if not placed:
                    frame.pack(fill="both", expand=True)
            elif placed:
                frame.pack_forget()
        for k, btn in self.tab_buttons.items():
            btn.set_active(k == key)
        if key == "report":
            self.report.yview_moveto(0.0)
        elif key == "detail":
            self.detail_area.scroll_top()
        elif key == "diag":
            self.diag_area.scroll_top()
        elif key == "content":
            self.content_area.scroll_top()
        elif key == "emotion":
            # 画布在隐藏时尺寸为 1，显示后必须重画一次
            self._idle(self.emo_chart.draw)
        elif key == "aspects":
            self.aspect_area.scroll_top()
        elif key == "angles":
            self.angle_area.scroll_top()

    def switch_theme(self, name):
        if self.busy or name == self.theme_name or name not in theme.THEMES:
            return
        self.theme_name = name
        self.theme = dict(theme.THEMES[name])
        self.theme["font"] = self.font
        self.theme["menu_font"] = (self.font, 10)
        state = {
            "path": self.path_var.get(),
            "enc": self.enc_var.get(),
            "tab": next((k for k, b in self.tab_buttons.items() if b.active),
                        "detail"),
        }
        for child in self.winfo_children():
            child.destroy()
        self._build_all()
        self.path_var.set(state["path"])
        self.enc_var.set(state["enc"])
        if self.result:
            self.render(self.result)
        self.select_tab(state["tab"])
        self.status_var.set("已切换为%s主题" % name)

    # ---------------- 空状态 ----------------
    def _show_empty_state(self):
        t = self.theme
        self.detail_area.clear()
        box = tk.Frame(self.detail_area.inner, bg=t["surface"])
        box.pack(fill="x", pady=(self.px(90), 0))
        tk.Label(box, text="还没有分析结果", bg=t["surface"], fg=t["text"],
                 font=self.f_h1).pack()
        tk.Label(box, text="选择一本 TXT 文本，点右上角「开始分析」\n"
                           "就会在这里给出五维得分与逐项指标。",
                 bg=t["surface"], fg=t["dim"], font=self.f_body,
                 justify="center").pack(pady=(self.px(10), 0))
        # 角度地图的空状态
        self.angle_area.clear()
        b0 = tk.Frame(self.angle_area.inner, bg=t["surface"])
        b0.pack(fill="x", pady=(self.px(90), 0))
        tk.Label(b0, text="评价角度地图", bg=t["surface"], fg=t["text"],
                 font=self.f_h1).pack()
        tk.Label(b0, text="分析完成后，这里会画出 8 个大角度的雷达图，\n"
                          "并逐条列出 %d 个指标的数值、口径与出处 ——\n"
                          "让你看清「这本书到底是按哪些角度被判断的」。"
                          % ANG.metric_count(),
                 bg=t["surface"], fg=t["dim"], font=self.f_body,
                 justify="center").pack(pady=(self.px(10), 0))

        self.diag_area.clear()
        b2 = tk.Frame(self.diag_area.inner, bg=t["surface"])
        b2.pack(fill="x", pady=(self.px(90), 0))
        tk.Label(b2, text="分析完成后，这里会列出亮点、问题与改进建议。",
                 bg=t["surface"], fg=t["dim"], font=self.f_body,
                 justify="center").pack()
        self.emo_chart.set_data([])
        self._update_emo_stats(None, None)
        self.yin_area.clear()
        self.yin_count_label.configure(text="阴阳句")
        b3 = tk.Frame(self.yin_area.inner, bg=t["surface"])
        b3.pack(fill="x", pady=(self.px(40), 0))
        tk.Label(b3, text="分析完成后，这里会画出全文情感曲线，"
                         "并标出阴阳句。",
                 bg=t["surface"], fg=t["dim"], font=self.f_body,
                 justify="center").pack()
        self.report.configure(state="normal")
        self.report.delete("1.0", "end")
        self.report.insert("1.0", "分析完成后，这里会生成完整的 Markdown 报告。\n"
                                  "可以复制或导出为 .md 文件。")
        self.report.configure(state="disabled")
        # 内容概览的空状态
        self.content_area.clear()
        bc = tk.Frame(self.content_area.inner, bg=t["surface"])
        bc.pack(fill="x", pady=(self.px(90), 0))
        tk.Label(bc, text="分析完成后，这里会给出精彩度判断、主要人物与全书摘要。",
                 bg=t["surface"], fg=t["dim"], font=self.f_body,
                 justify="center").pack()
        # 文学鉴赏维度的空状态
        self.aspect_area.clear()
        ba = tk.Frame(self.aspect_area.inner, bg=t["surface"])
        ba.pack(fill="x", pady=(self.px(90), 0))
        tk.Label(ba, text="分析完成后，这里会从情节张力、人物塑造等六个角度"
                          "补充判断这本书的好坏。",
                 bg=t["surface"], fg=t["dim"], font=self.f_body,
                 justify="center").pack()

    # ---------------- 交互 ----------------
    def choose_file(self):
        path = filedialog.askopenfilename(
            title="选择要分析的 TXT 文本",
            filetypes=[("文本文件", "*.txt"), ("Markdown", "*.md"),
                       ("所有文件", "*.*")])
        if path:
            self.path_var.set(path)
            self.enc_var.set("自动识别")
            self.start_analysis()

    def _retry_online(self):
        """重置联网状态并重新分析当前文件，让程序再次尝试 GLM 在线分析。"""
        if self.busy:
            return
        glm_client.GLM_AVAILABLE = None
        p = self.path_var.get().strip().strip('"')
        if p and os.path.isfile(p):
            self.mode_var.set("正在重新连接 %s…" % glm_client.glm_display_name())
            self.start_analysis()
        else:
            self.mode_var.set("本地分析 · 离线优先（重连请先选择文件）")

    def _on_model_change(self, event=None):
        """用户切换模型：更新选用模型并（若已选文件）用新模型重新分析。"""
        name = self.model_var.get()
        mid = glm_client.GLM_NAME_TO_ID.get(name)
        if not mid or mid == glm_client.GLM_MODEL:
            return
        glm_client.set_glm_model(mid)
        if self.busy:
            return
        p = self.path_var.get().strip().strip('"')
        if p and os.path.isfile(p):
            self.mode_var.set("正在切换到 %s…" % glm_client.glm_display_name())
            self.start_analysis()
        else:
            self.mode_var.set("本地分析 · 离线优先（已选 %s）" % glm_client.glm_display_name())

    def start_analysis(self):
        if self.busy:
            return
        path = self.path_var.get().strip().strip('"')
        if not path:
            messagebox.showinfo("提示", "请先选择一个 TXT 文本文件。")
            return
        if not os.path.isfile(path):
            messagebox.showerror("文件不存在", "找不到文件：\n%s" % path)
            return
        try:
            if os.path.getsize(path) == 0:
                messagebox.showwarning("空文件", "这个文件是空的，无法分析。")
                return
        except OSError as exc:
            messagebox.showerror("无法读取", str(exc))
            return

        self.busy = True
        self.btn_run.set_enabled(False)
        self.btn_run.set_text("分析中…")
        self.progress.pack(side="right")
        self.progress.start(12)
        self._spinner_start()
        self.status_var.set("正在分析…（大文件可能需要几秒）")
        enc = self.enc_var.get()
        self.worker = threading.Thread(target=self._worker, args=(path, enc),
                                       daemon=True)
        self.worker.start()
        self.after(60, self._poll)

    def _worker(self, path, enc):
        try:
            text, used = fileio.read_text_file(path, enc)
            if not text.strip():
                self.queue.put(("err", "文件内容为空（或解码后无有效字符）。"))
                return
            res = analyzer.analyze_text(text, path, used)
            self.queue.put(("ok", res))
        except Exception:
            self.queue.put(("err", traceback.format_exc()))

    def _poll(self):
        try:
            kind, payload = self.queue.get_nowait()
        except queue.Empty:
            self.after(60, self._poll)
            return
        self.progress.stop()
        self.progress.pack_forget()
        self._spinner_stop()
        self.busy = False
        self.btn_run.set_enabled(True)
        self.btn_run.set_text("开始分析")
        if kind == "err":
            self.status_var.set("分析失败")
            messagebox.showerror("分析失败", payload)
            return
        self.render(payload)

    # ---------------- 渲染 ----------------
    def render(self, res):
        self.result = res
        t = self.theme
        px = self.px
        st = res["stats"]
        g = res["grade"]
        col = self._grade_color(g["code"])
        self._animate_score(res["total"], col, g)
        self.verdict_label.configure(text=g["comment"], fg=t["body"])
        self._count_up(self.stat_vals["chars"], st["cjk"], C.fmt_int)
        self._count_up(self.stat_vals["paras"], st["paragraphs"], C.fmt_int)
        self._count_up(self.stat_vals["read"], st["read_minutes"],
                       C.fmt_duration)
        wd = res.get("wonder") or {}
        if wd:
            wtone = {"good": "ok", "accent": "accent", "mid": "mid",
                     "low": "warn"}.get(wd.get("tone"), "text")
            self.stat_vals["wonder"].configure(text="%.0f" % wd["score"],
                                               fg=t[wtone])
            self.stat_labels["wonder"].configure(
                text="精彩度 · %s" % wd["level"])
        else:
            self.stat_vals["wonder"].configure(text="—", fg=t["text"])
            self.stat_labels["wonder"].configure(text="精彩度")
        if self.chip.winfo_width() <= 1:
            self.after(60, self._draw_chip)
        else:
            self._draw_chip()
        self._radar_animate()
        self._fill_detail(res)
        self._fill_diag(res)
        self._fill_emotion(res)
        self._fill_content(res)
        self._fill_aspects(res)
        self._fill_angles(res)
        self.report.configure(state="normal")
        self.report.delete("1.0", "end")
        self.report.insert("1.0", res["report"])
        self.report.configure(state="disabled")
        self.report.yview_moveto(0.0)
        self.status_var.set(
            "完成 · %s · 编码 %s · 用时 %.2f 秒" %
            (os.path.basename(res["file"]) if res["file"] else "内置文本",
             res["encoding"], res["elapsed"]))
        # 在线 / 离线模式指示
        online = (res.get("content") or {}).get("online")
        if online:
            self.mode_var.set("在线分析 · " + glm_client.glm_display_name())
            self.mode_label.configure(fg=t["ok"])
        elif glm_client.GLM_AVAILABLE is False:
            self.mode_var.set("本地分析 · 在线调用失败已回退")
            self.mode_label.configure(fg=t["warn"])
        else:
            self.mode_var.set("本地分析 · 在线暂忙，下回自动重试")
            self.mode_label.configure(fg=t["dim2"])
        self.detail_area.scroll_top()
        self.angle_area.scroll_top()
        self.diag_area.scroll_top()
        self.content_area.scroll_top()

    def _count_up(self, label, target, formatter):
        """统计数字从 0 数到目标值（错峰缓动，视觉上有「数据填进来」的感觉）。"""
        target = target or 0

        def frame(v, done):
            try:
                label.configure(text=formatter(target * v))
            except tk.TclError:
                pass

        anim.Tween(label, 520, frame, easing="out",
                   key=("stat", id(label))).start()

    def _radar_animate(self):
        """五维雷达从中心生长（ease-out-cubic 缓动，只重绘本 Canvas）。"""
        self._radar_grow = 0.0

        def frame(v, done):
            self._radar_grow = v
            self._draw_radar()

        anim.Tween(self.radar, 560, frame, easing="out",
                   key=("scorecard-radar", id(self))).start()

    def _animate_score(self, target, col=None, grade=None):
        """环形总分从 0 扫到目标值，等级徽章随后弹入。"""
        t = self.theme
        col = col or t["accent"]
        if grade:
            self.grade_big.configure(text=grade.get("code") or "",
                                     fg=col)
            self.grade_desc.configure(text=grade.get("title") or "")
        self.score_ring.set_value(target, color=col, caption="综合评分",
                                  sub="满分 100", animate=True)
        # 等级徽章：轻微回弹，与环形收尾错开
        def pop(v, done):
            try:
                self.grade_big.configure(font=(self.font,
                                               int(20 + 8 * v), "bold"))
            except tk.TclError:
                pass

        anim.Tween(self.grade_big, 520, pop, easing="back",
                   key=("grade-pop", id(self))).start(delay=180)

    # ---- 分析中旋转指示 ----
    def _spinner_start(self):
        sp = getattr(self, "spinner", None)
        if sp is None:
            return
        try:
            sp.pack(side="left", padx=(self.px(14), 0))
        except tk.TclError:
            pass
        self._spin_on = True
        self._spin_angle = 0
        self._spin_tick()

    def _spin_tick(self):
        if not getattr(self, "_spin_on", False):
            return
        sp = getattr(self, "spinner", None)
        if sp is None or not sp.winfo_exists():
            return
        t = self.theme
        c = sp
        c.delete("all")
        cx = self.px(20)
        cy = self.px(20)
        r = self.px(13)
        # 底圈
        c.create_arc(cx - r, cy - r, cx + r, cy + r, start=0, extent=360,
                     style="arc", outline=theme._mix(t["surface"], t["dim"], 0.45),
                     width=self.px(3))
        # 旋转弧
        c.create_arc(cx - r, cy - r, cx + r, cy + r,
                     start=self._spin_angle, extent=270, style="arc",
                     outline=t["accent"], width=self.px(3))
        self._spin_angle = (self._spin_angle + 14) % 360
        self.after(40, self._spin_tick)

    def _spinner_stop(self):
        self._spin_on = False
        sp = getattr(self, "spinner", None)
        if sp is not None:
            try:
                sp.delete("all")
            except tk.TclError:
                pass
            try:
                sp.pack_forget()
            except tk.TclError:
                pass

    # ---- 维度得分页 ----
    def _fill_detail(self, res):
        t = self.theme
        px = self.px
        area = self.detail_area
        area.clear()
        inner = area.inner

        for i, key in enumerate(C.DIM_ORDER):
            d = res["dimensions"][key]
            lvl = theme._level_key(d["ratio"])
            col, soft, border, txt = theme._tone(t, lvl)
            if i:
                tk.Frame(inner, height=1, bg=t["soft_line"]).pack(
                    fill="x", pady=(px(20), 0))
            blk = tk.Frame(inner, bg=t["surface"])
            blk.pack(fill="x", pady=(px(20) if i else px(14), 0))

            head = tk.Frame(blk, bg=t["surface"])
            head.pack(fill="x")
            tk.Label(head, text=d["name"], bg=t["surface"], fg=t["text"],
                     font=self.f_dim).pack(side="left")
            chip = tk.Canvas(head, width=px(56), height=px(22), bd=0,
                             highlightthickness=0, bg=t["surface"])
            chip.pack(side="left", padx=(px(10), 0))
            theme._round_rect(chip, 0.5, 0.5, px(56) - 0.5, px(21.5), px(11),
                        fill=soft, outline=border, width=1)
            chip.create_text(px(28), px(11.5), text=report._level_word(d["ratio"]),
                             font=self.f_small_b, fill=txt)
            tk.Label(head, text="/ 20", bg=t["surface"], fg=t["faint"],
                     font=self.f_max).pack(side="right")
            tk.Label(head, text="%.1f" % d["score"], bg=t["surface"],
                     fg=col, font=self.f_dim_score).pack(
                         side="right", padx=(0, px(4)))

            bar = widgets.ScoreBar(blk, t, height=px(8), bg=t["surface"])
            bar.pack(fill="x", pady=(px(10), 0))
            bar.set(d["ratio"], col)

            rows = tk.Frame(blk, bg=t["surface"])
            rows.pack(fill="x", pady=(px(10), 0))
            rows.grid_columnconfigure(0, minsize=px(190))
            rows.grid_columnconfigure(1, minsize=px(150))
            rows.grid_columnconfigure(2, weight=1)
            for r, item in enumerate(d["detail"][:6]):
                note = item[2] if len(item) > 2 else ""
                tk.Label(rows, text=item[0], bg=t["surface"], fg=t["body"],
                         font=self.f_body, anchor="w").grid(
                             row=r, column=0, sticky="w", pady=px(5))
                tk.Label(rows, text=item[1], bg=t["surface"], fg=t["text"],
                         font=self.f_bold, anchor="w").grid(
                             row=r, column=1, sticky="w", pady=px(5))
                tk.Label(rows, text=note, bg=t["surface"], fg=t["dim"],
                         font=self.f_body, anchor="w", justify="left").grid(
                             row=r, column=2, sticky="w", pady=px(5))
        tk.Frame(inner, height=px(26), bg=t["surface"]).pack(fill="x")
        self._idle(area.bind_wheel_all)

    # ---- 诊断页 ----
    def _fill_diag(self, res):
        t = self.theme
        px = self.px
        area = self.diag_area
        area.clear()
        inner = area.inner
        self._wrap_labels = []
        col = self._grade_color(res["grade"]["code"])

        tk.Label(inner, text="%.1f 分 · %s 级 · %s"
                 % (res["total"], res["grade"]["code"], res["grade"]["title"]),
                 bg=t["surface"], fg=col, font=self.f_h1,
                 anchor="w").pack(fill="x", pady=(px(10), 0))
        intro = tk.Label(inner, text=res["grade"]["comment"],
                         bg=t["surface"], fg=t["body"], font=self.f_body,
                         anchor="w", justify="left",
                         wraplength=px(700))
        intro.pack(fill="x", pady=(px(8), 0))
        self._wrap_labels.append(intro)

        self._diag_section(inner, "亮点", res["highlights"], t["ok"])
        self._diag_section(inner, "问题", res["issues"], t["bad"])
        self._diag_section(inner, "改进建议", res["suggestions"], t["accent"])

        tk.Label(inner, text="评分由文本统计特征估算，仅供选书与改稿参考。",
                 bg=t["surface"], fg=t["faint"], font=self.f_small,
                 anchor="w").pack(fill="x", pady=(px(24), px(6)))
        inner.bind("<Configure>", self._on_diag_resize, add="+")
        self._idle(area.bind_wheel_all)
        self._idle(lambda: self._on_diag_resize_width(inner.winfo_width()))

    def _on_diag_resize(self, ev):
        self._on_diag_resize_width(ev.width)

    def _on_diag_resize_width(self, width):
        """诊断页文字宽度跟随面板宽度，避免右侧留大片空白。"""
        w = max(self.px(240), int(width) - self.px(34))
        for lbl in getattr(self, "_wrap_labels", []):
            try:
                lbl.configure(wraplength=w)
            except tk.TclError:
                pass

    def _diag_section(self, parent, title, items, color):
        t = self.theme
        px = self.px
        tk.Frame(parent, height=1, bg=t["soft_line"]).pack(
            fill="x", pady=(px(20), 0))
        head = tk.Frame(parent, bg=t["surface"])
        head.pack(fill="x", pady=(px(14), 0))
        dot = tk.Canvas(head, width=px(8), height=px(8), bd=0,
                        highlightthickness=0, bg=t["surface"])
        dot.pack(side="left", pady=(px(4), 0))
        dot.create_oval(0, 0, px(7), px(7), fill=color, outline="")
        tk.Label(head, text=title, bg=t["surface"], fg=t["text"],
                 font=self.f_dim).pack(side="left", padx=(px(8), 0))
        for s in items:
            row = tk.Frame(parent, bg=t["surface"])
            row.pack(fill="x", pady=(px(8), 0))
            tk.Label(row, text="•", bg=t["surface"], fg=color,
                     font=self.f_bold).pack(side="left", padx=(px(4), px(8)),
                                            anchor="n")
            lbl = tk.Label(row, text=s, bg=t["surface"], fg=t["body"],
                           font=self.f_body, anchor="w", justify="left",
                           wraplength=px(700))
            lbl.pack(side="left", fill="x", expand=True)
            self._wrap_labels.append(lbl)

    # ---- 情感曲线页 ----
    def _build_emotion_page(self, parent):
        t = self.theme
        px = self.px

        # ---------- 控制栏 ----------
        ctrl = tk.Frame(parent, bg=t["surface"])
        ctrl.pack(fill="x", pady=(px(12), 0))

        r1 = tk.Frame(ctrl, bg=t["surface"])
        r1.pack(fill="x")
        tk.Label(r1, text="窗口大小", bg=t["surface"], fg=t["dim2"],
                 font=self.f_small, width=7, anchor="w").pack(side="left")
        self.emo_win_var = tk.IntVar(value=self.emo_window)
        self.sl_win = widgets.ThinSlider(r1, t, 5, 500, self.emo_window, px(190),
                                 command=lambda v: self._on_emo_slide("win", v),
                                 on_release=self._recalc_emotion)
        self.sl_win.pack(side="left", padx=(px(6), 0))
        self.emo_win_str = tk.StringVar(value=str(self.emo_window))
        self._emo_numbox(r1, self.emo_win_str,
                         self._apply_win_entry).pack(side="left",
                                                     padx=(px(8), 0))
        tk.Label(r1, text="句", bg=t["surface"], fg=t["dim2"],
                 font=self.f_small).pack(side="left", padx=(px(6), 0))
        tk.Label(r1, text="快捷", bg=t["surface"], fg=t["faint"],
                 font=self.f_small).pack(side="left", padx=(px(16), px(6)))
        for v in (20, 50, 100, 200, 500):
            widgets.FlatButton(r1, str(v), (lambda vv=v: self._set_emo_win(vv)), t,
                       kind="quiet", bg=t["surface"], font=self.f_small,
                       pad_x=px(10), pad_y=px(4), radius=px(8)
                       ).pack(side="left", padx=(0, px(6)))

        r2 = tk.Frame(ctrl, bg=t["surface"])
        r2.pack(fill="x", pady=(px(6), 0))
        tk.Label(r2, text="滑动步长", bg=t["surface"], fg=t["dim2"],
                 font=self.f_small, width=7, anchor="w").pack(side="left")
        self.emo_step_var = tk.IntVar(value=self.emo_step)
        self.sl_step = widgets.ThinSlider(r2, t, 1, 60, self.emo_step, px(190),
                                  command=lambda v: self._on_emo_slide("step", v),
                                  on_release=self._recalc_emotion)
        self.sl_step.pack(side="left", padx=(px(6), 0))
        self.emo_step_str = tk.StringVar(value=str(self.emo_step))
        self._emo_numbox(r2, self.emo_step_str,
                         self._apply_step_entry).pack(side="left",
                                                      padx=(px(8), 0))
        tk.Label(r2, text="句", bg=t["surface"], fg=t["dim2"],
                 font=self.f_small).pack(side="left", padx=(px(6), 0))
        tk.Label(r2, text="快捷", bg=t["surface"], fg=t["faint"],
                 font=self.f_small).pack(side="left", padx=(px(16), px(6)))
        for v in (1, 5, 10, 25):
            widgets.FlatButton(r2, str(v), (lambda vv=v: self._set_emo_step(vv)), t,
                       kind="quiet", bg=t["surface"], font=self.f_small,
                       pad_x=px(10), pad_y=px(4), radius=px(8)
                       ).pack(side="left", padx=(0, px(6)))

        self.emo_hint_label = tk.Label(ctrl,
                 text="窗口 = 一次取多少句算一个点（越大越平滑、看大势；"
                      "越小越灵敏、看起伏）；步长 = 每次往后挪几句。",
                 bg=t["surface"], fg=t["faint"], font=self.f_small,
                 anchor="w", justify="left")
        self.emo_hint_label.pack(fill="x", pady=(px(6), 0))
        self.emo_hint_default = self.emo_hint_label.cget("text")
        # 全书情感走向结论（在线模式：是否跌宕起伏 + 关键转折）
        self.emo_arc_label = tk.Label(ctrl, text="", bg=t["surface"],
                 fg=t["body"], font=self.f_body, anchor="w", justify="left",
                 wraplength=px(900))
        self.emo_arc_label.pack(fill="x", pady=(px(4), 0))

        # ---------- 概览数字 ----------
        stat = tk.Frame(parent, bg=t["surface"])
        stat.pack(fill="x", pady=(px(12), 0))
        self.emo_stats = {}
        for key, label in (("segs", "情感区间"), ("high", "最高"),
                           ("low", "最低"), ("avg", "平均"),
                           ("span", "波动幅度"), ("yin", "阴阳句")):
            col = tk.Frame(stat, bg=t["surface"])
            col.pack(side="left", padx=(0, px(30)))
            v = tk.Label(col, text="—", bg=t["surface"], fg=t["text"],
                         font=self.f_stat_v)
            v.pack(anchor="w")
            tk.Label(col, text=label, bg=t["surface"], fg=t["dim2"],
                     font=self.f_stat_l).pack(anchor="w")
            self.emo_stats[key] = v

        # ---------- 折线图 ----------
        self.emo_chart = widgets.EmotionChart(
            parent, t,
            {"small": self.f_small, "small_b": self.f_small_b,
             "body": self.f_body},
            self.px, bg=t["surface"], height=px(260))
        self.emo_chart.pack(fill="both", expand=True, pady=(px(8), 0))

        # ---------- 阴阳句列表 ----------
        yin = tk.Frame(parent, bg=t["surface"], height=px(168))
        yin.pack(fill="x", pady=(px(10), 0))
        yin.pack_propagate(False)
        head = tk.Frame(yin, bg=t["surface"])
        head.pack(fill="x")
        self.yin_count_label = tk.Label(head, text="阴阳句", bg=t["surface"],
                                        fg=t["text"], font=self.f_dim)
        self.yin_count_label.pack(side="left")
        tk.Label(head, text="字面褒义实则带刺 / 反问 / 褒贬混用"
                           "（启发式识别，仅供参考）",
                 bg=t["surface"], fg=t["faint"], font=self.f_small
                 ).pack(side="left", padx=(px(10), 0))
        self.yin_area = widgets.ScrollArea(yin, t)
        self.yin_area.pack(fill="both", expand=True, pady=(px(8), 0))

    def _emo_numbox(self, parent, var, on_return):
        """曲线参数的小输入框。"""
        t = self.theme
        px = self.px
        box = widgets.RoundBox(parent, t, radius=px(9), height=px(26), pad_x=px(7),
                       width=px(56))
        e = tk.Entry(box.body, textvariable=var, font=self.f_small, width=4,
                     bd=0, relief="flat", bg=t["surface_alt"], fg=t["text"],
                     insertbackground=t["accent"], highlightthickness=0,
                     justify="center")
        e.pack(fill="x")
        e.bind("<Return>", lambda ev: on_return())
        e.bind("<FocusOut>", lambda ev: on_return())
        return box

    def _on_emo_slide(self, which, val):
        try:
            iv = int(float(val))
        except (TypeError, ValueError):
            return
        if which == "win":
            self.emo_win_var.set(iv)
            self.emo_win_str.set(str(iv))
        else:
            self.emo_step_var.set(iv)
            self.emo_step_str.set(str(iv))

    def _apply_win_entry(self):
        self._apply_emo_entry("win")

    def _apply_step_entry(self):
        self._apply_emo_entry("step")

    def _apply_emo_entry(self, which):
        s_var = self.emo_win_str if which == "win" else self.emo_step_str
        i_var = self.emo_win_var if which == "win" else self.emo_step_var
        fallback = self.emo_window if which == "win" else self.emo_step
        try:
            iv = int(float(s_var.get().strip()))
        except (ValueError, AttributeError):
            iv = fallback
        iv = max(2, min(20000, iv)) if which == "win" \
            else max(1, min(5000, iv))
        s_var.set(str(iv))
        i_var.set(iv)
        self._sync_sliders()
        self._recalc_emotion()

    def _set_emo_win(self, v):
        self.emo_tuned = True
        self.emo_win_var.set(v)
        self.emo_win_str.set(str(v))
        self._sync_sliders()
        self._recalc_emotion()

    def _set_emo_step(self, v):
        self.emo_tuned = True
        self.emo_step_var.set(v)
        self.emo_step_str.set(str(v))
        self._sync_sliders()
        self._recalc_emotion()

    def _sync_sliders(self):
        """输入框 / 快捷按钮改值后，把滑块拉回同一位置。"""
        for attr, var in (("sl_win", self.emo_win_var),
                          ("sl_step", self.emo_step_var)):
            widget = getattr(self, attr, None)
            if widget is None:
                continue
            try:
                widget.set_value(int(var.get()))
            except (TypeError, ValueError, tk.TclError):
                pass

    def _recalc_emotion(self, animate=False):
        res = self.result
        if res and (res.get("emotion") or {}).get("online_sentiment"):
            return  # 在线情感弧线由 GLM 直接生成，跳过本地窗口/步长逻辑
        if not res or "emotion" not in res:
            return
        try:
            w = int(self.emo_win_var.get())
            s = int(self.emo_step_var.get())
        except (TypeError, ValueError):
            return
        w = max(2, min(20000, w))
        s = max(1, min(5000, s))
        self.emo_window = w
        self.emo_step = s
        self.emo_win_str.set(str(w))
        self.emo_step_str.set(str(s))
        emo = res["emotion"]
        curve = emotion.emotion_curve(emo, w, s)
        self.emo_curve = curve
        self._update_emo_stats(curve, emo)
        hint = ""
        if len(curve) < 2:
            hint = ("全文只有 %d 句，窗口 %d 句太大，画不出曲线 —— 请调小窗口大小"
                    % (emo["sent_count"], w))
        self.emo_chart.set_data(curve, hint, animate=animate)
        self.status_var.set("情感曲线 · 窗口 %d 句 · 步长 %d 句 · %d 个区间"
                            % (w, s, len(curve)))

    def _update_emo_stats(self, curve, emo):
        t = self.theme
        vals = {"segs": "—", "high": "—", "low": "—", "avg": "—",
                "span": "—", "yin": "—"}
        colors = {}
        if curve and emo:
            sm = emotion.emotion_summary(curve, emo)
            vals["segs"] = C.fmt_int(len(curve))
            vals["high"] = "%+.2f" % sm["high"]["value"]
            vals["low"] = "%+.2f" % sm["low"]["value"]
            vals["avg"] = "%+.2f" % sm["avg"]
            vals["span"] = "%.2f" % sm["span"]
            vals["yin"] = "%d 句" % emo["yin_total"]
            colors["high"] = t["warm"] if sm["high"]["value"] >= 0 else t["cool"]
            colors["low"] = t["warm"] if sm["low"]["value"] >= 0 else t["cool"]
            colors["avg"] = t["warm"] if sm["avg"] >= 0 else t["cool"]
        for key, lbl in self.emo_stats.items():
            try:
                lbl.configure(text=vals.get(key, "—"),
                              fg=colors.get(key, t["text"]))
            except tk.TclError:
                pass

    def _fill_emotion(self, res):
        emo = res.get("emotion") or {}
        # 在线情感弧线：由 GLM 直接生成，无需本地窗口/步长
        seg = emo.get("online_sentiment")
        if seg:
            self._render_online_emotion(seg, emo)
            return
        # 本地分支：恢复控制栏提示文案
        if hasattr(self, "emo_hint_label"):
            self.emo_hint_label.configure(text=self.emo_hint_default)
        if hasattr(self, "emo_arc_label"):
            self.emo_arc_label.configure(text="")
        # 文本太短时默认 100 句窗口画不出曲线，先自动给一个合适的窗口
        if not self.emo_tuned:
            suggest = emotion.suggest_window(emo.get("sent_count", 0))
            if suggest != self.emo_window:
                self.emo_window = suggest
                self.emo_win_var.set(suggest)
                self.emo_win_str.set(str(suggest))
                self._sync_sliders()
        self._fill_yin_list(emo)
        self._recalc_emotion(animate=True)

    def _render_online_emotion(self, seg, emo):
        """用 GLM 返回的 16 段情绪值绘制在线情感弧线。"""
        t = self.theme
        pts = [{"start": i + 1, "end": i + 1,
                "value": max(-1.0, min(1.0, float(v) / 100.0)), "yin": 0}
               for i, v in enumerate(seg)]
        self.emo_curve = pts
        # 概览数字
        try:
            sm = emotion.emotion_summary(pts, emo)
            vals = {"segs": C.fmt_int(len(pts)),
                    "high": "%+.2f" % sm["high"]["value"],
                    "low": "%+.2f" % sm["low"]["value"],
                    "avg": "%+.2f" % sm["avg"],
                    "span": "%.2f" % sm["span"],
                    "yin": "—"}
            colors = {
                "high": t["warm"] if sm["high"]["value"] >= 0 else t["cool"],
                "low": t["warm"] if sm["low"]["value"] >= 0 else t["cool"],
                "avg": t["warm"] if sm["avg"] >= 0 else t["cool"],
            }
        except Exception:
            vals = {"segs": str(len(pts)), "high": "—", "low": "—",
                    "avg": "—", "span": "—", "yin": "—"}
            colors = {}
        for key, lbl in self.emo_stats.items():
            try:
                lbl.configure(text=vals.get(key, "—"),
                              fg=colors.get(key, t["text"]))
            except tk.TclError:
                pass
        # 控制栏提示：在线模式不适用窗口/步长
        if hasattr(self, "emo_hint_label"):
            self.emo_hint_label.configure(
                text="在线模式：情感弧线由 %s 直接生成（全书 %d 段），窗口/步长不适用。"
                     % (glm_client.glm_display_name(), len(pts)))
        self._fill_yin_list(emo)
        arc = emo.get("online_arc") or {}
        if arc and hasattr(self, "emo_arc_label"):
            parts = ["全书情感走向：%s" % (arc.get("ups_downs") or "—")]
            if arc.get("shape"):
                parts.append("弧线形状：%s" % arc["shape"])
            if arc.get("comment"):
                parts.append(arc["comment"])
            tps = arc.get("turning_points") or []
            if tps:
                tp_txt = "；".join(
                    "%s（%+.0f→%+.0f）%s" % (tp.get("at") or "某处",
                        tp.get("from", 0), tp.get("to", 0),
                        tp.get("event") or "") for tp in tps[:4])
                parts.append("关键转折：" + tp_txt)
            self.emo_arc_label.configure(text=chr(10).join(parts), fg=t["accent"])
        elif hasattr(self, "emo_arc_label"):
            self.emo_arc_label.configure(text="")
        self.emo_chart.set_data(
            pts, "由 %s 在线生成 · 全书 %d 段情感弧线"
                 % (glm_client.glm_display_name(), len(pts)), xlabel_kind="seg",
            animate=True)
        self.status_var.set("情感曲线 · 在线分析（%s）· %d 段"
                           % (glm_client.glm_display_name(), len(pts)))

    def _fill_yin_list(self, emo):
        t = self.theme
        px = self.px
        area = self.yin_area
        area.clear()
        self._yin_wrap = []
        items = emo.get("yin_list") or []
        total = emo.get("yin_total", 0)
        self.yin_count_label.configure(text="阴阳句 %d" % total)
        if not items:
            tk.Label(area.inner,
                     text="未检出阴阳句 —— 全文情感表达比较直白。",
                     bg=t["surface"], fg=t["dim"], font=self.f_body,
                     anchor="w").pack(fill="x", pady=(px(6), 0))
            return
        shown = min(len(items), 40)
        if len(items) > shown:
            tk.Label(area.inner,
                     text="按可疑程度列出前 %d 条（共 %d 条）" % (shown, total),
                     bg=t["surface"], fg=t["faint"], font=self.f_small,
                     anchor="w").pack(fill="x", pady=(0, px(6)))
        for it in items[:shown]:
            row = tk.Frame(area.inner, bg=t["surface"])
            row.pack(fill="x", pady=(0, px(9)))
            ysrc = ("第%s句" % C.fmt_int(it["index"])) if it.get("index") \
                else "在线摘录"
            tk.Label(row, text=ysrc,
                     bg=t["surface"], fg=t["dim2"], font=self.f_small,
                     anchor="w", width=10).pack(side="left", anchor="n",
                                                pady=(px(1), 0))
            lbl = tk.Label(row, text=it["text"], bg=t["surface"],
                           fg=t["body"], font=self.f_body, anchor="w",
                           justify="left", wraplength=px(600))
            lbl.pack(side="left", fill="x", expand=True, padx=(0, px(10)))
            self._yin_wrap.append(lbl)
            pill = tk.Canvas(row, width=px(78), height=px(20), bd=0,
                             highlightthickness=0, bg=t["surface"])
            pill.pack(side="right", anchor="n")
            col = t["warn"]
            soft = theme._mix(t["surface"], col, 0.20 if t["dark"] else 0.13)
            border = theme._mix(t["surface"], col, 0.40 if t["dark"] else 0.34)
            theme._round_rect(pill, 0.5, 0.5, px(78) - 0.5, px(19.5), px(10),
                        fill=soft, outline=border, width=1)
            pill.create_text(px(39), px(10.5),
                             text=it["reason"].split("/")[0],
                             font=self.f_small_b,
                             fill=col if t["dark"]
                             else theme._mix(col, "#000000", 0.24))
        inner = area.inner
        inner.bind("<Configure>", self._on_yin_resize, add="+")
        self._idle(area.bind_wheel_all)
        self._idle(lambda: self._on_yin_resize_width(inner.winfo_width()))

    def _on_yin_resize(self, ev):
        self._on_yin_resize_width(ev.width)

    def _on_yin_resize_width(self, width):
        w = max(self.px(200), int(width) - self.px(180))
        for lbl in getattr(self, "_yin_wrap", []):
            try:
                lbl.configure(wraplength=w)
            except tk.TclError:
                pass

    # ---------------- 内容概览页 ----------------
    def _build_aspect_page(self, parent):
        """第六个标签页：文学鉴赏维度（离线 / 在线都渲染）。"""
        t = self.theme
        px = self.px
        self._aspect_wrap = []
        self.aspect_area = widgets.ScrollArea(parent, t)
        self.aspect_area.pack(fill="both", expand=True, pady=(px(4), 0))
        self.aspect_area.inner.bind("<Configure>",
                                    self._on_aspect_resize, add="+")

    def _on_aspect_resize(self, ev):
        w = max(self.px(240), int(ev.width) - self.px(24))
        for lbl in getattr(self, "_aspect_wrap", []):
            try:
                lbl.configure(wraplength=w)
            except tk.TclError:
                pass

    def _fill_aspects(self, res):
        t = self.theme
        px = self.px
        area = self.aspect_area
        area.clear()
        self._aspect_wrap = []
        inner = area.inner
        rows = res.get("aspects") or []
        asum = res.get("aspect_summary") or {}
        online_any = any(x.get("online") for x in rows)

        # ---- 顶部说明卡 ----
        card = tk.Frame(inner, bg=t["surface_alt"],
                        highlightbackground=t["hairline"],
                        highlightthickness=px(1))
        card.pack(fill="x", pady=(px(10), 0), padx=px(4))
        box = tk.Frame(card, bg=t["surface_alt"])
        box.pack(fill="x", padx=px(20), pady=px(16))
        tk.Label(box, text="文学鉴赏维度 · 判断一本书好坏的补充视角",
                 bg=t["surface_alt"], fg=t["text"],
                 font=self.f_h1).pack(anchor="w")
        if asum.get("text"):
            tk.Label(box, text=asum["text"], bg=t["surface_alt"],
                     fg=t["body"], font=self.f_body, anchor="w",
                     justify="left").pack(anchor="w", pady=(px(8), 0))
        src = ("由 %s 通读全书后评分" % glm_client.glm_display_name()
               if online_any else "由本地启发式模型评分")
        tk.Label(box, text="独立于五维综合评分，不改变总分与等级；%s。" % src,
                 bg=t["surface_alt"], fg=t["dim2"], font=self.f_small,
                 anchor="w", justify="left").pack(anchor="w", pady=(px(6), 0))

        # ---- 六个维度 ----
        for a in rows:
            lvl = theme._level_key(a["score"] / 100.0)
            col, soft, border, txt = theme._tone(t, lvl)
            if a is not rows[0]:
                tk.Frame(inner, height=1, bg=t["soft_line"]).pack(
                    fill="x", pady=(px(18), 0))
            blk = tk.Frame(inner, bg=t["surface"])
            blk.pack(fill="x", pady=(px(18) if a is rows[0] else px(16), 0))

            head = tk.Frame(blk, bg=t["surface"])
            head.pack(fill="x")
            tk.Label(head, text=a["name"], bg=t["surface"], fg=t["text"],
                     font=self.f_dim).pack(side="left")
            chip = tk.Canvas(head, width=px(56), height=px(22), bd=0,
                             highlightthickness=0, bg=t["surface"])
            chip.pack(side="left", padx=(px(10), 0))
            theme._round_rect(chip, 0.5, 0.5, px(56) - 0.5, px(21.5),
                        px(11), fill=soft, outline=border, width=1)
            chip.create_text(px(28), px(11.5), text=a["level"],
                             font=self.f_small_b, fill=txt)
            tk.Label(head, text="/ 100", bg=t["surface"], fg=t["faint"],
                     font=self.f_max).pack(side="right")
            tk.Label(head, text="%.1f" % a["score"], bg=t["surface"],
                     fg=col, font=self.f_dim_score).pack(
                         side="right", padx=(0, px(4)))

            bar = widgets.ScoreBar(blk, t, height=px(8), bg=t["surface"])
            bar.pack(fill="x", pady=(px(10), 0))
            bar.set(a["score"] / 100.0, col)

            if a.get("note"):
                nl = tk.Label(blk, text=a["note"], bg=t["surface"],
                              fg=t["body"], font=self.f_body, anchor="w",
                              justify="left", wraplength=px(900))
                nl.pack(fill="x", pady=(px(8), 0))
                self._aspect_wrap.append(nl)
            if a.get("online") and a.get("offline_score") is not None:
                tk.Label(blk, text="在线评分 %.1f / 离线启发式 %.1f"
                         % (a["score"], a["offline_score"]),
                         bg=t["surface"], fg=t["dim2"],
                         font=self.f_small).pack(anchor="w", pady=(px(4), 0))
            for e in (a.get("evidence") or []):
                tk.Label(blk, text="· %s" % str(e), bg=t["surface"],
                         fg=t["dim2"], font=self.f_small, anchor="w",
                         justify="left", wraplength=px(900)).pack(
                             anchor="w", pady=(px(2), 0))
                self._aspect_wrap.append(blk.winfo_children()[-1])

        self._idle(area.bind_wheel_all)
        self._idle(lambda: self._on_aspect_resize_width(
            inner.winfo_width()))

    def _on_aspect_resize_width(self, width):
        w = max(self.px(240), int(width) - self.px(24))
        for lbl in getattr(self, "_aspect_wrap", []):
            try:
                lbl.configure(wraplength=w)
            except tk.TclError:
                pass

    # ---------------- 角度地图页 ----------------
    def _build_angle_page(self, parent):
        """第三个标签页：评价角度地图（8 大角度 / 40+ 指标）。"""
        t = self.theme
        px = self.px
        self._angle_wrap = []
        self.angle_area = widgets.ScrollArea(parent, t)
        self.angle_area.pack(fill="both", expand=True, pady=(px(4), 0))
        self.angle_area.inner.bind("<Configure>", self._on_angle_resize,
                                   add="+")

    def _on_angle_resize(self, ev):
        self._on_angle_resize_width(ev.width)

    def _on_angle_resize_width(self, width):
        w = max(self.px(240), int(width) - self.px(24))
        for lbl in getattr(self, "_angle_wrap", []):
            try:
                lbl.configure(wraplength=w)
            except tk.TclError:
                pass

    def _fill_angles(self, res):
        """渲染「评价角度地图」：说明卡 + 雷达 + 八角度明细（可折叠指标表）。"""
        t = self.theme
        px = self.px
        area = self.angle_area
        area.clear()
        self._angle_wrap = []
        inner = area.inner
        amap = res.get("angles") or {}
        rows = amap.get("angles") or []
        if not rows:
            tk.Label(inner, text="没有可用的角度数据", bg=t["surface"],
                     fg=t["dim"], font=self.f_body).pack(pady=px(60))
            return

        # ---- 顶部说明卡 ----
        card = tk.Frame(inner, bg=t["surface_alt"],
                        highlightbackground=t["hairline"],
                        highlightthickness=px(1))
        card.pack(fill="x", pady=(px(10), 0), padx=px(4))
        box = tk.Frame(card, bg=t["surface_alt"])
        box.pack(fill="x", padx=px(20), pady=px(16))
        tk.Label(box, text="评价角度地图 · 这本书是从哪些角度被判断的",
                 bg=t["surface_alt"], fg=t["text"],
                 font=self.f_h1).pack(anchor="w")
        note = amap.get("note") or ""
        if note:
            lbl = tk.Label(box, text=note, bg=t["surface_alt"], fg=t["body"],
                           font=self.f_body, anchor="w", justify="left",
                           wraplength=px(880))
            lbl.pack(fill="x", pady=(px(8), 0))
            self._angle_wrap.append(lbl)
        sub = ("共 %d 个大角度、%d 个可解释指标 —— 往下滑可以看到每个指标的"
               "原始数值、取分区间和它的出处。" % (len(rows), ANG.metric_count()))
        lbl2 = tk.Label(box, text=sub, bg=t["surface_alt"], fg=t["dim"],
                        font=self.f_small, anchor="w", justify="left",
                        wraplength=px(880))
        lbl2.pack(fill="x", pady=(px(6), 0))
        self._angle_wrap.append(lbl2)
        lbl3 = tk.Label(box, text=ANG.intro_text(), bg=t["surface_alt"],
                        fg=t["dim2"], font=self.f_small,
                        anchor="w", justify="left", wraplength=px(880))
        lbl3.pack(fill="x", pady=(px(2), 0))
        self._angle_wrap.append(lbl3)

        # ---- 评分概览：环形角度分 + 权重彩带 + 最强 / 最弱 ----
        self._angle_overview(inner, amap)

        # ---- 雷达 + 总览表 左右布局 ----
        duo = tk.Frame(inner, bg=t["surface"])
        duo.pack(fill="x", pady=(px(14), 0), padx=px(4))

        left = tk.Frame(duo, bg=t["surface"])
        left.pack(side="left", fill="both", expand=False)
        radar_w = px(330)
        self.angle_radar = widgets.AngleRadar(left, t, {
            "small": self.f_small, "small_b": self.f_small_b,
            "body": self.f_body}, px, bg=t["surface"], height=radar_w)
        self.angle_radar.configure(width=radar_w)
        self.angle_radar.pack()
        axes = [(a["short"], a["score"] if a["score"] is not None else 0.0,
                 a["name"]) for a in rows]
        self.angle_radar.set_data(axes, animate=True)

        right = tk.Frame(duo, bg=t["surface"])
        right.pack(side="left", fill="both", expand=True, padx=(px(18), 0))
        tk.Label(right, text="角度总览", bg=t["surface"], fg=t["text"],
                 font=self.f_dim).pack(anchor="w")
        for a in rows:
            self._angle_row(right, a)
        self._idle(lambda: self.angle_radar.draw())

        # ---- 每个角度的指标明细 ----
        tk.Frame(inner, height=1, bg=t["soft_line"]).pack(
            fill="x", pady=(px(20), 0))
        tk.Label(inner, text="逐角度明细（点开看每个指标怎么算的）",
                 bg=t["surface"], fg=t["text"], font=self.f_h1).pack(
                     anchor="w", pady=(px(14), 0), padx=px(4))
        for a in rows:
            self._angle_block(inner, a)

        self._idle(area.bind_wheel_all)
        self._idle(lambda: self._on_angle_resize_width(
            inner.winfo_width()))

    def _angle_overview(self, parent, amap):
        """角度总览卡：环形总分 + 权重彩带 + 最强 / 最弱角度的落点。"""
        t = self.theme
        px = self.px
        rows = amap.get("angles") or []
        total = amap.get("score") or 0.0
        best = amap.get("best")
        worst = amap.get("worst")

        card = tk.Frame(parent, bg=t["surface"])
        card.pack(fill="x", pady=(px(16), 0), padx=px(4))

        ring_w = widgets.ScoreRing(
            card, t, {"score": (self.font, 22, "bold"), "small": self.f_small},
            px, size=px(120), bg=t["surface"])
        ring_w.pack(side="left")
        lvl = theme._level_key(total / 100.0) if total else None
        ring_col = t[lvl] if lvl else t["dim2"]
        ring_w.set_value(total, color=ring_col, caption="角度总分",
                         sub="/ 100", animate=True)

        mid = tk.Frame(card, bg=t["surface"])
        mid.pack(side="left", fill="both", expand=True,
                 padx=(px(18), px(10)))
        tk.Label(mid, text="八个角度的权重分布（越宽代表这个角度越影响总分）",
                 bg=t["surface"], fg=t["dim"], font=self.f_small,
                 anchor="w").pack(fill="x")
        # 权重彩带：同一色系按角度深浅递进，避免八个杂色互相打架
        items = [(a["short"], a["weight"],
                  theme._mix(t["accent"], t["accent_hover"],
                             0.12 + 0.10 * i))
                 for i, a in enumerate(rows)]
        self.angle_weights = widgets.StackedBar(mid, t, px, height=px(12),
                                                bg=t["surface"], labels=True)
        # StackedBar 的悬停提示画在顶边之上、角度名画在底边之下，需额外留出高度
        self.angle_weights.configure(height=px(44))
        self.angle_weights.pack(fill="x", pady=(px(14), px(12)))
        self.angle_weights.set_data(items, animate=True)

        tips = []
        if best:
            tips.append(("最强角度", best["name"],
                         "%.1f" % (best["score"] * 100), t["ok"]))
        if worst and (not best or worst["key"] != best["key"]):
            tips.append(("最弱角度", worst["name"],
                         "%.1f" % (worst["score"] * 100), t["warn"]))
        tiprow = tk.Frame(mid, bg=t["surface"])
        tiprow.pack(fill="x")
        for i, (tag, name, val, col) in enumerate(tips):
            box = tk.Frame(tiprow, bg=t["surface"])
            box.pack(side="left", fill="x", expand=True,
                     padx=(0, px(8) if i == 0 else 0))
            tk.Label(box, text=tag, bg=t["surface"], fg=t["faint"],
                     font=self.f_small, anchor="w").pack(fill="x")
            line = tk.Frame(box, bg=t["surface"])
            line.pack(fill="x")
            tk.Label(line, text=name, bg=t["surface"], fg=t["text"],
                     font=self.f_small_b, anchor="w").pack(side="left")
            tk.Label(line, text=val, bg=t["surface"], fg=col,
                     font=self.f_small_b).pack(side="left",
                                               padx=(px(8), 0))

        tk.Frame(parent, height=1, bg=t["soft_line"]).pack(
            fill="x", pady=(px(18), 0))

    def _angle_row(self, parent, a):
        """总览表里的一行：名字 + 迷你条 + 分数 + 等级。"""
        t = self.theme
        px = self.px
        sc = a.get("score")
        row = tk.Frame(parent, bg=t["surface"])
        row.pack(fill="x", pady=(px(7), 0))
        tk.Label(row, text=a["short"], bg=t["surface"],
                 fg=t["body"], font=self.f_small, width=4,
                 anchor="w").pack(side="left")
        bar = widgets.ScoreBar(row, t, height=px(6), bg=t["surface"])
        bar.pack(side="left", fill="x", expand=True, padx=(px(6), px(8)))
        if sc is None:
            bar.set(0.0, t["faint"])
            val = "—"
            col = t["dim2"]
        else:
            col, _soft, _bd, _tx = theme._tone(
                t, theme._level_key(sc))
            bar.set(sc, col)
            val = "%.0f" % (sc * 100)
        tk.Label(row, text=val, bg=t["surface"], fg=col,
                 font=self.f_small_b, width=3, anchor="e").pack(side="left")
        tk.Label(row, text=a["level"], bg=t["surface"], fg=t["dim2"],
                 font=self.f_small, width=3, anchor="e").pack(
                     side="left", padx=(px(6), px(6)))

    def _angle_block(self, parent, a):
        """单个角度的详细块：头部 + 说明 + 可展开的指标表。"""
        t = self.theme
        px = self.px
        sc = a.get("score")
        lvl = theme._level_key(sc) if sc is not None else "bad"
        col, soft, border, txt = theme._tone(t, lvl) if sc is not None \
            else (t["dim2"], t["surface_alt"], t["hairline"], t["dim2"])

        tk.Frame(parent, height=1, bg=t["soft_line"]).pack(
            fill="x", pady=(px(16), 0))
        blk = tk.Frame(parent, bg=t["surface"])
        blk.pack(fill="x", pady=(px(14), 0), padx=px(4))

        head = tk.Frame(blk, bg=t["surface"])
        head.pack(fill="x")
        tk.Label(head, text=a["name"], bg=t["surface"], fg=t["text"],
                 font=self.f_dim).pack(side="left")
        chip = tk.Canvas(head, width=px(56), height=px(22), bd=0,
                         highlightthickness=0, bg=t["surface"])
        chip.pack(side="left", padx=(px(10), 0))
        theme._round_rect(chip, 0.5, 0.5, px(56) - 0.5, px(21.5), px(11),
                          fill=soft, outline=border, width=1)
        chip.create_text(px(28), px(11.5), text=a["level"],
                         font=self.f_small_b, fill=txt)
        tk.Label(head, text="权重 %.0f%%" % (a["weight"] * 100),
                 bg=t["surface"], fg=t["faint"],
                 font=self.f_small).pack(side="right", padx=(0, px(10)))
        tk.Label(head, text=("%.1f" % (sc * 100)) if sc is not None else "—",
                 bg=t["surface"], fg=col, font=self.f_dim_score).pack(
                     side="right", padx=(0, px(4)))

        bar = widgets.ScoreBar(blk, t, height=px(8), bg=t["surface"])
        bar.pack(fill="x", pady=(px(10), 0))
        bar.set(sc if sc is not None else 0.0, col)

        dl = tk.Label(blk, text=a["desc"], bg=t["surface"], fg=t["dim"],
                      font=self.f_small, anchor="w", justify="left",
                      wraplength=px(880))
        dl.pack(fill="x", pady=(px(8), 0))
        self._angle_wrap.append(dl)
        if a.get("note"):
            nl = tk.Label(blk, text=a["note"], bg=t["surface"], fg=t["body"],
                          font=self.f_body, anchor="w", justify="left",
                          wraplength=px(880))
            nl.pack(fill="x", pady=(px(4), 0))
            self._angle_wrap.append(nl)

        # 指标清单：每行 = 指标名 / 原始数值 / 得分条 / 分数，下面一行写清口径
        tbl = tk.Frame(blk, bg=t["surface"])
        tbl.pack(fill="x", pady=(px(6), px(2)))
        head_line = tk.Frame(tbl, bg=t["surface"])
        head_line.pack(fill="x", padx=(px(2), px(42)))
        tk.Label(head_line, text="指标", bg=t["surface"], fg=t["faint"],
                 font=self.f_small_b, anchor="w").pack(side="left")
        tk.Label(head_line, text="原始数值 · 得分（满分 100）", bg=t["surface"],
                 fg=t["faint"], font=self.f_small_b).pack(side="right")

        for ri, it in enumerate(a.get("metrics") or []):
            why = it.get("what") or ""
            how = it.get("how") or ""
            ref = it.get("ref") or ""
            sub = why
            if how:
                sub = ("%s 算法：%s" % (why, how)).strip()
            if ref:
                sub = "%s · 出处：%s" % (sub, ref)
            row = widgets.MetricRow(tbl, t, px, it, stripe=(ri % 2 == 1),
                                    sub=sub.strip(), wrap=px(760),
                                    on_click=self._show_metric_detail,
                                    animate=True)
            row.pack(fill="x", padx=px(2), pady=(px(1), px(1)))
            if row.lbl_sub is not None:
                self._angle_wrap.append(row.lbl_sub)

    def _show_metric_detail(self, item):
        """点指标行：弹出这个指标的完整口径（数值、得分、算法、出处）。"""
        sc = item.get("score")
        lvl = item.get("level") or "无数据"
        lines = [
            "指标：%s" % item.get("name", ""),
            "原始数值：%s" % (item.get("value_text") or "—"),
            "得分：%s（%s）" % ("—" if sc is None else "%.1f / 100" % (sc * 100),
                             lvl),
            "",
            "在评什么：%s" % (item.get("what") or "—"),
            "",
            "怎么算：%s" % (item.get("how") or "—"),
            "",
            "出处：%s" % (item.get("ref") or "—"),
        ]
        if sc is None:
            lines.append("")
            lines.append("说明：样本太短，这个指标的取分区间不适用，所以不参与打分。")
        messagebox.showinfo("指标口径 · %s" % item.get("name", ""),
                            "\n".join(lines))

    def _build_content_page(self, parent):
        t = self.theme
        px = self.px
        self._content_wrap = []
        self.content_area = widgets.ScrollArea(parent, t)
        self.content_area.pack(fill="both", expand=True, pady=(px(4), 0))
        # 窗口变窄时按实际宽度重排长文本，避免右侧被裁掉
        self.content_area.inner.bind("<Configure>",
                                     self._on_content_resize, add="+")

    def _on_content_resize(self, ev):
        w = max(self.px(240), int(ev.width) - self.px(24))
        for lbl in getattr(self, "_content_wrap", []):
            try:
                lbl.configure(wraplength=w)
            except tk.TclError:
                pass

    # ---- 小节标题 ----
    def _content_section(self, parent, title, sub=""):
        t = self.theme
        px = self.px
        head = tk.Frame(parent, bg=t["surface"])
        head.pack(fill="x", pady=(px(26), px(12)))
        bar = tk.Frame(head, bg=t["accent"], width=px(3), height=px(15))
        bar.pack(side="left", padx=(0, px(9)))
        bar.pack_propagate(False)
        tk.Label(head, text=title, bg=t["surface"], fg=t["text"],
                 font=self.f_h2, anchor="w").pack(side="left")
        if sub:
            tk.Label(head, text=sub, bg=t["surface"], fg=t["faint"],
                     font=self.f_small, anchor="w"
                     ).pack(side="left", padx=(px(10), 0), pady=(px(3), 0))

    def _fill_content(self, res):
        t = self.theme
        px = self.px
        area = self.content_area
        area.clear()
        self._content_wrap = []
        inner = area.inner
        content = res.get("content") or {}

        # ===== 精彩度判断 =====
        wonder = res.get("wonder")
        if wonder:
            self._content_wonder(inner, wonder)

        # ===== 主要人物 =====
        online = content.get("online")
        self._content_section(
            inner, "主要人物",
            "%s 在线整理" % glm_client.glm_display_name() if online else "对白归因 + 出现频次 · 机器初稿")
        self._content_characters(inner, content.get("characters") or [])

        # ===== 全书摘要 =====
        self._content_section(
            inner, "全书摘要",
            "%s 在线概括" % glm_client.glm_display_name() if online else "开端 / 发展 / 结局 · 机器初稿")
        self._content_overview(inner, content)

        self._idle(area.bind_wheel_all)

    # ---- 精彩度卡片 ----
    def _content_wonder(self, parent, w):
        t = self.theme
        px = self.px
        tone = {"good": "ok", "accent": "accent", "mid": "mid",
                "low": "warn"}.get(w.get("tone"), "dim")
        colr = t[tone]

        card = tk.Frame(parent, bg=t["surface_alt"],
                        highlightbackground=t["hairline"],
                        highlightthickness=px(1))
        card.pack(fill="x", pady=(px(6), 0))

        top = tk.Frame(card, bg=t["surface_alt"])
        top.pack(fill="x", padx=px(24), pady=(px(22), px(18)))

        left = tk.Frame(top, bg=t["surface_alt"])
        left.pack(side="left", padx=(0, px(26)))
        tk.Label(left, text="精彩度", bg=t["surface_alt"], fg=t["dim2"],
                 font=self.f_small).pack(anchor="w")
        num = tk.Frame(left, bg=t["surface_alt"])
        num.pack(anchor="w")
        tk.Label(num, text="%.0f" % w["score"], bg=t["surface_alt"], fg=colr,
                 font=self.f_wonder).pack(side="left")
        tk.Label(num, text="/100", bg=t["surface_alt"], fg=t["dim2"],
                 font=self.f_max).pack(side="left", padx=(px(3), 0),
                                        pady=(px(16), 0))

        right = tk.Frame(top, bg=t["surface_alt"])
        right.pack(side="left", fill="both", expand=True)
        hd = tk.Frame(right, bg=t["surface_alt"])
        hd.pack(fill="x")
        tk.Label(hd, text=w["level"], bg=colr, fg="#FFFFFF",
                 font=self.f_chip, padx=px(11), pady=px(4)).pack(side="left")
        tk.Label(hd, text="读起来是否让人停不下来", bg=t["surface_alt"],
                 fg=t["faint"], font=self.f_small
                 ).pack(side="left", padx=(px(10), 0))
        tk.Label(right, text=w["comment"], bg=t["surface_alt"], fg=t["body"],
                 font=self.f_para, anchor="w", justify="left",
                 wraplength=px(500)).pack(fill="x", pady=(px(10), 0))

        # 五维细分（本地词典模型才有；在线分析由 GLM 直接给出结论，不展示子分）
        if not w.get("online"):
            subs = [("情感起伏", "swing"), ("情感强度", "intensity"),
                    ("冲突张力", "tension"), ("对话生动", "dialogue"),
                    ("节奏变化", "pacing")]
            bars = tk.Frame(card, bg=t["surface_alt"])
            bars.pack(fill="x", padx=px(24), pady=(0, px(18)))
            for i, (label, key) in enumerate(subs):
                cf = tk.Frame(bars, bg=t["surface_alt"])
                cf.pack(side="left", fill="x", expand=True,
                        padx=(0 if i == 0 else px(14), 0))
                r = tk.Frame(cf, bg=t["surface_alt"])
                r.pack(fill="x")
                tk.Label(r, text=label, bg=t["surface_alt"], fg=t["dim"],
                         font=self.f_small).pack(side="left")
                v = max(0.0, min(1.0, w.get(key, 0.0) or 0.0))
                tk.Label(r, text="%d" % round(v * 100), bg=t["surface_alt"],
                         fg=t["dim2"], font=self.f_small).pack(side="right")
                trk = tk.Frame(cf, bg=t["track"], height=px(4))
                trk.pack(fill="x", pady=(px(6), 0))
                trk.pack_propagate(False)
                if v > 0:
                    tk.Frame(trk, bg=colr).place(x=0, y=0, relwidth=v,
                                                 relheight=1.0)

        # 判断理由
        if w.get("reasons"):
            tk.Frame(card, height=1, bg=t["hairline"]).pack(
                fill="x", padx=px(24))
            rs = tk.Frame(card, bg=t["surface_alt"])
            rs.pack(fill="x", padx=px(24), pady=(px(16), px(20)))
            for reason in w["reasons"]:
                row = tk.Frame(rs, bg=t["surface_alt"])
                row.pack(fill="x", pady=(0, px(7)))
                tk.Label(row, text="•", bg=t["surface_alt"], fg=colr,
                         font=self.f_para).pack(side="left",
                                                padx=(px(2), px(9)))
                tk.Label(row, text=reason, bg=t["surface_alt"], fg=t["body"],
                         font=self.f_para, anchor="w", justify="left",
                         wraplength=px(560)
                         ).pack(side="left", fill="x", expand=True)

    # ---- 人物卡片 ----
    def _content_characters(self, parent, chars):
        t = self.theme
        px = self.px
        if not chars:
            lab = tk.Label(parent, text="这段文本里没有稳定的对白 / 姓名线索，"
                                        "没能抽出人物。散文、说明文，或人名不带"
                                        "常见姓氏时常见。",
                           bg=t["surface"], fg=t["dim"], font=self.f_para,
                           anchor="w", justify="left", wraplength=px(600))
            lab.pack(fill="x")
            self._content_wrap.append(lab)
            return
        show = chars[:10]
        maxm = max([c["mentions"] for c in show] or [1]) or 1
        grid = tk.Frame(parent, bg=t["surface"])
        grid.pack(fill="x")
        grid.columnconfigure(0, weight=1, uniform="charcard")
        grid.columnconfigure(1, weight=1, uniform="charcard")
        for i, c in enumerate(show):
            self._char_card(grid, c, i // 2, i % 2, maxm)

    def _char_card(self, grid, c, r, col, maxm):
        t = self.theme
        px = self.px
        card = tk.Frame(grid, bg=t["surface_alt"],
                        highlightbackground=t["hairline"],
                        highlightthickness=px(1))
        card.grid(row=r, column=col, sticky="nsew",
                  padx=(0 if col == 0 else px(12), 0), pady=(0, px(12)))
        box = tk.Frame(card, bg=t["surface_alt"])
        box.pack(fill="x", padx=px(15), pady=px(14))

        head = tk.Frame(box, bg=t["surface_alt"])
        head.pack(fill="x")
        av = tk.Canvas(head, width=px(30), height=px(30), bg=t["surface_alt"],
                       bd=0, highlightthickness=0)
        av.pack(side="left", padx=(0, px(11)))
        theme._round_rect(av, 0, 0, px(30), px(30), px(15),
                    fill=t["accent_soft"], outline="")
        av.create_text(px(15), px(15), text=(c["name"] or "?")[0],
                       fill=t["accent_text"], font=self.f_h2)
        nm = tk.Frame(head, bg=t["surface_alt"])
        nm.pack(side="left", fill="x", expand=True)
        tk.Label(nm, text=c["name"], bg=t["surface_alt"], fg=t["text"],
                 font=self.f_h2, anchor="w").pack(fill="x")
        if c.get("role"):
            sub = c["role"]
        else:
            sub = "对白 %d 次 · 提及 %d 次" % (c["speak"], c["mentions"])
        tk.Label(nm, text=sub, bg=t["surface_alt"], fg=t["dim2"],
                 font=self.f_small, anchor="w").pack(fill="x",
                                                     pady=(px(2), 0))

        # 提及频次条：在线分析没有频次数据，略去
        if not c.get("role") and c["mentions"] > 0:
            ratio = min(1.0, c["mentions"] / float(maxm))
            bar = tk.Frame(box, bg=t["track"], height=px(3))
            bar.pack(fill="x", pady=(px(11), 0))
            bar.pack_propagate(False)
            if ratio > 0:
                tk.Frame(bar, bg=t["accent"]).place(x=0, y=0, relwidth=ratio,
                                                    relheight=1.0)

    # ---- 全书摘要 ----
    def _content_overview(self, parent, content):
        t = self.theme
        px = self.px
        gist = (content.get("gist") or "").strip()
        acts = [a for a in (content.get("acts") or []) if a.get("text")]
        if not gist and not acts:
            tk.Label(parent, text="文本过短，没有足够的句子来生成摘要。",
                     bg=t["surface"], fg=t["dim"], font=self.f_para,
                     anchor="w").pack(fill="x")
            return

        box = tk.Frame(parent, bg=t["surface"])
        box.pack(fill="x")

        # 一句总览（字数 / 章数 / 核心人物），基于真实统计
        if gist:
            lead = tk.Frame(box, bg=t["accent_soft"])
            lead.pack(fill="x", pady=(0, px(18)))
            lab = tk.Label(lead, text=gist, bg=t["accent_soft"],
                           fg=t["accent_text"], font=self.f_para, anchor="w",
                           justify="left", wraplength=px(630))
            lab.pack(fill="x", padx=px(14), pady=px(11))
            self._content_wrap.append(lab)

        for a in acts:
            blk = tk.Frame(box, bg=t["surface"])
            blk.pack(fill="x", pady=(0, px(18)))
            head = tk.Frame(blk, bg=t["surface"])
            head.pack(fill="x", pady=(0, px(7)))
            tk.Label(head, text=a["label"], bg=t["surface_alt"],
                     fg=t["dim"], font=self.f_small_b, padx=px(9),
                     pady=px(3)).pack(side="left")
            lab = tk.Label(blk, text=a["text"], bg=t["surface"],
                           fg=t["body"], font=self.f_para, anchor="w",
                           justify="left", wraplength=px(630))
            lab.pack(fill="x")
            self._content_wrap.append(lab)

        if content.get("online"):
            note_text = ("以上人物与摘要由 %s 在线分析生成，机器整理仅供参考；"
                         "如需逐句查证可关闭联网退回本地分析。" % glm_client.glm_display_name())
        else:
            note_text = ("摘要按「开端 / 发展 / 结局」从原文抽取代表性句子，"
                         "用来快速把握骨架，不代表完整情节。")
        note = tk.Label(parent, text=note_text,
                        bg=t["surface"], fg=t["faint"], font=self.f_small,
                        anchor="w", justify="left", wraplength=px(620))
        note.pack(fill="x", pady=(px(2), 0))
        self._content_wrap.append(note)

    # ---------------- 导出 ----------------
    def copy_report(self):
        if not self.result:
            messagebox.showinfo("提示", "还没有可复制的报告，请先分析一本书。")
            return
        self.clipboard_clear()
        self.clipboard_append(self.result["report"])
        self.status_var.set("报告已复制到剪贴板")

    def export_report(self):
        if not self.result:
            messagebox.showinfo("提示", "还没有可导出的报告，请先分析一本书。")
            return
        base = os.path.splitext(os.path.basename(self.result["name"]))[0]
        init_dir = os.path.dirname(self.result["file"]) if self.result["file"] \
            else os.getcwd()
        path = filedialog.asksaveasfilename(
            title="导出分析报告", initialdir=init_dir,
            initialfile="%s_质量分析报告.md" % base, defaultextension=".md",
            filetypes=[("Markdown", "*.md"), ("文本文件", "*.txt")])
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8-sig", newline="\n") as fh:
                fh.write(self.result["report"])
        except OSError as exc:
            messagebox.showerror("导出失败", str(exc))
            return
        self.status_var.set("报告已导出：%s" % path)
        if messagebox.askyesno("导出成功", "报告已保存到：\n%s\n\n现在打开它吗？" % path):
            try:
                os.startfile(path)  # noqa: 仅 Windows
            except Exception:
                pass

    # ---------------- 帮助 ----------------
    def show_about(self):
        messagebox.showinfo(
            "评分说明",
            "书评官 BookJudge v%s\n\n"
            "评分模型（满分 100）：\n"
            "  · 结构完整（20）章节划分、分段是否合理\n"
            "  · 文采词汇（20）用字丰富度（Heaps 定律校正）\n"
            "  · 可读易读（20）平均句长、长句比例、标点节奏\n"
            "  · 文本规范（20）乱码、广告灌水、标点滥用\n"
            "  · 原创不注水（20）滑窗重复率、复读句、重复段落\n\n"
            "等级：88+ 优秀 / 76+ 良好 / 64+ 中上 / 50+ 一般 / 36+ 较差 / 更差\n\n"
            "情感曲线：\n"
            "  · 先给每一句算一个情感值（内置中文情感词典 + 否定/程度修正）\n"
            "  · 再用「窗口 / 步长」在句序列上滑动，取窗口均值连成折线\n"
            "  · 窗口越大越平滑（看大势），越小越灵敏（看起伏），可自由调整\n"
            "  · 阴阳句：明褒实贬、反问带刺、褒贬混用、语气表里不一的句子\n\n"
            "全书情感走向（在线）：\n"
            "  · 覆盖全书各阶段均匀取样，按开端/铺垫/发展/高潮/转折/结局还\n"
            "    原情节，判断是否跌宕起伏并列出关键转折点，不再只看头尾\n"
            "  · 阴阳句在线结果需为原文逐字摘录，逐条校验并与本地结果合并\n\n"
            "文学鉴赏维度（离线 + 在线）：\n"
            "  · 情节张力 / 人物塑造 / 场景质感 / 主题立意 / 情感共鸣 / 叙事节奏\n"
            "  · 作为补充视角，独立呈现，不改变五维总分与等级\n\n"
            "内容概览（本地启发式，机器初稿）：\n"
            "  · 精彩度：情感起伏 + 情感强度 + 冲突张力 + 对话生动 + 节奏变化，\n"
            "    判断这本书读起来精不精彩、容不容易让人读下去\n"
            "  · 主要人物：从对白归因（引号前后的说话人）+ 出现频次 + 主语位置\n"
            "    三路交叉验证抽取，散文 / 说明文可能抽不到\n"
            "  · 全书摘要：按「开端 / 发展 / 结局」三段，各取原文里最有代表性的\n"
            "    叙述句，覆盖全书脉络；遇到对白片段会自动只保留叙述部分\n\n"
            "提示：本评分、情感值与精彩度都是启发式统计结果，通俗小说与严肃文学"
            "的标准不同，请结合内容本身判断。\n\n"
            "快捷键：Ctrl+1~7 切换标签页；右上角可切换浅色 / 深色主题。"
            % C.VERSION)


def main_gui(initial_file=None, selftest=False):
    """启动图形界面；selftest=True 时不弹窗，仅渲染后返回分析结果。"""
    theme._enable_hidpi()
    BookJudgeApp.initial_file = initial_file
    BookJudgeApp.selftest = selftest
    app = BookJudgeApp()
    if BookJudgeApp.selftest:
        app.withdraw()
        app.update()
        res = analyzer.analyze_text(C.SELFTEST_TEXT, "", "内置文本", online=False)
        app.render(res)
        app.update()
        app.destroy()
        return res
    app.mainloop()
    return None
