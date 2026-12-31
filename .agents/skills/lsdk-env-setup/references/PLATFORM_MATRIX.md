# 平台矩阵：Linux vs Windows

**先判断自己在哪个平台，再选命令。** 本 SDK 两平台都能编译，但入口与工具来源
不同；混用会得出"环境坏了 / 出不了固件"的错误结论。

## 判定

```bash
uname -s          # Linux / Darwin
```

```powershell
$env:OS           # Windows_NT
```

构建系统内部用同一判据：`ifeq ($(OS),Windows_NT)` → `BUILD_ENV := windows`，
否则 `BUILD_ENV := linux`（根 `Makefile`）。

## 逐项对照

| 维度 | Windows | Linux |
| --- | --- | --- |
| 编译入口 | 仓库根 `build.bat`（`build.bat -C <子目录> <目标>` 可转交） | `make` |
| make 来源 | 仓库自带 `tools/msys64/usr/bin/make.exe`，**只有 `build.bat` 注入 PATH** | 系统 `make`（`apt install make`） |
| 裸 shell 的 `make` | **通常 not found，属正常** | 在 PATH |
| ARM gcc 解压 | `gcc-arm-none-eabi-windows.7z` + 自带 `tools/7z/7z.exe` | `gcc-arm-none-eabi-linux.tar.bz2.part*` + `cat`/`tar -xj` |
| 构建辅助程序 | `*.exe`（fcelf / ecsecure / defaultCfg / ioResource / create_ota_package / lfsutil） | 同名无后缀 ELF，仓库已带 |
| 7z | 自带 `tools/7z/7z.exe` | 系统 `7z` |
| PATH 分隔符 | `;` | `:` |
| 终端重定向 | PowerShell `>` 写 UTF-16LE，构建日志必须用 `cmd /c "... > f 2>&1"` | 原生 UTF-8，无此问题 |
| 烧录 | 支持（vendor `FlashToolCLI.exe`） | **不支持**，只能编译 |
| 可用的 `make` 目标 | 只有 `all`/`build`/`burn`/`check`/`clean`/`cleanall`/`help`/`showParams`/`showtime` | 同左（同一份 Makefile） |

`rules/Makefile.tools` 按 `BUILD_ENV` 在 `.exe` 与无后缀程序之间切换；
`CROSS_COMPILE := $(GCC_PATH)/bin/arm-none-eabi-` 是绝对路径，与 PATH 无关。

## 为什么"激活工具链环境"不是一个步骤

`rules/Makefile` 第 13 行写的是 `PATH ?= $(TOP)/tools/msys64/usr/bin;$(PATH)`，但：

1. `?=` 不覆盖已由环境提供的 `PATH`（实测 `$(origin PATH)` = `environment`）；
2. 该行没有 `export`，即便生效也不进子进程环境。

所以 Windows 上没有"先 export PATH 再 make"这条路，**只能经由 `build.bat`**。

## 环境就绪判据

| 检查 | Windows | Linux |
| --- | --- | --- |
| 编译入口可用 | `.\build.bat help` 退出码 0 | `make help` 退出码 0 |
| 工具链已解压 | `tools/toolchain/gcc/bin/arm-none-eabi-gcc.exe` 存在 | `tools/toolchain/gcc/bin/arm-none-eabi-gcc` 存在 |
| 首次编译产物 | `gccout/<工程>/*.binpkg` | 同左 |
| 烧录环境 | `tools/flashtools/FlashToolCLI_V*/`（`download.py` 会解压） | 不适用 |

`check_env.py` 的 `build entry` 一项即按此判定：Windows 只看 `build.bat` 在不在，
**不把 `make` 缺失算失败**。

## 常见误判

| 现象 | 错结论 | 正解 |
| --- | --- | --- |
| Windows 下 `make not found` | "SDK 装坏了 / 这里出不了固件" | 用 `.\build.bat <目标>`，入口自带 make |
| `bash` 指向 `system32\bash.exe` 且报 `ERROR_FILE_NOT_FOUND` | "shell 坏了" | 那是未装发行版的 WSL，构建不需要它 |
| Linux 下 `create_ota_package: Exec format error` | "仓库的二进制坏了" | 那是 x86-64 ELF；arm64 主机需 x86 兼容层 |
| Linux 下跑 `flash.py` | "烧录工具报错" | 烧录仅 Windows，vendor CLI 只有 `.exe` |
