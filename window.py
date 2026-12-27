# -*- coding: utf-8 -*-
"""主窗口"""
from __future__ import annotations

import logging
import os
import time

from PySide6.QtCore import (QEasingCurve, QPointF, QRectF, Qt, QThread, QTimer,
                            Signal)
from PySide6.QtGui import QDesktopServices
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QPushButton
from PySide6.QtGui import (QColor, QFont, QIcon, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap, QRadialGradient)
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel,
                               QMessageBox, QSizePolicy, QVBoxLayout, QWidget)

import clip
import core
import leigod
import local_guard as guard
import steam_cef
import ui as U

MARGIN = 14          # 阴影留白
RADIUS = 16


class Worker(QThread):
    done = Signal(object)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self.fn = fn

    def run(self):
        try:
            r = self.fn()
        except Exception as e:  # noqa: BLE001
            r = (False, "操作失败；请核对本机客户端状态。", None)
        self.done.emit(r)


import threading
from pathlib import Path
from rc_process import snapshot as read_names
from dota_watch import DotaWatch

class Poller(QThread):
    status=Signal(object)
    def __init__(self,parent=None):
        super().__init__(parent)
        self._stop=threading.Event()
    def stop(self): self._stop.set()
    def run(self):
        while not self._stop.is_set():
            self.status.emit(read_names())
            self._stop.wait(4)

class MainWindow(QWidget):
    def __init__(self, cfg, tray=None):
        super().__init__()
        self.cfg = cfg
        self.cfg.pop("game_bindings",None)
        self.tray = tray
        self.snap = None
        self._busy = False
        self._drag = None
        self._steam_on = False
        self._dota_on = False
        self._hint_shown = False
        self._worker = None
        self._idle_worker = None
        self._boot_worker = None
        self._boot_busy = False
        self._accel_by_us = False  # never trust a previous session
        self._dota_watch = DotaWatch()
        self._flash_timer = QTimer(self)
        self._flash_timer.setSingleShot(True)
        self._flash_timer.timeout.connect(self._flash_expired)

        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Window | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle("DOTA 2 服务器切换")
        self.setFixedWidth(500)
        ico = U.res("assets", "app.ico")
        if os.path.isfile(ico):
            self.setWindowIcon(QIcon(ico))

        self._build()
        self.refresh()
        self.poller = Poller(self)
        self.poller.status.connect(self._on_proc_status)
        self.poller.start()

    # ---------------------------------------------------------------- layout
    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(MARGIN, MARGIN, MARGIN, MARGIN)
        outer.setSpacing(0)

        self.title = U.TitleBar(self)
        outer.addWidget(self.title)

        body = QVBoxLayout()
        body.setContentsMargins(16, 2, 16, 14)
        body.setSpacing(11)
        outer.addLayout(body)

        cards = QHBoxLayout()
        cards.setSpacing(10)
        self.card_cn = U.RegionCard(core.CN, "国服", "自动设启动项 · 关加速", "-perfectworld", U.C_CN)
        self.card_sea = U.RegionCard(core.SEA, "东南亚", "清空启动项 · 开雷神加速", "留空", U.C_SEA,
                                          mono=False)
        for c in (self.card_cn, self.card_sea):
            c.clicked.connect(self.switch_to)
            cards.addWidget(c, 1)
        body.addLayout(cards)

        self.info = U.InfoPanel(self)
        body.addWidget(self.info)

        # 设置面板
        panel = QFrame()
        panel.setObjectName("settingsPanel")
        panel.setStyleSheet(
            f"QFrame#settingsPanel {{ background:{U.C_PANEL}; border:1px solid {U.C_LINE};"
            f" border-radius:12px; }}")
        pl = QVBoxLayout(panel)
        pl.setContentsMargins(14, 8, 14, 8)
        pl.setSpacing(0)
        self.t_leg = U.ToggleRow("联动雷神加速器", "切东南亚自动开加速，切国服自动关", True, U.C_OK)
        self.t_idle = U.ToggleRow("退出 Dota 2 五分钟后暂停时长", "仅限本工具本次开启的 Dota 2 加速", True, U.C_OK)
        self.t_boot = U.ToggleRow("开机自动启动", "随系统启动，常驻托盘", False, U.C_OK)
        self.t_leg.toggled.connect(self._on_leg_toggled)
        self.t_idle.toggled.connect(self._on_idle_toggled)
        self.t_boot.toggled.connect(self._on_boot_toggled)
        for i, r in enumerate((self.t_leg, self.t_idle, self.t_boot)):
            if i:
                ln = QFrame()
                ln.setFixedHeight(1)
                ln.setStyleSheet(f"background:{U.C_LINE};")
                pl.addWidget(ln)
            pl.addWidget(r)
        body.addWidget(panel)
        footer=QHBoxLayout()
        self.update_btn=QPushButton("检查新版本")
        self.update_btn.clicked.connect(self.check_update)
        self.github_btn=QPushButton("GitHub 项目")
        self.github_btn.clicked.connect(self.open_project)
        for button in (self.update_btn,self.github_btn): footer.addWidget(button)
        body.addLayout(footer)
        # 状态栏
        st = QWidget()
        st.setFixedHeight(26)
        sl = QHBoxLayout(st)
        sl.setContentsMargins(2, 0, 2, 0)
        sl.setSpacing(6)
        self.lb_status = QLabel()
        self.lb_status.setTextFormat(Qt.RichText)
        self.lb_status.setStyleSheet("font-size:8.3pt;")
        sl.addWidget(self.lb_status, 0)
        sl.addStretch(1)
        self.lb_hint = QLabel("点一下卡片即可")
        self.lb_hint.setStyleSheet(f"color:{U.C_DIMMER}; font-size:8pt;")
        sl.addWidget(self.lb_hint, 0)
        body.addWidget(st)

        self._set_status("就绪", U.C_OK)
        self.t_leg.setChecked(bool(self.cfg.get("leigod_link", True)))
        self.t_idle.setChecked(bool(self.cfg.get("auto_pause", True)))
        self.t_boot.setChecked(core.autostart_enabled())
        self.t_boot.setToolTip({"disabled_by_windows":"Windows 已禁用：请在 设置 → 应用 → 启动 中手动开启。","path_mismatch":"启动路径已失效，请重新打开本开关。","read_error":"无法核对注册表或当前程序路径。"}.get(core.boot_status().reason,"使用当前用户的 Windows 登录启动项，无需管理员权限。"))

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(MARGIN, MARGIN, -MARGIN, -MARGIN)
        # 柔和投影
        p.setPen(Qt.NoPen)
        for i in range(12, 0, -1):
            a = int(3 + 11 * (1 - i / 12.0) ** 2.2)
            p.setBrush(QColor(0, 0, 0, a))
            p.drawRoundedRect(r.adjusted(-i * 0.85, -i * 0.85 + 2, i * 0.85, i * 0.85 + 4),
                              RADIUS + i * 0.5, RADIUS + i * 0.5)
        # 主体
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        g.setColorAt(0.0, QColor("#111721"))
        g.setColorAt(1.0, QColor(U.C_BG))
        p.setBrush(g)
        p.drawRoundedRect(r, RADIUS, RADIUS)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor("#242F3D"), 1))
        p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), RADIUS - 0.5, RADIUS - 0.5)

        # 氛围光: 左上红 / 右上青
        path = QPainterPath()
        path.addRoundedRect(r, RADIUS, RADIUS)
        p.save()
        p.setClipPath(path)
        p.setPen(Qt.NoPen)
        g1 = QRadialGradient(QPointF(r.left() + r.width() * 0.12, r.top() - 20), r.width() * 0.72)
        g1.setColorAt(0.0, QColor(228, 66, 62, 40))
        g1.setColorAt(1.0, QColor(228, 66, 62, 0))
        p.setBrush(g1)
        p.drawRect(r)
        g2 = QRadialGradient(QPointF(r.right() - r.width() * 0.08, r.top() - 40), r.width() * 0.66)
        g2.setColorAt(0.0, QColor(34, 184, 207, 34))
        g2.setColorAt(1.0, QColor(34, 184, 207, 0))
        p.setBrush(g2)
        p.drawRect(r)
        p.restore()

    # ---------------------------------------------------------------- data
    def refresh(self):
        try:
            self.snap = core.snapshot()
        except Exception as e:  # noqa: BLE001
            self._set_status(f"读取失败：{e}", U.C_WARN)
            return
        s = self.snap
        self.card_cn.code = "-perfectworld"
        self.card_sea.code = "留空"
        for c, reg in ((self.card_cn, core.CN), (self.card_sea, core.SEA)):
            c.selected = (s.region == reg)
            c.update()

        self.info.row_steam.setValue(self._pretty(s.steam_path) or "未找到 Steam")
        self.info.row_dota.setValue(self._pretty(s.dota_path) or "未找到 Dota 2")
        cur = s.current
        if cur is not None:
            self.info.row_launch.setValue(
                cur.launch if cur.launch else "（空，国际服）",
                "当前账号的启动项")
            title = cur.title
            n = len([a for a in s.accounts if a.region is not None])
            extra = f"  ·  {n} 个账号" if n > 1 else ""
            self.info.row_acc.setValue(f"{title}{extra}",
                                       f"账号 ID {cur.accid}")
        else:
            self.info.row_launch.setValue("—")
            self.info.row_acc.setValue("未登录过 Steam")

        if s.error:
            self._set_status(s.error, U.C_WARN)
        elif cur is not None:
            name = "国服" if s.region == core.CN else "东南亚"
            self._set_status(f"当前：{name}", U.C_OK)
            if self.tray:
                self.tray.set_region(s.region)
        self._update_dot()

    @staticmethod
    def _pretty(path):
        if not path:
            return path
        return path[0].upper() + path[1:] if len(path) > 1 else path

    def _update_dot(self):
        if self._dota_on:
            self.title.set_status(U.C_WARN, "游戏中")
        elif self._steam_on:
            self.title.set_status(U.C_OK, "Steam 运行中")
        else:
            self.title.set_status(U.C_DIMMER, "Steam 未运行")

    def _on_proc_status(self,names):
        if names is None:
            self._dota_watch.reset()
            return
        steam_on,dota_on="steam.exe" in names,"dota2.exe" in names
        changed=steam_on!=self._steam_on or dota_on!=self._dota_on
        self._steam_on,self._dota_on=steam_on,dota_on
        if changed:self._update_dot()
        if self._dota_watch.update(dota_on,self._watch_enabled()):
            self._on_idle_timeout()

    def _watch_enabled(self):
        return (guard.allowed() and not self._busy and self._accel_by_us and self.t_idle.isChecked()
                and self.t_leg.isChecked())
    def sync_watch(self):
        if hasattr(self,"_dota_watch"): self._dota_watch.reset()

    def open_project(self):
        QDesktopServices.openUrl(QUrl("https://github.com/lsqmmnn/D2RegionSwitcher"))
    def check_update(self):
        if getattr(self,"_update_worker",None) and self._update_worker.isRunning(): return
        self.update_btn.setEnabled(False)
        def job():
            from updates import check_and_stage,UpdateUnavailable,UpdateError
            try:
                file=check_and_stage("1.1.3",Path(os.environ.get("LOCALAPPDATA") or Path.home())/"D2RegionSwitcherFullRC"/"updates")
                return True,"新版已验签，单独保存在："+str(file)+"。当前版本未替换。",None
            except UpdateUnavailable as e: return False,("正式签名发布渠道尚未启用，本次未下载。" if "identity" in str(e) else "当前已是最新版本。"),None
            except UpdateError: return False,"未取得可信的新版本；当前程序未变。",None
        def done(result):
            ok,msg,_=result
            self.update_btn.setEnabled(True)
            QMessageBox.information(self,"软件更新",msg)
        self._update_worker=Worker(job,self)
        self._update_worker.done.connect(done)
        self._update_worker.start()

    def _set_status(self, text, color=U.C_DIM):
        self.lb_status.setText(
            f'<span style="color:{color};">●</span>'
            f'<span style="color:{U.C_DIM};">&nbsp;{text}</span>')
        self.lb_status.setToolTip(text)

    def flash(self, text, color=U.C_OK, ms=4500):
        """状态栏提示; 用单个 timer, 新的提示会取消上一个的复位, 避免互相覆盖"""
        self._set_status(text, color)
        self._flash_timer.start(ms)

    def _flash_expired(self):
        if not self._busy:
            self.refresh()

    # ---------------------------------------------------------------- settings
    def _on_leg_toggled(self, v):
        self.cfg["leigod_link"] = v
        self.sync_watch()
        core.save_cfg(self.cfg)

    def _on_idle_toggled(self, v):
        self.cfg["auto_pause"] = v
        self.sync_watch()
        core.save_cfg(self.cfg)

    def _on_boot_toggled(self, v):
        if getattr(self, "_boot_busy", False):
            return
        self._boot_busy = True
        self.flash("正在设置开机自启…", U.C_DIM, 2000)

        def job():
            try:
                return core.set_autostart(v), "", None
            except Exception:  # noqa: BLE001
                logging.exception("set_autostart failed")
                return False, "", None

        self._boot_worker = Worker(job, self)
        self._boot_worker.done.connect(lambda r: self._boot_done(bool(r[0]), v))
        self._boot_worker.start()

    def _boot_done(self, ok, v):
        self._boot_busy = False
        if ok:
            self.t_boot.setChecked(v)      # 确保视觉状态与注册表一致
            self.flash("已开启开机自启" if v else "已关闭开机自启", U.C_OK, 4000)
        else:
            self.flash("设置失败（安全软件可能拦了计划任务）", U.C_WARN, 5000)
            self.t_boot.setChecked(core.autostart_enabled())
        self.t_boot.setToolTip({"disabled_by_windows":"Windows 已禁用：请在 设置 → 应用 → 启动 中手动开启。","path_mismatch":"启动路径已失效，请重新打开本开关。","read_error":"无法核对注册表或当前程序路径。"}.get(core.boot_status().reason,"使用当前用户的 Windows 登录启动项，无需管理员权限。"))

    def set_account(self, accid):
        self.cfg["account"] = accid
        core.save_cfg(self.cfg)
        if self.snap:
            for a in self.snap.accounts:
                if a.accid == accid:
                    self.snap.current = a
                    break
        self.refresh()

    def sync_settings(self):
        self.t_boot.setChecked(core.autostart_enabled())
        self.t_boot.setToolTip({"disabled_by_windows":"Windows 已禁用：请在 设置 → 应用 → 启动 中手动开启。","path_mismatch":"启动路径已失效，请重新打开本开关。","read_error":"无法核对注册表或当前程序路径。"}.get(core.boot_status().reason,"使用当前用户的 Windows 登录启动项，无需管理员权限。"))

    # ---------------------------------------------------------------- switch
    def switch_to(self, region):
        if self._busy:
            return
        self._start_job(region, "国服" if region == core.CN else "东南亚")

    def _start_job(self, region, name):
        if not guard.allowed():
            answer=QMessageBox.question(self,"本次会话：第三方客户端本地联动许可","本功能使用 Steam / 雷神非公开的本地调试接口，可能创建 Steam 本地调试标记或以调试方式启动雷神；也可能在必要时将雷神窗口置前并执行图像识别点击。接口不保证由厂商支持，即使仅本机监听也存在风险。工具会验证监听地址和程序归属，退出时仅移除本次创建且未变更的标记；已经开启的调试监听可能要正常退出相关客户端才消失。本次确认才允许联动，不会后台静默启用。是否同意？",QMessageBox.Yes|QMessageBox.No,QMessageBox.No)
            if answer!=QMessageBox.Yes:return
            guard.allow()
        self._busy = True
        self.sync_watch()
        for c in (self.card_cn, self.card_sea):
            c.busy = True
            c.update()
        self._set_status(f"正在处理{name}…", U.C_SEA)

        cfg_leg = bool(self.cfg.get("leigod_link", True))
        dota_on = self._dota_on

        # 仅在需要回退 UI 截图点击雷神时才收起面板, CDP 后台控制不挡操作
        need_hide = cfg_leg and leigod.running() and not leigod.cdp_available()
        self._was_visible = self.isVisible() and need_hide
        if self._was_visible:
            self.hide()

        def job():
            msgs, warns = [], []
            payload = {}
            logging.info("switch -> %s leg=%s dota=%s", region, cfg_leg, dota_on)

            # ---- 1. Steam 启动项: 优先 CEF 实时无感修改; 端口未开时按 Steam 运行态自动回退
            snap_now = self.snap
            steam_path = (snap_now.steam_path if snap_now else None) or core.find_steam_path()
            flag_ready = steam_cef.ensure_debug_flag(steam_path)
            steam_done = False
            try:
                ok_s, m_s, new_launch = steam_cef.apply_region(region, log=logging.info)
                if ok_s:
                    msgs.append(m_s)
                    payload["steam_launch"] = new_launch
                    payload["steam_region"] = region
                    steam_done = True
            except steam_cef.SteamCEFUnavailable as e:
                logging.info("steam_cef unavailable (%s), falling back", e)
            except Exception as e:  # noqa: BLE001
                logging.exception("steam_cef failed, falling back")
                warns.append(f"Steam CEF 异常，已回退：{e}")

            if not steam_done:
                if not core.steam_running():
                    # Steam 未运行: 直接静默改写当前账号 localconfig.vdf, 无内存覆盖风险
                    ok_vdf, m_vdf, new_val = self._write_vdf_offline(region)
                    if ok_vdf:
                        payload["steam_launch"] = new_val
                        payload["steam_region"] = region
                        msgs.append(m_vdf)
                        steam_done = True
                    else:
                        warns.append(m_vdf)
                else:
                    # Steam 运行中但未开启 8080 调试端口 -> 标记弹窗引导重启一次 Steam, 同时做兜底提示
                    payload["steam_cef_needs_restart"] = True
                    payload["steam_path"] = steam_path
                    payload["steam_flag_ready"] = flag_ready
                    payload["target_region"] = region
                    hint = "需重启一次 Steam 开启自动修改" if flag_ready else "未能写入 Steam 调试配置"
                    if region == core.CN:
                        try:
                            if clip.set_text(core.CN_FLAG):
                                msgs.append(f"已复制 {core.CN_FLAG}（{hint}）")
                            else:
                                warns.append(f"写剪贴板失败（{hint}）")
                        except Exception as e:  # noqa: BLE001
                            logging.exception("clipboard failed")
                            warns.append(f"复制到剪贴板失败：{e}")
                    else:
                        warns.append(f"暂未自动清空启动项（{hint}）")

            # ---- 2. 雷神
            if not cfg_leg:
                pass
            elif not leigod.installed():
                warns.append("没找到雷神加速器")
            elif core.dota_foreground():
                warns.append("Dota2 正在全屏前台，没动加速器")
            else:
                if not leigod.running():
                    msgs.append("雷神没开，正在启动（约 20 秒）")
                try:
                    ok, m = leigod.apply(
                        "cn" if region == core.CN else "sea", log=logging.info)
                    (msgs if ok else warns).append(m)
                    if ok:
                        payload["accel_by_us"] = (region == core.SEA)
                except Exception as e:  # noqa: BLE001
                    logging.exception("leigod apply failed")
                    warns.append(f"雷神操作异常：{e}")

            return True, " · ".join(msgs + warns) or "已处理", payload

        self._worker = Worker(job, self)
        self._worker.done.connect(self._job_done)
        self._worker.start()

    def _job_done(self, result):
        ok, msg, payload = result
        if isinstance(payload, dict) and "accel_by_us" in payload:
            self._accel_by_us = bool(payload["accel_by_us"])
            self.cfg["accel_by_us"] = self._accel_by_us
            core.save_cfg(self.cfg)
        self._busy = False
        self.sync_watch()
        for c in (self.card_cn, self.card_sea):
            c.busy = False
            c.update()
        self.refresh()
        if isinstance(payload, dict) and "steam_launch" in payload and self.snap and self.snap.current:
            lv = payload["steam_launch"]
            reg = payload.get("steam_region") or core.detect_region(lv)
            self.snap.current.launch = lv
            self.snap.current.region = reg
            for c, r in ((self.card_cn, core.CN), (self.card_sea, core.SEA)):
                c.selected = (reg == r)
                c.update()
            self.info.row_launch.setValue(lv if lv else "（空，国际服）", "当前账号的启动项")
            if self.tray:
                self.tray.set_region(reg)
        if getattr(self, "_was_visible", False):
            self.show_panel()
        needs_restart = isinstance(payload, dict) and payload.get("steam_cef_needs_restart")
        if ok:
            self.flash(msg, U.C_WARN if needs_restart else U.C_OK, 8000)
            self.notify(msg)
        else:
            self._set_status(msg, U.C_WARN)
            self.notify(msg, error=True)
        if needs_restart:
            QTimer.singleShot(120, lambda p=dict(payload): self._prompt_steam_restart(p))

    @staticmethod
    def _write_vdf_offline(region):
        """Steam 未运行时直接原子改写当前账号 localconfig.vdf。返回 (ok, msg, new_launch)"""
        try:
            s_disk = core.snapshot()
            cur_acc = s_disk.current
            if cur_acc is None or not cur_acc.cfg_path:
                return False, "未找到 Steam 账号配置", ""
            txt = core._read_text(cur_acc.cfg_path)
            new_txt, hit = core.set_launch_options(txt, region)
            if not hit:
                return False, "未在 Steam 配置中找到 Dota 2 启动项", ""
            core.write_text_atomic(cur_acc.cfg_path, new_txt, tag=".steam")
            new_val = core.apply_region(cur_acc.launch or "", region)
            msg = f"已写入 Steam 启动项（{new_val}）" if new_val else "已清空 Steam 启动项"
            return True, msg, new_val
        except Exception as e:  # noqa: BLE001
            logging.exception("offline vdf write failed")
            return False, f"写 Steam 配置失败：{e}", ""

    def _prompt_steam_restart(self, payload):
        """首次未开启 Steam 调试端口时，弹窗明确引导用户一键安全重启 Steam"""
        if self._busy:
            return
        self.show_panel()
        steam_path = payload.get("steam_path") or core.find_steam_path()
        flag_ready = bool(payload.get("steam_flag_ready"))
        region = payload.get("target_region") or core.SEA
        target_desc = "添加 -perfectworld（国服）" if region == core.CN else "清空 -perfectworld（东南亚 / 国际服）"
        fallback_tip = (
            "本次已将 -perfectworld 复制到剪贴板，如需立即游玩可先手动粘贴。"
            if region == core.CN
            else "本次如需立即游玩东南亚服，可先在 Steam → Dota 2 属性中手动清空启动选项。"
        )

        box = QMessageBox(self)
        box.setStyleSheet("")
        box.setWindowModality(Qt.WindowModal)

        if not flag_ready or not steam_path:
            box.setIcon(QMessageBox.Warning)
            box.setWindowTitle("无法自动开启 Steam 调试端口")
            box.setText(
                "未能向 Steam 安装目录写入本地调试配置（.cef-enable-remote-debugging），"
                "暂时无法自动修改 Dota 2 启动项。\n\n"
                "请检查：\n"
                "1. 是否已以管理员身份运行本程序；\n"
                "2. Steam 是否已正常安装且目录可写入。\n\n"
                f"{fallback_tip}"
            )
            box.addButton("我知道了", QMessageBox.AcceptRole)
            box.exec()
            return

        if core.dota_running():
            box.setIcon(QMessageBox.Information)
            box.setWindowTitle("需要重启一次 Steam（检测到游戏运行中）")
            box.setText(
                "已为 Steam 写入自动修改启动项所需的配置（.cef-enable-remote-debugging），"
                "但当前 Steam 尚未开启调试端口，暂时无法自动修改启动项。\n\n"
                "检测到 Dota 2 正在运行，为避免强退游戏，本次不会自动重启 Steam。\n"
                "请在本局结束后，手动彻底退出 Steam（点击左上角 Steam → 退出，不要只点右上角 ×）"
                "并重新打开。重启生效后，以后切服将全程自动增删启动项，无需再重启。\n\n"
                f"{fallback_tip}"
            )
            box.addButton("我知道了", QMessageBox.AcceptRole)
            box.exec()
            return

        box.setIcon(QMessageBox.Information)
        box.setWindowTitle("首次使用：需要重启一次 Steam")
        box.setText(
            "程序已在 Steam 目录写入本地调试配置（.cef-enable-remote-debugging），"
            "需要重启一次 Steam 才能开启自动修改启动项功能。\n\n"
            "• 重启生效后，以后每次切换「国服 / 东南亚」都会自动修改 Dota 2 启动项，全程无感，无需再重启 Steam。\n"
            f"• 点击下方「立即重启 Steam 并自动切换」，程序会安全退出 Steam、自动为本次{target_desc}，然后重新打开 Steam。\n\n"
            "（提示：如果重启 Steam 并登录完成后依然无法自动修改，请检查本机是否有其他软件占用了 8080 端口。）"
        )
        btn_restart = box.addButton("立即重启 Steam 并自动切换", QMessageBox.AcceptRole)
        box.addButton("稍后我自己重启", QMessageBox.RejectRole)
        box.setDefaultButton(btn_restart)
        box.exec()
        if box.clickedButton() == btn_restart:
            self._restart_steam_and_apply(steam_path, region)
        else:
            self.flash("请手动彻底退出并重启 Steam（左上角 Steam → 退出），重启后即可自动改启动项", U.C_WARN, 9000)

    def _restart_steam_and_apply(self, steam_path, region):
        if self._busy:
            return
        self._busy = True
        self.sync_watch()
        for c in (self.card_cn, self.card_sea):
            c.busy = True
            c.update()
        self._set_status("正在安全重启 Steam 并更新启动项，请稍候…", U.C_SEA)

        def job():
            payload = {}
            if core.dota_running():
                return False, "检测到 Dota 2 正在运行，已取消重启 Steam", payload
            steam_cef.ensure_debug_flag(steam_path)
            logging.info("restarting Steam at %s for region=%s", steam_path, region)
            if not core.shutdown_steam(steam_path, timeout=35):
                return False, "Steam 未能在 35 秒内退出，请手动点击 Steam 左上角「Steam → 退出」并重新打开", payload
            ok_vdf, m_vdf, new_val = self._write_vdf_offline(region)
            if ok_vdf:
                payload["steam_launch"] = new_val
                payload["steam_region"] = region
            ok_start = core.start_steam(steam_path)
            if not ok_start:
                return False, f"{m_vdf}，但自动拉起 Steam 失败，请手动打开 Steam", payload
            for _ in range(16):
                if core.steam_running():
                    break
                time.sleep(0.5)
            if ok_vdf:
                return True, f"{m_vdf} · Steam 正在重新启动，登录完成后后续切服将全程自动生效", payload
            return True, f"Steam 正在重新启动（{m_vdf}），登录完成后再次点击卡片即可自动修改", payload

        self._worker = Worker(job, self)
        self._worker.done.connect(self._job_done)
        self._worker.start()

    # -------------------------------------------------------------- idle
    def _on_idle_timeout(self):
        if self._dota_on or not self._watch_enabled():
            return
        names=read_names()
        if names is None or "dota2.exe" in names or "leigod.exe" not in names:
            return
        self.flash("已退出游戏 5 分钟，正在暂停雷神时长…", U.C_OK, 8000)

        def job():
            try:
                names=read_names()
                if names is None or "dota2.exe" in names: return False,"Dota 2 状态变化，取消暂停。",None
                ok, m = leigod.stop_only(pause_time=True, log=logging.info)
            except Exception as e:  # noqa: BLE001
                ok, m = False, f"暂停失败: {e}"
            return ok, m, None

        def done(r):
            ok, m, _ = r
            if ok:
                self._accel_by_us = False
                self.cfg["accel_by_us"] = False
                core.save_cfg(self.cfg)
            self.flash(m, U.C_OK if ok else U.C_WARN, 6000)

        self._idle_worker = Worker(job, self)
        self._idle_worker.done.connect(done)
        self._idle_worker.start()

    def notify(self, msg, error=False):
        if self.tray:
            self.tray.showMessage("DOTA 2 服务器切换", msg,
                                  self.tray.icon(), 3000)

    def hide_to_tray(self, first=False):
        self.hide()
        if first and not self.cfg.get("tray_hint_shown"):
            self.cfg["tray_hint_shown"] = True
            core.save_cfg(self.cfg)
            if self.tray:
                self.tray.showMessage(
                    "已最小化到托盘",
                    "右键托盘图标即可一键切换 国服 / 东南亚。",
                    self.tray.icon(), 4000)

    def center_on_screen(self):
        scr = QApplication.primaryScreen().availableGeometry()
        self.move(scr.center().x() - self.width() // 2,
                  max(20, scr.center().y() - self.height() // 2 - 30))

    def show_panel(self):
        self.show()
        self.raise_()
        self.activateWindow()
        self.refresh()

    def closeEvent(self, e):
        e.ignore()
        self.hide_to_tray()

    # 拖动
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self._drag is not None and e.buttons() & Qt.LeftButton:
            self.move(e.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, e):
        self._drag = None
