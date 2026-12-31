---
name: lsdk-env-setup
display_name_zh: 环境搭建
display_name_en: Environment Setup
description: Lierda OpenCPU SDK 新机器环境准备与自检：Python/pyserial/py7zr、USB 驱动、工具链与 FlashToolCLI 的懒解压与手动补齐、仓库短路径约束、Linux/Windows 平台矩阵与构建入口、账号权限、Windows 写权限探针、受限沙箱下的 msys64 运行时探针与中文文件编码纪律，以及一键自检脚本 check_env.py。当新接入本仓库、在新机器上配置开发环境、遇到 "python not found / pyserial not found / 识别不到 Lierda At Port" 等环境类报错、长路径编译失败、或出现 PermissionError [WinError 5] 与中文乱码时使用。不包含编译/烧录操作步骤。
description_en: "Environment preparation and self-check for the Lierda OpenCPU SDK on a new machine: Python/pyserial/py7zr, USB driver, lazy extraction and manual repair of the ARM toolchain and FlashToolCLI, the short-checkout-path constraint, the Linux/Windows platform matrix and build entry, account setup, the Windows write-access probe, and safe UTF-8 editing of CJK sources, plus the one-shot check_env.py script. Use when onboarding, configuring a new workstation, diagnosing environment errors such as 'python not found' or a missing 'Lierda At Port', long-path build failures, or when writes fail with WinError 5 and CJK text turns into mojibake. Does not cover build/flash procedures."
version: v1.8
license: Apache-2.0
compatibility: "Windows（编译/烧录平台），Linux 仅编译；Python 3.10+ 与 pip（安装 pyserial/py7zr）；管理员权限（仅 USB 驱动安装时需要）；仓库检出路径宜短（实测 85 字符会让 gcc 依赖文件路径畸形）"
---

# LSDK 环境搭建

## 最短读集（≤4 条，按顺序）

1. `AGENTS.md`
2. 本文件 `SKILL.md`
3. `references/FIRST_RUN.md`
4. `references/PLATFORM_MATRIX.md`

> 禁止先读：`docs/internal/**`。

## 硬件准备

| 物料 | 说明 |
| --- | --- |
| 开发模组 | 见丝印型号（NT26F6D0 / NT26FCNB60WNA / NT26K2B1…） |
| 评估板/主板 | 与模组配套，引出 USB/串口 |
| USB 数据线 | **必须支持数据传输**（仅充电线无法烧录/抓日志） |
| USB 转串口工具 | 可选，UART 模式烧录/抓物理串口日志时使用 |

## 软件准备

| 软件 | 版本 | 安装 | 用途 |
| --- | --- | --- | --- |
| Git | 2.x | 官网/包管理器 | 代码获取 |
| Python | 3.6+（建议 3.10） | 官网安装并加入 PATH | 烧录脚本/日志抓取 |
| pyserial | 最新 | `python -m pip install pyserial` | **烧录与串口必备** |
| py7zr | 可选 | `python -m pip install py7zr` | .7z 解压（缺失时自动用自带 7z.exe） |
| 串口工具 | 可选 | SSCOM/PuTTY 等 | 直接看串口日志 |
| ARM GCC 工具链 | **无需单独安装** | 首次编译自动解压 | 编译 |

- **工具链随仓库提供**：`tools/toolchain/gcc-arm-none-eabi-windows.7z`（Windows）/
  `gcc-arm-none-eabi-linux.tar.bz2.part*`（Linux），首次编译自动解压到
  `tools/toolchain/gcc/`。保证磁盘剩余 > 5 GB，勿手动删除解压文件、勿提交该目录。
- **编译入口分平台**：Windows 用 `build.bat`（带 msys64 PATH），Linux 用系统 `make`；
  裸 shell 里没有 `make` 是正常状态。
- **Linux 额外依赖**（Ubuntu 20.04+）：

  ```bash
  sudo apt update
  sudo apt install -y make 7z lib32z1 lib32stdc++6 python3.10
  ```

- **烧录仅 Windows**：`tools/flashtools/download.py` 及其后继脚本
  （flash.py / vibe.py）依赖 vendor 的 `FlashToolCLI.exe`；
  Linux 环境可编译到 `gccout/<工程>/*.binpkg`，烧录请切到 Windows。
- 两平台的入口、辅助程序（`.exe` / ELF）、7z 与 PATH 分隔符差异见
  [`references/PLATFORM_MATRIX.md`](references/PLATFORM_MATRIX.md)。
- **USB 驱动**：首次插模组若设备管理器识别不到 "Lierda At Port"，按 Lierda
  在线文档的《USB 驱动安装指导》安装（未烧录过固件的新板只有 QDLoade Port
  属正常现象）。

## 首编四前置（短路径 / gcc / FlashToolCLI / 端口）

任一不过关都会在首编/首烧处伪装成别的问题；判据见
[`references/FIRST_RUN.md`](references/FIRST_RUN.md)。

## 账号与权限

- 代码平台 `code.lierda.com` 账号（入职 IT 流程开通）；
- SSH Key 添加到代码平台个人设置，`ssh -T git@code.lierda.com` 验证；
- 本仓库读写权限（找 TL 申请加入用户组）。

## 一键自检

```bash
python .agents/skills/lsdk-env-setup/scripts/check_env.py
```

自检里 **build entry** 按平台判定：Windows 只看 `build.bat`，**`make` 缺失不算失败**；
Linux 才要求 `make`（规则见 [`references/PLATFORM_MATRIX.md`](references/PLATFORM_MATRIX.md)）。

检查项与退出码：

| 退出码 | 含义 |
| --- | --- |
| 0 | 全部通过（py7zr 缺失仅 warn） |
| 1 | 存在失败项（按输出逐项修复） |

检查内容：Python ≥ 3.6、pyserial 可导入、py7zr（可选）、工具链目录状态、
**检出路径长度**、**FlashToolCLI 是否已解压**、**本平台构建入口**、**bundled make
能否真正启动**（Windows）、当前 Lierda 端口枚举与 AT 口 VID/PID（按描述识别，
仅列举不占用）。脚本不写文件，只跑一次 `make --version`。

## 环境坑（按需读）

Windows 解释器 shim、受限沙箱、宿主持测 L1、Windows 写权限与中文编码、常见环境问题、
技能可见性自检——全部原样搬到
[`references/ENV_PITFALLS.md`](references/ENV_PITFALLS.md)。遇到对应报错再按表处置；
平台差异见 [`references/PLATFORM_MATRIX.md`](references/PLATFORM_MATRIX.md)，
首编四前置见 [`references/FIRST_RUN.md`](references/FIRST_RUN.md)。

## Agent 契约（跨客户端通用）

- **缺参先问**：本技能自检无需参数；但"要跑哪个工程/模组"未定时先问，不套默认值。
- **机器出口**：`check_env.py` 退出码 0/1；`sync_skill_roots.py --check` 退出码 0/1
  （缺投影或内容漂移均非 0，并给出可粘贴的修复命令）。
- **假信号**：`import serial` 成功 ≠ 能识别到模组（端口要 live 枚举）；
  工具链目录存在 ≠ 可用（首次编译才解压，磁盘需 > 5 GB）。
- **卡住上报**：给「已排除项 + 下一步命令 + 需用户提供的唯一信息」。
- 通用约定见 `.agents/AGENT_CONTRACT.md`。

> 深度流程见本技能 `references/PLATFORM_MATRIX.md` 与
> `docs/LSDK_VibeCoding用户使用说明.md`（环境自检清单、提问礼仪、反馈渠道）。
