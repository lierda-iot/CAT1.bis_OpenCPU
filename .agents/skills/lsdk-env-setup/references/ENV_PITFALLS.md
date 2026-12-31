# 环境类坑与处置（原 SKILL.md 正文）

> 按需读取。自检入口在 `SKILL.md`；平台差异见 [`PLATFORM_MATRIX.md`](PLATFORM_MATRIX.md)，
> 首编四前置见 [`FIRST_RUN.md`](FIRST_RUN.md)，沙箱判读见
> [`SANDBOX_RUNTIME.md`](SANDBOX_RUNTIME.md)。本文只搬不删。

## Python 解释器注意事项（Windows）

- 构建系统通过 `PYTHON` 变量调用解释器；某些 Python 版本管理器（如 pyenv-win
  的 shim）在 msys 的 make 环境下不可用，会报
  `basename: command not found` 或 `python not found`。
- 解法：指定真实解释器，例如
  `.\build.bat burn PYTHON=<真实python目录>/python.exe pkg=... type=...`，
  或把真实 Python 目录前置到 PATH。
- 烧录/日志脚本均可用 `python tools/flashtools/flash_cli/<脚本>.py` 直接调用；
  现行根 `Makefile` 只有 `all`/`build`/`burn`/`check`/`clean`/`cleanall`/
  `help`/`showParams`/`showtime`，`make verify`/`log`/`loop` 等并不存在。

## 受限沙箱：编译跑不了 ≠ 环境坏了

受限会话里 `tools/msys64` 的 `make`/`sh`/`mkdir` 因命名管道被拒，1 秒内以
`couldn't create signal pipe, Win32 error 5` 退出，`build.bat` 与任何 `make`
目标都跑不了。**这是会话限制**：不重解压工具链，换完全信任会话重跑同一条命令
即可。`check_env.py` 第 6 项用 `make --version` 探针提前报出它，可作申请信任
会话的依据；判读表与实测见
[`references/SANDBOX_RUNTIME.md`](SANDBOX_RUNTIME.md)。

## 宿主持测环境（L1，可选但强烈建议）

新功能的纯逻辑（`*_core.h/.c`）可在宿主机上跑 Unity 单测，**不必上板**，是
vibecoding 最快的反馈环。本机已实测可用：

- 编译器：仓库内 `<仓库路径>/.workbuddy/cctest/mingw64/bin/gcc.exe`（MinGW-w64 16.2.0）；
  PATH 上有 gcc 的机器可直接用；
- **PATH 需含 `tools/msys64/usr/bin`**：模块测试 recipe 调用 `mkdir` 等
  coreutils，缺了会以 exit 2 失败；
- 指定编译器时**路径用正斜杠**（recipe 由 bash 执行，反斜杠会被吃掉）；
- **`OUT_DIR`/`TMP`/`TEMP`/`TMPDIR` 必须指向仓库内可写路径**（如 `gccout/` 下）：
  系统临时目录会被 gcc 拒绝（`Cannot create temporary file`），
  只读目录下链接器写不出 `.exe`。

跑法（PowerShell）：

```powershell
$env:PATH = "tools/msys64/usr/bin;" + $env:PATH
$env:TMP = "<仓库路径>/gccout/tmp"; $env:TEMP = $env:TMP
python examples/L_CT4IT02_1698W/tests/autotest/run_autotest.py --level host `
    --cc <仓库路径>/.workbuddy/cctest/mingw64/bin/gcc.exe   # 正斜杠
```

## Windows 写入与中文编码（动手前先读）

### 写入前先做 1 秒写探针

仓库里 `examples/`、`docs/`、`tools/` 等目录的 ACL 可能继承自历史检出，
Agent 会遇到"**读得到、写不了**"（`PermissionError [WinError 5]`），往往是改到
一半才发现。动手前先跑：

```powershell
foreach ($p in @('examples','docs','tools','.agents')) {
  $f = Join-Path $p '_dsprobe.tmp'
  try { Set-Content -LiteralPath $f -Value x -ErrorAction Stop; Remove-Item $f; "OK   $p" }
  catch { "FAIL $p -> $($_.Exception.Message)" }
}
```

只对输出 `FAIL` 的目录补一次写权限项（改动前备份原 ACL、改动后逐条复核），
**不要**为了让一次写操作通过就长期放开整个工作区的权限；探针通过后默认策略
即可正常写入。

### 中文文件不要用 PowerShell 整文件重写

- PowerShell 5.1 的 `>`、`Out-File`、`Tee-Object`、`Set-Content` 默认写
  **UTF-16LE（`FF FE` BOM）**，拿它重写 UTF-8 中文源文件会把中文变成
  `锛?` 式乱码，且原始字节顺序被打乱；
- 改带中文的文件一律走：读 `bytes` → `decode("utf-8")` → 精确替换 →
  `encode("utf-8")` → `write_bytes`，写完再 `decode("utf-8")` 严格校验一次；
- 本机 `python -c "..."` 容易被引号/缩进坑（`IndentationError`、`|| goto :error`
  刷屏）：把脚本 `Out-File -Encoding utf8` 到临时 `.py` 再 `python <file>`；
- 有些查看/编辑工具会把带中文的 UTF-8 文件误判成"二进制"而拒绝处理，这时用
  `python` 读字节打印内容，不要据此认为文件损坏。

## 常见环境问题

| 现象 | 原因 | 解决 |
| --- | --- | --- |
| `ERROR: python not found` | Python 未装/不在 PATH，或 shim 不可用 | 装 Python 3.6+；或用 `PYTHON=<解释器路径>` 覆盖 |
| `ERROR: pyserial not found` | 缺依赖 | `python -m pip install pyserial` |
| 识别不到 "Lierda At Port" | 驱动未装 / USB 线仅充电 / 固件异常 | 装驱动、换数据线；boot 引脚拉高复位强制进入下载模式 |
| gcc 报依赖路径畸形 / gcc 或 FlashToolCLI 找不到 / AT 口 VID/PID 不匹配 | 路径过长 / 工具链或 vendor 工具未解压 / 新批次 `3505:0000` | 按 [`references/FIRST_RUN.md`](FIRST_RUN.md) 换短路径、手动 7z 解压、加 `--no-vidpid` |
| 首次编译特别慢或报磁盘错误 | 首次编译自动解压工具链 | 正常现象；保证磁盘剩余 > 5 GB |
| `gccout/` 被误提交导致构建诡异 | 产物目录未清理 | `make cleanall` 后重编；`gccout/` 不提交 |
| 写文件报 `PermissionError [WinError 5]` | 目录 ACL 缺当前用户写权限项 | 先跑上节写探针定界，只修 `FAIL` 的目录 |
| 中文变 `锛?` 乱码 | 用 PowerShell 重定向/`Out-File` 重写了 UTF-8 文件 | 用 Python 按 UTF-8 字节读写，勿用 PowerShell 重写 |

## 技能包在本机的可见性（换机器/换客户端必跑）

技能真源在 `.agents/skills/`，客户端不会自动去那里找；换机器/客户端后跑这两条：

```bash
python .agents/skills/lsdk-env-setup/scripts/check_env.py   # Python/pyserial/工具链/端口
python .agents/tools/contextpack/sync_skill_roots.py --check           # 技能是否已投影到各客户端根
# 缺/漂移时按 hint 执行：python .agents/tools/contextpack/sync_skill_roots.py --apply
```

以当前主机自检输出为准；历史权限、版本和耗时不作为当前环境结论。
