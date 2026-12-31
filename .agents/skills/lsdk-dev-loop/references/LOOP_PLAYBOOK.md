# 闭环排障与交付检查（原 SKILL.md 正文）

> 按需读取。闭环编排与命令在 `SKILL.md`；本文只搬不删，失败时按表定位。

## 真机 UI 调测

统一用 `python examples/L_CT4IT02_1698W/tools/ui_bench.py`，不要手拼旧的
`capture_log.py --at ...` + `shot.py` 命令。动作、输入路径与验收判据见
`examples/L_CT4IT02_1698W/docs/ui-bench.md`。

## 四类失败的处置

### 编译失败

1. 读报错定位文件行号；API 用法查 `examples/demo/` 对应示例；
2. 修代码 → 重新编译；连续失败先 `make cleanall` 排除产物残留；
3. 确认日志开头 `Project is:` 与 `MODEM`/`MODEMPKG` 是目标工程（改代码不生效
   的高频原因就是编错了工程）。

### 烧录失败（按退出码分治）

| 退出码 | 含义 | 动作 |
| --- | --- | --- |
| 2 | 参数/契约 | 核对包路径、`--expect-version` |
| 3 | 端口 | `list_ports.py --lierda-only`；关闭占用端口的串口工具 |
| 4 | probe | `--retry N` 加大重试；确认充电线/驱动；boot 拉高复位强制进下载模式 |
| 5 | 烧录 | 看 `logging_output.log`（工具目录）指路；重试 |
| 6 | verify/post-check | 按输出区分是本地哈希、读回还是 AT 门失败 |
| 7 | 看门狗 | 模组无响应；检查 USB 连接后重试 |

### 运行时错误（日志分析）

1. 抓 25s 启动日志 + 60s 运行日志；
2. 搜错误标记（见下表）与源码位置；
3. 对照黄金样本判断哪些是预期缺失（如前两条 boot 日志）；
4. 修复后回到第 1 步。

### 无输出

1. 确认端口描述是 "Lierda At Port"、波特率 115200-8N1；
2. 确认日志出口：`appLogPort=0` 时日志在 AT 口；`logcfg.py` 查实际配置；
3. "Lierda Log Port" 0 字节属已知现象，换 AT 口；
4. 仍无输出 = 固件可能在日志初始化前崩溃，review 最近改动；
5. 需要最早启动日志用物理 UART（CP210x）抓。
6. **有输出但不属于你的固件**：`ATI`/`AT+CGMR` 对镜像内容零分辨力，设备可能
   跑着另一版镜像。抓 boot 日志看 `mode=demo|app` 与 demo 前缀
   （`[tone-1khz]`、`[bat_adc]` …），并对 `gccout/<工程>/` 下 `.bin` 做前缀检索
   交叉核对产物归属。

## 日志分析模式

| 模式 | 含义 | 动作 |
| --- | --- | --- |
| `AudioInit ret=0 len=32000` | 音频初始化成功（tone 包） | 正常 |
| `volume=50 sw ret=0 codec ret=0` | 音量/编解码就绪（默认音量 50，2026-10-21 由 100 下调） | 正常 |
| `loop=N play ret=0`（N 递增） | 循环播放正常 | 正常 |
| `[tone-1khz] AT volume set=<v>` | TONEVOL 设置生效佐证 | 正常 |
| 前两条 boot 日志缺失 | USB 重枚举期间必然丢失 | 预期，不断言 |
| `ERROR` 紧跟 AT 命令 | 命令不支持/参数错 | 对照适用边界（如 TONEVOL 非 tone 包） |
| 反复复位/boot loop | 初始化崩溃或看门狗 | 查复位前最后一条错误 |

## 交付前检查单

- [ ] 固件一编完就**主动问要不要刷**（不等"发布"才问）；没检测到设备时提示先上电、
     再用能传数据的 USB 线连接；
- [ ] 交付报四行：`Build` / `Host tests` / `Device tests` / `Unverified`，
      前三行只认 `PASS` / `FAIL` / `NOT RUN`；
- [ ] 每个 `PASS` 带证据（`文件：` / `命令：… -> …`），按
`docs/development/output-quality.md`；状态卡跑 `check_claims.py` 通过；
- [ ] `git status`：除新增 untracked 外无新 `M` 条目；
- [ ] 按改动类型跑对应门禁（`--level smoke` / `--level full`），退出码 0；
- [ ] UI 改动：`python .agents/tools/gates/check_all.py --only sim` 全绿（PC 闭环先于烧录）；纯设备侧改动不需要这一步；
- [ ] 交付物不带绝对路径、不写死 COM 号（COMx 占位）；
- [ ] 新增断言可溯源实测黄金样本；
- [ ] 引用日志 / vendor / issue 时标了来源与「仅引用，未执行」；
- [ ] 提交信息符合 Angular 约定 `<type>(<scope>): <subject>`，Body 写清改了什么与为什么。
