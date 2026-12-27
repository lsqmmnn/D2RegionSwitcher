# -*- coding: utf-8 -*-
"""
雷神加速器联动

雷神以管理员权限运行, 普通权限进程既不能给它发消息也不能注入鼠标,
所以本程序必须以管理员身份运行 (打包时带 requireAdministrator)。

它的界面是 Electron/Chromium, 没有开放 UIA 无障碍树, 无法按控件名定位,
因此采用「唤起窗口 -> 截屏识别按钮 -> 模拟点击」的方式:

  未加速  主按钮 = 白色  宽 204px (CSS .leigod-button.primary)
  加速中  主按钮 = 红色  (CSS .acc-button.speeding  background: Red)
"""
from __future__ import annotations

import os
import time
import winreg

import leigod_cdp
import local_guard as guard

import numpy as np
from PIL import ImageGrab
import ctypes
from ctypes import wintypes as w

user32 = ctypes.windll.user32
user32.SetProcessDPIAware()

TITLE = "雷神加速器"
CLASS = "Chrome_WidgetWin_1"

# 布局常量(基于 1200x750 界面实测, 逻辑像素; 实际按按钮宽度自动校准)
LIST_SEA = (110, 321)     # "我的加速" 第 1 项: DOTA2 东南亚服
LIST_CN = (110, 380)      # 第 2 项: DOTA2国服
BTN_W = 204               # acc-button 固定宽度

WM_CLOSE = 0x0010


# --------------------------------------------------------------------------
# 探测
# --------------------------------------------------------------------------
def exe_path():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Classes\leigod\shell\open\command") as k:
            v = winreg.QueryValueEx(k, "")[0]
    except OSError:
        return None
    v = (v or "").strip()
    if v.startswith('"'):
        end = v.find('"', 1)
        return v[1:end] if end > 0 else None
    return v.split()[0] if v else None


def installed():
    p = exe_path()
    return bool(p and os.path.isfile(p))


def running():
    import core
    return "leigod.exe" in core.running_processes()


def cdp_available(port=None):
    p = leigod_cdp.DEFAULT_PORT if port is None else port
    return leigod_cdp.is_available(port=p)


def hwnd():
    h=user32.FindWindowW(CLASS,TITLE) or 0
    return h if guard.verify_window(h) else 0


def rect(h):
    r = w.RECT()
    user32.GetWindowRect(h, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def _cloaked(h):
    """窗口被 DWM 隐藏(最小化到托盘/其它虚拟桌面)时为 True"""
    try:
        v = ctypes.c_int(0)
        ctypes.windll.dwmapi.DwmGetWindowAttribute(h, 14, ctypes.byref(v), 4)
        return bool(v.value)
    except Exception:
        return False


def ensure_running(timeout=40.0, log=None):
    """雷神没运行就把它启动起来(本程序已是管理员权限, 不会再弹 UAC)"""
    if not guard.allowed():return False
    if running():
        return True
    exe = exe_path()
    if not exe or not os.path.isfile(exe):
        return False
    import subprocess
    cmd = [exe, *leigod_cdp.cdp_launch_args()]
    if log:
        log(f"[雷神] 没在运行, 启动 {' '.join(cmd)}")
    try:
        subprocess.Popen(cmd, cwd=os.path.dirname(exe))
    except OSError:
        return False
    t0 = time.time()
    while time.time() - t0 < timeout:
        time.sleep(1.0)
        if leigod_cdp.is_available(timeout=0.5):
            return True
        if running() and hwnd():
            time.sleep(2.5)          # 等它把界面渲染出来
            return True
    return running()


def visible_hwnd():
    h = hwnd()
    if not h or not user32.IsWindowVisible(h) or user32.IsIconic(h):
        return 0
    l, t, r, b = rect(h)
    if t < -10000 or r - l < 400 or b - t < 300:
        return 0
    if _cloaked(h):
        return 0
    return h


def activate(h, wait=0.35):
    """确保雷神窗口在最前面, 否则截到的是别的窗口"""
    if user32.GetForegroundWindow() == h and not _cloaked(h):
        return True
    try:
        user32.SetForegroundWindow(h)
    except Exception:
        pass
    time.sleep(wait)
    return user32.GetForegroundWindow() == h


def wake(timeout=10.0):
    """把雷神主窗口叫出来, 返回 hwnd"""
    h = hwnd()
    if h and user32.IsIconic(h):        # 上次被我们最小化了
        user32.ShowWindow(h, 9)         # SW_RESTORE
        time.sleep(0.9)
        if user32.IsWindowVisible(h) and not user32.IsIconic(h):
            return h
    h = visible_hwnd()
    if h:
        return h
    try:
        os.startfile("leigod://")
    except OSError:
        pass
    t0 = time.time()
    while time.time() - t0 < timeout:
        time.sleep(0.35)
        h = visible_hwnd()
        if h:
            time.sleep(0.9)   # 等 Chromium 渲染出内容
            return h
    return 0


def _esc():
    user32.keybd_event(0x1B, 0, 0, 0)
    time.sleep(0.04)
    user32.keybd_event(0x1B, 0, 0x0002, 0)


def hide(h, log=None):
    """把窗口收起来 —— 只最小化, 绝不发关闭消息。

    踩过的坑: 雷神收到关闭会弹「温馨提示 / 退出加速器 · 最小化到托盘 / 确定 取消」,
    而且**默认选中"退出加速器"**。这个框一旦被点"确定"就把加速器关了
    (刚给东南亚开的加速也一起没了); 不理它就一直卡在界面上 —— 两边都是坑。

    所以改成最小化: 不会弹框、不会影响正在跑的加速, 下次 wake() 直接还原来点。
    """
    if not h:
        return
    try:
        user32.ShowWindow(h, 6)                 # SW_MINIMIZE
        time.sleep(0.35)
        if log and user32.IsWindowVisible(h) and not user32.IsIconic(h):
            log("[雷神] 最小化没生效")
    except Exception:
        pass


def ready_state(h, log=None):
    """读主按钮状态; 若认不出来(多半是残留确认框挡住了) 先按 Esc 再试一次"""
    st, box, scale = button_state(h)
    if st is None:
        if log:
            log("[雷神] 认不出主按钮, 可能有确认框, 按 Esc 再试")
        activate(h)
        _esc()
        time.sleep(0.5)
        _esc()
        time.sleep(0.6)
        st, box, scale = button_state(h)
    return st, box, scale


# --------------------------------------------------------------------------
# 截图 / 识别
# --------------------------------------------------------------------------
def grab(h):
    if not guard.verify_window(h):raise RuntimeError("Window not verified")
    if not activate(h):
        raise RuntimeError("雷神窗口没在前台, 无法截图")
    l, t, r, b = rect(h)
    img = ImageGrab.grab(bbox=(l, t, r, b), all_screens=True)
    if img.size != (r - l, b - t):
        raise RuntimeError("截图尺寸异常")
    return img


def _block(mask, w, h, min_w=120, min_h=26):
    x0, x1 = int(w * 0.08), int(w * 0.68)
    y0, y1 = int(h * 0.33), int(h * 0.63)
    sub = mask[y0:y1, x0:x1]
    if sub.size == 0:
        return None
    rows = sub.sum(axis=1)
    cand = np.where(rows > min_w)[0]
    if cand.size == 0:
        return None
    groups = np.split(cand, np.where(np.diff(cand) > 4)[0] + 1)
    best = max(groups, key=len)
    if len(best) < min_h:
        return None
    # 在行段内做列投影: 按钮内部有文字, 单行会被切断, 整段投影才能拿到完整宽度
    band = sub[best[0]:best[-1] + 1]
    colsum = band.sum(axis=0)
    thr = max(6, int(len(best) * 0.45))
    cols = np.where(colsum > thr)[0]
    if cols.size < min_w:
        return None
    cg = np.split(cols, np.where(np.diff(cols) > 4)[0] + 1)
    cbest = max(cg, key=len)
    if len(cbest) < min_w:
        return None
    return (int(cbest[0]) + x0, int(best[0]) + y0,
            int(cbest[-1]) + x0, int(best[-1]) + y0)


def detect(img):
    """返回 {'normal': box, 'speeding': box}  (窗口内像素坐标)"""
    a = np.asarray(img.convert("RGB")).astype(np.int16)
    h, w, _ = a.shape
    R, G, B = a[:, :, 0], a[:, :, 1], a[:, :, 2]
    white = (R > 222) & (G > 222) & (B > 222)
    red = (R > 110) & ((R - G) > 55) & ((R - B) > 55)
    out = {}
    for name, m in (("normal", white), ("speeding", red)):
        box = _block(m, w, h)
        if box:
            out[name] = box
    return out


def find_time_button(img):
    """右上角「暂停时长 / 开启时长」按钮

    返回 ((x, y), state):
      state='running' 红色实心按钮 = 当前正在计时, 点一下 -> 暂停
      state='paused'  白色实心按钮 = 已经暂停, 点一下 -> 恢复计时
    """
    a = np.asarray(img.convert("RGB")).astype(np.int16)
    h, w, _ = a.shape
    R, G, B = a[:, :, 0], a[:, :, 1], a[:, :, 2]
    masks = (
        ("running", (R > 105) & ((R - G) > 55) & ((R - B) > 55)),
        ("paused", (R > 205) & (G > 205) & (B > 205)),
    )
    y0, y1 = 0, max(10, int(h * 0.11))
    x0, x1 = int(w * 0.52), w
    for state, m in masks:
        sub = m[y0:y1, x0:x1]
        rows = sub.sum(axis=1)
        cand = np.where(rows > 35)[0]
        if cand.size == 0:
            continue
        groups = np.split(cand, np.where(np.diff(cand) > 3)[0] + 1)
        g = max(groups, key=len)
        if len(g) < 12:
            continue
        band = sub[g[0]:g[-1] + 1]
        cols = np.where(band.sum(axis=0) > len(g) * 0.6)[0]
        if cols.size < 35:
            continue
        cg = np.split(cols, np.where(np.diff(cols) > 4)[0] + 1)
        cb = max(cg, key=len)
        if not (35 <= len(cb) <= 220):
            continue
        return ((int((cb[0] + cb[-1]) / 2) + x0,
                 int((g[0] + g[-1]) / 2) + y0), state)
    return None


def rows_from_image(img, log=None):
    """识别「我的加速」列表里的 Dota 2 行 —— 不写死顺序

    用户经常加速别的游戏, 列表顺序会变(实测顺序: 东南亚 / ROB RUN / 国安 / 港服)。
    靠两个特征认:
      图标: 深红底 + DOTA 红标 -> 平均色 r 明显大于 g/b, 且整体很暗
      区服: 图标右边那面小旗 -> 蓝色=东南亚, 红色=国服
    返回 {'sea': (x, y), 'cn': (x, y)} (窗口内像素坐标)
    """
    a = np.asarray(img.convert("RGB")).astype(np.int16)
    hh, ww, _ = a.shape
    x0, x1 = int(ww * 0.02), int(ww * 0.13)
    sub = a[:, x0:x1]
    sat = sub.max(axis=2) - sub.min(axis=2)
    hit = np.where((sat > 45).sum(axis=1) > 6)[0]
    out = {}
    if hit.size == 0:
        return out
    for g in np.split(hit, np.where(np.diff(hit) > 6)[0] + 1):
        if len(g) < 12:
            continue
        band_sat = sat[g[0]:g[-1] + 1]
        colmask = (band_sat > 45).sum(axis=0) > 2
        idx = np.where(colmask)[0]
        if idx.size == 0:
            continue
        runs = np.split(idx, np.where(np.diff(idx) > 3)[0] + 1)
        runs = [r for r in runs if len(r) >= 6]
        if not runs:
            continue
        icon = runs[0]
        if len(icon) < 18:                      # 图标应该够宽, 太窄的是别的东西
            continue
        icon_px = a[g[0]:g[-1] + 1, x0 + icon[0]:x0 + icon[-1] + 1].reshape(-1, 3)
        mr, mg, mb = [int(v) for v in icon_px.mean(axis=0)]
        if not (70 <= mr <= 155 and mg < 45 and mb < 40
                and (mr - mg) > 45 and (mr - mb) > 55):
            continue                            # 不是 Dota 2 的深红图标
        kind = None
        for r in runs[1:]:
            if not (5 <= len(r) <= 26):
                continue
            bx = a[g[0]:g[-1] + 1, x0 + r[0]:x0 + r[-1] + 1]
            bs = bx.max(axis=2) - bx.min(axis=2)
            m = bs > 38
            if m.sum() < 8:
                continue
            br, bg_, bb = [int(v) for v in bx[m].mean(axis=0)]
            if br > bb + 30:
                kind = "cn"
            elif bb > br + 30:
                kind = "sea"
            if kind:
                if log:
                    log(f"[雷神] 行 y={ (g[0]+g[-1])//2 } 图标={mr},{mg},{mb} 旗色={br},{bg_},{bb} -> {kind}")
                break
        if kind and kind not in out:
            cx = x0 + (icon[0] + icon[-1]) // 2
            out[kind] = (int(cx), int((g[0] + g[-1]) // 2))
    return out


def row_pos(h, kind, scale=1.0, logf=None):
    """取某一行的点击坐标(窗口内像素)。识别不到就退回老的固定位置"""
    try:
        rows = rows_from_image(grab(h), logf)
    except Exception:
        rows = {}
    if kind in rows:
        return rows[kind]
    pos = LIST_SEA if kind == "sea" else LIST_CN
    if logf:
        logf(f"[雷神] 没认出 {kind} 的行, 退回固定位置 {pos}")
    return (int(pos[0] * scale), int(pos[1] * scale))


def button_state(h):
    """('normal'|'speeding'|None, box, scale)"""
    img = grab(h)
    d = detect(img)
    for k in ("speeding", "normal"):
        if k in d:
            bw = d[k][2] - d[k][0]
            return k, d[k], max(0.6, bw / float(BTN_W))
    return None, None, 1.0


# --------------------------------------------------------------------------
# 鼠标
# --------------------------------------------------------------------------
def click(x, y):
    x, y = int(round(x)), int(round(y))
    sw = user32.GetSystemMetrics(0) or 1920
    sh = user32.GetSystemMetrics(1) or 1080
    user32.SetCursorPos(x, y)
    time.sleep(0.06)
    user32.mouse_event(0x0002, 0, 0, 0, 0)   # LEFTDOWN
    time.sleep(0.05)
    user32.mouse_event(0x0004, 0, 0, 0, 0)   # LEFTUP


def click_box(h, box):
    if not guard.verify_window(h) or user32.GetForegroundWindow()!=h:raise RuntimeError("Window not verified")
    l, t, _r, _b = rect(h)
    click(l + (box[0] + box[2]) / 2.0, t + (box[1] + box[3]) / 2.0)


def click_win(h, x, y):
    if not guard.verify_window(h) or user32.GetForegroundWindow()!=h:raise RuntimeError("Window not verified")
    l, t, _r, _b = rect(h)
    click(l + x, t + y)


# --------------------------------------------------------------------------
# 主流程
# --------------------------------------------------------------------------
def _wait_state(h, want, timeout):
    t0 = time.time()
    while time.time() - t0 < timeout:
        time.sleep(0.5)
        st, _box, _sc = button_state(h)
        if st == want:
            return True
    return False


def find_dialog_ok(img):
    """雷神「当前正在加速游戏，是否确定要停止加速?」弹窗里的「确定」白色按钮"""
    a = np.asarray(img.convert("RGB")).astype(np.int16)
    h, w, _ = a.shape
    R, G, B = a[:, :, 0], a[:, :, 1], a[:, :, 2]
    white = (R > 225) & (G > 225) & (B > 225)
    y0, y1 = int(h * 0.45), int(h * 0.86)
    x0, x1 = int(w * 0.15), int(w * 0.66)
    sub = white[y0:y1, x0:x1]
    rows = sub.sum(axis=1)
    cand = np.where(rows > 60)[0]
    if cand.size == 0:
        return None
    for g in np.split(cand, np.where(np.diff(cand) > 4)[0] + 1):
        if len(g) < 22:
            continue
        band = sub[g[0]:g[-1] + 1]
        cols = np.where(band.sum(axis=0) > len(g) * 0.7)[0]
        if cols.size < 55:
            continue
        cg = np.split(cols, np.where(np.diff(cols) > 5)[0] + 1)
        cb = max(cg, key=len)
        if not (55 <= len(cb) <= 200):
            continue
        return (int((cb[0] + cb[-1]) / 2) + x0, int((g[0] + g[-1]) / 2) + y0)
    return None


def dismiss_dialog(h, logf=None):
    """如果有人确认框, 点掉它; 返回是否点了"""
    st, _b, _s = button_state(h)
    if st is not None:
        return False
    try:
        btn = find_dialog_ok(grab(h))
    except Exception:
        return False
    if not btn:
        return False
    click_win(h, btn[0], btn[1])
    if logf:
        logf(f"[雷神] 出现确认框, 点确定 {btn}")
    time.sleep(1.3)
    return True


def apply(region, keep_window=False, log=None):
    """region: 'cn' | 'sea'"""
    def logf(msg):
        if log:
            log(msg)

    if not installed():
        return False, "没有检测到雷神加速器"
    was_running = running()
    if not was_running:
        if not ensure_running(log=logf):
            return False, "雷神没启动起来"
    if not was_running or leigod_cdp.is_available():
        try:
            leigod_cdp.wait_ready(timeout=25.0 if not was_running else 8.0, log=logf)
            return leigod_cdp.apply(region, log=logf)
        except leigod_cdp.CDPUnavailable as e:
            logf(f"[雷神] CDP 不可用, 回退 UI 方案: {e}")
    else:
        logf("[雷神] 当前运行的雷神未开放 CDP 端口, 回退 UI 方案")
    h = wake()
    if not h:
        return False, "唤起雷神窗口失败"
    try:
        l, t, r, b = rect(h)
        W, H = r - l, b - t
        st, box, scale = ready_state(h, logf)
        logf(f"[雷神] 窗口 {W}x{H} 初始={st} scale={scale:.2f}")
        if st is None:
            return False, "雷神界面被对话框挡住了（请手动点一下「取消」）或界面改版了"
        scale = scale or 1.0

        def pick(kind, name):
            x, y = row_pos(h, kind, scale, logf)
            click_win(h, x, y)
            time.sleep(0.95)
            s2, b2, _sc = button_state(h)
            logf(f"[雷神] 选中「{name}」({x},{y}) -> {s2}")
            return s2, b2

        if region == "cn":
            stopped = False
            for kind, nm in (("sea", "东南亚服"), ("cn", "国服")):
                s2, b2 = pick(kind, nm)
                if s2 == "speeding":
                    click_box(h, b2)
                    time.sleep(1.0)
                    if dismiss_dialog(h, logf):
                        pass
                    stopped = _wait_state(h, "normal", 8)
                    logf(f"[雷神] 停止加速 {'成功' if stopped else '失败'}")
                    time.sleep(0.7)
                    break
            # 只有真的停掉了 Dota 的加速才暂停时长。
            # 用户可能正在加速别的游戏(列表里那些行), 那时 pause 会连它一起停掉。
            if stopped:
                msg = "已停止雷神加速"
                tp = find_time_button(grab(h))
                if tp:
                    logf(f"[雷神] 时长按钮 {tp[0]} state={tp[1]}")
                    if tp[1] == "running":
                        click_win(h, tp[0][0], tp[0][1])
                        time.sleep(0.8)
                        msg += "，已暂停时长"
                else:
                    logf("[雷神] 没找到时长按钮")
            else:
                msg = "雷神当前没有在加速 Dota2（没动别的游戏）"
            try:
                pick("cn", "国服")
            except Exception:
                pass
            return True, msg

        s2, b2 = pick("sea", "东南亚服")
        if s2 == "speeding":
            return True, "雷神已在加速东南亚"
        tp = find_time_button(grab(h))
        if tp and tp[1] == "paused":
            logf("[雷神] 时长是暂停状态, 先恢复")
            click_win(h, tp[0][0], tp[0][1])
            time.sleep(1.0)
            s2, b2, _sc = button_state(h)
        if s2 != "normal":
            return False, "没找到「开始加速」按钮"
        click_box(h, b2)
        ok = _wait_state(h, "speeding", 12)
        logf(f"[雷神] 开始加速 {'成功' if ok else '失败'}")
        if not ok:
            tp = find_time_button(grab(h))
            if tp and tp[1] == "paused":
                click_win(h, tp[0][0], tp[0][1])
                time.sleep(1.0)
                s3, b3, _sc = button_state(h)
                if s3 == "normal":
                    click_box(h, b3)
                    ok = _wait_state(h, "speeding", 12)
        return (True, "雷神已开始加速") if ok else (False, "开启加速没成功")
    finally:
        if not keep_window:
            hide(h, logf)


def stop_only(pause_time=True, log=None):
    """只停 Dota2 的加速(会先选中对应行), 用于退出游戏后的自动暂停。

    不能直接点主按钮: 列表里选中项可能是别的游戏(用户经常加速别的),
    那样子按钮是那个游戏的"停止加速", 一点就把人家停了。
    所以先按识别出来的行把 Dota2 的两行点一遍, 看谁在加速。
    """
    def logf(m):
        if log:
            log(m)
    if not running():
        return False, "雷神没在运行"
    if leigod_cdp.is_available():
        try:
            return leigod_cdp.stop_only(pause_time=pause_time, log=logf)
        except leigod_cdp.CDPUnavailable as e:
            logf(f"[雷神] CDP 不可用, 回退 UI 方案: {e}")
    else:
        logf("[雷神] 当前运行的雷神未开放 CDP 端口, 回退 UI 方案")
    h = wake()
    if not h:
        return False, "唤起雷神窗口失败"
    try:
        st, box, scale = ready_state(h, logf)
        if st is None:
            return False, "雷神界面被对话框挡住了（请手动点一下「取消」）"
        box = None
        for kind in ("sea", "cn"):
            x, y = row_pos(h, kind, scale, logf)
            click_win(h, x, y)
            time.sleep(0.9)
            st, b2, scale = ready_state(h, logf)
            logf(f"空闲暂停: {kind} -> {st}")
            if st == "speeding":
                box = b2
                break
        if not box:
            return True, "雷神当前没有在加速 Dota2"
        click_box(h, box)
        time.sleep(1.0)
        dismiss_dialog(h, logf)
        ok = _wait_state(h, "normal", 8)
        if pause_time and ok:
            tp = find_time_button(grab(h))
            if tp and tp[1] == "running":
                click_win(h, tp[0][0], tp[0][1])
                time.sleep(0.5)
        return ok, "已停止加速并暂停时长" if ok else "停止加速没成功"
    finally:
        hide(h, logf)


