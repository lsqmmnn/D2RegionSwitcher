# -*- coding: utf-8 -*-
"""界面预览截图(开发用)"""
import os
import sys

from PySide6.QtCore import QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import core
import ui as U
from window import MainWindow

app = QApplication(sys.argv)
app.setQuitOnLastWindowClosed(False)
f = QFont("Microsoft YaHei UI")
f.setPointSizeF(9.0)
app.setFont(f)

win = MainWindow(core.load_cfg())
win.show()
win.refresh()

out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "preview.png")


def shot():
    pm = win.grab()
    pm.save(out)
    print("saved", out, pm.size())
    app.quit()


QTimer.singleShot(900, shot)
app.exec()
