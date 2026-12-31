# 编译问题排查（原 SKILL.md 正文）

> 按需读取。入口与成功判据在 `SKILL.md`；日志编码与长命令行根因见
> [`BUILD_ENTRY.md`](BUILD_ENTRY.md)，完整开关矩阵见
> [`BUILD_SWITCHES.md`](BUILD_SWITCHES.md)。本文只搬不删，供排障时逐条对照。

| 现象 | 原因 | 解决 |
| --- | --- | --- |
| `make` / `gcc` / `arm-none-eabi-gcc` not found（Windows） | **正常**：裸 shell 没有工具链，`build.bat` 自带 | 用 `.\build.bat <目标> ...` 从仓库根启动；Linux 才直接 `make` |
| 首编失败：gcc 报依赖路径畸形 / `arm-none-eabi-gcc: not found` | 仓库路径过长 / 工具链未解压 | 按「首编三查」换短路径或手动 7z 解压；V02 板别用 F9D 参数 |
| `No rule to make target 'xxx'` | 该目标不在当前 Makefile | 用 `tools/flashtools/flash_cli/*.py` 或 `build.bat -C <子目录> <目标>` |
| `ERROR: python not found` | pyenv-win 的 shim 在 msys make 下不可用 | 用真实解释器：`PYTHON=<真实python目录>/python.exe`，或换 `python tools/flashtools/flash_cli/*.py` 直调 |
| 改代码后烧录不生效 | 增量未重编 / 编的是其他工程 | `make all` 全清；确认 `Project is:` 与 MODEM/MODEMPKG |
| 首次编译极慢 / 磁盘错误 | 自动解压工具链 | 正常；磁盘剩余 > 5 GB，勿删 `tools/toolchain/gcc/` |
| 构建诡异、产物异常 | `gccout/` 残留 | `make cleanall` 后重编 |
| 切换音频开关后 tone 不出现 | 优先级被 `HWDEMO_XIAOZHI_EN=y` 占用，或处在 `BUILD_MODE=app` | 只保留 `HWDEMO_SOUND_ES8375_EN=y` 且 `BUILD_MODE=demo`，全清重编 |
| `BUILD_MODE=app requires at least one APP_*_EN=y` | 关掉了全部 `APP_*_EN` | 至少开一个（默认 `APP_BAJI_EN=y`），或改用 `BUILD_MODE=demo` |
| 写了 `HWDEMO_*` 却不编译对应 demo | 当前是 `BUILD_MODE=app` | 该开关只在 demo 段处理，改用 `BUILD_MODE=demo` |
| 丢进 `app/src/` 的 .c 没被编译 | 当前是 `BUILD_MODE=demo` | 通配编译只在 app 段，改用 `BUILD_MODE=app` |
| 编译 error | 源码/配置问题 | 读报错定位文件行号；API 用法查 `examples/demo/` |
| 日志有一行 `make[1]: /bin/sh: Command not found` | 精简 msys 固有噪音；同时说明某次 `$(shell ...)` 失败 | 用三件套判定；要提交号就显式传 `APP_BUILD_GIT_SHORT` |
| 日志有**十几行** `Command not found` + `CONFIG_APP_BURN_ADDR undeclared` | 命令行赋值总长越线，子 make 无法 fork 配方 shell | 长赋值改成环境变量传，命令行只留 4 个标识；见 `references/BUILD_ENTRY.md` |
| `HWDEMO_XXX_EN=1` 没报错但没编进该 demo | 只有 BOOT_SPLASH 归一化 `1/0`，其余只认 `y` | 换 `=y`；或 dry-run 数目标 `.o` 是否为 0 |
| 固件里提交号是 `unknown` | `$(shell git ...)` 没跑成，回落默认值 | 显式传 `APP_BUILD_GIT_SHORT=<git short>` |
| 构建日志被 L2 判"没有 Build end 标记" | 日志是 PowerShell 写出的 UTF-16LE | 改用 `cmd /c "... > log 2>&1"`，或先转码 |
