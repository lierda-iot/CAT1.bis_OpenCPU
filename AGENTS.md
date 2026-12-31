# LSDK 仓库 Agent 规则

> 本文件是 AI Agent 在本仓（cat1.bis_opencpu_internal，Lierda OpenCPU SDK）的
> **仓库级规则入口**。细节与"为什么"见 [ai-guide.md](docs/development/ai-guide.md)；
> 工程约定见 `examples/L_CT4IT02_1698W/AGENTS.md`，C 代码见
> [coding-conventions.md](docs/development/engineering/coding-conventions.md)；
> 文档索引 `docs/README.md`，机读上下文 `docs/AI_CONTEXT.json`，板级事实
> `examples/L_CT4IT02_1698W/docs/hardware/board-guide.md`。

## 工作流入口

| 任务 | 唯一入口 | 说明 |
| --- | --- | --- |
| 新人上手 | `docs/LSDK_VibeCoding用户使用说明.md` | 工具接入 + 第一个闭环 |
| 编译（Windows） | `.\build.bat all PROJECT=L_CT4IT02_1698W BUILD_MODE=demo\|app` | **Windows 唯一入口**；裸 shell 无 `make` 属正常；默认 V02=`NT26F8D0`/`F8D_A`；V01（`NT26F9D0`/`F9D_A`）仅内部验证且必须显式写 `LIOT_BOARD_EC718_L_CT4IT02_HW_V02=0`，F9D_A 不对外发布 |
| 编译（Linux） | `make all PROJECT=L_CT4IT02_1698W BUILD_MODE=demo\|app` | 系统 make；烧录不支持；同一 V02 默认/V01 显式规则 |
| 烧录/更新固件 | `python tools/flashtools/flash_cli/flash.py <pkg> [--verify --post-check]` | 仅 Windows；三工具选择见 `lsdk-flash` 技能 |
| 一键闭环 | `python tools/flashtools/flash_cli/vibe.py [--spec ...]` | 烧录→boot→AT→裁决一条命令 |
| 验证/测试 | `examples/L_CT4IT02_1698W/tests/autotest/run_autotest.py --level ...` | L0–L3 分层门禁 |
| 带屏 UI（新页面/控件/字体/配色/布局） | 先 PC 模拟器：`examples/L_CT4IT02_1698W/sim/tools/run.py`（首次自动备 SDL2，无需手工安装） | `python .agents/tools/gates/check_all.py --only sim` 全绿才进烧录；上手见 `sim/docs/usage.md`；模拟器绿 ≠ 设备绿 |

**目标名以 `Makefile` 为准**：`atcheck`/`verify`/`smoke`/`log`/`loop`/`gui` 等**不存在**，
一律走 `flash_cli/*.py`；宿主持测在 `examples/<工程>/tests/Makefile`。烧录词映射、验开关、
问/看/跑、跑批独占见 [ai-guide.md §2](docs/development/ai-guide.md#2-入口路由先读哪一个)。

## 仓库边界

- **内部 SDK：不改原有仓库内容，需要时新增单独文件**。落点：产品文档→`docs/`、烧录/日志
  脚本→`tools/flashtools/flash_cli/`（vendor 与 `download.py` 留上级）、vibecoding 自有的
  产品/目录/查询/上下文/门禁/构建校验/发布/资产/字体工具→`.agents/tools/`（旧
  `tools/*` 转发入口已移除，统一使用新路径）、AI 资产→`.agents/`。动已跟踪文件只允许自身资产维护或用户明确要求
  的适配；提交前 `git status` 自查无意外 `M`。
- 工程资产在 `examples/L_CT4IT02_1698W/`；平台级事实源在 `rules/Makefile.modem`
  （模组↔底包）与 `config/default.ini`（端口模型）。
- **生成物不手改**：`docs/AI_CONTEXT.json` 由 `gen_context.py` 生成、桥接文件
  （`CLAUDE.md`/`GEMINI.md`/copilot/cursor）由 `sync_skill_roots.py --apply` 生成；
  源变后重生，手改即被 `--check` 判漂移（含分支/提交漂移）。

## 纪律红线

1. **git 纪律**：`git add` 只给显式路径（禁 `-A`）、提交前 grep 绝对路径；新需求开工先
   `git checkout -b feature/<slug>`（缺陷 `fix/<slug>`）；提交前 `git branch --show-current`
   自查，长期集成分支不落新特性；信息用 Angular `<type>(<scope>): <subject>`。
2. **零绝对路径、零固定 COM 号**：端口一律 `COMx` 占位、按**描述字符串**识别
   （`Lierda At Port` / `Lierda QDLoade Port`，后者是厂商拼写、照抄别改；脚本同时接受
   `QDLoader` 拼写）；解释器写 `python`（本机专用路径只记在项目记忆里）。
3. **事实须实测溯源**：黄金样本、约束、坑必须来自实测记录并注明日期；
   不确定的事实先验证再写入，宁缺毋假。
4. **破坏性操作须授权**：`--erase` 全擦、删文件、`git reset --hard`、整分区写入
   （NVRAM size 勿给到 2048）等不可逆操作，执行前告知风险并取得授权。
5. **活证据原则**：缓存、端口名、截图、历史日志不构成设备状态证据——设备身份与健康
   以**当次 live AT 输出**为准（vibe.py post-check 与 `specs/identity.json` 即此落地）。
6. **交付前跑 `python .agents/tools/gates/check_all.py`**，看到 `ALL_GATES_PASS` 才算完；清掉
   `__pycache__`。改过技能 `version` 就 `make_release.py --build`（`--check` 不一致 exit 1）。
   关卡清单以脚本 `GATES` 表为唯一真源。
7. **带屏 UI 先过模拟器**：新页面/控件/字体/配色/布局，先在 PC 模拟器出图
   （`examples/L_CT4IT02_1698W/sim/tools/run.py`，首次自动备 SDL2），`--only sim` 全绿才进烧录；
   模拟器绿 ≠ 设备绿（触摸驱动、帧率等真机项仍要做）。

## 交付输出质量

**每个 `PASS` 都要有证据**（文件路径存在，或命令可复跑并带关键输出），没跑的一律写
`NOT RUN`；六维度与十条自检见 [output-quality.md](docs/development/output-quality.md)，
账本核对用 `check_claims.py <状态卡>`。

## 工程规则（C 代码）

模块专注、接口最小、纯逻辑放 core seam、单文件 ≤1500 行、命名常量、失败回滚、资源唯一
所有者、栈上避免大数组、不重写上游——每条背后的硬件事实见
[coding-conventions.md](docs/development/engineering/coding-conventions.md)。

## 环境事实（详见 ai-guide.md §10）

- 两平台都能编、入口不同：Windows 用仓库根 `build.bat`（它把 `tools/msys64/usr/bin` 加进
  PATH，裸 shell 没 `make` 属正常）；Linux 用系统 `make`。**烧录仅 Windows**；Python 3.10+、
  `pyserial`。
- **版本钉住，不追新**：模组/底包以 config 与 `rules/Makefile.modem` 为准，以当次 `make`
  退出码、产物与 AT 身份输出为准；缓存或记忆中的版本号不构成证据。
- 黄金样本、NVRAM 单次写入 ≤512B、整分区 2048B 硬复位、**"8 MiB RAM" ≠ 可用 RAM**
  （2 MiB 静态区 + 5.08 MiB 堆，互不回流）、新机首编四坑、受限沙箱 `msys64` 起不来等
  细节见 [ai-guide.md §10](docs/development/ai-guide.md#10-环境事实与已知坑)。

## AI 资产唯一真源：`.agents/`

规则只一个入口（本文件），技能真源在 `.agents/skills/lsdk-*/`（入 git，不取客户端副本）；
桥接/投影只能命令生成。机读上下文 `docs/AI_CONTEXT.json` 按块读（`ctx.py board`/`demos`/
`switches`/`capabilities`）；哪页该读用 `doc_map.py`、大文档按节读（`--sections <页>`）；
预算门 `context_cost.py`（常驻 ≤24KB、单任务 ≤40KB、单文档 64KB），加"必读"先删一条。
证据脱敏：`verdict.json` 只含相对路径与 `COMx` 占位。加新板见
`.agents/AGENT_CONTRACT_AUTHORING.md` §6。
