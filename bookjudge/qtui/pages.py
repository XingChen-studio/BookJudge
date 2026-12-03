# -*- coding: utf-8 -*-
"""七个内容页面：维度得分、角度地图、内容概览、情感曲线、诊断建议、报告原文、鉴赏维度。"""
from __future__ import annotations

import os

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (QDialog, QFileDialog, QFrame, QGridLayout,
                               QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit,
                               QSizePolicy, QVBoxLayout, QWidget)

from qfluentwidgets import (ComboBox, InfoBar, InfoBarPosition, PlainTextEdit,
                            PrimaryPushButton, PushButton, SpinBox,
                            TransparentPushButton, isDarkTheme, qconfig)

from .. import emotion as EMO
from . import charts, theme as T, widgets
from .widgets import (BulletList, Card, ChartScroll, Divider, LevelChip, MetricRow,
                      MiniBar, Page, SectionTitle, StatTile, Themed, font)


class Txt(QLabel, Themed):
    """跟随主题变色的文本标签。"""

    def __init__(self, text="", px=13, bold=False, key="body", wrap=False, parent=None):
        super().__init__(text, parent)
        self._px = px
        self._bold = bold
        self._key = key
        self.setFont(font(px, bold))
        if wrap:
            self.setWordWrap(True)
        self.track_theme()
        self._restyle()

    def _theme_changed(self, *_):
        self._restyle()

    def _restyle(self):
        self.setFont(font(self._px, self._bold))
        self.setStyleSheet("color:%s;background:transparent;" % T.hex_of(self._key))


class MetricDialog(QDialog):
    """指标口径弹窗：这个指标在评什么、怎么算、出处。"""

    def __init__(self, item, parent=None):
        super().__init__(parent)
        self.setWindowTitle("指标口径 · %s" % item.get("name", ""))
        self.setMinimumWidth(560)
        dark = isDarkTheme()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 22, 24, 20)
        lay.setSpacing(10)

        name = Txt(item.get("name") or "—", 17, True, "text", True)
        lay.addWidget(name)
        sc = item.get("score")
        head = QHBoxLayout()
        head.setSpacing(10)
        head.addWidget(Txt("原始数值 %s" % (item.get("value_text") or "—"), 12.5, False, "dim"))
        head.addStretch(1)
        if sc is not None:
            head.addWidget(Txt("得分 %.1f / 100" % (float(sc) * 100), 13, True, "text"))
            head.addWidget(LevelChip(item.get("level") or "—"))
        lay.addLayout(head)

        lay.addWidget(Divider())
        for title, value in (("在评什么", item.get("what")), ("怎么算", item.get("how")), ("出处", item.get("ref"))):
            if not value:
                continue
            t = Txt(title, 11.5, True, "dim")
            lay.addWidget(t)
            v = Txt(str(value), 12.5, False, "body", True)
            v.setTextInteractionFlags(Qt.TextSelectableByMouse)
            lay.addWidget(v)

        if sc is None:
            lay.addWidget(Txt("样本太短或该指标不适用，本次不参与打分。", 12, False, "warn", True))

        lay.addSpacing(4)
        btn = QHBoxLayout()
        btn.addStretch(1)
        ok = PushButton("知道了", self)
        ok.clicked.connect(self.accept)
        btn.addWidget(ok)
        lay.addLayout(btn)


class BasePage(Page):
    """所有内容页的骨架：标题 + 说明 + 滚动区。"""

    page_title = ""
    page_sub = ""

    def __init__(self, parent=None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(26, 16, 8, 10)
        outer.setSpacing(10)

        head = QVBoxLayout()
        head.setSpacing(3)
        self.lbl_title = Txt(self.page_title, 23, True, "text")
        head.addWidget(self.lbl_title)
        if self.page_sub:
            self.lbl_sub = Txt(self.page_sub, 12.5, False, "dim", True)
            head.addWidget(self.lbl_sub)
        outer.addLayout(head)

        self.scroll = ChartScroll(self)
        outer.addWidget(self.scroll, 1)
        self.res = None

    def update_result(self, res):
        self.res = res
        self.scroll.clear()
        try:
            self.build(res)
        except Exception as exc:  # 单页出错不该拖垮整个界面
            box = Card("这一页渲染出错了")
            box.add(Txt("%s: %s" % (type(exc).__name__, exc), 12.5, False, "bad", True))
            self.scroll.add(box)
        self.scroll.col.addStretch(1)

    def build(self, res):
        raise NotImplementedError


def _kv_row(label, value, note=""):
    """一行三列信息：名称 / 数值 / 说明。"""
    row = QWidget()
    lay = QHBoxLayout(row)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(14)
    a = Txt(label, 12.5, False, "body")
    a.setFixedWidth(150)
    lay.addWidget(a, 0, Qt.AlignTop)
    b = Txt(value, 12.5, True, "text")
    b.setFixedWidth(150)
    lay.addWidget(b, 0, Qt.AlignTop)
    if note:
        c = Txt(note, 12, False, "dim", True)
        c.setMaximumWidth(560)
        lay.addWidget(c, 1, Qt.AlignTop)
    else:
        lay.addStretch(1)
    return row


class DetailPage(BasePage):
    page_title = "维度得分 · 五维评分"
    page_sub = "结构、文采、可读、规范、原创五个维度各 20 分，合计 100 分。"

    def build(self, res):
        g = res.get("grade") or {}
        col = T.level_color(g.get("title", "").split(" · ")[0] if " · " in g.get("title", "") else None)

        top = Card()
        row = QHBoxLayout()
        row.setSpacing(22)
        ring = charts.ScoreRing(size=168)
        ring.set_value(res.get("total") or 0, color=g.get("color"), caption="综合评分", sub="满分 100")
        row.addWidget(ring, 0, Qt.AlignTop)

        side = QVBoxLayout()
        side.setSpacing(6)
        side.addWidget(Txt(g.get("code") or "—", 34, True, "text"))
        side.addWidget(Txt(g.get("title") or "—", 15, True, "body"))
        side.addWidget(Txt(g.get("comment") or "", 12.5, False, "dim", True))
        side.addStretch(1)
        stat = QHBoxLayout()
        stat.setSpacing(26)
        w = res.get("wonder") or {}
        for label, val in (("字数", "%d" % (res.get("stats", {}).get("chars") or 0)),
                           ("情感基调", w.get("level") or "—"),
                           ("阅读时长", "约 %.0f 分钟" % (res.get("stats", {}).get("read_minutes") or 0))):
            t = StatTile(label, val)
            t.setMinimumWidth(110)
            stat.addWidget(t)
        stat.addStretch(1)
        side.addLayout(stat)
        row.addLayout(side, 1)
        top.add_layout(row)
        self.scroll.add(top)

        dims = res.get("dimensions") or {}
        from ..constants import DIM_ORDER

        # 五维雷达：一眼看出强在哪、弱在哪
        axes = []
        for key in DIM_ORDER:
            d = dims.get(key)
            if not d:
                continue
            ratio = d.get("ratio")
            axes.append((d.get("short") or d.get("name") or key,
                         ratio if ratio is not None else 0.0,
                         d.get("name") or key))
        if len(axes) >= 3:
            card = Card("五维雷达", "五个维度各 20 分，越靠外越好；角点颜色代表该维度强弱。")
            radar = charts.RadarChart()
            radar.setFixedSize(560, 400)
            radar.set_data(axes, animate=True)
            wrap = QHBoxLayout()
            wrap.addStretch(1)
            wrap.addWidget(radar, 0)
            wrap.addStretch(1)
            card.add_layout(wrap)
            self.scroll.add(card)

        for key in DIM_ORDER:
            d = dims.get(key)
            if not d:
                continue
            card = Card()
            head = QHBoxLayout()
            head.setSpacing(10)
            head.addWidget(Txt(d.get("name") or key, 15.5, True, "text"))
            head.addWidget(Txt(d.get("short") or "", 12, False, "dim"))
            head.addStretch(1)
            mb = MiniBar(height=6)
            mb.setFixedWidth(140)
            mb.set_ratio(d.get("ratio"), color=T.score_color(d.get("ratio")))
            head.addWidget(mb)
            head.addWidget(Txt("%.1f" % (d.get("score") or 0), 15, True, "text"))
            head.addWidget(Txt("/ %d" % (d.get("max") or 20), 12, False, "faint"))
            card.add_layout(head)
            for item in (d.get("detail") or []):
                if len(item) >= 3:
                    card.add(_kv_row(str(item[0]), str(item[1]), str(item[2])))
                elif len(item) == 2:
                    card.add(_kv_row(str(item[0]), str(item[1])))
            self.scroll.add(card)


class AnglesPage(BasePage):
    page_title = "角度地图 · 这本书是从哪些角度被判断的"
    page_sub = "8 个大角度、50 个可解释指标；点任意指标可查看它的口径与出处。"

    def update_result(self, res):
        amap = res.get("angles") or {}
        if getattr(self, "lbl_sub", None) is not None:
            head = ("8 个大角度、50 个可解释指标。在线模式下 8 个角度的得分由 AI 通读全文判断，"
                    "指标数值仍由本地统计算出；点任意指标可查看它的口径与出处。"
                    if amap.get("online") else
                    "8 个大角度、50 个可解释指标；离线时全部由本地统计算出，"
                    "点任意指标可查看它的口径与出处。")
            self.lbl_sub.setText(head)
        super().update_result(res)

    def build(self, res):
        amap = res.get("angles") or {}
        angles = amap.get("angles") or []
        ai_on = bool(amap.get("online"))

        # 概览
        ov = Card()
        row = QHBoxLayout()
        row.setSpacing(24)
        total = amap.get("score")
        ring = charts.ScoreRing(size=150)
        ring.set_value(total or 0, color=T.score_color((total or 0) / 100.0),
                       caption="角度总分", sub="满分 100")
        row.addWidget(ring, 0, Qt.AlignTop)

        right = QVBoxLayout()
        right.setSpacing(8)
        cap = QHBoxLayout()
        cap.setSpacing(8)
        cap.addWidget(Txt("各角度权重", 12, True, "dim"))
        cap.addWidget(widgets.Badge("8 个角度 · AI 通读判断" if ai_on else "8 个角度 · 本地统计",
                                    tone="accent" if ai_on else "dim"))
        cap.addStretch(1)
        right.addLayout(cap)
        items = []
        for a in angles:
            sc = a.get("score")
            # 段宽=权重，段色=该角度得分（一眼看出哪块拖了后腿）
            c = (T.color("track")).name() if sc is None else T.score_color(sc).name()
            items.append((a.get("short") or a.get("name") or "", a.get("weight") or 0,
                          sc or 0, c))
        wb = charts.WeightBar()
        wb.set_data(items)
        right.addWidget(wb)

        bw = QHBoxLayout()
        bw.setSpacing(28)
        best = amap.get("best") or {}
        worst = amap.get("worst") or {}
        for label, node, tone in (("最强角度", best, "ok"), ("最弱角度", worst, "warn")):
            box = QVBoxLayout()
            box.setSpacing(2)
            box.addWidget(Txt(label, 11.5, False, "dim"))
            line = QHBoxLayout()
            line.setSpacing(6)
            line.addWidget(Txt(node.get("name") or "—", 14, True, "text"))
            sc = node.get("score")
            line.addWidget(Txt("—" if sc is None else "%.0f" % (sc * 100), 14, True, tone))
            line.addStretch(1)
            box.addLayout(line)
            bw.addLayout(box)
        bw.addStretch(1)
        right.addLayout(bw)
        if amap.get("note"):
            right.addWidget(Txt(amap["note"], 12, False, "dim", True))
        row.addLayout(right, 1)
        ov.add_layout(row)
        self.scroll.add(ov)

        # 雷达
        radar_card = Card("八角度雷达", "越靠外表示该角度表现越好；灰色代表样本不足。")
        rc = charts.RadarChart()
        rc.setMinimumHeight(340)
        rc.set_data([(a[0], a[1], a[0]) for a in (amap.get("radar") or [])])
        radar_card.add(rc)
        self.scroll.add(radar_card)

        # 逐角度
        for a in angles:
            card = Card()
            head = QHBoxLayout()
            head.setSpacing(10)
            head.addWidget(Txt(a.get("name") or "—", 16, True, "text"))
            if a.get("level"):
                head.addWidget(LevelChip(a.get("level")))
            if a.get("online"):
                head.addWidget(widgets.Badge("AI", tone="accent"))
            if a.get("partial"):
                head.addWidget(Txt("部分指标样本不足", 11.5, False, "faint"))
            head.addStretch(1)
            head.addWidget(Txt("权重 %.0f%%" % ((a.get("weight") or 0) * 100), 12, False, "dim"))
            sc = a.get("score")
            head.addWidget(Txt("—" if sc is None else "%.0f" % (sc * 100), 17, True, "text"))
            card.add_layout(head)
            if a.get("desc"):
                card.add(Txt(a["desc"], 12.5, False, "body", True))
            if a.get("note"):
                card.add(Txt(a["note"], 12, False, "dim", True))

            for i, m in enumerate(a.get("metrics") or []):
                sub = m.get("what") or ""
                if m.get("how"):
                    sub = ("%s 算法：%s" % (sub, m["how"])).strip()
                if m.get("ref"):
                    sub = "%s · 出处：%s" % (sub, m["ref"])
                row = MetricRow(m, sub=sub.strip(), wrap=880, animate=(i < 3))
                row.clicked.connect(self._show_metric)
                card.add(row)
            self.scroll.add(card)

    def _show_metric(self, item):
        dlg = MetricDialog(item, self)
        dlg.exec()


class ContentPage(BasePage):
    page_title = "内容概览 · 这本书在讲什么"
    page_sub = "人物、结构推进与整体梗概（离线为规则抽取，接入在线模型后会更准确）。"

    def update_result(self, res):
        if getattr(self, "lbl_sub", None) is not None:
            online = bool((res.get("content") or {}).get("online"))
            self.lbl_sub.setText(
                "人物与梗概由在线模型读完文本后给出，频次仍取自本地全文统计。"
                if online else
                "人物与梗概由本地规则抽取（jieba 词性 + 对白归因）；接入在线模型后会更准。")
        super().update_result(res)

    def build(self, res):
        c = res.get("content") or {}
        chars = c.get("characters") or []
        online = bool(res.get("content", {}).get("online"))
        if chars:
            note = ("人物由在线模型认定并按重要度排序；出现次数与台词数取自本地全文统计。"
                    if online else "按出现次数与台词量排序。")
            card = Card("主要人物", note)
            if online:
                card.head.addWidget(widgets.Badge("AI 认定", tone="accent"))
            grid = QGridLayout()
            grid.setHorizontalSpacing(18)
            grid.setVerticalSpacing(8)
            for i, ch in enumerate(chars[:12]):
                cell = QVBoxLayout()
                cell.setSpacing(1)
                nm = QHBoxLayout()
                nm.setSpacing(6)
                nm.addWidget(Txt(ch.get("name") or "—", 13.5, True, "text"))
                role = (ch.get("role") or "").strip()
                if role:
                    nm.addWidget(Txt(role[:10], 11, False, "faint"))
                nm.addStretch(1)
                cell.addLayout(nm)
                cell.addWidget(Txt("%d 次 · 台词 %d"
                                   % (ch.get("mentions") or 0, ch.get("speak") or 0),
                                   12, False, "dim"))
                grid.addLayout(cell, i // 4, i % 4)
            card.add_layout(grid)
            self.scroll.add(card)

        kws = c.get("keywords") or []
        if kws:
            card = Card("主题词", "jieba TF-IDF 抽取的高权重名词，越大表示越能代表全书主题。")
            cloud = widgets.KeywordCloud(kws)
            card.add(cloud)
            self._kw_cloud = cloud
            self.scroll.add(card)

        if c.get("gist"):
            card = Card("一句话梗概")
            card.add(Txt(c["gist"], 14, False, "body", True))
            self.scroll.add(card)

        acts = c.get("acts") or []
        if acts:
            card = Card("结构推进", "开头、发展、高潮、结尾各自的内容摘要。")
            for a in acts:
                box = QVBoxLayout()
                box.setSpacing(3)
                box.addWidget(Txt(a.get("label") or "—", 13, True, "accent"))
                box.addWidget(Txt(a.get("text") or "", 12.5, False, "body", True))
                card.add_layout(box)
            self.scroll.add(card)

        ov = c.get("overview") or []
        if ov:
            card = Card("内容要点")
            card.add(BulletList(ov, tone="accent"))
            self.scroll.add(card)


class EmotionPage(BasePage):
    page_title = "情感曲线 · 情绪如何起伏"
    page_sub = "逐句情感打分后滚动平均，曲线向上是正向情绪，向下是压抑或负面。"

    def __init__(self, parent=None):
        super().__init__(parent)
        self._window = None
        self._step = 1

    def build(self, res):
        emo = res.get("emotion") or {}
        n = int(emo.get("sent_count") or 0)
        auto_win = EMO.suggest_window(n) if n else 100

        ctrl = Card()
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(Txt("统计窗口", 12.5, False, "body"))
        self.spin_win = SpinBox()
        self.spin_win.setRange(1, max(2, max(n, 2)))
        self.spin_win.setValue(int(auto_win))
        self.spin_win.setFixedWidth(136)
        self.spin_win.setSuffix(" 句")
        self.spin_win.valueChanged.connect(self._replot)
        row.addWidget(self.spin_win)

        self.btn_auto = TransparentPushButton()
        self.btn_auto.setText("自动 %d" % auto_win)
        self.btn_auto.setFixedWidth(96)
        self.btn_auto.clicked.connect(self._use_auto_window)
        row.addWidget(self.btn_auto)

        row.addSpacing(14)
        row.addWidget(Txt("步长", 12.5, False, "body"))
        self.spin_step = SpinBox()
        self.spin_step.setRange(1, max(2, max(n, 2)))
        self.spin_step.setValue(1)
        self.spin_step.setFixedWidth(124)
        self.spin_step.setSuffix(" 句")
        self.spin_step.valueChanged.connect(self._replot)
        row.addWidget(self.spin_step)
        row.addStretch(1)
        row.addWidget(Txt("共 %d 句" % n, 12, False, "dim"))
        ctrl.add_layout(row)

        hint = Txt("窗口越大曲线越平滑、越能看出整体走向；窗口越小越能看清局部波动。"
                   "步长决定每隔几句取一个点。", 12, False, "dim", wrap=True)
        ctrl.add(hint)
        self.scroll.add(ctrl)

        card = Card()
        self.line = charts.EmotionLine()
        self.line.setMinimumHeight(320)
        card.add(self.line)
        self.scroll.add(card)

        self.lbl_tip = Txt("", 12, False, "dim", wrap=True)
        self.scroll.add(self.lbl_tip)
        self._first_plot = True

        stats = Card("情感统计")
        grid = QGridLayout()
        grid.setHorizontalSpacing(22)
        grid.setVerticalSpacing(6)
        pairs = [
            ("平均情感", "%+.3f" % (emo.get("avg") or 0)),
            ("正向句", "%d" % (emo.get("pos_sent") or 0)),
            ("负向句", "%d" % (emo.get("neg_sent") or 0)),
            ("阴沉标记", "%d" % (emo.get("yin_total") or 0)),
            ("分析句数", "%d" % n),
            ("截断", "是" if emo.get("sent_truncated") else "否"),
        ]
        for i, (k, v) in enumerate(pairs):
            grid.addWidget(Txt(k, 12, False, "dim"), i // 3, (i % 3) * 2)
            grid.addWidget(Txt(v, 14, True, "text"), i // 3, (i % 3) * 2 + 1)
        stats.add_layout(grid)
        self.scroll.add(stats)

        self._replot()

    def _use_auto_window(self):
        res = self.res or {}
        n = int((res.get("emotion") or {}).get("sent_count") or 0)
        if n:
            self.spin_win.setValue(int(EMO.suggest_window(n)))

    def _replot(self, *_):
        if not hasattr(self, "line"):
            return
        res = self.res or {}
        emo = res.get("emotion") or {}
        n = int(emo.get("sent_count") or 0)
        window = self.spin_win.value() if hasattr(self, "spin_win") else 100
        step = self.spin_step.value() if hasattr(self, "spin_step") else 1
        if window > max(1, n):
            window = max(1, n)
        if step > max(1, n):
            step = max(1, n)
        try:
            curve = EMO.emotion_curve(emo, window=window, step=step) if n else []
        except Exception:
            curve = []
        pts = [float(p.get("value") or 0) for p in curve]
        # 只有第一次（整页渲染）播放生长动画；之后调参数立刻重画，
        # 否则每次拖动数字都重播 900ms 缓动，界面像卡住一样。
        animate = bool(getattr(self, "_first_plot", False))
        self._first_plot = False
        self.line.set_data(pts, xlabel="窗口", animate=animate)
        self.line.setToolTip("窗口 %d 句 · 步长 %d 句" % (window, step))
        if hasattr(self, "lbl_tip"):
            if n < 2:
                self.lbl_tip.setText("这本书的句子太少，暂时画不出情感起伏。")
            else:
                flat = max(pts) - min(pts) if pts else 0.0
                self.lbl_tip.setText(
                    "当前：窗口 %d 句 · 步长 %d 句 · 共 %d 个采样点，起伏幅度 %.3f。"
                    % (window, step, len(pts), flat))


class DiagPage(BasePage):
    page_title = "诊断与建议 · 哪里好、哪里要改"
    page_sub = "亮点、问题与可执行的修改建议，按重要性排序。"

    def build(self, res):
        hl = res.get("highlights") or []
        iss = res.get("issues") or []
        sug = res.get("suggestions") or []

        if hl:
            card = Card("亮点", "%d 条" % len(hl))
            card.add(BulletList(hl, tone="ok"))
            self.scroll.add(card)
        if iss:
            card = Card("问题", "%d 条" % len(iss))
            card.add(BulletList(iss, tone="bad"))
            self.scroll.add(card)
        if sug:
            card = Card("修改建议", "照着改可以最快提升分数")
            card.add(BulletList(sug, tone="warn"))
            self.scroll.add(card)

        w = res.get("wonder") or {}
        if w:
            card = Card("故事感体检", w.get("comment") or "")
            grid = QGridLayout()
            grid.setHorizontalSpacing(20)
            grid.setVerticalSpacing(6)
            for i, (k, label) in enumerate((("swing", "起伏"), ("intensity", "强度"),
                                            ("tension", "张力"), ("dialogue", "对话"),
                                            ("pacing", "节奏"), ("water", "注水"))):
                v = w.get(k)
                grid.addWidget(Txt(label, 11.5, False, "dim"), i // 3, (i % 3) * 2)
                grid.addWidget(Txt("—" if v is None else "%.2f" % float(v), 13.5, True, "text"),
                               i // 3, (i % 3) * 2 + 1)
            card.add_layout(grid)
            if w.get("reasons"):
                card.add(Divider())
                card.add(BulletList(list(w["reasons"]), tone="accent"))
            self.scroll.add(card)


class ReportPage(BasePage):
    page_title = "报告原文 · 可复制可导出"
    page_sub = "完整的 Markdown 分析报告，包含第十节「评价角度地图」。"

    def build(self, res):
        bar = Card()
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(Txt("共 %d 行" % len((res.get("report") or "").splitlines()), 12, False, "dim"))
        row.addStretch(1)
        b_copy = PushButton("复制全文")
        b_copy.clicked.connect(self._copy)
        row.addWidget(b_copy)
        b_save = PrimaryPushButton("导出为 .md")
        b_save.clicked.connect(self._save)
        row.addWidget(b_save)
        bar.add_layout(row)
        self.scroll.add(bar)

        self.edit = PlainTextEdit()
        self.edit.setReadOnly(True)
        self.edit.setPlainText(res.get("report") or "")
        self.edit.setMinimumHeight(620)
        dark = isDarkTheme()
        self.edit.setStyleSheet(
            "QPlainTextEdit{background:%s;color:%s;border:1px solid %s;border-radius:10px;"
            "padding:10px;font-family:'Microsoft YaHei UI';font-size:13px;}"
            % (T.hex_of("card", dark), T.hex_of("body", dark), T.hex_of("border", dark)))
        self.scroll.add(self.edit)

    def _copy(self):
        from PySide6.QtWidgets import QApplication
        QApplication.clipboard().setText(self.edit.toPlainText())
        InfoBar.success("已复制", "报告全文已复制到剪贴板。", duration=1800,
                        position=InfoBarPosition.TOP_RIGHT, parent=self)

    def _save(self):
        path, _ = QFileDialog.getSaveFileName(self, "导出报告", "书评报告.md", "Markdown (*.md)")
        if not path:
            return
        with open(path, "w", encoding="utf-8") as f:
            f.write(self.edit.toPlainText())
        InfoBar.success("已导出", path, duration=2400, position=InfoBarPosition.TOP_RIGHT, parent=self)


class AspectsPage(BasePage):
    page_title = "鉴赏维度 · 六个文学侧面"
    page_sub = "人物、情节、语言、主题、氛围、结构六个侧面各自的得分与证据。"

    def build(self, res):
        aspects = res.get("aspects") or []
        summary = res.get("aspect_summary") or {}
        if summary.get("text"):
            card = Card("总览", "在线审读" if summary.get("online") else "离线规则判定")
            card.add(Txt(summary["text"], 13, False, "body", True))
            self.scroll.add(card)

        for a in aspects:
            card = Card()
            head = QHBoxLayout()
            head.setSpacing(10)
            head.addWidget(Txt(a.get("name") or "—", 15.5, True, "text"))
            if a.get("level"):
                head.addWidget(LevelChip(a.get("level")))
            head.addStretch(1)
            sc = a.get("score")
            head.addWidget(Txt("—" if sc is None else "%.0f" % float(sc), 17, True, "text"))
            card.add_layout(head)
            if a.get("desc"):
                card.add(Txt(a["desc"], 12.5, False, "dim", True))
            if a.get("note"):
                card.add(Txt(a["note"], 12.5, False, "body", True))
            ev = a.get("evidence") or []
            if ev:
                card.add(BulletList(list(ev)[:8], tone="accent"))
            self.scroll.add(card)


class EmptyPage(Page):
    """未分析时的欢迎页。"""

    opened = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.track_theme()

    def paintEvent(self, _e):
        dark = isDarkTheme()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), T.color("bg", dark))

        w, h = self.width(), self.height()
        cx, cy = w / 2.0, h / 2.0 - 30
        accent = T.color("accent", dark)
        # 图标：三层同心圆环
        p.setBrush(Qt.NoBrush)
        for i, r in enumerate((74, 56, 38)):
            pen = QPen(QColor(accent.red(), accent.green(), accent.blue(), 60 + i * 40), 2)
            p.setPen(pen)
            p.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(QColor(accent.red(), accent.green(), accent.blue(), 40)))
        p.drawEllipse(QRectF(cx - 20, cy - 20, 40, 40))

        p.setPen(QPen(T.color("text", dark)))
        p.setFont(font(21, True))
        p.drawText(QRectF(0, cy + 100, w, 32), Qt.AlignHCenter, "选一本书，开始体检")
        p.setFont(font(13))
        p.setPen(QPen(T.color("dim", dark)))
        p.drawText(QRectF(0, cy + 138, w, 56), Qt.AlignHCenter | Qt.TextWordWrap,
                   "支持 txt 文本。分析会给出综合评分、五个维度、八个评价角度、\n"
                   "五十个可解释指标与完整的文字报告。")
