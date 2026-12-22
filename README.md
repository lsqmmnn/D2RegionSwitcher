# DOTA2 服务器切换（D2RegionSwitcher）

一个常驻 Windows 托盘的轻量工具，用于在 Dota 2 的**国服**与**东南亚服**之间一键切换，自动热修改 Steam 启动项并联动雷神加速器（支持 Windows 10 / 11）。

## 核心功能

- **点「国服」**：通过 Steam CEF 自动为 Dota 2 添加 `-perfectworld` 启动项（无需重启 Steam），同时后台静默控制雷神停止加速并暂停时长。
- **点「东南亚」**：自动移除 `-perfectworld` 启动项，同时后台静默恢复雷神时长并开启加速（未运行会自动拉起）。
- **退出 Dota 2 五分钟后**：若加速由本程序开启，自动停止加速并暂停时长，避免忘记关加速器浪费时长。
- **托盘常驻**：图标颜色直观显示当前区服（红 CN / 青 SE），右键直接切服，左键打开面板。
- **开机自启**：通过计划任务（最高权限，不弹 UAC）实现，失败时自动退回注册表 `HKCU Run`。
- **雷神联动可开关**：不使用雷神加速器的用户可在面板关闭联动，仍可单独使用 Steam 一键切服。

## 工作原理

- **Steam 启动项热修改（Steam CEF）**：连接 Steam 本地调试端口（`127.0.0.1:8080`），直接调用 Steam 客户端内部接口实时修改 Dota 2 启动项，不破坏 `localconfig.vdf`，无需手动复制粘贴。
  - *首次使用提示*：若首次切服时 Steam 未开启调试模式，程序会先将 `-perfectworld` 写入剪贴板并提示重启一次 Steam；重启后即可全程全自动热改。
- **雷神后台静默控制（CDP 优先）**：优先通过雷神内置 Chromium 的本地 CDP 调试协议直接触发前端接口开关加速、暂停/恢复时长，全程后台静默，不抢游戏焦点；仅当 CDP 不可用时才自动回退到截图识别 + 模拟点击。

## 直接使用（推荐）

1. 前往右侧 **Releases** 下载 `D2RegionSwitcher.exe`（单文件绿色版，免安装）。
2. 双击运行；如弹出 Windows SmartScreen 提示，点击「更多信息 → 仍要运行」；弹出管理员权限提示点击「是」（用于控制管理员权限运行的雷神加速器及配置开机自启）。
3. 点击窗口右上角 `×` 最小化到右下角托盘，右键托盘图标即可随时切服。

## 开发与打包

- **运行环境**：Windows 10 / 11，Python 3.10+（开发用 3.13）
- **依赖**：`PySide6`、`Pillow`、`numpy`（打包用 `pyinstaller`）

```bash
pip install PySide6 pillow numpy pyinstaller
python main.py            # 直接运行
python preview.py         # 渲染界面预览到 preview.png
```

> 开发调试可加 `--no-elevate` 跳过管理员提权，`--silent` 静默启动不显示主面板。

**打包单文件 EXE：**

```bash
python -m PyInstaller --noconfirm --onefile --windowed --name D2RegionSwitcher `
  --icon assets/app.ico --add-data "assets;assets" --version-file version.txt `
  --exclude-module tkinter --exclude-module PySide6.QtQml --exclude-module PySide6.QtQuick `
  --exclude-module PySide6.QtQuickWidgets --exclude-module PySide6.QtPdf --exclude-module PySide6.QtSql `
  --exclude-module PySide6.QtTest --exclude-module PySide6.QtDesigner --exclude-module PySide6.QtOpenGL `
  --exclude-module PySide6.QtOpenGLWidgets --exclude-module PySide6.QtPrintSupport main.py
```

产物位于 `dist/D2RegionSwitcher.exe`（约 62MB 单文件）。

## 代码结构

| 文件 | 职责 |
|---|---|
| `main.py` | 入口：日志、管理员提权、单实例检测、托盘图标与菜单 |
| `window.py` | 主面板窗口：切服流程编排、空闲自动暂停、设置持久化 |
| `ui.py` | 自绘暗色控件：区域卡片、信息行、开关行 |
| `core.py` | Steam 路径与账号探测、`localconfig.vdf` 读取、开机自启 |
| `steam_cef.py` | Steam CEF（8080 端口）连接与 Dota 2 启动项实时热修改 |
| `leigod_cdp.py` | 雷神加速器本地 CDP 协议连接与后台静默控制（首选） |
| `leigod.py` | 雷神加速器联动调度，以及 CDP 不可用时的截图识别回退方案 |
| `clip.py` | ctypes 实现的剪贴板读写（作为首次未重启 Steam 时的兜底） |
| `make_icons.py` / `preview.py` | 生成图标资源 / 渲染界面预览 |
| `assets/` | 应用图标与托盘图标（CN 红 / SEA 青 / app） |
| `version.txt` | PyInstaller 版本信息资源 |

## 配置与日志位置

- 配置：`%APPDATA%\D2RegionSwitcher\config.json`
- 日志：`%APPDATA%\D2RegionSwitcher\app.log`
- 异常截图（仅回退模式）：`%APPDATA%\D2RegionSwitcher\shots\`

## 注意事项

- **Steam 8080 端口**：Steam CEF 依赖本地 `127.0.0.1:8080` 端口；若本机其他开发服务占用了 8080，会自动回退到剪贴板提示模式。
- **雷神回退机制**：正常情况下通过 CDP 后台静默操作，不受高分屏缩放影响；若雷神版本变更导致 CDP 不可用，会自动回退到截图识别模式，窗口操作完仅最小化不关闭。
- **防打扰**：Dota 2 全屏在前台时不会主动抢焦点操作雷神窗口。