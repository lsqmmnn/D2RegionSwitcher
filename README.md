# DOTA2 服务器切换（D2RegionSwitcher）

一个常驻 Windows 托盘的小工具，用来在 Dota 2 的**国服**与**东南亚服**之间一键切换，并联动雷神加速器。

## 功能

- **点「国服」**：把 `-perfectworld` 写入剪贴板（你自己在 Steam 属性→启动选项里粘贴），同时让雷神停止加速并暂停时长。
- **点「东南亚」**：让雷神恢复时长并开始加速（没开会自动拉起），启动选项留空由你自己清掉。
- **退出 Dota 2 五分钟后**：若加速是本程序开的，自动停止加速并暂停时长。
- **托盘常驻**：图标颜色即当前区服（红 CN / 青 SE），右键直接切换，左键开面板。
- **开机自启**：计划任务（最高权限，不弹 UAC），失败退回 HKCU Run。
- 只读方式识别 Steam 安装路径、账号与 Dota 2 启动项，**对 Steam 的配置文件只读不写**。

## 运行环境

- Windows 10/11
- Python 3.10+（开发用 3.13）
- 依赖：`PySide6`、`Pillow`、`numpy`（打包用 `pyinstaller`）

```bash
pip install PySide6 pillow numpy pyinstaller
python main.py            # 直接运行
python preview.py         # 渲染界面预览到 preview.png
```

> 程序启动时会尝试提权到管理员（雷神是管理员权限运行的，普通权限操作不了它的窗口）。
> 开发调试可加 `--no-elevate` 跳过提权，`--silent` 静默启动不显示面板。

## 打包

```bash
python -m PyInstaller --noconfirm --onefile --windowed --name D2RegionSwitcher \
  --icon assets/app.ico --add-data "assets;assets" --version-file version.txt \
  --exclude-module tkinter --exclude-module PySide6.QtQml --exclude-module PySide6.QtQuick \
  --exclude-module PySide6.QtQuickWidgets --exclude-module PySide6.QtPdf --exclude-module PySide6.QtSql \
  --exclude-module PySide6.QtTest --exclude-module PySide6.QtDesigner --exclude-module PySide6.QtOpenGL \
  --exclude-module PySide6.QtOpenGLWidgets --exclude-module PySide6.QtPrintSupport main.py
```

产物在 `dist/D2RegionSwitcher.exe`（约 54MB 单文件）。

## 代码结构

| 文件 | 职责 |
|---|---|
| `main.py` | 入口：日志、提权、单实例、托盘图标与菜单 |
| `window.py` | 主面板窗口：切换流程、空闲自动暂停、设置项持久化 |
| `ui.py` | 自绘暗色控件：区域卡片、信息行、开关行 |
| `core.py` | Steam 探测（注册表→库目录→userdata）、`localconfig.vdf` 读写与启动项增删、开机自启 |
| `leigod.py` | 雷神加速器联动：截图识别按钮/列表行/时长按钮、模拟鼠标点击、确认框处理 |
| `clip.py` | ctypes 实现的剪贴板读写（不依赖 pywin32） |
| `make_icons.py` / `preview.py` | 生成图标资源 / 渲染界面预览 |
| `assets/` | 应用图标与托盘图标（CN 红 / SEA 青 / app） |
| `version.txt` | PyInstaller 版本信息资源 |

## 配置与日志位置

- 配置：`%APPDATA%\D2RegionSwitcher\config.json`
- 日志：`%APPDATA%\D2RegionSwitcher\app.log`
- 失败截图：`%APPDATA%\D2RegionSwitcher\shots\`

## 已知约束

- 雷神界面没有开放无障碍/API 接口，只能靠截图识别 + 模拟键鼠；界面改版会失效，日志里会写明识别结果。
- 雷神窗口操作完只做**最小化**，绝不发关闭消息（关闭会弹「退出加速器/最小化到托盘」确认框，默认项是退出）。
- 雷神「我的加速」列表顺序会变，程序按图标颜色 + 区服小旗色识别 Dota 2 行，不依赖位置。
- Dota 2 全屏在前台时不会去动雷神，避免抢焦点；只影响雷神联动，不影响剪贴板。
- Steam 启动项由用户手动粘贴；程序不会重启 Steam，也不写 `localconfig.vdf`。

详细使用说明见 `使用说明.txt`。
