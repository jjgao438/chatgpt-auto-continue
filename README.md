# ChatGPT Auto Continue

> Fork 定时模式开发版（1.2.0-dev）。以下为新增功能与限制；后续原作者说明中的默认行为和原版 EXE 不适用于定时模式。

[English](#english) | [中文](#中文)

当 ChatGPT 桌面版（Windows）的 5 小时用量限额重置后，自动发送「继续」，让 Codex / Agent 接着干活 -- 不用熬夜守着。

A tiny Windows tray app that watches the ChatGPT desktop app and automatically sends a "continue" message once your 5-hour usage limit resets, so your Codex / agent work keeps going overnight.

![platform](https://img.shields.io/badge/platform-Windows-0078D6) ![python](https://img.shields.io/badge/python-3.9+-3776AB) ![license](https://img.shields.io/badge/license-MIT-green)

---


## Fork 定时模式 / Scheduled mode (experimental)

本分支加入可选的本地间隔任务（默认 5 小时），不是服务端额度重置工具。
OpenAI 未公开确认占用额度的空消息能够提前启动下一轮 5 小时窗口；
每条高推理消息可能计入 5 小时和每周额度。请遵守使用限制，勿以此规避限额。

### Windows 源码试用

1. 安装 Python 3.9+，下载本分支源码，在 PowerShell 中执行
   `python -m pip install -r requirements.txt`，再执行 `python tray_app.py`。
2. 打开并登录 ChatGPT 桌面版，新建一个专用会话，手动选择你希望使用的
   模型/推理等级。不要在此会话放置工作草稿。
3. 保持专用会话打开，运行 `python inspect_target.py` 查看窗口标题、
   已选项及可能的模型按钮名称（只在本机控制台显示，不上传）。
   在托盘「设置」中选择 scheduled，输入专用会话的完整标题和当前模型按钮的完整名称，
   填写消息、间隔小时数（默认 5），保存。
4. 点击「开始监测」。首次满足安全条件后尝试发送。定时以实际尝试时间为锚点
   （不固定在每天 04:00 等时刻）；关闭后再打开或休眠恢复时，只补一次，
   不追发错过的多个周期。计时保存于程序目录 `schedule_state.json`。
5. 如需开机运行，勾选「启动后自动开始监测」，然后在 PowerShell 执行
   `powershell -File .\install_startup.ps1`。该脚本仅安装当前用户登录后的托盘快捷方式；
   可用 `powershell -File .\install_startup.ps1 -Remove` 移除。
   ChatGPT 本身需已启动、登录，专用会话及模型选中；工具不会自动打开或选中它们。

定时模式默认允许电脑正常睡眠。锁屏、关机、窗口最小化、键鼠最近一分钟有操作、
会话/模型不明确、存在草稿、限额提示、模型工作中均不会发送。
Windows UI Automation 界面支持不一致，如果无法可靠识别或调用，宁可跳过；
若写入后无法点击发送，请手动检查草稿，工具不会回车兜底或立即重试。
计时文件在发送动作前保存，防止崩溃后重发；计时文件损坏时应停止工具并手动检查，
不要直接覆盖。日志中的调用成功只表示桌面按钮调用，不表示服务器确认接收或额度变化。
原作者功能仍可通过 legacy 模式使用（旧模式有清空当前输入框的行为，请谨慎）。

### 验证

`python -m unittest discover -s tests -v` 测试首次运行、持续计时、重启补一次、
损坏状态文件。Windows 实际 UI 和开机自启尚需在用户电脑端验证，
本分支未打包 EXE。


## English

### Features

- **Polls every minute** and classifies the ChatGPT window into three states:
  - `limited` – the "you've reached your usage limit" banner is visible → wait quietly;
  - `working` – "thinking" / stop button visible → don't disturb;
  - `idle` – free quota and nothing running → send your custom text (default `继续` / "continue") if the cooldown (default 30 min) has passed.
- **System tray app** (pystray): live status icon (orange = limited, green = working, blue = idle, gray = stopped), start/stop, send once, settings dialog, open logs.
- **Stays awake** while running (prevents Windows sleep; does not keep the screen on).
- **CLI mode** for headless use: `python main.py loop` / `python main.py once`.
- Works with a **minimized** ChatGPT window (restores it only for the moment of sending).

### Install

**Option A – download the exe (recommended)**

Grab `ChatGPT-Auto-Continue.exe` from [Releases](https://github.com/iYuXiaoyan/chatgpt-auto-continue/releases), put it anywhere, double-click. A tray icon appears; right-click it for the menu. Settings and logs live next to the exe (`settings.json`, `logs/`).

**Option B – run from source**

```bat
pip install -r requirements.txt
python tray_app.py        :: tray app
python main.py loop       :: or CLI
```

### Requirements

- Windows 10/11, ChatGPT **desktop** app open and signed in.
- The machine must stay **unlocked** (the tool prevents sleep, but cannot act on a lock screen).

### Disclaimer

Unofficial tool, not affiliated with or endorsed by OpenAI. "ChatGPT" is a trademark of OpenAI. It only reads UI text and sends keystrokes to a window you own; use at your own risk.

---

## 中文

### 功能

- **每分钟轮询** ChatGPT 桌面版窗口，三态状态机：
  - `limited` 限额用完 → 静默等待；
  - `working` Codex 工作中 → 不打扰；
  - `idle` 空闲 → 冷却期（默认 30 分钟）过后自动发送自定义文本（默认「继续」）。
- **托盘小软件**：图标颜色即状态（橙=限额，绿=工作中，蓝=空闲，灰=停止），右键菜单含 开始/停止、立即发送、设置、打开日志。
- 运行期间**防止系统睡眠**（不点亮屏幕）。
- 支持 **CLI 无界面模式**：`python main.py loop` / `once`。
- ChatGPT 窗口**最小化也能用**（发送瞬间短暂还原窗口）。

### 安装使用

**方式 A：下载 exe（推荐）**

在 [Releases](https://github.com/iYuXiaoyan/chatgpt-auto-continue/releases) 下载 `ChatGPT-Auto-Continue.exe`，放到任意位置双击即可。托盘图标右键出菜单；设置和日志存放在 exe 旁边（`settings.json`、`logs/`）。

**方式 B：源码运行**

```bat
pip install -r requirements.txt
python tray_app.py        :: 托盘版
python main.py loop       :: 或命令行版
```

### 前提

- Windows 10/11，ChatGPT **桌面版**已登录并保持打开。
- 电脑**不能锁屏**：工具只防睡眠，锁屏下任何键鼠自动化都无效。

### 免责声明

非官方工具，与 OpenAI 无关，「ChatGPT」为 OpenAI 商标。工具只读取界面文本、向本机窗口发送键盘输入，请自行评估风险后使用。

## License

[MIT](LICENSE)

