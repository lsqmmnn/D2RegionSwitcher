# -*- coding: utf-8 -*-
"""DOTA 2 服务器切换 —— 程序入口 / 托盘"""
from __future__ import annotations

import ctypes
import logging
import os
import sys
import time
import traceback

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QAction, QFont, QIcon, QPixmap
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QApplication, QMenu, QSystemTrayIcon)

import core
import ui as U
from window import MainWindow

APP_KEY = "D2RegionSwitcher.single.1"


def _icon(name):
    p = U.res("assets", name)
    return QIcon(p) if os.path.isfile(p) else QIcon()


class Tray(QSystemTrayIcon):
    def __init__(self, win, app):
        super().__init__()
        self.win = win
        self.app = app
        self._icons = {core.CN: _icon("cn.ico"), core.SEA: _icon("sea.ico")}
        self.setIcon(self._icons[core.SEA])
        self.setToolTip("DOTA 2 服务器切换")
        self.menu = QMenu()
        self.menu.setStyleSheet(U.MENU_QSS)
        self.menu.aboutToShow.connect(self._rebuild)
        self.setContextMenu(self.menu)
        self.activated.connect(self._on_activated)

    def set_region(self, region):
        ic = self._icons.get(region) or self._icons[core.SEA]
        self.setIcon(ic)
        name = "国服" if region == core.CN else "东南亚"
        self.setToolTip(f"DOTA 2 服务器切换\n当前：{name}")

    def _on_activated(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.win.show_panel()

    def _rebuild(self):
        self.menu.clear()
        region = self.win.snap.region if self.win.snap else None
        head = QAction("DOTA 2 服务器", self.menu)
        head.setEnabled(False)
        self.menu.addAction(head)

        a1 = self.menu.addAction(("● " if region == core.CN else "    ") + "国服（完美世界）")
        a1.triggered.connect(lambda: self.win.switch_to(core.CN))
        a2 = self.menu.addAction(("● " if region == core.SEA else "    ") + "东南亚（国际服）")
        a2.triggered.connect(lambda: self.win.switch_to(core.SEA))
        self.menu.addSeparator()

        a3 = self.menu.addAction("打开控制面板")
        a3.triggered.connect(self.win.show_panel)
        boot = core.autostart_enabled()
        a4 = self.menu.addAction(("✓ " if boot else "    ") + "开机自动启动")
        a4.triggered.connect(lambda: self._toggle_boot())
        self.menu.addSeparator()
        a5 = self.menu.addAction("退出")
        a5.triggered.connect(self._quit)

    def _toggle_boot(self):
        try:
            new = not core.autostart_enabled()
            core.set_autostart(new)
            self.win.sync_settings()
            self.showMessage("DOTA 2 服务器切换",
                             "已开启开机自启" if new else "已关闭开机自启",
                             self.icon(), 2500)
        except Exception as e:  # noqa: BLE001
            self.showMessage("设置失败", str(e), self.icon(), 4000)

    def _quit(self):
        self.win.poller.stop()
        self.hide()
        self.app.quit()


def _setup_log():
    base = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"),
                        "D2RegionSwitcher")
    try:
        os.makedirs(base, exist_ok=True)
        path = os.path.join(base, "app.log")
        if os.path.isfile(path) and os.path.getsize(path) > 800_000:
            os.replace(path, path + ".old")
        logging.basicConfig(filename=path, level=logging.INFO,
                            format="%(asctime)s %(levelname)s %(message)s",
                            encoding="utf-8")
    except Exception:
        pass

    def hook(t, v, tb):
        logging.error("未捕获异常:\n%s", "".join(traceback.format_exception(t, v, tb)))
        sys.__excepthook__(t, v, tb)

    sys.excepthook = hook


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def elevate_if_needed():
    """雷神以管理员权限运行, 普通权限碰不了它 -> 启动时自动提权"""
    if is_admin():
        return True
    if "--no-elevate" in sys.argv or not getattr(sys, "frozen", False):
        return True
    args = " ".join(f'"{a}"' if " " in a else a for a in sys.argv[1:]
                    if a != "--no-elevate")
    try:
        r = ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable,
                                                args, None, 1)
        return int(r) <= 32
    except Exception:
        return True


def main():
    _setup_log()
    if not elevate_if_needed():
        return 0
    logging.info("启动, args=%s", sys.argv)
    app = QApplication(sys.argv)
    app.setApplicationName("DOTA 2 服务器切换")
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(_icon("app.ico"))
    f = QFont("Microsoft YaHei UI")
    f.setPointSizeF(9.0)
    app.setFont(f)

    # 单实例: 双击快的时候两个进程会同时起来同时判定"没有实例",
    # 所以连接要重试几次, 并且 listen 失败也必须退出
    for i in range(6):
        sock = QLocalSocket()
        sock.connectToServer(APP_KEY)
        if sock.waitForConnected(250):
            sock.write(b"show")
            sock.flush()
            sock.waitForBytesWritten(300)
            logging.info("已有实例在运行, 通知它显示后退出")
            return 0
        sock.abort()
        if i >= 2:
            break
        time.sleep(0.3)
    QLocalServer.removeServer(APP_KEY)
    server = QLocalServer()
    if not server.listen(APP_KEY):
        logging.info("listen 失败, 说明已有实例在运行 -> 退出")
        return 0

    cfg = core.load_cfg()
    core.refresh_autostart()
    win = MainWindow(cfg)
    tray = Tray(win, app)
    win.tray = tray
    tray.show()
    tray.set_region(win.snap.region if win.snap else core.SEA)
    logging.info("tray available=%s visible=%s geo=%s",
                 QSystemTrayIcon.isSystemTrayAvailable(), tray.isVisible(),
                 win.snap.region if win.snap else "?")

    def on_conn():
        c = server.nextPendingConnection()
        if c:
            c.readyRead.connect(lambda: win.show_panel())
            c.disconnected.connect(c.deleteLater)
    server.newConnection.connect(on_conn)

    if not cfg.get("first_run_done"):
        cfg["first_run_done"] = True
        core.save_cfg(cfg)
        tray.showMessage("DOTA 2 服务器切换已就绪",
                         "右下角托盘图标右键即可切换国服 / 东南亚。",
                         tray.icon(), 6000)

    silent = "--silent" in sys.argv
    if not silent:
        win.show_panel()
        win.center_on_screen() if hasattr(win, "center_on_screen") else None
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
