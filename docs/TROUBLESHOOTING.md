# 排障索引（TROUBLESHOOTING）

> 适用：本仓 `cat1.bis_opencpu_internal` 的常见复发症状。
> 只收**复发 ≥2 次**、且每条都能用命令复核的问题。按症状找；找不到再去各 demo 的 `docs/`。

## 1. 裸 shell 里 `make` 找不到
- 原因：本机 `make` 不在 PATH；Windows 必须经 `build.bat`（它注入 `tools/msys64`）。
- 证据：[engineering/environment-setup.md](development/engineering/environment-setup.md)「三个缺件错觉」。
- 命令：`.\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A BUILD_MODE=demo`

## 2. gcc 依赖路径畸形 / 编译中途怪错
- 原因：检出目录路径过长（2026-11-19 实测 85 字符必失败）。
- 证据：[engineering/environment-setup.md](development/engineering/environment-setup.md) 路径硬约束。
- 命令：`(Get-Location).Path.Length`，超过约 80 就换盘符根下的短目录。

## 3. 烧录报 `3505:0000` 或认不到 AT 口
- 原因：新批次 AT 口 VID/PID 变化；端口应按**描述**识别，不写死 COM 号。
- 证据：`lsdk-flash` 技能端口模型（`Lierda At Port` / `Lierda QDLoade Port`）。
- 命令：`python tools/flashtools/flash_cli/flash.py <pkg> --no-vidpid`（上位机仍按描述选口）。

## 4. 写 NVRAM 后模组硬复位
- 原因：单次写入 `size > 512 B`；整分区按 2048 B 写会触发复位。
- 证据：内部实测记录（NVRAM 单次写入 ≤512 B）。
- 命令：检查写入调用的 `size` 参数是否 ≤512，分块 + read-modify-write。

## 5. 抓启动日志时最早两行总是缺
- 原因：USB 重枚举期丢失，属已知规律，不是脚本 bug。
- 证据：内部开发手册的已知坑。
- 命令：`python tools/flashtools/flash_cli/capture_log.py --reset`，以「复位后第一次打印」为有效起点。

## 6. 屏上中文显示成方块
- 原因：CJK 字库子集缺该字，编译能过、面板只画空框。
- 证据：[engineering/display-and-fonts.md](development/engineering/display-and-fonts.md)。
- 命令：`python .agents/tools/fonts/tests/test_font_subset.py`（门禁 `font subset unit`）。

## 7. 模拟器相关门禁成片跳过 / 报缺 `sim.exe`
- 原因：冷树从未构建模拟器，需要先出 `build/sim.exe`。
- 证据：`sim build` 门在实际构建 simulator。
- 命令：`python examples/L_CT4IT02_1698W/sim/tools/build.py`

## 8. `docs conventions` 门红（D1/D2）
- 原因：新增文档没登记到 `docs/README.md`，或登记了不存在的文件。
- 证据：[doc-conventions.md](doc-conventions.md) R1/R2。
- 命令：`python .agents/tools/check_docs.py --verbose` 看逐条清单。

## 9. 受限沙箱里 `tools/msys64` 起不来（`couldn't create signal pipe`）
- 原因：沙箱策略限制，不是工具链损坏；换会话权限即可。
- 证据：[engineering/environment-setup.md](development/engineering/environment-setup.md) 沙箱探针。
- 命令：先跑 `python .agents/skills/lsdk-env-setup/scripts/check_env.py` 自检。

## 10. 门禁假红：改代码的同时另一会话在跑批
- 原因：同一检出并发两批会互相踩；`build.bat` 与批锁已保护，但别强跑第二批。
- 证据：2026-11-30 16:12 实测——一边改 `ui_page.c` 一边跑批，13 门在 5 s 内红。
- 命令：等锁自动释放，或 `python .agents/tools/gates/check_all.py --wait 60`；确知不冲突才 `--no-lock`。
