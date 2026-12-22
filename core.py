# -*- coding: utf-8 -*-
"""
Dota 2 服务器切换器 —— Steam / Dota2 启动项读写核心

设计要点:
  * 不依赖第三方库, 纯标准库 + Win32 注册表
  * 只做"最小写入": 保留用户其它启动参数(如 -console -gamestateintegration)
  * 写入前自动备份, 原子替换, 保持原文件编码与缩进风格
  * 全部路径自动探测: 注册表 -> libraryfolders.vdf -> 常见目录兜底
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import winreg

APPID = "570"
DOTA_DIRNAME = "dota 2 beta"
CN_FLAG = "-perfectworld"
CN = "cn"
SEA = "sea"
REGION_NAMES = {CN: "国服 · 完美世界", SEA: "东南亚 · 国际服"}

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "D2RegionSwitcher"

CREATE_NO_WINDOW = 0x08000000
DETACHED_PROCESS = 0x00000008


# --------------------------------------------------------------------------
# 注册表
# --------------------------------------------------------------------------
def _reg_str(root, path, name):
    try:
        with winreg.OpenKey(root, path) as k:
            val, _ = winreg.QueryValueEx(k, name)
            return val if isinstance(val, str) else None
    except OSError:
        return None


# --------------------------------------------------------------------------
# VDF 解析 (KeyValues 轻量实现, 保留文本位置以便就地改写)
# --------------------------------------------------------------------------
class VNode:
    __slots__ = ("key", "value", "children", "kstart", "vstart", "vend",
                 "bstart", "bend")

    def __init__(self):
        self.key = ""
        self.value = None
        self.children = []
        self.kstart = self.vstart = self.vend = -1
        self.bstart = self.bend = -1

    def get(self, key):
        key = key.lower()
        for c in self.children:
            if c.key.lower() == key:
                return c
        return None

    def walk(self):
        for c in self.children:
            yield c
            yield from c.walk()


_ESCAPES = {"n": "\n", "t": "\t", "\\": "\\", '"': '"'}


def _tokenize(s):
    i, n = 0, len(s)
    while i < n:
        c = s[i]
        if c in " \t\r\n":
            i += 1
            continue
        if c == "/" and i + 1 < n and s[i + 1] == "/":
            j = s.find("\n", i)
            i = n if j < 0 else j + 1
            continue
        if c == '"':
            j = i + 1
            buf = []
            while j < n:
                ch = s[j]
                if ch == "\\" and j + 1 < n:
                    buf.append(_ESCAPES.get(s[j + 1], s[j + 1]))
                    j += 2
                    continue
                if ch == '"':
                    break
                buf.append(ch)
                j += 1
            yield ("str", "".join(buf), i, j + 1)
            i = j + 1
            continue
        if c == "{":
            yield ("open", "{", i, i + 1)
            i += 1
            continue
        if c == "}":
            yield ("close", "}", i, i + 1)
            i += 1
            continue
        j = i
        while j < n and s[j] not in ' \t\r\n{}"':
            j += 1
        yield ("str", s[i:j], i, j)
        i = j


def parse_vdf(text: str) -> VNode:
    root = VNode()
    stack = [root]
    pending = None  # 等待 { 或 值 的键节点
    for kind, val, start, end in _tokenize(text):
        if kind == "str":
            if pending is None:
                node = VNode()
                node.key = val
                node.kstart = start
                pending = node
            else:
                pending.value = val
                pending.vstart, pending.vend = start, end
                stack[-1].children.append(pending)
                pending = None
        elif kind == "open":
            if pending is None:
                pending = VNode()
                pending.key = ""
                pending.kstart = start
            pending.bstart = start
            stack[-1].children.append(pending)
            stack.append(pending)
            pending = None
        elif kind == "close":
            for node in reversed(stack):
                if node.bstart >= 0 and node.bend < 0 and node is not root:
                    node.bend = start
                    break
            if len(stack) > 1:
                stack.pop()
            pending = None
    return root


# --------------------------------------------------------------------------
# 路径探测
# --------------------------------------------------------------------------
def _norm(p: str) -> str:
    if not p:
        return p
    p = p.strip().strip('"')
    p = os.path.expandvars(p)
    # Steam 注册表里常写成 e:/program files (x86)/steam
    return os.path.normpath(p.replace("/", "\\"))


def find_steam_path():
    cands = []
    for root, path in (
        (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam"),
    ):
        for name in ("SteamPath", "InstallPath"):
            v = _reg_str(root, path, name)
            if v:
                cands.append(_norm(v))
    for drive in "CDEFGH":
        cands += [f"{drive}:\\Program Files (x86)\\Steam",
                  f"{drive}:\\Program Files\\Steam",
                  f"{drive}:\\Steam",
                  f"{drive}:\\Games\\Steam"]
    for c in cands:
        if c and os.path.isfile(os.path.join(c, "steam.exe")):
            return c
    return None


def _read_text(path):
    with open(path, "r", encoding="utf-8", newline="") as f:
        return f.read()


def library_paths(steam_path):
    """返回 [(库根目录, 该库是否记录过 Dota2)]，主库优先。"""
    out = []
    if steam_path:
        out.append((steam_path, True))
    lf = os.path.join(steam_path or "", "steamapps", "libraryfolders.vdf")
    if os.path.isfile(lf):
        try:
            root = parse_vdf(_read_text(lf))
        except OSError:
            root = None
        if root is not None:
            for node in root.walk():
                if node.get("path") is None or node.value is not None:
                    continue
                lib = _norm(node.get("path").value or "")
                if not lib:
                    continue
                apps = node.get("apps")
                has = bool(apps and apps.get(APPID) is not None)
                if has:
                    # 记录过 570 的库排前面
                    out.insert(0, (lib, True))
                elif all(lib != p for p, _ in out):
                    out.append((lib, False))
    seen, res = set(), []
    for p, has in out:
        k = p.lower()
        if k and k not in seen:
            seen.add(k)
            res.append((p, has))
    return res


def find_dota_path(steam_path):
    """优先返回真正带 dota2.exe 的安装目录（可能是空壳残留目录）。"""
    best, best_score = None, 0
    for lib, _has in library_paths(steam_path):
        p = os.path.join(lib, "steamapps", "common", DOTA_DIRNAME)
        if not os.path.isdir(p):
            continue
        exe = os.path.join(p, "game", "bin", "win64", "dota2.exe")
        if os.path.isfile(exe):
            return p
        if os.path.isdir(os.path.join(p, "game", "dota")) and best_score < 1:
            best, best_score = p, 1
    return best


# --------------------------------------------------------------------------
# 账号与启动项
# --------------------------------------------------------------------------
def login_users(steam_path):
    """解析 loginusers.vdf -> {accountid: {...}}"""
    out = {}
    if not steam_path:
        return out
    p = os.path.join(steam_path, "config", "loginusers.vdf")
    if not os.path.isfile(p):
        return out
    try:
        txt = _read_text(p)
    except OSError:
        return out
    root = parse_vdf(txt)
    for node in root.children:
        for u in node.children:
            sid = u.key
            if not sid.isdigit():
                continue
            try:
                accid = str(int(sid) - 76561197960265728)
            except ValueError:
                continue
            info = {"steamid": sid, "accountid": accid,
                    "persona": "", "account": "", "ts": 0}
            if u.get("PersonaName"):
                info["persona"] = u.get("PersonaName").value or ""
            if u.get("AccountName"):
                info["account"] = u.get("AccountName").value or ""
            if u.get("timestamp"):
                try:
                    info["ts"] = int(u.get("timestamp").value or 0)
                except ValueError:
                    pass
            out[accid] = info
    return out


def account_config(steam_path, accid):
    return os.path.join(steam_path, "userdata", str(accid), "config", "localconfig.vdf")


def _apps_node(root):
    """找到 Software/Valve/Steam/apps 节点。"""
    for node in root.walk():
        if node.key.lower() == "apps" and node.bstart >= 0 and node.children:
            parent = None
            for cand in root.walk():
                if node in cand.children:
                    parent = cand
                    break
            if parent is not None and parent.key.lower() == "steam":
                return node
    # 兜底: 任何含 570 子块的 apps
    for node in root.walk():
        if node.key.lower() == "apps" and node.get(APPID) and node.bstart >= 0:
            return node
    return None


def read_launch_options(text):
    """返回 (value, node) — 找不到时 value=None"""
    root = parse_vdf(text)
    apps = _apps_node(root)
    if apps is None:
        return None, None
    app = apps.get(APPID)
    if app is None or app.bstart < 0:
        return None, None
    lo = app.get("LaunchOptions")
    if lo is None or lo.value is None:
        return "", app
    return lo.value, app


def apply_region(value: str, region: str) -> str:
    """精确增删 -perfectworld 词元, 保留用户其它自定义启动参数"""
    raw = (value or "").strip()
    tokens = re.findall(r'"[^"]*"|\S+', raw)
    kept = [t for t in tokens if t.strip('"').lower() != CN_FLAG]
    if region == CN:
        kept.append(CN_FLAG)
    return " ".join(kept).strip()


def detect_region(value: str) -> str:
    if value and CN_FLAG in value.lower():
        return CN
    return SEA


def set_launch_options(text, region, new_value=None):
    """就地改写 LaunchOptions, 返回 (新文本, 是否命中)"""
    root = parse_vdf(text)
    apps = _apps_node(root)
    if apps is None:
        return text, False
    app = apps.get(APPID)
    if app is None or app.bstart < 0:
        return text, False

    target = apply_region(new_value if new_value is not None else
                          ((app.get("LaunchOptions").value
                            if app.get("LaunchOptions") else "") or ""), region)

    lo = app.get("LaunchOptions")
    if lo is not None and lo.vstart >= 0:
        # 值区间是 $"..."
        return text[:lo.vstart] + '"' + target.replace('"', '') + '"' + text[lo.vend:], True

    # 不存在 -> 插入到 570 块内, 缩进对齐同块第一个键
    pos = app.bstart + 1
    indent = "\t\t\t\t\t\t"
    if app.children:
        child = app.children[0]
        line_start = text.rfind("\n", 0, child.kstart) + 1
        prefix = text[line_start:child.kstart]
        if prefix and not prefix.strip():
            indent = prefix
    insert = "\n" + indent + '"LaunchOptions"\t\t"' + target.replace('"', '') + '"'
    return text[:pos] + insert + text[pos:], True


def backup_dir():
    base = os.environ.get("APPDATA") or tempfile.gettempdir()
    d = os.path.join(base, "D2RegionSwitcher", "backup")
    os.makedirs(d, exist_ok=True)
    return d


def write_text_atomic(path, text, keep_backup=True, tag=""):
    raw = None
    with open(path, "rb") as f:
        raw = f.read()
    bom = raw.startswith(b"\xef\xbb\xbf")
    if keep_backup:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        name = f"{os.path.basename(path)}{tag}.{stamp}.bak"
        try:
            shutil.copy2(path, os.path.join(backup_dir(), name))
        except OSError:
            pass
    data = text.encode("utf-8-sig" if bom else "utf-8")
    tmp = path + ".d2tmp"
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    # 保留时间戳无关紧要, 但需要覆盖原文件
    for attempt in range(6):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.4)
    try:
        with open(path, "wb") as f:
            f.write(data)
        os.remove(tmp)
    except OSError as e:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise e


# --------------------------------------------------------------------------
# 进程控制
# --------------------------------------------------------------------------
def dota_foreground():
    """Dota 2 是否正在前台全屏 —— 在打游戏时别去抢焦点"""
    import ctypes
    u = ctypes.windll.user32
    h = u.GetForegroundWindow()
    if not h:
        return False
    cls = ctypes.create_unicode_buffer(64)
    u.GetClassNameW(h, cls, 64)
    if cls.value != "SDL_app":
        return False
    n = u.GetWindowTextLengthW(h)
    t = ctypes.create_unicode_buffer(n + 1)
    u.GetWindowTextW(h, t, n + 1)
    if "Dota 2" not in t.value:
        return False
    from ctypes import wintypes as w
    r = w.RECT()
    u.GetWindowRect(h, ctypes.byref(r))
    return (r.right - r.left) > 800 and (r.bottom - r.top) > 600


def running_processes():
    """一次性拿到全部进程名(小写), 比逐个过滤快"""
    try:
        out = subprocess.run(["tasklist", "/NH"], capture_output=True, text=True,
                             encoding="gbk", errors="replace",
                             creationflags=CREATE_NO_WINDOW, timeout=15).stdout
    except Exception:
        return set()
    names = set()
    for line in (out or "").splitlines():
        parts = line.split()
        if parts:
            names.add(parts[0].lower().strip())
    return names


def process_running(exe_name):
    try:
        out = subprocess.run(
            ["tasklist", "/NH", "/FI", f"IMAGENAME eq {exe_name}"],
            capture_output=True, text=True, encoding="gbk", errors="replace",
            creationflags=CREATE_NO_WINDOW, timeout=10).stdout
    except Exception:
        return False
    return exe_name.lower() in (out or "").lower()


def steam_running():
    return process_running("steam.exe")


def dota_running():
    return process_running("dota2.exe")


def shutdown_steam(steam_path, timeout=40):
    exe = os.path.join(steam_path, "steam.exe")
    if not os.path.isfile(exe):
        return False
    try:
        subprocess.run([exe, "-shutdown"], creationflags=CREATE_NO_WINDOW, timeout=25)
    except Exception:
        pass
    t0 = time.time()
    while time.time() - t0 < timeout:
        if not steam_running():
            time.sleep(1.2)  # 等它把配置写完
            return True
        time.sleep(0.7)
    return not steam_running()


def start_steam(steam_path):
    exe = os.path.join(steam_path, "steam.exe")
    if not os.path.isfile(exe):
        return False
    # 优先通过 explorer.exe 拉起, 避免管理员权限的本程序把 Steam 也以管理员身份启动
    try:
        subprocess.Popen(["explorer.exe", exe], close_fds=True)
        return True
    except Exception:
        pass
    try:
        subprocess.Popen([exe], cwd=steam_path, close_fds=True,
                         creationflags=DETACHED_PROCESS)
        return True
    except Exception:
        return False


# --------------------------------------------------------------------------
# 开机自启
# --------------------------------------------------------------------------
def _launch_target():
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    script = os.path.abspath(getattr(sys.modules.get("__main__"), "__file__", "") or "")
    if not script.lower().endswith(".py"):
        script = os.path.abspath(sys.argv[0]) if sys.argv and not sys.argv[0].startswith("-") else ""
    pyw = sys.executable.replace("python.exe", "pythonw.exe")
    if not os.path.isfile(pyw):
        pyw = sys.executable
    return f'"{pyw}" "{script}"' if script else f'"{pyw}"'


def autostart_command():
    return _launch_target() + " --silent"


def autostart_enabled():
    v = _reg_str(winreg.HKEY_CURRENT_USER, RUN_KEY, RUN_VALUE)
    return bool(v)


TASK_NAME = "D2RegionSwitcher"


def _schtasks(args, timeout=8):
    try:
        return subprocess.run(["schtasks"] + args, capture_output=True, text=True,
                              encoding="gbk", errors="replace",
                              creationflags=CREATE_NO_WINDOW, timeout=timeout)
    except Exception:
        return None


def _task_exists():
    r = _schtasks(["/query", "/tn", TASK_NAME])
    return bool(r and r.returncode == 0)


def autostart_value():
    return _reg_str(winreg.HKEY_CURRENT_USER, RUN_KEY, RUN_VALUE)


def _set_run_value(v):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                        winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, RUN_VALUE, 0, winreg.REG_SZ, v)


def _del_run_value():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                            winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, RUN_VALUE)
    except OSError:
        pass


def autostart_enabled():
    """注册表有值, 或上次成功设置过计划任务 -> 视为已开启
    (每次查 schtasks 会很慢, 还容易被安全软件卡住, 所以用配置里的标记兜底)"""
    if autostart_value():
        return True
    try:
        return bool(load_cfg().get("autostart_on"))
    except Exception:
        return False


def set_autostart(on):
    """优先计划任务(最高权限登录启动, 不弹 UAC); 被安全软件拦住时退回 Run 项"""
    cfg = load_cfg()
    if on:
        target = autostart_command()
        ok = False
        try:
            r = _schtasks(["/create", "/tn", TASK_NAME, "/tr", target,
                           "/sc", "onlogon", "/rl", "HIGHEST", "/f"])
            if r is not None and r.returncode == 0:
                ok = True
                _del_run_value()
                logging.info("autostart: task created")
            else:
                logging.warning("autostart: schtasks failed rc=%s err=%s",
                                getattr(r, "returncode", None),
                                (getattr(r, "stderr", "") or "")[:200])
        except Exception:
            logging.exception("autostart: schtasks exception")
        if not ok:
            try:
                _set_run_value(target)
                ok = True
                logging.info("autostart: fell back to HKCU Run")
            except OSError:
                logging.exception("autostart: run key failed")
        cfg["autostart_on"] = ok
        save_cfg(cfg)
        return ok
    try:
        _schtasks(["/delete", "/tn", TASK_NAME, "/f"])
    except Exception:
        pass
    _del_run_value()
    cfg["autostart_on"] = False
    save_cfg(cfg)
    return True


def refresh_autostart():
    """exe 被移动/改名后, 把自启项指回新位置"""
    if not autostart_enabled():
        return
    cfg = load_cfg()
    here = sys.executable if getattr(sys, "frozen", False) else sys.argv[0]
    if cfg.get("autostart_exe") != here:
        if set_autostart(True):
            cfg["autostart_exe"] = here
            save_cfg(cfg)


# --------------------------------------------------------------------------
# 设置持久化
# --------------------------------------------------------------------------
def config_path():
    base = os.environ.get("APPDATA") or tempfile.gettempdir()
    d = os.path.join(base, "D2RegionSwitcher")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "config.json")


DEFAULT_CFG = {
    "all_accounts": True,
    "leigod_link": True,
    "auto_pause": True,
    "restart_steam": False,
    "time_opened": False,
    "account": "",
    "first_run_done": False,
}


def load_cfg():
    cfg = dict(DEFAULT_CFG)
    try:
        with open(config_path(), "r", encoding="utf-8") as f:
            cfg.update(json.load(f))
    except Exception:
        pass
    return cfg


def save_cfg(cfg):
    try:
        with open(config_path(), "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except OSError:
        pass


# --------------------------------------------------------------------------
# 汇总状态
# --------------------------------------------------------------------------
class Account:
    def __init__(self, accid, persona, account, ts, cfg_path, region, launch):
        self.accid = accid
        self.persona = persona
        self.account = account
        self.ts = ts
        self.cfg_path = cfg_path
        self.region = region      # None = 该账号无 Dota2 配置
        self.launch = launch

    @property
    def title(self):
        return self.persona or self.account or self.accid


class Snapshot:
    def __init__(self):
        self.steam_path = None
        self.dota_path = None
        self.accounts = []
        self.current = None
        self.error = ""

    @property
    def region(self):
        return self.current.region if self.current else None


def snapshot():
    snap = Snapshot()
    snap.steam_path = find_steam_path()
    if not snap.steam_path:
        snap.error = "未找到 Steam 安装目录"
        return snap
    snap.dota_path = find_dota_path(snap.steam_path)
    users = login_users(snap.steam_path)
    ud = os.path.join(snap.steam_path, "userdata")
    ids = []
    if os.path.isdir(ud):
        ids = [d for d in os.listdir(ud) if d.isdigit()]
    for accid in ids:
        cfgp = account_config(snap.steam_path, accid)
        if not os.path.isfile(cfgp):
            continue
        info = users.get(accid, {})
        region, launch = None, None
        try:
            text = _read_text(cfgp)
            val, _node = read_launch_options(text)
            if val is not None:
                region = detect_region(val)
                launch = val
        except OSError:
            continue
        acc = Account(accid, info.get("persona", ""), info.get("account", ""),
                      info.get("ts", 0), cfgp, region, launch)
        snap.accounts.append(acc)
    snap.accounts.sort(key=lambda a: (a.region is None, -a.ts))
    with_dota = [a for a in snap.accounts if a.region is not None]
    snap.current = with_dota[0] if with_dota else (snap.accounts[0] if snap.accounts else None)
    if snap.current and snap.current.region is None:
        # 选中的账号没有 dota 配置, 退回到有配置的
        snap.current = with_dota[0] if with_dota else snap.current
    return snap
