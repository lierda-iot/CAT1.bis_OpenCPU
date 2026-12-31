# 测试细节与排障（原 SKILL.md 正文）

> 按需读取。入口、分层命令与交付门禁在 `SKILL.md`；编码专论见
> [`BUILD_LOG_ENCODING.md`](BUILD_LOG_ENCODING.md)。本文只搬不删。

## 退出码与失败分类

| 退出码 | 含义 |
| --- | --- |
| 0 | 无失败、无环境错误（skip/warn 不影响） |
| 2 | 用法或环境错误（缺宿主 gcc、缺产物、缺 pyserial、端口缺失/被占用…） |
| 3 | 存在测试失败或脚本缺陷 |

每条用例带 `failure_class`：

| 类 | 含义 | 退出码 |
| --- | --- | --- |
| `env_error` | 环境/操作问题（端口被占用、模组拔出、缺工具） | 2 |
| `test_fail` | 固件行为不符断言（AT 回显错、boot 日志缺行、音量不对） | 3 |
| `infra_error` | 脚本/harness 自身缺陷（用例抛异常、未知 result） | 3 |

失败与环境错误同时出现以 3 为准。失败分类自检（需模组在线）：
`python examples/L_CT4IT02_1698W/tests/autotest/verify_failure_class.py`
（占用端口 / 模拟无端口 / 注入错误黄金字符串，分别期望 2 / 2 / 3）。

## 报告（落盘 out/autotest-<时间戳>/ 或 --report 指定）

- `report.json`：机器可读，含 `env.at_port`/`env.fw`/`env.with_burn`，每用例带
  `failure_class`，summary 带分类计数；`manual_checks` 只列本镜像真链入的 demo，
  `manual_checks_omitted` 说明为何略过（`.map` 缺失时标 `applicability`）；
- `summary.md` 一行式摘要表；`process-log.md` 逐步证据；`junit.xml` 供 CI
  （`test_fail`→failure、`env_error`→error、skip→skipped）；`evidence/` L3 原始证据。

归档分享前用 `--scrub`（COM 号/绝对路径/hostname → 描述/相对路径/<scrubbed>）。

## SKIP 三档语义（SKIP ≠ PASS）

| 档 | 含义 | 该怎么处理 |
| --- | --- | --- |
| 能力不在镜像（合法 SKIP） | 本镜像没链入该 demo（如 tone 判据跑在电池镜像上） | 正常跳过，`report.json` 会写 `manual_checks_omitted` 说明原因 |
| 缺前置参数（掩盖性 SKIP） | 如 `--level artifact` 不带 `--build-log`，L2 两条静默 SKIP | **补参数重跑**，不能当通过 |
| 缺产物/环境（应转 ERROR） | 缺 `gccout/`、`--level host` 缺 gcc | 先修环境，别按 skip 计数 |

退出码只看有无失败与环境错误，**不看 SKIP 数量**——"退出码 0"必须配
`report.json` 的 pass/skip 计数一起读。

## 自动判据 / 人工确认项（为什么退出码 0 还有人工项）

- `manual_checks`：本镜像真的链入了对应 demo 时才会列出的人工确认项；
- `manual_checks_omitted` + `applicability`：说明为何略过（镜像里没有该 demo，
  或 `.map` 缺失无法判定）；
- 机器只判**自洽性**（返回成功、通道稳定、数值在量程内、周期数达标）；
  **准确性**（物理量对不对）必须人工/万用表，脚本永不承诺。

## 新增一个用例

1. 在对应 `cases_l*.py` 写 `fn(ctx) -> (result, detail)`，result 取
   `common.PASS/FAIL/WARN/SKIP/ERROR`，detail 用 ASCII；
2. 把 `Case("<稳定 id>", "Lx", fn)` 加进该模块的 `CASES`；
3. 需要新层级入口时在 `run_autotest.py` 的 `LEVELS` 登记；
4. 断言必须能溯源到实测黄金样本，不接受推演断言。

## L1 宿主持测跑法（本机实测可跑，2026-11-02）

L1 **不需要上板**，本机已实测：16 模块 97 用例 0 失败、exit 0
（MinGW gcc 16.2.0，约 235 s）。三个前提不满足时 L1 会以 `infra_error`（exit 3）
呈现，像 harness 坏了，其实是调用方式问题：

1. **PATH 前置 `tools/msys64/usr/bin`**：recipe 用 `mkdir -p` 等 coreutils，
   找不到 `mkdir` 时 exit 2；
2. **`--cc` 用正斜杠路径**：recipe 由 `/bin/bash` 执行，反斜杠被当转义符吃掉；
3. **`OUT_DIR`/`TMP`/`TEMP`/`TMPDIR` 指向仓库内可写路径**（如 `gccout/`）：
   系统临时目录被 gcc 拒绝，只读目录下链接器写不出 `.exe`。

```powershell
$env:PATH = "tools/msys64/usr/bin;" + $env:PATH       # 仅宿主持测入口需要
python examples/L_CT4IT02_1698W/tests/autotest/run_autotest.py --level host `
    --cc <仓库路径>/.workbuddy/cctest/mingw64/bin/gcc.exe
```

`host-test` 是**子目录**目标（不在根 `Makefile`）：Windows 走
`.\build.bat -C examples\L_CT4IT02_1698W\tests host-test CC=<gcc 正斜杠路径>`，
Linux 走 `make -C …`；单模块加 `MODULE=sound_es8375`（旧名 `tone_1khz` 仍可用，
别名保留一版）。Windows 裸 shell 里没有
`make`，别直接调它。

## `--build-log` 的编码要求（L2 假失败头号来源）

`l2_build_end_marker` / `l2_resource_budget` 只认单字节或 UTF-8 日志；日志是
**UTF-16LE（`FF FE` BOM）**时两条变成 `fail` + `skip`——**像构建没跑完，其实是
日志读废**。PowerShell 5.1 的 `>`、`Tee-Object`、`Out-File` 默认写 UTF-16LE，
存日志一律交给 cmd：

```powershell
cmd /c ".\build.bat all PROJECT=... MODEM=... MODEMPKG=... > gccout\build.log 2>&1"
```

前 2 字节是 `FF FE` 就先转码再跑，别据此断言编译失败。来源与转码命令见
[构建日志编码](BUILD_LOG_ENCODING.md)。

## 工具逻辑单测（vibe.py，stdlib only）

`tools/flashtools/flash_cli/tests/test_vibe_logic.py` 覆盖一键闭环的决策核心：
boot 日志扫描、flash 退出码→失败分类映射、spec 适用性门禁、verdict 聚合、
RESULT 行格式。**不碰硬件、不依赖 pyserial**，任何装了 Python 的机器可跑：

```bash
python tools/flashtools/flash_cli/tests/test_vibe_logic.py     # 23 用例
```

其中 `test_map_matches_flash_py` 是**交叉不变式**：正则解析 flash.py 的
`EXIT_*` 常量，断言与 vibe.py 的 `FLASH_EXIT_MAP` 键集合一致——防止两个
文件的退出码表漂移导致失败被静默误分类。改任一侧退出码语义时，本测试必须
同步更新并通过。

## 环境备注

- L1 需要宿主 `gcc` 与 `make`，两者都**不自动回退**：Windows 上靠 `build.bat`
  提供 make，另用 `--cc <正斜杠路径>` 指定编译器。仓库内
  `<仓库路径>/.workbuddy/cctest/mingw64/bin/gcc.exe` 是已验证可用的 MinGW-w64 16.2.0；
- 新功能若没登记到 `tests/Makefile` 的 `MODULE_MAP`，它的单测**不会**被 L1 跑到
  （用 `check_feature_wiring.py --feature <name>` 可查）；
- L3 另需 pyserial 与在线的 NT26F9D0 模组；端口按描述识别，`--port` 可显式指定；
- `out/` 是运行产物目录，可随时删除。

运行时以本次报告中的 pass/skip/failure_class 和构建日志内容为准；历史耗时不作通过判据。
