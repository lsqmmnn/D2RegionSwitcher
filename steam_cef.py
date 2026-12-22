# -*- coding: utf-8 -*-
"""Steam CEF 实时读写 Dota 2 启动项（纯标准库，端口未开时可安全回退）"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.request

import leigod_cdp

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8080
DOTA_APPID = 570
CN_FLAG = "-perfectworld"
DEBUG_FLAG_FILE = ".cef-enable-remote-debugging"


class SteamCEFUnavailable(RuntimeError):
    """Steam CEF 调试端口未开、未登录完成或接口不可用，可安全回退"""


class SteamCEFError(RuntimeError):
    """已连接但调用 Steam CEF 接口失败"""


def ensure_debug_flag(steam_path: str | None) -> bool:
    """在 Steam 根目录放置 .cef-enable-remote-debugging 空文件，重启 Steam 后生效"""
    if not steam_path or not os.path.isdir(steam_path):
        return False
    flag_path = os.path.join(steam_path, DEBUG_FLAG_FILE)
    if os.path.isfile(flag_path):
        return True
    try:
        with open(flag_path, "wb"):
            pass
        return True
    except OSError:
        return False


def compute_launch_options(current: str | None, region: str) -> str:
    """精确增删 -perfectworld 词元，保留用户其它自定义启动参数"""
    raw = (current or "").strip()
    tokens = re.findall(r'"[^"]*"|\S+', raw)
    kept = [t for t in tokens if t.strip('"').lower() != CN_FLAG]
    if region == "cn":
        kept.append(CN_FLAG)
    return " ".join(kept).strip()


def _http_get_json(url: str, timeout: float = 0.8):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(url, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def find_shared_js_target(
    port: int = DEFAULT_PORT,
    host: str = DEFAULT_HOST,
    timeout: float = 0.8,
) -> dict:
    last_err = None
    for path in ("/json", "/json/list"):
        try:
            data = _http_get_json(f"http://{host}:{port}{path}", timeout=timeout)
            if isinstance(data, list):
                for t in data:
                    if t.get("title") == "SharedJSContext" and t.get("webSocketDebuggerUrl"):
                        return t
                raise SteamCEFUnavailable(f"Steam CEF {host}:{port} 未找到 SharedJSContext")
        except SteamCEFUnavailable:
            raise
        except Exception as e:
            last_err = e
    raise SteamCEFUnavailable(f"Steam CEF 端口 {host}:{port} 不可用: {last_err}")


def is_available(
    port: int = DEFAULT_PORT,
    host: str = DEFAULT_HOST,
    timeout: float = 0.4,
) -> bool:
    try:
        find_shared_js_target(port=port, host=host, timeout=timeout)
        return True
    except SteamCEFUnavailable:
        return False


def _read_details_js(appid: int) -> str:
    aid = int(appid)
    return f"""
new Promise((resolve) => {{
  const apps = window.SteamClient && window.SteamClient.Apps;
  if (!apps || typeof apps.RegisterForAppDetails !== "function") {{
    return resolve({{ ok: false, reason: "no_api" }});
  }}
  const hasSet = typeof apps.SetAppLaunchOptions === "function";
  let done = false;
  const timer = setTimeout(() => {{
    if (!done) {{
      done = true;
      resolve({{ ok: false, reason: "timeout", hasSet }});
    }}
  }}, 3000);
  const reg = apps.RegisterForAppDetails({aid}, (d) => {{
    if (done) return;
    done = true;
    clearTimeout(timer);
    try {{ reg && reg.unregister && reg.unregister(); }} catch (e) {{}}
    const keysCount = d ? Object.keys(d).length : 0;
    if (!d || keysCount === 0) {{
      return resolve({{ ok: false, reason: "not_logged_in", hasSet }});
    }}
    resolve({{
      ok: true,
      hasSet,
      launchOptions: typeof d.strLaunchOptions === "string" ? d.strLaunchOptions : "",
    }});
  }});
}})
"""


def _set_launch_js(appid: int, value: str) -> str:
    aid = int(appid)
    val = json.dumps(value, ensure_ascii=False)
    return f"""
(async () => {{
  const apps = window.SteamClient && window.SteamClient.Apps;
  if (!apps || typeof apps.SetAppLaunchOptions !== "function") {{
    return {{ ok: false, reason: "no_set_api" }};
  }}
  await Promise.resolve(apps.SetAppLaunchOptions({aid}, {val}));
  return {{ ok: true }};
}})()
"""


def read_launch_options(
    appid: int = DOTA_APPID,
    port: int = DEFAULT_PORT,
    host: str = DEFAULT_HOST,
    timeout: float = 4.0,
) -> str:
    target = find_shared_js_target(port=port, host=host, timeout=min(timeout, 1.0))
    ws_url = target["webSocketDebuggerUrl"]
    try:
        with leigod_cdp.SimpleCDPClient(ws_url, timeout=timeout) as cli:
            res = cli.evaluate(_read_details_js(appid), await_promise=True, timeout=timeout)
    except leigod_cdp.CDPUnavailable as e:
        raise SteamCEFUnavailable(str(e)) from e
    except leigod_cdp.CDPError as e:
        raise SteamCEFError(str(e)) from e

    if not isinstance(res, dict) or not res.get("ok"):
        reason = res.get("reason") if isinstance(res, dict) else "bad_response"
        raise SteamCEFUnavailable(f"Steam 尚未就绪: {reason}")
    return str(res.get("launchOptions") or "")


def set_launch_options(
    value: str,
    appid: int = DOTA_APPID,
    port: int = DEFAULT_PORT,
    host: str = DEFAULT_HOST,
    timeout: float = 5.0,
) -> str:
    target = find_shared_js_target(port=port, host=host, timeout=min(timeout, 1.0))
    ws_url = target["webSocketDebuggerUrl"]
    try:
        with leigod_cdp.SimpleCDPClient(ws_url, timeout=timeout) as cli:
            res = cli.evaluate(_set_launch_js(appid, value), await_promise=True, timeout=timeout)
            if not isinstance(res, dict) or not res.get("ok"):
                reason = res.get("reason") if isinstance(res, dict) else "bad_response"
                raise SteamCEFUnavailable(f"Steam SetAppLaunchOptions 不可用: {reason}")
            # 读回确认 Steam 内存状态已更新
            for _ in range(5):
                time.sleep(0.2)
                chk = cli.evaluate(_read_details_js(appid), await_promise=True, timeout=timeout)
                if isinstance(chk, dict) and chk.get("ok"):
                    actual = str(chk.get("launchOptions") or "")
                    if actual == value:
                        return actual
            raise SteamCEFError("写入后校验未匹配目标启动项")
    except leigod_cdp.CDPUnavailable as e:
        raise SteamCEFUnavailable(str(e)) from e
    except leigod_cdp.CDPError as e:
        raise SteamCEFError(str(e)) from e


def apply_region(
    region: str,
    appid: int = DOTA_APPID,
    port: int = DEFAULT_PORT,
    host: str = DEFAULT_HOST,
    log=None,
) -> tuple[bool, str, str]:
    """通过 Steam CEF 实时设置 Dota 2 启动项。

    返回: (ok, message, new_launch_options)
    端口未开或未登录完成时抛出 SteamCEFUnavailable，由调用方决定回退。
    """
    cur = read_launch_options(appid=appid, port=port, host=host)
    target = compute_launch_options(cur, region)
    if log:
        log(f"steam_cef: region={region} cur={cur!r} -> target={target!r}")
    if cur == target:
        if region == "cn":
            return True, f"Steam 启动项已是 {CN_FLAG}", target
        return True, ("Steam 启动项已为空" if not target else f"Steam 启动项已去掉 {CN_FLAG}"), target

    actual = set_launch_options(target, appid=appid, port=port, host=host)
    # 给 Steam 一点时间同步落盘 localconfig.vdf，便于 UI 刷新直接读到一致状态
    time.sleep(0.35)
    if region == "cn":
        return True, f"已将 Steam 启动项设为 {actual}", actual
    return True, ("已清空 Steam 启动项" if not actual else f"已从 Steam 启动项移除 {CN_FLAG}"), actual


def _self_test() -> None:
    assert compute_launch_options("", "cn") == "-perfectworld"
    assert compute_launch_options("-perfectworld", "cn") == "-perfectworld"
    assert compute_launch_options("-PERFECTWORLD", "cn") == "-perfectworld"
    assert compute_launch_options("-console -novid", "cn") == "-console -novid -perfectworld"
    assert compute_launch_options("-perfectworld", "sea") == ""
    assert compute_launch_options("-console -perfectworld -novid", "sea") == "-console -novid"
    assert compute_launch_options('"-foo bar" -perfectworld', "sea") == '"-foo bar"'
    assert compute_launch_options("", "sea") == ""
    print("STEAM_CEF_SELF_TEST_OK")


if __name__ == "__main__":
    _self_test()