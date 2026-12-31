# 环境准备：三个"缺件"错觉与路径长度

> 适用：新机器首次编译/烧录前，或出现"找不到编译器/找不到工具/长路径报错"时。

## 1. 先跑自检，别先重装

```text
python .agents/skills/lsdk-env-setup/scripts/check_env.py
```

它检查 Python、`pyserial`、工具链、`FlashToolCLI`、端口、仓库路径长度。
**先看它说什么，再动手**——本页记录的坑里，有一半是"看起来缺东西，其实不缺"。

## 2. 三个"缺件"错觉

### 2.1 缺 `arm-none-eabi-gcc.exe`：可能在，只是没解压

工具链是**懒解压**：仓库分发时可能只有压缩包，首次构建时才展开。
所以"文件不存在"不等于"要重新下载整套"。先看 `tools/toolchain/` 下有没有压缩包或半成品目录，
再决定是否重解压——重解压整套会覆盖掉别人改过的工具链配置。

### 2.2 缺 `FlashToolCLI.exe`：它在版本子目录里

实测位置（2026-11-24）：

```text
tools/flashtools/FlashToolCLI_V4.1.23_260807/FlashToolCLI.exe     7,127,579 B
tools/flashtools/FlashToolCLI_V4.1.23_260807.7z
```

**不在** `tools/flashtools/FlashToolCLI.exe`。按固定路径去找必然"找不到"，
而按"`tools/flashtools/**/FlashToolCLI.exe`"找就有。烧录脚本自己做这件事，人去手点不必纠结路径。

### 2.3 msys64 起不来：这是策略，不是坏件

受限沙箱里 `tools/msys64` 会报 `couldn't create signal pipe`（2026-11-03 实测）。
这**不是**工具链损坏、也**不是**"这台机器不能编译"——换 `danger-full-access` 会话即可。

同类症状还有 `PermissionError [WinError 5]`：先确认是不是沙箱策略，
再怀疑权限；`write` 类工具可能能写，而 shell 不能，别用一次失败下结论。

### 2.4 模拟器没开窗：SDL2 还没解（现在会自动解）

模拟器开窗要 SDL2。它的压缩包在 `tools/sdl2/sdl2-2.32.10-1-win64.zip`（2.67 MiB，随仓库，
来源记在 `tools/sdl2/PROVENANCE.md`）。`examples/L_CT4IT02_1698W/sim` 的 `tools\run.py`
第一次开窗（或编 demo 页）时自动解到 `sim/third_party/sdl2`（gitignore）——不联网、不用
`pacman -S`、不用改 PATH。所以看到 `backend=headless-only` 时，先跑一次 `python tools\run.py`；
要手动也可以 `python tools\fetch_sdl2.py`（先 zip 后网络）。

## 3. 路径长度：这是硬约束

**检出目录越短越好。** 2026-11-19 实测：路径 **85 字符必失败**（gcc 依赖路径畸形）；
本机当前仓库路径 60 字符，工作正常。

```text
好：D:\x\sdk
不好：D:\Users\某某\Documents\公司项目\2026\客户A\Lierda\opencpu\internal\...
```

失败形态不是干净报错，而是**依赖文件里出现畸形路径**，表现为莫名其妙的重定义、
找不到头文件、增量构建永远重编。遇到这类"玄学"，先量一下路径长度。

## 4. 平台入口矩阵

| 平台 | 编译 | 烧录 | 说明 |
| --- | --- | --- | --- |
| Windows | `.\build.bat all ...` | ✅ `flash.py` / `vibe.py` | `build.bat` 把 `tools/msys64/usr/bin` 加进 PATH；**裸 shell 里没有 `make` 属正常** |
| Linux | `make all ...` | ❌ | 工具链与厂商烧录器只有 Windows 版 |

**不要因为裸 shell 里 `make` 报"找不到"就装 msys2/cygwin**：Windows 的唯一入口是 `build.bat`。

## 5. Python 与依赖

- Python **3.10+**（本机实测 3.11.4）；`pyserial`（实测 3.5，`pip install pyserial`）；
- 解释器一律写 `python`，不写本机绝对路径（换机器就失效）；
- 需要 7z 解压的场景用仓库自带的 `py7zr` 路径，不要求用户装 7-Zip。

## 6. 端口识别：按描述，不按 COM 号

| 口 | 描述字符串 |
| --- | --- |
| AT / 日志口 | `Lierda At Port` |
| 下载口 | `Lierda QDLoade Port`（厂商拼写，照抄；脚本同时接受 `QDLoader`） |

两条已知例外：

1. 新批次 AT 口可能报 `3505:0000`（VID/PID 与预期不符）→ 加 `--no-vidpid`，仍按描述识别；
2. 拔插后 `COM` 号会变 → 永远不要把手上的 `COMx` 写进脚本或文档。

## 7. 首次上板前的 30 秒检查单

```text
[ ] check_env.py 无 FAIL
[ ] 仓库路径 < 85 字符（越短越好）
[ ] 板子是 V01（NT26F9D0/F9D_A）还是 V02（NT26F8D0/F8D_A）——看丝印，别猜
[ ] 设备管理器里同时有 "Lierda At Port" 与 "Lierda QDLoade Port"
[ ] python -c "import serial" 不报错
```

## 8. 不覆盖

- 不覆盖 CI/容器环境（本仓的门禁在 Windows 与 Linux 上都能跑，但烧录段不适用）。
- 不覆盖公司内网代理、驱动签名策略这类组织级问题。
- 路径长度的失败阈值来自单机实测（85 字符必失败、60 字符正常），中间值没有逐点测（**未验证**）。
