# -*- coding: utf-8 -*-
"""剪贴板读写（纯 ctypes，不依赖 pywin32）

只用到 CF_UNICODETEXT。写入失败的常见原因是别的程序正占着剪贴板，
所以带重试。
"""
from __future__ import annotations

import ctypes
import time

user32 = ctypes.windll.user32
k32 = ctypes.windll.kernel32

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

k32.GlobalAlloc.restype = ctypes.c_void_p
k32.GlobalLock.restype = ctypes.c_void_p
k32.GlobalLock.argtypes = [ctypes.c_void_p]
k32.GlobalUnlock.argtypes = [ctypes.c_void_p]
user32.GetClipboardData.restype = ctypes.c_void_p
user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
user32.SetClipboardData.restype = ctypes.c_void_p


def get_text():
    for _ in range(5):
        if not user32.OpenClipboard(0):
            time.sleep(0.08)
            continue
        try:
            h = user32.GetClipboardData(CF_UNICODETEXT)
            if not h:
                return None
            p = k32.GlobalLock(ctypes.c_void_p(h))
            if not p:
                return None
            try:
                return ctypes.wstring_at(p)
            finally:
                k32.GlobalUnlock(ctypes.c_void_p(h))
        finally:
            user32.CloseClipboard()
    return None


def set_text(text, retries=8):
    """写剪贴板；成功返回 True"""
    data = text.encode("utf-16-le") + b"\x00\x00"
    for _ in range(retries):
        if not user32.OpenClipboard(0):
            time.sleep(0.1)
            continue
        try:
            user32.EmptyClipboard()
            h = k32.GlobalAlloc(GMEM_MOVEABLE, len(data))
            if not h:
                return False
            p = k32.GlobalLock(ctypes.c_void_p(h))
            if not p:
                return False
            ctypes.memmove(p, data, len(data))
            k32.GlobalUnlock(ctypes.c_void_p(h))
            user32.SetClipboardData(CF_UNICODETEXT, ctypes.c_void_p(h))
            return True
        finally:
            user32.CloseClipboard()
    return False
