# -*- coding: utf-8 -*-
"""主界面 —— 自绘暗色卡片风格"""
from __future__ import annotations

import os

from PySide6.QtCore import (QEasingCurve, Property, QPoint, QPointF, QRectF,
                            QSize, Qt, QTimer, QUrl, Signal, QPropertyAnimation)
from PySide6.QtGui import (QAction, QColor, QDesktopServices, QFont,
                           QFontMetricsF, QIcon, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap, QCursor)
from PySide6.QtWidgets import (QApplication, QDialog, QFrame, QHBoxLayout,
                               QLabel, QMenu, QPushButton, QSizePolicy,
                               QVBoxLayout, QWidget)

import core

# ---------------------------------------------------------------- palette
C_BG = "#0D1117"
C_PANEL = "#151C25"
C_PANEL_HI = "#1A222D"
C_LINE = "#232D3A"
C_TEXT = "#E7EEF7"
C_DIM = "#8492A6"
C_DIMMER = "#5E6B7D"
C_CN = "#E4423E"
C_SEA = "#22B8CF"
C_OK = "#3DD68C"
C_WARN = "#F0B429"

FONT_UI = "Microsoft YaHei UI"
FONT_MONO = "Cascadia Mono"

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(HERE, "assets")


def res(*parts):
    """打包后资源在 sys._MEIPASS 下"""
    import sys
    base = getattr(sys, "_MEIPASS", HERE)
    p = os.path.join(base, *parts)
    if os.path.exists(p):
        return p
    return os.path.join(HERE, *parts)


def mix(a, b, t):
    a, b = QColor(a), QColor(b)
    return QColor(int(a.red() + (b.red() - a.red()) * t),
                  int(a.green() + (b.green() - a.green()) * t),
                  int(a.blue() + (b.blue() - a.blue()) * t))


def font(size, weight=QFont.Normal, fam=FONT_UI, spacing=0.0):
    f = QFont(fam)
    f.setPointSizeF(size)
    f.setWeight(weight)
    if spacing:
        f.setLetterSpacing(QFont.AbsoluteSpacing, spacing)
    return f


# ---------------------------------------------------------------- widgets
class Switch(QWidget):
    toggled = Signal(bool)

    def __init__(self, checked=False, accent=C_OK, parent=None):
        super().__init__(parent)
        self.setFixedSize(42, 24)
        self.setCursor(Qt.PointingHandCursor)
        self._on = checked
        self._t = 1.0 if checked else 0.0
        self.accent = QColor(accent)
        self._anim = QPropertyAnimation(self, b"t", self)
        self._anim.setDuration(150)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)

    def get_t(self):
        return self._t

    def set_t(self, v):
        self._t = v
        self.update()

    t = Property(float, get_t, set_t)

    def isChecked(self):
        return self._on

    def setChecked(self, on, animate=True, emit=False):
        on = bool(on)
        if on == self._on and animate:
            return
        self._on = on
        if animate:
            self._anim.stop()
            self._anim.setStartValue(self._t)
            self._anim.setEndValue(1.0 if on else 0.0)
            self._anim.start()
        else:
            self.set_t(1.0 if on else 0.0)
        if emit:
            self.toggled.emit(on)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.setChecked(not self._on, emit=True)
        super().mousePressEvent(e)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        r = h / 2
        off = mix("#2A3442", self.accent.name(), self._t)
        p.setPen(Qt.NoPen)
        p.setBrush(off)
        p.drawRoundedRect(QRectF(0, 0, w, h), r, r)
        d = 18
        x = 3 + (w - d - 6) * self._t
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QRectF(x, (h - d) / 2, d, d))


class IconButton(QWidget):
    """标题栏的最小化 / 关闭按钮"""

    def __init__(self, kind="min", parent=None):
        super().__init__(parent)
        self.kind = kind
        self.setFixedSize(30, 30)
        self.setCursor(Qt.PointingHandCursor)
        self._hover = False

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self._hover:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#C42A22") if self.kind == "close" else QColor("#222C39"))
            p.drawRoundedRect(QRectF(0, 0, 30, 30), 8, 8)
        col = QColor("#FFFFFF") if (self._hover and self.kind == "close") else QColor("#9AA7B8")
        p.setPen(QPen(col, 1.4, Qt.SolidLine, Qt.RoundCap))
        cx, cy = 15, 15
        if self.kind == "close":
            p.drawLine(QPointF(cx - 4.5, cy - 4.5), QPointF(cx + 4.5, cy + 4.5))
            p.drawLine(QPointF(cx + 4.5, cy - 4.5), QPointF(cx - 4.5, cy + 4.5))
        else:
            p.drawLine(QPointF(cx - 5, cy + 1), QPointF(cx + 5, cy + 1))


class RegionCard(QWidget):
    clicked = Signal(str)

    def __init__(self, region, title, sub, code, accent, mono=True, parent=None):
        super().__init__(parent)
        self.region = region
        self.title = title
        self.sub = sub
        self.code = code
        self.accent = QColor(accent)
        self.accent_d = self.accent.darker(150)
        self.selected = False
        self.busy = False
        self._hover = 0.0
        self.setMinimumHeight(152)
        self.setCursor(Qt.PointingHandCursor)
        self._anim = QPropertyAnimation(self, b"hoverv", self)
        self._anim.setDuration(140)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self.f_title = font(12.0, QFont.DemiBold)
        self.f_sub = font(8.0, QFont.Normal)
        self.mono = mono
        self.f_code = font(7.5 if mono else 8.0, QFont.Normal,
                           FONT_MONO if mono else FONT_UI)
        self.f_badge = font(7.0, QFont.DemiBold)
        self.f_mark = font(9.8, QFont.Bold, spacing=0.6)

    def get_hoverv(self):
        return self._hover

    def set_hoverv(self, v):
        self._hover = v
        self.update()

    hoverv = Property(float, get_hoverv, set_hoverv)

    def enterEvent(self, e):
        if not self.selected and not self.busy:
            self._anim.stop()
            self._anim.setStartValue(self._hover)
            self._anim.setEndValue(1.0)
            self._anim.start()

    def leaveEvent(self, e):
        self._anim.stop()
        self._anim.setStartValue(self._hover)
        self._anim.setEndValue(0.0)
        self._anim.start()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and not self.busy:
            self.clicked.emit(self.region)

    def _round(self, painter, rect, radius, color):
        painter.setPen(Qt.NoPen)
        painter.setBrush(color)
        painter.drawRoundedRect(rect, radius, radius)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        w, h = self.width(), self.height()
        r = QRectF(1, 1, w - 2, h - 2)

        # 背景
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        if self.selected:
            g.setColorAt(0.0, mix(C_PANEL_HI, self.accent.name(), 0.14))
            g.setColorAt(1.0, mix(C_PANEL, self.accent.name(), 0.03))
        else:
            base = mix(C_PANEL, "#2A3546", self._hover * 0.55)
            g.setColorAt(0.0, base)
            g.setColorAt(1.0, C_PANEL.darker() if False else QColor(C_PANEL).darker(103))
        p.setPen(Qt.NoPen)
        p.setBrush(g)
        p.drawRoundedRect(r, 14, 14)

        # 边框
        if self.selected:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(self.accent.red(), self.accent.green(),
                                 self.accent.blue(), 210), 1.5))
            p.drawRoundedRect(r.adjusted(0.75, 0.75, -0.75, -0.75), 13.6, 13.6)
        elif self._hover > 0.02:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(90, 105, 125, int(70 + 120 * self._hover)), 1.2))
            p.drawRoundedRect(r.adjusted(0.6, 0.6, -0.6, -0.6), 13.8, 13.8)
        else:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor("#2A3543"), 1.0))
            p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 13.8, 13.8)

        # 选中：顶部高光条
        if self.selected:
            gg = QLinearGradient(0, 0, w, 0)
            gg.setColorAt(0.0, QColor(self.accent.red(), self.accent.green(), self.accent.blue(), 0))
            gg.setColorAt(0.5, QColor(self.accent.red(), self.accent.green(), self.accent.blue(), 235))
            gg.setColorAt(1.0, QColor(self.accent.red(), self.accent.green(), self.accent.blue(), 0))
            p.setBrush(gg)
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(QRectF(28, 2.0, w - 56, 2.2), 1.1, 1.1)

        # 圆标
        badge = QRectF(16, 16, 40, 40)
        bg = QLinearGradient(badge.topLeft(), badge.bottomRight())
        bg.setColorAt(0.0, self.accent.lighter(112))
        bg.setColorAt(1.0, self.accent_d)
        p.setBrush(bg)
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(badge, 12.5, 12.5)
        p.setPen(QColor("#FFFFFF"))
        p.setFont(self.f_mark)
        p.drawText(badge, Qt.AlignCenter, "CN" if self.region == core.CN else "SE")

        # 标题 / 副标题
        p.setPen(QColor(C_TEXT))
        p.setFont(self.f_title)
        p.drawText(QRectF(16, 63, w - 32, 24), Qt.AlignLeft | Qt.AlignVCenter, self.title)
        p.setPen(QColor(C_DIM))
        p.setFont(self.f_sub)
        p.drawText(QRectF(16, 86, w - 32, 18), Qt.AlignLeft | Qt.AlignVCenter, self.sub)

        # 启动项代码胶囊
        fm = QFontMetricsF(self.f_code)
        tw = fm.horizontalAdvance(self.code)
        pill_w = min(tw + 18, w - 32)
        pill = QRectF(16, 114, pill_w, 23)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#0A0E13"))
        p.drawRoundedRect(pill, 7, 7)
        p.setPen(QPen(QColor("#1E2836"), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(pill.adjusted(0.5, 0.5, -0.5, -0.5), 6.6, 6.6)
        p.setPen(QColor(self.accent.lighter(135)) if self.mono else QColor(C_DIM))
        p.setFont(self.f_code)
        p.drawText(pill.adjusted(9, 0, -6, 0), Qt.AlignLeft | Qt.AlignVCenter, self.code)

        # 当前徽章
        if self.selected and not self.busy:
            bw, bh = 40, 20
            b = QRectF(w - 16 - bw, 18, bw, bh)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(self.accent.red(), self.accent.green(), self.accent.blue(), 62))
            p.drawRoundedRect(b, 6, 6)
            p.setPen(QColor("#FFFFFF"))
            p.setFont(self.f_badge)
            p.drawText(b, Qt.AlignCenter, "当前")

        # 忙碌遮罩
        if self.busy:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(13, 17, 23, 205))
            p.drawRoundedRect(r, 14, 14)
            p.setPen(QColor(C_TEXT))
            p.setFont(font(9.5, QFont.DemiBold))
            p.drawText(r, Qt.AlignCenter, "正在切换…")


class ToggleRow(QWidget):
    toggled = Signal(bool)

    def __init__(self, title, desc, checked=False, accent=C_OK, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.PointingHandCursor)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 6, 0, 6)
        lay.setSpacing(10)
        box = QVBoxLayout()
        box.setSpacing(1)
        self.lb_t = QLabel(title)
        self.lb_t.setStyleSheet(f"color:{C_TEXT}; font-size:9.5pt;")
        self.lb_d = QLabel(desc)
        self.lb_d.setStyleSheet(f"color:{C_DIMMER}; font-size:8pt;")
        box.addWidget(self.lb_t)
        box.addWidget(self.lb_d)
        lay.addLayout(box, 1)
        self.sw = Switch(checked, accent)
        self.sw.toggled.connect(self.toggled)
        lay.addWidget(self.sw, 0, Qt.AlignVCenter)

    def isChecked(self):
        return self.sw.isChecked()

    def setChecked(self, v, emit=False):
        self.sw.setChecked(v, animate=False, emit=emit)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.sw.setChecked(not self.sw.isChecked(), emit=True)


class LinkRow(QWidget):
    """信息行: 左侧标签 + 右侧值(可点击/可带按钮)"""

    clicked = Signal()

    def __init__(self, label, value="", mono=False, chevron=False, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.PointingHandCursor)
        self._hover = False
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.lb_key = QLabel(label)
        self.lb_key.setFixedWidth(62)
        self.lb_key.setStyleSheet(f"color:{C_DIMMER}; font-size:8pt;")
        self.lb_key.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.lb_val = QLabel(value)
        self.lb_val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.lb_val.setTextInteractionFlags(Qt.NoTextInteraction)
        self.chev = QLabel("›")
        self.chev.setStyleSheet(f"color:{C_DIMMER}; font-size:11pt;")
        self.chev.setVisible(chevron)
        lay.addWidget(self.lb_key, 0)
        lay.addWidget(self.lb_val, 1)
        lay.addWidget(self.chev, 0)
        self.setMono(mono)
        self.setMinimumHeight(25)

    def setMono(self, mono):
        if mono:
            self.lb_val.setStyleSheet(f"color:{C_DIM}; font-size:7.8pt; font-family:'{FONT_MONO}','Consolas';")
        else:
            self.lb_val.setStyleSheet(f"color:{C_DIM}; font-size:8.6pt;")

    def setValue(self, text, tip=""):
        self._text = text
        self._tip = tip or text
        self.lb_val.setToolTip(self._tip)
        self._elide()

    def _elide(self):
        txt = getattr(self, "_text", "")
        fm = QFontMetricsF(self.lb_val.font())
        avail = max(60, self.lb_val.width() - 6)
        self.lb_val.setText(fm.elidedText(txt, Qt.ElideMiddle, avail))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._elide()

    def enterEvent(self, e):
        self.lb_val.setStyleSheet(self.lb_val.styleSheet().replace(C_DIM, C_TEXT))

    def leaveEvent(self, e):
        self.lb_val.setStyleSheet(self.lb_val.styleSheet().replace(C_TEXT, C_DIM))

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.clicked.emit()


class ConfirmDialog(QDialog):
    def __init__(self, title, text, ok_text="确定", cancel_text="取消",
                 checkbox=None, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.result_check = False
        self._drag = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 18, 18, 18)
        card = QFrame()
        card.setObjectName("card")
        card.setStyleSheet(f"""
            QFrame#card {{ background:{C_BG}; border:1px solid {C_LINE};
                           border-radius:14px; }}
        """)
        outer.addWidget(card)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(22, 20, 22, 18)
        lay.setSpacing(10)
        t = QLabel(title)
        t.setStyleSheet(f"color:{C_TEXT}; font-size:11pt; font-weight:600;")
        lay.addWidget(t)
        d = QLabel(text)
        d.setWordWrap(True)
        d.setStyleSheet(f"color:{C_DIM}; font-size:9pt; line-height:150%;")
        lay.addWidget(d)
        self.cb = None
        if checkbox:
            from PySide6.QtWidgets import QCheckBox
            self.cb = QCheckBox(checkbox)
            self.cb.setStyleSheet(f"""
                QCheckBox {{ color:{C_DIMMER}; font-size:8.5pt; }}
                QCheckBox::indicator {{ width:14px; height:14px; border-radius:4px;
                    border:1px solid {C_LINE}; background:#111823; }}
                QCheckBox::indicator:checked {{ background:{C_OK}; border-color:{C_OK}; }}
            """)
            lay.addWidget(self.cb)
        lay.addSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addStretch(1)
        b2 = QPushButton(cancel_text)
        b2.setCursor(Qt.PointingHandCursor)
        b2.setFixedHeight(34)
        b2.setMinimumWidth(82)
        b2.setStyleSheet(f"""
            QPushButton {{ background:transparent; color:{C_DIM}; border:1px solid {C_LINE};
                border-radius:9px; font-size:9pt; padding:0 16px; }}
            QPushButton:hover {{ background:#1A222D; color:{C_TEXT}; }}
        """)
        b2.clicked.connect(self.reject)
        b1 = QPushButton(ok_text)
        b1.setCursor(Qt.PointingHandCursor)
        b1.setFixedHeight(34)
        b1.setMinimumWidth(96)
        b1.setStyleSheet(f"""
            QPushButton {{ background:{C_SEA}; color:#04191E; border:none;
                border-radius:9px; font-size:9pt; font-weight:600; padding:0 16px; }}
            QPushButton:hover {{ background:{QColor(C_SEA).lighter(112).name()}; }}
        """)
        b1.clicked.connect(self.accept)
        row.addWidget(b2)
        row.addWidget(b1)
        lay.addLayout(row)
        self.setFixedWidth(400)
        self.setModal(True)

    def done(self, r):
        if self.cb is not None:
            self.result_check = self.cb.isChecked()
        super().done(r)


class TitleBar(QWidget):
    def __init__(self, win, parent=None):
        super().__init__(parent)
        self.win = win
        self.setFixedHeight(46)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(18, 10, 12, 4)
        lay.setSpacing(9)
        ico = QLabel()
        pm = QPixmap(res("assets", "app_64.png"))
        if not pm.isNull():
            ico.setPixmap(pm.scaled(22, 22, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        lay.addWidget(ico)
        t = QLabel("DOTA 2 服务器切换")
        t.setStyleSheet(f"color:{C_TEXT}; font-size:9.8pt; font-weight:600;")
        lay.addWidget(t)
        lay.addStretch(1)
        self.dot = QLabel()
        self.dot.setTextFormat(Qt.RichText)
        self.dot.setStyleSheet("font-size:8pt;")
        lay.addWidget(self.dot)
        lay.addSpacing(4)
        self.b_min = IconButton("min")
        self.b_min.mousePressEvent = lambda e: self.win.hide_to_tray()
        self.b_close = IconButton("close")
        self.b_close.mousePressEvent = lambda e: self.win.hide_to_tray(first=True)
        lay.addWidget(self.b_min)
        lay.addWidget(self.b_close)

    def set_status(self, dot_color, text):
        self.dot.setText(
            f'<span style="color:{dot_color};">●</span>'
            f'<span style="color:{C_DIMMER};">&nbsp;{text}</span>')


class InfoPanel(QFrame):
    def __init__(self, win, parent=None):
        super().__init__(parent)
        self.win = win
        self.setObjectName("infoPanel")
        self.setStyleSheet(f"""
            QFrame#infoPanel {{ background:{C_PANEL}; border:1px solid {C_LINE};
                                border-radius:12px; }}
        """)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 11, 14, 11)
        lay.setSpacing(7)
        self.row_steam = LinkRow("Steam", "", mono=True)
        self.row_dota = LinkRow("游戏目录", "", mono=True)
        self.row_launch = LinkRow("启动项", "", mono=True)
        self.row_acc = LinkRow("Steam 账号", "", mono=False, chevron=True)
        for r in (self.row_steam, self.row_dota, self.row_launch):
            lay.addWidget(r)
        lay.addWidget(self.row_acc)
        self.row_steam.clicked.connect(self.open_steam)
        self.row_dota.clicked.connect(self.open_dota)
        self.row_acc.clicked.connect(self.pick_account)

    def open_steam(self):
        if self.win.snap and self.win.snap.steam_path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.win.snap.steam_path))

    def open_dota(self):
        if self.win.snap and self.win.snap.dota_path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.win.snap.dota_path))

    def pick_account(self):
        if not self.win.snap or not self.win.snap.accounts:
            return
        m = QMenu(self)
        m.setStyleSheet(MENU_QSS)
        m.addAction(self._sep("选择要修改的账号"))
        for a in self.win.snap.accounts:
            if a.region is None:
                continue
            mark = "● " if (self.win.snap.current and a.accid == self.win.snap.current.accid) else "   "
            act = m.addAction(f"{mark}{a.title}   ·  {a.account}")
            act.setData(a.accid)
        m.addSeparator()
        act_all = m.addAction("✓ 同步修改所有账号" if self.win.cfg.get("all_accounts")
                              else "   仅修改所选账号")
        act_all.setCheckable(False)
        act_all.triggered.connect(lambda: self.win.toggle_all_accounts())
        res_ = m.exec(QCursor.pos())
        if res_ and res_.data():
            self.win.set_account(res_.data())

    @staticmethod
    def _sep(text):
        a = QAction(text, None)
        a.setEnabled(False)
        return a


MENU_QSS = f"""
QMenu {{ background:#121922; border:1px solid {C_LINE}; border-radius:10px;
         padding:6px; color:{C_TEXT}; }}
QMenu::item {{ padding:7px 22px 7px 16px; border-radius:6px; font-size:9pt;
               font-family:'{FONT_UI}'; }}
QMenu::item:selected {{ background:#1E2836; }}
QMenu::item:disabled {{ color:{C_DIMMER}; font-size:8pt; padding:6px 16px 2px 16px; }}
QMenu::separator {{ height:1px; background:{C_LINE}; margin:6px 10px; }}
"""
