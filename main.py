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

APP_KEY = "D2RegionSwitcher.full.rc.1"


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
        self.menu.addAction("项目主页 · GitHub", self.win.open_project)
        self.menu.addAction("检查新版本", self.win.check_update)
        a5 = self.menu.addAction("退出")
        a5.triggered.connect(self._quit)

    def _toggle_boot(self):
        try:
            new = not core.autostart_enabled()
            if not core.set_autostart(new):
                raise RuntimeError("请检查 Windows 设置 → 应用 → 启动；本工具不会覆盖系统禁用。")
            self.win.sync_settings()
            self.showMessage("DOTA 2 服务器切换",
                             "已开启开机自启" if new else "已关闭开机自启",
                             self.icon(), 2500)
        except Exception as e:  # noqa: BLE001
            self.showMessage("设置失败", str(e), self.icon(), 4000)

    def _quit(self):
        self.win.poller.stop()
        # A bounded UI observation may be in flight: never destroy a running QThread.
        self.hide()
        def finish():
            jobs=[getattr(self.win,k,None) for k in ("poller","_worker","_boot_worker","_update_worker","_idle_worker")]
            if any(j is not None and j.isRunning() for j in jobs): QTimer.singleShot(100,finish)
            else:
                import local_guard
                local_guard.cleanup()
                self.app.quit()
        finish()


def _setup_log():
    # No persistent diagnostic logs; errors can contain local configuration.
    logging.getLogger().addHandler(logging.NullHandler())
    logging.getLogger().setLevel(logging.CRITICAL+1)

def main():
    _setup_log()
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
    try: return app.exec()
    finally:
        import local_guard
        local_guard.cleanup()


if __name__ == "__main__":
    if "--rc-smoke" in sys.argv:
        from rc_smoke import run
        sys.exit(run())
    sys.exit(main())
