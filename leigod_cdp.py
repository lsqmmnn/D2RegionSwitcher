# -*- coding: utf-8 -*-
"""雷神加速器 CDP 控制后端（纯标准库，后台无感操作，不截屏/不抢焦点）"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import socket
import struct
import time
import urllib.parse
import urllib.request

import local_guard as guard

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 19222

DOTA_SEA_GAME_ID = 116   # DOTA2 (东南亚服)
DOTA_CN_GAME_ID = 872    # DOTA2国服 (国服)
DOTA_GAME_IDS = (DOTA_SEA_GAME_ID, DOTA_CN_GAME_ID)

SCENE_NAME = "d2region"


class CDPUnavailable(RuntimeError):
    """CDP 端口未开放、页面未就绪或 Pinia 入口缺失，可安全回退到 UI 方案"""


class CDPError(RuntimeError):
    """已连接但 CDP 协议或 JS 执行报错"""


def cdp_launch_args(port: int = DEFAULT_PORT, host: str = DEFAULT_HOST) -> list[str]:
    """实测 11.0.23 必须带 --debug-app 才会保留调试端口"""
    if not guard.allowed() or host!=DEFAULT_HOST or port!=DEFAULT_PORT: raise CDPUnavailable("Not authorized")
    return [
        "--debug-app",
        f"--remote-debugging-port={int(port)}",
        f"--remote-debugging-address={host}",
    ]


def _http_get_json(url: str, timeout: float = 1.5):
    return guard.read_json(url,timeout)


def fetch_targets(port: int = DEFAULT_PORT, host: str = DEFAULT_HOST, timeout: float = 1.5) -> list[dict]:
    data = _http_get_json(f"http://{host}:{port}/json/list", timeout=timeout)
    return data if isinstance(data, list) else []


def find_page_target(port: int = DEFAULT_PORT, host: str = DEFAULT_HOST, timeout: float = 1.5) -> dict:
    try:
        targets = fetch_targets(port=port, host=host, timeout=timeout)
    except Exception as e:
        raise CDPUnavailable(f"CDP 端口 {host}:{port} 不可用: {e}") from e

    pages = [t for t in targets if t.get("type") == "page" and t.get("webSocketDebuggerUrl")]
    if not pages:
        raise CDPUnavailable(f"CDP 端口 {host}:{port} 未找到可用 page target")

    matches=[t for t in pages if "renderer.asar" in str(t.get("url","")) or "雷神" in str(t.get("title",""))]
    if len(matches)!=1:raise CDPUnavailable("Unrecognized or ambiguous LeiGod page")
    return matches[0]


def is_available(port: int = DEFAULT_PORT, host: str = DEFAULT_HOST, timeout: float = 0.8) -> bool:
    try:
        find_page_target(port=port, host=host, timeout=timeout)
        return True
    except CDPUnavailable:
        return False


class SimpleCDPClient:
    """极简本地 WebSocket CDP 客户端（仅用于 Runtime.evaluate）"""

    def __init__(self, ws_url: str, timeout: float = 10.0):
        try:
            u=guard.validate_url(ws_url)
            host,port=u.hostname,u.port
            path=u.path
            owner=guard.check_owner(port,host)
        except Exception as e:raise CDPUnavailable("Local endpoint denied") from e

        try:
            self.sock = socket.create_connection((host, port), timeout=timeout)
            self.sock.settimeout(timeout)
            if guard.check_owner(port,host)!=owner:
                self.sock.close();raise CDPUnavailable("Endpoint owner changed")
        except OSError as e:
            raise CDPUnavailable(f"连接 CDP WebSocket 失败: {e}") from e

        self._buf = bytearray()
        self._seq = 0

        key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        try:
            self.sock.sendall(req.encode("ascii"))
            hdr = bytearray()
            while b"\r\n\r\n" not in hdr:
                chunk = self.sock.recv(4096)
                if not chunk:
                    raise CDPUnavailable("WebSocket 握手提前关闭")
                hdr.extend(chunk)
                if len(hdr)>65536:raise CDPUnavailable("Invalid handshake header")
            sep = hdr.index(b"\r\n\r\n")
            head_txt = hdr[:sep].decode("latin1", errors="replace")
            self._buf.extend(hdr[sep + 4:])
            first_line = head_txt.splitlines()[0] if head_txt else ""
            if " 101 " not in first_line:
                raise CDPUnavailable(f"WebSocket 握手失败: {first_line}")
            expected = base64.b64encode(
                hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")).digest()
            ).decode("ascii")
            if expected.lower() not in head_txt.lower():
                raise CDPUnavailable("WebSocket Sec-WebSocket-Accept 校验失败")
        except Exception:
            self.close()
            raise

    def __enter__(self) -> "SimpleCDPClient":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def _read_exact(self, n: int) -> bytes:
        while len(self._buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise CDPError("WebSocket 连接已断开")
            self._buf.extend(chunk)
        out = bytes(self._buf[:n])
        del self._buf[:n]
        return out

    def _send_frame(self, opcode: int, payload: bytes) -> None:
        mask = os.urandom(4)
        length = len(payload)
        head = bytearray([0x80 | (opcode & 0x0F)])
        if length < 126:
            head.append(0x80 | length)
        elif length < 65536:
            head.append(0x80 | 126)
            head.extend(struct.pack("!H", length))
        else:
            head.append(0x80 | 127)
            head.extend(struct.pack("!Q", length))
        head.extend(mask)
        masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
        self.sock.sendall(bytes(head) + masked)

    def _recv_message(self) -> str | None:
        chunks: list[bytes] = []
        while True:
            b0, b1 = self._read_exact(2)
            fin = bool(b0 & 0x80)
            opcode = b0 & 0x0F
            is_masked = bool(b1 & 0x80)
            length = b1 & 0x7F
            if length == 126:
                length = struct.unpack("!H", self._read_exact(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._read_exact(8))[0]
            mask = self._read_exact(4) if is_masked else b""
            data = self._read_exact(length) if length else b""
            if is_masked:
                data = bytes(b ^ mask[i & 3] for i, b in enumerate(data))
            if opcode == 0x8:
                return None
            if opcode == 0x9:
                self._send_frame(0xA, data)
                continue
            if opcode == 0xA:
                continue
            if opcode in (0x0, 0x1, 0x2):
                chunks.append(data)
                if fin:
                    return b"".join(chunks).decode("utf-8", errors="replace")

    def evaluate(self, expression: str, await_promise: bool = True, timeout: float = 12.0):
        self._seq += 1
        req_id = self._seq
        prev_timeout = self.sock.gettimeout()
        self.sock.settimeout(timeout)
        try:
            msg = {
                "id": req_id,
                "method": "Runtime.evaluate",
                "params": {
                    "expression": expression,
                    "returnByValue": True,
                    "awaitPromise": bool(await_promise),
                },
            }
            self._send_frame(0x1, json.dumps(msg, ensure_ascii=False).encode("utf-8"))
            while True:
                raw = self._recv_message()
                if raw is None:
                    raise CDPError("等待 CDP 响应时连接关闭")
                obj = json.loads(raw)
                if obj.get("id") != req_id:
                    continue
                if "error" in obj:
                    raise CDPError(str(obj["error"]))
                res = obj.get("result") or {}
                if res.get("exceptionDetails"):
                    det = res["exceptionDetails"]
                    exc = det.get("exception") or {}
                    raise CDPError(str(exc.get("description") or det.get("text") or "JS exception"))
                return (res.get("result") or {}).get("value")
        finally:
            try:
                self.sock.settimeout(prev_timeout)
            except OSError:
                pass

    def close(self) -> None:
        try:
            self._send_frame(0x8, b"")
        except Exception:
            pass
        try:
            self.sock.close()
        except Exception:
            pass


# --------------------------------------------------------------------------
# JS 片段（只触及 acc / user 仓库状态与时长按钮，不读取账号/Token/Cookie）
# --------------------------------------------------------------------------
_STATE_JS = r"""
(() => {
  const app = document.querySelector("#app")?.__vue_app__;
  const pinia = app?.config?.globalProperties?.$pinia;
  const acc = pinia?._s?.get("acc");
  const user = pinia?._s?.get("user");
  const timeBtn = document.querySelector("button.time-button");
  const rawId = acc?.accInfo?.game_id;
  const curId = (rawId === "" || rawId == null) ? null : Number(rawId);
  return {
    ok: Boolean(acc && user),
    hasPinia: Boolean(pinia?._s),
    hash: String(location.hash || "").split("?")[0],
    accStatus: acc?.accInfo?.accStatus ?? null,
    gameId: Number.isFinite(curId) && curId > 0 ? curId : null,
    accProgress: Number(acc?.accInfo?.accProgress ?? 0),
    timeStatus: user?.userTimeInfo?.timeStatus ?? null,
    notCanPauseTimeLeft: Number(user?.userTimeInfo?.notCanPauseTimeLeft ?? 0),
    canPauseTimeLeft: Number(user?.userTimeInfo?.canPauseTimeLeft ?? 0),
    hasStartAcc: typeof acc?.startAcc === "function",
    hasStopAcc: typeof acc?.stopAcc === "function",
    hasToggleTime: typeof user?.toggleTimeStatus === "function",
    hasRefreshTime: typeof user?.refreshTime === "function",
    timeBtnText: timeBtn ? String(timeBtn.innerText || "").trim() : null,
    timeBtnPaused: timeBtn ? timeBtn.classList.contains("paused") : null,
  };
})()
"""


def _start_acc_js(game_id: int) -> str:
    gid = json.dumps(int(game_id))
    scene = json.dumps("home")
    return f"""
(async () => {{
  const acc = document.querySelector("#app")?.__vue_app__?.config?.globalProperties?.$pinia?._s?.get("acc");
  if (!acc || typeof acc.startAcc !== "function") {{
    return {{ ok: false, reason: "no_start_action" }};
  }}
  await acc.startAcc({{ game_id: {gid}, scene: {scene} }});
  return {{ ok: true, accStatus: acc.accInfo?.accStatus ?? null }};
}})()
"""


def _stop_acc_js(game_id: int) -> str:
    gid = json.dumps(int(game_id))
    reason = json.dumps(SCENE_NAME)
    return f"""
(async () => {{
  const acc = document.querySelector("#app")?.__vue_app__?.config?.globalProperties?.$pinia?._s?.get("acc");
  if (!acc || typeof acc.stopAcc !== "function") {{
    return {{ ok: false, reason: "no_stop_action" }};
  }}
  await acc.stopAcc({{ game_id: {gid}, isConfirm: false, reason: {reason} }});
  return {{ ok: true, accStatus: acc.accInfo?.accStatus ?? null }};
}})()
"""


def _toggle_time_js(action: str) -> str:
    act = json.dumps(action)
    scene = json.dumps(SCENE_NAME)
    want_paused = "true" if action == "pause" else "false"
    return f"""
(async () => {{
  const user = document.querySelector("#app")?.__vue_app__?.config?.globalProperties?.$pinia?._s?.get("user");
  if (user && typeof user.toggleTimeStatus === "function") {{
    await user.toggleTimeStatus({act}, {{ scene: {scene} }});
    return {{ ok: true, via: "pinia", timeStatus: user.userTimeInfo?.timeStatus ?? null }};
  }}
  const btn = document.querySelector("button.time-button");
  if (btn && !btn.disabled) {{
    const isPaused = btn.classList.contains("paused");
    const needClick = ({want_paused} && !isPaused) || (!{want_paused} && isPaused);
    if (needClick) {{
      btn.click();
      return {{ ok: true, via: "dom" }};
    }}
    return {{ ok: true, via: "dom_noop" }};
  }}
  return {{ ok: false, reason: "no_toggle_action" }};
}})()
"""


_REFRESH_TIME_JS = """
(async () => {
  const user = document.querySelector("#app")?.__vue_app__?.config?.globalProperties?.$pinia?._s?.get("user");
  if (user && typeof user.refreshTime === "function") {
    await user.refreshTime();
    return true;
  }
  return false;
})()
"""


# --------------------------------------------------------------------------
# 高层控制逻辑（支持注入 eval_fn 做离线测试）
# --------------------------------------------------------------------------
def _run_with_client(port: int, host: str, fn):
    target = find_page_target(port=port, host=host, timeout=1.5)
    with SimpleCDPClient(target["webSocketDebuggerUrl"], timeout=10.0) as client:
        def eval_fn(expr: str, await_promise: bool = True, timeout: float = 12.0):
            return client.evaluate(expr, await_promise=await_promise, timeout=timeout)
        return fn(eval_fn)


def wait_ready(port: int = DEFAULT_PORT, host: str = DEFAULT_HOST, timeout: float = 25.0, log=None) -> dict:
    """等待雷神页面与 Pinia acc/user 仓库加载完成"""
    t0 = time.time()
    last_err = None
    while time.time() - t0 < timeout:
        try:
            def check(eval_fn):
                return eval_fn(_STATE_JS, await_promise=False, timeout=5.0)
            st = _run_with_client(port, host, check)
            if isinstance(st, dict) and st.get("ok") and st.get("hasStartAcc") and st.get("hasStopAcc"):
                return st
        except (CDPUnavailable, CDPError, OSError) as e:
            last_err = e
        time.sleep(0.8)
    raise CDPUnavailable(f"等待雷神 CDP 页面就绪超时: {last_err}")


def _poll_until(eval_fn, predicate, timeout: float, interval: float = 0.5, refresh_once: bool = False):
    t0 = time.time()
    refreshed = False
    state = eval_fn(_STATE_JS, await_promise=False, timeout=5.0)
    while True:
        if predicate(state):
            return True, state
        elapsed = time.time() - t0
        if elapsed >= timeout:
            return False, state
        if refresh_once and not refreshed and elapsed >= timeout * 0.5:
            refreshed = True
            try:
                eval_fn(_REFRESH_TIME_JS, await_promise=True, timeout=6.0)
            except Exception:
                pass
        time.sleep(interval)
        state = eval_fn(_STATE_JS, await_promise=False, timeout=5.0)


def _ensure_time(eval_fn, want_status: str, logf, sleep_fn=time.sleep, timeout: float = 7.0) -> tuple[bool, str]:
    st = eval_fn(_STATE_JS, await_promise=False, timeout=5.0)
    cur = st.get("timeStatus")
    if cur == want_status:
        return True, f"时长已是 {want_status}"

    if want_status == "pause":
        if st.get("accStatus") not in (None, "normal"):
            return False, "仍有加速未停止，取消暂停时长"
        if (st.get("notCanPauseTimeLeft") or 0) > 0:
            return False, "当前为不可暂停时长，未执行暂停"

    action = "pause" if want_status == "pause" else "resume"
    try:
        r = eval_fn(_toggle_time_js(action), await_promise=True, timeout=10.0)
    except (socket.timeout, TimeoutError):
        r = {"ok": True, "via": "timeout_poll"}
    except CDPError as e:
        return False, f"切换时长失败: {e}"

    if isinstance(r, dict) and not r.get("ok"):
        return False, f"找不到时长切换入口: {r.get('reason')}"

    logf(f"[雷神-CDP] toggleTimeStatus({action}) -> {r}")
    ok, st2 = _poll_until(
        eval_fn,
        lambda s: s.get("timeStatus") == want_status,
        timeout=timeout,
        interval=0.5,
        refresh_once=True,
    )
    if ok:
        return True, "已暂停时长" if want_status == "pause" else "已恢复时长"
    return False, f"时长状态未切到 {want_status}（当前={st2.get('timeStatus')}）"


def _stop_dota_core(eval_fn, pause_time: bool, logf, sleep_fn=time.sleep) -> tuple[bool, str]:
    st = eval_fn(_STATE_JS, await_promise=False, timeout=5.0)
    if not st.get("ok"):
        raise CDPUnavailable("Pinia acc/user 仓库不可用")

    acc_status = st.get("accStatus")
    cur_gid = st.get("gameId")

    if acc_status == "normal" or cur_gid is None:
        return True, "雷神当前没有在加速 Dota2（没动别的游戏）"

    if cur_gid not in DOTA_GAME_IDS:
        logf(f"[雷神-CDP] 当前加速 game_id={cur_gid} 非 Dota2，跳过")
        return True, f"雷神正在加速其他游戏（ID {cur_gid}），未停止也未暂停时长"

    if not st.get("hasStopAcc"):
        raise CDPUnavailable("acc.stopAcc 不可用")

    try:
        r = eval_fn(_stop_acc_js(cur_gid), await_promise=True, timeout=10.0)
    except (socket.timeout, TimeoutError):
        r = {"ok": True, "via": "timeout_poll"}
    except CDPError as e:
        return False, f"停止加速调用失败: {e}"

    if isinstance(r, dict) and not r.get("ok"):
        raise CDPUnavailable(f"acc.stopAcc 不可用: {r.get('reason')}")

    ok, st_after = _poll_until(
        eval_fn,
        lambda s: s.get("accStatus") == "normal",
        timeout=10.0,
        interval=0.5,
    )
    logf(f"[雷神-CDP] stopAcc({cur_gid}) -> ok={ok} status={st_after.get('accStatus')}")
    if not ok:
        return False, "停止加速超时"

    msg = "已停止雷神加速"
    if pause_time:
        # 仅当确实停掉 Dota2 且已处于 normal 时才尝试暂停
        p_ok, p_msg = _ensure_time(eval_fn, "pause", logf, sleep_fn=sleep_fn)
        if p_ok and st_after.get("timeStatus") != "pause":
            msg += "，已暂停时长"
        elif not p_ok:
            logf(f"[雷神-CDP] 暂停跳过/失败: {p_msg}")
            if "不可暂停" in p_msg:
                msg += "（当前为不可暂停时长）"
            else:
                msg += f"（{p_msg}）"
    return True, msg


def _apply_core(eval_fn, region: str, logf, sleep_fn=time.sleep) -> tuple[bool, str]:
    if region == "cn":
        return _stop_dota_core(eval_fn, pause_time=True, logf=logf, sleep_fn=sleep_fn)

    st = eval_fn(_STATE_JS, await_promise=False, timeout=5.0)
    if not st.get("ok"):
        raise CDPUnavailable("Pinia acc/user 仓库不可用")
    if not st.get("hasStartAcc"):
        raise CDPUnavailable("acc.startAcc 不可用")

    acc_status = st.get("accStatus")
    cur_gid = st.get("gameId")

    if acc_status == "speeding" and cur_gid == DOTA_SEA_GAME_ID:
        return True, "雷神已在加速东南亚"

    if acc_status not in (None, "normal") and cur_gid not in (None, DOTA_SEA_GAME_ID):
        if cur_gid == DOTA_CN_GAME_ID:
            logf("[雷神-CDP] 当前在加速国服(872)，先停掉再切东南亚(116)")
            ok, m = _stop_dota_core(eval_fn, pause_time=False, logf=logf, sleep_fn=sleep_fn)
            if not ok:
                return False, m
        else:
            logf(f"[雷神-CDP] 当前在加速其他游戏 game_id={cur_gid}，拒绝自动覆盖")
            return False, f"雷神正在加速其他游戏（ID {cur_gid}），未自动切换"

    if st.get("timeStatus") == "pause":
        logf("[雷神-CDP] 时长已暂停，先恢复时长")
        r_ok, r_msg = _ensure_time(eval_fn, "timeing", logf, sleep_fn=sleep_fn)
        if not r_ok:
            return False, f"恢复时长失败：{r_msg}"

    try:
        r = eval_fn(_start_acc_js(DOTA_SEA_GAME_ID), await_promise=True, timeout=12.0)
    except (socket.timeout, TimeoutError):
        r = {"ok": True, "via": "timeout_poll"}
    except CDPError as e:
        return False, f"开始加速调用失败: {e}"

    if isinstance(r, dict) and not r.get("ok"):
        raise CDPUnavailable(f"acc.startAcc 不可用: {r.get('reason')}")

    ok, st_after = _poll_until(
        eval_fn,
        lambda s: s.get("accStatus") == "speeding" and s.get("gameId") == DOTA_SEA_GAME_ID,
        timeout=18.0,
        interval=0.6,
    )
    logf(f"[雷神-CDP] startAcc({DOTA_SEA_GAME_ID}) -> ok={ok} status={st_after.get('accStatus')} gid={st_after.get('gameId')}")
    return (True, "雷神已开始加速") if ok else (False, "开启加速超时")


def apply(region: str, port: int = DEFAULT_PORT, host: str = DEFAULT_HOST, log=None) -> tuple[bool, str]:
    def logf(m: str):
        if log:
            log(m)
    return _run_with_client(port, host, lambda ev: _apply_core(ev, region, logf))


def stop_only(pause_time: bool = True, port: int = DEFAULT_PORT, host: str = DEFAULT_HOST, log=None) -> tuple[bool, str]:
    def logf(m: str):
        if log:
            log(m)
    return _run_with_client(port, host, lambda ev: _stop_dota_core(ev, pause_time=pause_time, logf=logf))


# --------------------------------------------------------------------------
# 离线 Mock 自测（不连接网络、不触碰真实雷神）
# --------------------------------------------------------------------------
def _self_test() -> None:
    class FakeEnv:
        def __init__(self, acc_status="normal", game_id=None, time_status="pause", not_can_pause=0):
            self.acc_status = acc_status
            self.game_id = game_id
            self.time_status = time_status
            self.not_can_pause = not_can_pause
            self.calls: list[str] = []

        def eval(self, expr: str, await_promise: bool = True, timeout: float = 12.0):
            if "timeBtnPaused" in expr:
                return {
                    "ok": True,
                    "hasPinia": True,
                    "accStatus": self.acc_status,
                    "gameId": self.game_id,
                    "timeStatus": self.time_status,
                    "notCanPauseTimeLeft": self.not_can_pause,
                    "hasStartAcc": True,
                    "hasStopAcc": True,
                    "hasToggleTime": True,
                    "hasRefreshTime": True,
                }
            if "refreshTime" in expr:
                return True
            if "toggleTimeStatus" in expr:
                if '"pause"' in expr:
                    self.calls.append("pause")
                    self.time_status = "pause"
                else:
                    self.calls.append("resume")
                    self.time_status = "timeing"
                return {"ok": True, "via": "pinia", "timeStatus": self.time_status}
            if "startAcc(" in expr:
                self.calls.append("start:116")
                self.acc_status = "speeding"
                self.game_id = 116
                return {"ok": True}
            if "stopAcc(" in expr:
                self.calls.append(f"stop:{self.game_id}")
                self.acc_status = "normal"
                self.game_id = None
                return {"ok": True}
            raise AssertionError(f"unexpected expr: {expr[:80]}")

    # 1. 切东南亚：暂停状态下先恢复再启动 116
    f1 = FakeEnv("normal", None, "pause")
    ok, _ = _apply_core(f1.eval, "sea", lambda _m: None)
    assert ok and f1.calls == ["resume", "start:116"], f1.calls

    # 2. 已在加速东南亚：无操作
    f2 = FakeEnv("speeding", 116, "timeing")
    ok, _ = _apply_core(f2.eval, "sea", lambda _m: None)
    assert ok and f2.calls == [], f2.calls

    # 3. 正在加速 ROB RUN (12408)：拒绝覆盖
    f3 = FakeEnv("speeding", 12408, "timeing")
    ok, msg = _apply_core(f3.eval, "sea", lambda _m: None)
    assert not ok and "12408" in msg and f3.calls == [], (ok, msg, f3.calls)

    # 4. 切国服停 116 并暂停时长
    f4 = FakeEnv("speeding", 116, "timeing")
    ok, msg = _stop_dota_core(f4.eval, True, lambda _m: None)
    assert ok and f4.calls == ["stop:116", "pause"] and "已暂停时长" in msg, (f4.calls, msg)

    # 5. 正在加速揍击派对 (709)：不停不暂停
    f5 = FakeEnv("speeding", 709, "timeing")
    ok, msg = _stop_dota_core(f5.eval, True, lambda _m: None)
    assert ok and f5.calls == [] and "709" in msg, (f5.calls, msg)

    # 6. 不可暂停时长：只停 116，不暂停
    f6 = FakeEnv("speeding", 116, "timeing", not_can_pause=120)
    ok, msg = _stop_dota_core(f6.eval, True, lambda _m: None)
    assert ok and f6.calls == ["stop:116"] and "不可暂停" in msg, (f6.calls, msg)

    # 7. 未在加速：不暂停时长
    f7 = FakeEnv("normal", None, "timeing")
    ok, _ = _stop_dota_core(f7.eval, True, lambda _m: None)
    assert ok and f7.calls == [], f7.calls

    print("LEIGOD_CDP_SELF_TEST_OK")


def main() -> int:
    ap = argparse.ArgumentParser(description="雷神 CDP 后端离线自测与只读状态查询")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = ap.parse_args()

    if args.self_test:
        _self_test()
        return 0
    if args.status:
        st = _run_with_client(args.port, DEFAULT_HOST, lambda ev: ev(_STATE_JS, False, 5.0))
        print(json.dumps(st, ensure_ascii=False, indent=2))
        return 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())