# -*- coding: utf-8 -*-
"""Qt 主窗口：FluentWindow 侧边导航 + 顶部来源栏 + 七个内容页。"""
from __future__ import annotations

import os
import sys
import traceback

from PySide6.QtCore import QRectF, Qt, QThread, Signal
from PySide6.QtGui import (QBrush, QColor, QFont, QIcon, QKeySequence, QPainter, QPen,
                           QShortcut)
from PySide6.QtWidgets import (QApplication, QFileDialog, QFrame, QHBoxLayout, QLabel,
                               QVBoxLayout, QWidget)

from qfluentwidgets import (ComboBox, FluentIcon as FIF, FluentWindow, InfoBar,
                            InfoBarPosition, LineEdit, NavigationItemPosition,
                            PrimaryPushButton, PushButton, SwitchButton, Theme,
                            TransparentPushButton, isDarkTheme, qconfig, setTheme)

from . import theme as T
from .pages import (AnglesPage, AspectsPage, ContentPage, DetailPage, DiagPage,
                    EmotionPage, EmptyPage, ReportPage)
from .widgets import Themed, font

from ..analyzer import analyze_text
from ..constants import APP_TITLE, SELFTEST_TEXT, VERSION
from ..fileio import ENCODING_CHOICES, read_text_file
from .. import glm_client as GLM


class Header(QWidget, Themed):
    """顶部来源栏：选文件、选编码、开始分析，以及状态与模型。"""

    choose_file = Signal()
    start = Signal()
    toggle_theme = Signal(bool)
    model_changed = Signal(str)
    ai_toggled = Signal(bool)
    test_conn = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_StyledBackground, False)
        self.track_theme()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(26, 12, 22, 12)
        lay.setSpacing(9)

        top = QHBoxLayout()
        top.setSpacing(10)
        self.lbl_app = QLabel("书评官 BookJudge")
        self.lbl_app.setFont(font(17, True))
        top.addWidget(self.lbl_app)
        self.lbl_ver = QLabel("v%s · 离线可用的文本体检" % VERSION)
        self.lbl_ver.setFont(font(11.5))
        top.addWidget(self.lbl_ver)
        top.addStretch(1)
        self.lbl_ai = QLabel("在线 AI 审读")
        self.lbl_ai.setFont(font(11.5))
        top.addWidget(self.lbl_ai)
        self.sw_ai = SwitchButton()
        self.sw_ai.setOnText("")
        self.sw_ai.setOffText("")
        self.sw_ai.setChecked(GLM.glm_enabled())
        self.sw_ai.checkedChanged.connect(self.ai_toggled.emit)
        top.addWidget(self.sw_ai)

        top.addSpacing(12)
        self.lbl_theme = QLabel("深色")
        self.lbl_theme.setFont(font(11.5))
        top.addWidget(self.lbl_theme)
        self.sw_theme = SwitchButton()
        self.sw_theme.setOnText("")
        self.sw_theme.setOffText("")
        self.sw_theme.setChecked(isDarkTheme())
        self.sw_theme.checkedChanged.connect(self.toggle_theme.emit)
        top.addWidget(self.sw_theme)
        lay.addLayout(top)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.edit_path = LineEdit()
        self.edit_path.setPlaceholderText("选择一个 txt 文件，或把它的完整路径粘贴到这里…")
        self.edit_path.setClearButtonEnabled(True)
        self.edit_path.setMinimumHeight(34)
        row.addWidget(self.edit_path, 1)

        self.cmb_enc = ComboBox()
        self.cmb_enc.addItems(list(ENCODING_CHOICES))
        self.cmb_enc.setCurrentIndex(0)
        self.cmb_enc.setFixedWidth(132)
        self.cmb_enc.setMinimumHeight(34)
        row.addWidget(self.cmb_enc)

        self.btn_pick = PushButton("选择文件")
        self.btn_pick.setMinimumHeight(34)
        self.btn_pick.clicked.connect(self.choose_file.emit)
        row.addWidget(self.btn_pick)

        self.btn_run = PrimaryPushButton("开始分析")
        self.btn_run.setMinimumHeight(34)
        self.btn_run.clicked.connect(self.start.emit)
        row.addWidget(self.btn_run)
        lay.addLayout(row)

        bottom = QHBoxLayout()
        bottom.setSpacing(8)
        self.lbl_status = QLabel("就绪：选择一本书开始体检")
        self.lbl_status.setFont(font(11.5))
        bottom.addWidget(self.lbl_status)
        bottom.addStretch(1)

        self.lbl_conn = QLabel("")
        self.lbl_conn.setFont(font(11.5))
        bottom.addWidget(self.lbl_conn)
        self.btn_test = TransparentPushButton("测试连接")
        self.btn_test.setFixedWidth(88)
        self.btn_test.clicked.connect(self.test_conn.emit)
        bottom.addWidget(self.btn_test)

        self.lbl_model = QLabel("审读模型")
        self.lbl_model.setFont(font(11.5))
        bottom.addWidget(self.lbl_model)
        self.cmb_model = ComboBox()
        names = list(GLM.GLM_MODEL_NAMES.values()) if isinstance(getattr(GLM, "GLM_MODEL_NAMES", None), dict) else []
        if not names:
            names = [GLM.glm_display_name()]
        self.cmb_model.addItems(names)
        self.cmb_model.setFixedWidth(176)
        self.cmb_model.currentTextChanged.connect(self.model_changed.emit)
        bottom.addWidget(self.cmb_model)
        lay.addLayout(bottom)

        self._restyle()

    def _theme_changed(self, *_):
        self._restyle()
        self.update()

    def _restyle(self):
        dark = isDarkTheme()
        self.lbl_app.setStyleSheet("color:%s;background:transparent;" % T.hex_of("text", dark))
        self.lbl_ver.setStyleSheet("color:%s;background:transparent;" % T.hex_of("faint", dark))
        self.lbl_theme.setStyleSheet("color:%s;background:transparent;" % T.hex_of("dim", dark))
        self.lbl_status.setStyleSheet("color:%s;background:transparent;" % T.hex_of("dim", dark))
        self.lbl_model.setStyleSheet("color:%s;background:transparent;" % T.hex_of("dim", dark))
        self.lbl_ai.setStyleSheet("color:%s;background:transparent;" % T.hex_of("dim", dark))
        self.sw_theme.setChecked(isDarkTheme())
        self.sw_ai.setChecked(GLM.glm_enabled())
        self.refresh_conn()

    def refresh_conn(self):
        """按当前联网状态刷新右上角那句状态，并用颜色区分可用性。"""
        dark = isDarkTheme()
        state = GLM.glm_mode()
        text = GLM.glm_status_text()
        key = {"online": "ok", "local": "bad", "off": "faint"}.get(state, "warn")
        self.lbl_conn.setText(text)
        self.lbl_conn.setStyleSheet("color:%s;background:transparent;"
                                    % T.hex_of(key, dark))
        self.btn_test.setEnabled(GLM.glm_enabled())

    def paintEvent(self, _e):
        dark = isDarkTheme()
        p = QPainter(self)
        p.fillRect(self.rect(), T.color("card", dark))
        p.setPen(QPen(T.color("hairline", dark), 1))
        p.drawLine(0, self.height() - 1, self.width(), self.height() - 1)

    def set_status(self, text):
        self.lbl_status.setText(text)

    def set_busy(self, busy):
        self.btn_run.setEnabled(not busy)
        self.btn_run.setText("分析中…" if busy else "开始分析")
        self.btn_pick.setEnabled(not busy)


class Worker(QThread):
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, path, encoding, text=None, enc_name="", parent=None):
        super().__init__(parent)
        self._path = path
        self._encoding = encoding
        self._text = text
        self._enc_name = enc_name

    def run(self):
        try:
            if self._text is not None:
                text, enc, path = self._text, self._enc_name, self._path
            else:
                text, enc = read_text_file(self._path, self._encoding)
                path = self._path
            # 总开关关掉时明确告诉分析器走纯本地，省掉一次注定失败的联网尝试
            res = analyze_text(text, path=path, encoding=enc,
                               online=None if GLM.glm_enabled() else False)
            self.done.emit(res)
        except Exception as exc:
            self.failed.emit("%s: %s" % (type(exc).__name__, exc))


class ProbeWorker(QThread):
    """后台探测在线审读是否可用（超时也不冻界面）。"""

    done = Signal(bool, str)

    def run(self):
        try:
            ok, msg = GLM.probe_glm()
        except Exception as exc:
            ok, msg = False, "%s: %s" % (type(exc).__name__, exc)
        self.done.emit(ok, msg)


class JudgeWindow(FluentWindow):
    """主窗口。"""

    def __init__(self, initial_file=None, selftest=False):
        super().__init__()
        self.setObjectName("JudgeWindow")
        self.setWindowTitle(APP_TITLE)
        self.resize(1280, 880)
        self._worker = None
        self._selftest = selftest
        self._pages = {}

        # 七页
        self.page_detail = DetailPage(self)
        self.page_angles = AnglesPage(self)
        self.page_content = ContentPage(self)
        self.page_emotion = EmotionPage(self)
        self.page_diag = DiagPage(self)
        self.page_report = ReportPage(self)
        self.page_aspects = AspectsPage(self)
        self.page_empty = EmptyPage(self)

        for page, name in (
            (self.page_detail, "detailInterface"),
            (self.page_angles, "anglesInterface"),
            (self.page_content, "contentInterface"),
            (self.page_emotion, "emotionInterface"),
            (self.page_diag, "diagInterface"),
            (self.page_report, "reportInterface"),
            (self.page_aspects, "aspectsInterface"),
        ):
            page.setObjectName(name)
            self._pages[name] = page

        self.header = Header(self)
        self.header.choose_file.connect(self._pick_file)
        self.header.start.connect(self._start)
        self.header.toggle_theme.connect(self._set_theme)
        self.header.model_changed.connect(self._set_model)
        self.header.ai_toggled.connect(self._set_ai)
        self.header.test_conn.connect(self._test_conn)

        self._mount()

        for page, icon, text in (
            (self.page_detail, FIF.DOCUMENT, "维度得分"),
            (self.page_angles, FIF.PIE_SINGLE, "角度地图"),
            (self.page_content, FIF.LIBRARY, "内容概览"),
            (self.page_emotion, FIF.HEART, "情感曲线"),
            (self.page_diag, FIF.CERTIFICATE, "诊断建议"),
            (self.page_report, FIF.EDIT, "报告原文"),
            (self.page_aspects, FIF.PALETTE, "鉴赏维度"),
        ):
            self.addSubInterface(page, icon, text, isTransparent=True)

        # 空态页不进导航，只作为「还没分析」时的占位
        self.page_empty.setObjectName("emptyInterface")
        self.stackedWidget.addWidget(self.page_empty)
        self.stackedWidget.setCurrentWidget(self.page_empty)

        self._bind_shortcuts()

        if initial_file:
            self.header.edit_path.setText(initial_file)
            self.load_file(initial_file)

    def _bind_shortcuts(self):
        """Ctrl+1~7 切页，F5 分析，Ctrl+O 选文件，Ctrl+S 导出报告。"""
        pages = [self.page_detail, self.page_angles, self.page_content, self.page_emotion,
                 self.page_diag, self.page_report, self.page_aspects]
        for i, page in enumerate(pages):
            sc = QShortcut(QKeySequence("Ctrl+%d" % (i + 1)), self)
            sc.activated.connect(lambda p=page: self.switchTo(p))
        for seq, slot in (("F5", self._start),
                          ("Ctrl+O", self._pick_file),
                          ("Ctrl+S", self.page_report._save)):
            QShortcut(QKeySequence(seq), self).activated.connect(slot)

    def _mount(self):
        """来源栏放在页面堆栈上方（垂直容器），并展开导航显示文字。"""
        self.widgetLayout.removeWidget(self.stackedWidget)
        holder = QWidget(self)
        holder.setObjectName("holder")
        v = QVBoxLayout(holder)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        v.addWidget(self.header)
        v.addWidget(self.stackedWidget, 1)
        self.widgetLayout.addWidget(holder)
        self.navigationInterface.setExpandWidth(190)
        self.navigationInterface.expand(useAni=False)

    # ---------- 交互 ----------
    def _pick_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择要评价的文本", "", "文本文件 (*.txt *.md);;所有文件 (*.*)")
        if path:
            self.header.edit_path.setText(path)
            self.load_file(path)

    def _set_theme(self, dark):
        setTheme(Theme.DARK if dark else Theme.LIGHT)
        # qfluentwidgets 切主题后，titleBar / 侧边导航 / 窗口背景不会自动重新解析样式表，
        # 会残留浅色底（表现为左侧大片白、导航只剩一条竖线）。重新设一次样式表可强制整树 repolish。
        self.setStyleSheet(" ")
        self.setStyleSheet("")
        self.update()

    def _set_model(self, name):
        """下拉框里放的是展示名，切模型要换成模型 id 才生效。"""
        try:
            model_id = GLM.GLM_NAME_TO_ID.get(name, name)
            GLM.set_glm_model(model_id)
            self.header.set_status("审读模型已切换为 %s" % GLM.glm_display_name())
            self.header.refresh_conn()
        except Exception:
            pass

    def _set_ai(self, on):
        """在线 AI 总开关：关掉后连请求都不发，只走本地统计。"""
        GLM.set_glm_enabled(on)
        self.header.refresh_conn()
        if on:
            self.header.set_status("已开启在线 AI 审读，点「测试连接」可先验证密钥是否可用")
        else:
            self.header.set_status("已关闭在线 AI 审读：全部指标由本地离线统计给出")

    def _test_conn(self):
        """点一下「测试连接」：后台发一次极小的请求，不阻塞界面。"""
        if not GLM.glm_enabled():
            InfoBar.warning("在线审读已关闭", "先把顶部的「在线 AI 审读」开关打开",
                            parent=self, position=InfoBarPosition.TOP_RIGHT, duration=3200)
            return
        self.header.btn_test.setEnabled(False)
        self.header.lbl_conn.setText("测试中…")
        self.header.set_status("正在测试与智谱服务器的连接…")
        self._probe = ProbeWorker(self)
        self._probe.done.connect(self._on_probe)
        self._probe.start()

    def _on_probe(self, ok, msg):
        self.header.btn_test.setEnabled(True)
        self.header.refresh_conn()
        if ok:
            self.header.set_status("连接正常：%s" % msg)
            InfoBar.success("连接成功", msg, parent=self,
                            position=InfoBarPosition.TOP_RIGHT, duration=3600)
        else:
            self.header.set_status("连接失败：%s" % msg)
            InfoBar.error("连接失败", msg, parent=self,
                          position=InfoBarPosition.TOP_RIGHT, duration=5200)

    def load_file(self, path):
        self.header.edit_path.setText(path)
        self._start()

    def _start(self):
        if self._worker is not None and self._worker.isRunning():
            return
        path = (self.header.edit_path.text() or "").strip().strip('"')
        if not path:
            InfoBar.warning("还没有选文件", "先点「选择文件」，或把 txt 路径粘贴到输入框。",
                            duration=2600, position=InfoBarPosition.TOP_RIGHT, parent=self)
            return
        if not os.path.exists(path):
            InfoBar.error("找不到这个文件", path, duration=3200,
                          position=InfoBarPosition.TOP_RIGHT, parent=self)
            return
        enc = self.header.cmb_enc.currentText()
        self.header.set_busy(True)
        self.header.set_status("正在分析：%s" % os.path.basename(path))
        self._worker = Worker(path, enc, parent=self)
        self._worker.done.connect(self._on_done)
        self._worker.failed.connect(self._on_failed)
        self._worker.start()

    def _on_done(self, res):
        self.header.set_busy(False)
        self.header.set_status("分析完成：%s（%.2f 秒）" % (res.get("name") or "", res.get("elapsed") or 0))
        self.render(res)
        InfoBar.success("分析完成", "综合评分 %.1f（%s）" % (res.get("total") or 0,
                                                          (res.get("grade") or {}).get("title") or ""),
                        duration=2200, position=InfoBarPosition.TOP_RIGHT, parent=self)

    def _on_failed(self, msg):
        self.header.set_busy(False)
        self.header.set_status("分析失败")
        InfoBar.error("分析失败", msg, duration=5000, position=InfoBarPosition.TOP_RIGHT, parent=self)

    def render(self, res):
        """把结果分发到七个页面。"""
        for page in (self.page_detail, self.page_angles, self.page_content,
                     self.page_emotion, self.page_diag, self.page_report, self.page_aspects):
            page.update_result(res)
        self.switchTo(self.page_detail)

    # ---------- 自检 ----------
    def run_selftest(self):
        text = SELFTEST_TEXT
        # 自检必须快且确定：不联网（联网失败会退避重试十几秒，且结果随网络变化）
        res = analyze_text(text, path="内置示例", encoding="内置", online=False)
        self.render(res)
        # 逐页切一遍，确保每页都能构建
        for page in (self.page_angles, self.page_content, self.page_emotion,
                     self.page_diag, self.page_report, self.page_aspects):
            self.stackedWidget.setCurrentWidget(page)
            QApplication.processEvents()
        self.switchTo(self.page_detail)
        QApplication.processEvents()
        return res


def main_gui(initial_file=None, selftest=False):
    app = QApplication.instance() or QApplication(sys.argv)
    app.setFont(QFont("Microsoft YaHei UI", 10))
    w = JudgeWindow(initial_file=initial_file, selftest=selftest)
    if selftest:
        res = w.run_selftest()
        w.close()
        return res
    w.show()
    w.raise_()
    w.activateWindow()
    return app.exec()
