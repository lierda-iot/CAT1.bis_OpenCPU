# 构建与测试：两条时间线与五档门禁（为什么这么慢、什么时候能快）

> 适用：改这个仓库的构建入口、测试线，或判断"这次改动该跑哪一档"。

## 1. 两条时间线：`all` 与 `build` 差 23 倍

同一份改动各编一次（2026-11-24 本仓实测，V01 / `NT26F9D0` / `F9D_A`）：

| 目标 | 行为 | 重编 CC | 挂钟 |
| --- | --- | ---: | ---: |
| `build` | 按 `-MMD` 增量 | 1 | 21.7 s |
| `all` | `all: clean build`，先删 `gccout/<工程>` 再全编 | 215 | 506 s |

**这不是风格建议，是许愿式迭代能不能忍的分界线**：改文案 22 秒，等 8 分钟没人愿意改第三次。

| 你改了什么 | 用哪个 | 为什么 |
| --- | --- | --- |
| `.c` 里的文案、颜色、尺寸、坐标 | `build` | 只影响一个 `.o`，增量正确 |
| `HWDEMO_*_EN` / `APP_*_EN` / 任何 `-D` 开关 | **`all`** | make 不跟踪编译选项，见 §2 |
| `Makefile` 的 `.o` 清单、`-I`、`.mk` | `all` | 依赖图变了，增量不可信 |
| 改 `config` 里的默认值 | `all` | 默认值会变成 `-D` |

## 2. `build` 为什么会"假成功"

`build` 只看文件时间戳与 `-MMD` 依赖，**不看你改了哪些编译选项**。于是：

```text
改 config 里的 HWDEMO_XXX_EN=y → 跑 build → 0 个 CC 编译、链接旧 .o、exit 0
→ 固件里还是旧行为，而流水线全绿
```

判据只有两条：**退出码 0** 且 **产物时间戳是这次生成的**。看到 `0 个 CC` 时不要庆祝，
先问"我改的是不是开关"。

## 3. 写命令前先验开关（0.1 秒，不用工具链）

11 条 `$(error)` 约束被静态化成一条命令：

```text
python .agents/tools/build/check_app_combo.py --command "<整条编译命令>"
```

覆盖的典型冲突：app 模式却没开任何 `APP_*_EN`、皮肤缺主人、ES8375 与 XIAOZHI 争用、
睡眠要求独占外设、extflash 与 photo demo 抢同一个 `0x010000` 窗口、`_EN=1` 只认 `y/n`。

**顺序**：先 `check_app_combo`（静态、0.1 s），再 `build`/`all`（分钟级），最后才上板。
组合错误在第一步就该被拦住，而不是编完 8 分钟才发现。

## 4. 五档测试与三个退出码

`examples/L_CT4IT02_1698W/tests/autotest/run_autotest.py --level <档>`：

| 档 | 跑哪些层 | 用例从哪来 |
| --- | --- | --- |
| `static` | L0 | 契约用例（开关、端口模型、`$(error)` 对应关系） |
| `host` | L0 + L1 | 宿主持测（`tests/Makefile` 的 `host-test MODULE=all`） |
| `artifact` | L0 + L2 | 产物自检（`binpkg` 结构、日志格式、资源标签） |
| `smoke` | L0 + L1(smoke) + L2 | 快速全链路，不含硬件 |
| `full` | L0 + L2 + L3 | 含硬件在环（需要板子与串口） |

退出码只有三个，含义固定：

```text
0  PASS
2  env_error     环境/操作问题（没工具链、没端口、权限不对）→ 别修代码，先修环境
3  test_fail     固件行为不符断言（AT 回显错、boot 日志缺行、音量值不对）
   infra_error   脚本自身缺陷（同一类，也要当成失败挡门）
```

**"失败分类"比"失败数量"重要**：退出码 2 时改代码是浪费，退出码 3 时改环境也是浪费。

实测基线（2026-11-24，`--level static`）：**L0 74 项通过**，是判断"我有没有把 L0 弄坏"的参照。

## 5. 宿主测试：不需要板子的那一层

```text
build.bat -C examples/L_CT4IT02_1698W/tests host-test MODULE=progress_bar
build.bat -C examples/L_CT4IT02_1698W/tests host-test MODULE=all
```

- 模块名由 `tests/Makefile` 的 `MODULE_MAP` 决定；写错名字是 **exit 2**（`unknown module`），
  不是"0 个测试通过"，别把它当成绿灯。
- 每个模块一套 Unity 工程，输出形如 `8 Tests 0 Failures 0 Ignored`——**Ignored 不为 0 要问为什么**。
- 纯逻辑必须放在 core seam（如 `*_core.c`）才能被宿主测试；LVGL 视图层测不了。

## 6. 交付前门禁（DoD）

```text
python .agents/tools/gates/check_all.py     → 必须 ALL_GATES_PASS（门数以 python .agents/tools/gates/check_all.py --list 为准）
```

它已经串起了：结构、引用、上下文漂移、发布清单、技能投影、脚本单测、`--level static`。
**不要自己拼一条更短的命令**：门禁的权威版本只有 `GATES` 表一处。

## 7. 五种假绿（都真实发生过）

| 假绿 | 真相 | 一眼识破 |
| --- | --- | --- |
| `build` 退出 0 | 可能 0 个 CC，产物是旧的 | 看 `CC` 计数与产物时间戳 |
| 测试全绿 | 可能整层被 skip | 看 `Ignored`/`skipped` 计数 |
| 产物自检过 | 只证明包结构对 | 不证明屏上有画面 |
| 构建日志 UTF-16 | L2 解析成乱码 → **假失败** | 用 `--build-log` 时确认编码 |
| 手动项（听声音）没写 | 报告全绿会让人以为"听过了" | 报告里 `MANUAL_CHECKS` 会标 `automated: False` |

## 8. 不覆盖

- 不覆盖 basePkg / `rtk` 包装 / `GCC_PATH` 的平台差异（见根 `AGENTS.md` 与 `lsdk-env-setup`）。
- 不覆盖烧录（`flash.py` / `vibe.py`）与串口日志抓取，那是设备段的事。
- 时间数字随机器与改动规模变化，换机器要重测，不要引用本页当基准。
