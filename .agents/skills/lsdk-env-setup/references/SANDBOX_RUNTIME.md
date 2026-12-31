# 受限沙箱下的 msys64 运行时（判读与实测）

适用：Windows 上以 Agent 方式工作、会话处于受限文件策略（DeepSeek Harness 的
`read-only` / `workspace-write`）时，编译一条命令都跑不起来。

## 1. 现象

```text
      1 [main] make 45456 .\tools\msys64\usr\bin\make.exe: *** fatal error -
      couldn't create signal pipe, Win32 error 5
```

- 出现时机：进程启动瞬间（约 0.5 s 内），**没有任何 `CC` / `AR` / `LINK` 行**；
- 同样症状出现在 `sh.exe`、`bash.exe`、`mkdir.exe` 上，即 `tools/msys64` 整套不可用；
- 因此 `build.bat`、`make <target>`、宿主持测（`make -C tests host-test`）全部无法执行；
- 用 `taskkill`/重试无意义，换一次沙箱策略后**同一条命令**即正常。

## 2. 归类：环境限制，不是缺陷

| 观察到的现象 | 正确结论 | 常见误判 |
| --- | --- | --- |
| `couldn't create signal pipe, Win32 error 5` | 会话沙箱拒绝命名管道 | 工具链损坏、SDK 不能编译 |
| 1 秒内失败、无编译行 | 进程根本没起来 | 源码 / 编译参数有问题 |
| 换全权限会话后完全通过 | 与工具链、代码无关 | 需要重装/重解压工具链 |

msys64 的每个二进制启动时都要创建命名管道；受限沙箱（Windows 上以作业对象与
受限令牌实现）直接拒绝，于是 cygwin 运行时初始化即失败。

## 3. 处置

1. **提前探针**：`python .agents/skills/lsdk-env-setup/scripts/check_env.py`，
   第 6 项 `build runtime (bundled make)`：
   - 通过 → `[PASS] ... GNU make starts`
   - 被拒 → `[FAIL] ... the session sandbox denies named pipes, so
     build.bat/make cannot run here; rebuild in a fully trusted session, not
     read-only or workspace-write`
   这一项失败时**不要**修工具链，它是申请“完全信任会话”的依据。
2. **不要重解压工具链**：`tools/toolchain/gcc` 与 `tools/msys64` 与本次失败无关。
3. **受限会话里能做的事**：资产预检 / `logo_show.py` 不带 `--stage`
   （只读 inspect）、L0 契约类检查、纯 Python 单测；这些都不需要 `make`。
4. **要编译/烧录**：换到完全信任会话后用同一入口重跑，不必改命令。

## 4. 探针契约（供维护者）

`check_env.py` 把判断与执行分开，便于在不受限机器上单测：

| 函数 | 职责 |
| --- | --- |
| `classify_runtime_probe(returncode, output)` | 纯函数，返回 `ok` / `blocked` / `broken` 与可执行提示 |
| `probe_runtime(make_path, timeout)` | 只跑一次 `make --version`，异常也归类，不抛出 |

判定依据（`RUNTIME_BLOCKED`）：输出含 `couldn't create signal pipe` 或
`Win32 error 5` → `blocked`；退出码 0 → `ok`；其余 → `broken`（提示重解压 /
重clone）。单测在 `.agents/tools/tests/test_check_env.py::TestRuntimeProbe`。

## 5. 实测记录（2026-11-03，Windows 10 + PowerShell 5.1）

| 会话策略 | 命令 | 结果 |
| --- | --- | --- |
| `workspace-write` | `logo_show.py --stage flash`（首次） | `build` 阶段 1 s 内失败，`couldn't create signal pipe, Win32 error 5`，verdict `error=build failed` |
| `workspace-write` | `.\build.bat all PROJECT=... MODEM=... MODEMPKG=... BUILD_MODE=demo` | 同一报错，exit 1，无任何编译行 |
| `danger-full-access` | 同一条 `logo_show.py --stage flash` | 全清重编 2080 s 后编译烧录一次通过，boot 日志 `loop=1..3 frames=25 write_err=0` |

结论：该报错**只**由会话沙箱引起；`tools/msys64` 与工具链本身完好。
