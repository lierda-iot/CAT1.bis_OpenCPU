# LSDK Skills — 本仓库专属 AI 技能工具包

`cat1.bis_opencpu_internal`（Lierda OpenCPU SDK，下称 LSDK）的项目级技能包，
为 AI 编码助手提供本仓库的编译、烧录、日志、AT 验证、自动测试与开发闭环的
可执行知识。每个技能 = 一个 `SKILL.md`（核心指令，自动加载）+ 按需加载的
`references/`（深度资料）+ `scripts/`（可直接执行的脚本）。

技能遵循 Agent Skills 开放标准（<https://agentskills.io/>）的目录约定，
front-matter 兼容 WorkBuddy / Cursor / Claude Code。

## 技能清单

| 技能 | 目录 | 版本 | 用途 |
| --- | --- | --- | --- |
| 想法到产品 | [`lsdk-idea`](lsdk-idea/SKILL.md) | v1.14 | 一句话想法→判级、六问、屏上证据、四问验收单与状态卡交接；不碰编译烧录细节 |
| 仓库导航 | [`lsdk-repo-map`](lsdk-repo-map/SKILL.md) | v1.6 | 目录结构、工程与模组/底包映射、端口模型、文档索引；回答"东西在哪、入口在哪" |
| 环境搭建 | [`lsdk-env-setup`](lsdk-env-setup/SKILL.md) | v1.8 | 新机器环境准备与自检（Python/pyserial/驱动/工具链）、Windows 写权限探针、受限沙箱 msys64 探针与中文编码纪律，含 `check_env.py` |
| 代码图谱 | [`lsdk-codegraph`](lsdk-codegraph/SKILL.md) | v1.3 | CodeGraph 环境准备：`setup_env.py` 一键装齐前置（幂等/只装缺的），`check_codegraph.py` 体检与建索引/增量同步 |
| 编译构建 | [`lsdk-build`](lsdk-build/SKILL.md) | v2.4 | 平台入口、构建参数、产物与清理；并发 `all` 冲突排查；长任务摘要反馈、完整日志与增量成功判据 |
| 新功能开发 | [`lsdk-new-feature`](lsdk-new-feature/SKILL.md) | v1.18 | 从 0 加新 demo/新 AT 命令：目录骨架与 core seam、Makefile 挂载、接入校验器、模拟器登记与过程产物、七步黄金路径、AI 漏点表 |
| 固件烧录 | [`lsdk-flash`](lsdk-flash/SKILL.md) | v1.8 | flash.py 单一入口、显式 QDL 恢复、端口模型与校验；重连复用已验证整包、分阶段摘要 |
| 串口日志 | [`lsdk-serial-log`](lsdk-serial-log/SKILL.md) | v1.3 | capture_log/list_ports/logcfg 抓日志、启动日志、日志出口模型 |
| AT 验证 | [`lsdk-at-check`](lsdk-at-check/SKILL.md) | v1.4 | at_check spec 驱动验证、verify/smoke 电池、黄金样本 |
| 自动测试 | [`lsdk-autotest`](lsdk-autotest/SKILL.md) | v1.8 | run_autotest.py 分层测试（L0–L3）、退出码、失败分类、`--build-log` 编码要求、交付门禁 |
| 开发闭环 | [`lsdk-dev-loop`](lsdk-dev-loop/SKILL.md) | v1.13 | build→flash→log→verify→analyze→fix 迭代策略与场景 SOP；真机 UI 任务转统一入口 |
| 真机 UI 台架 | [`lsdk-ui-bench`](lsdk-ui-bench/SKILL.md) | v1.3 | `ui_bench.py` 统一真机点击/长按/滑动/截图入口，按 `lvgl` 或 `ui-core` 显式选路并核验日志/截图证据；支持 JSON 场景组合执行 |
| 开机图片与 GIF 快显 | [`lsdk-logo-show`](lsdk-logo-show/SKILL.md) | v1.10 | 单一开关 + GIF/静态模式；默认 Lierda GIF；定期有效进度、完整运行日志、断线后仅恢复安装 |
| DSH 插件真机闭环 | [`lsdk-dsh-vibe`](lsdk-dsh-vibe/SKILL.md) | v0.3 | DSH 应用中心插件把参数改动串成编译→打包→烧录→boot 证据；工具边界、审批与租约、四类失败处置 |
| 宣传 GIF 生成 | [`lsdk-showcase-gif`](lsdk-showcase-gif/SKILL.md) | v3.1 | 生成/改版展示 GIF；来源核对、文案节奏、布局色差、成片验收与资产登记 |
| 离线发布目录同步 | [`lsdk-dist-sync`](lsdk-dist-sync/SKILL.md) | v1.1 | SDK 更新后按 publish-policy 白名单重建离线目录/整包 zip、同步 lock 并归档 V01/V02 出厂固件；支持 hold/publish/pin/yank，保持 `dist/` 不入库 |

> 版本列的取值由 `.validate_toolkit.py` 与对应 `SKILL.md` 的 `version` 键比对，
> 改技能版本不改清单会 FAIL。

## 开发工作流

```mermaid
flowchart LR
    repo["1. lsdk-repo-map"] --> env["2. lsdk-env-setup"]
    env --> build["3. lsdk-build"]
    build --> flash["4. lsdk-flash"]
    flash --> log["5. lsdk-serial-log"]
    log --> at["6. lsdk-at-check"]
    at --> loop["7. lsdk-dev-loop"]
    loop -->|"fix & rebuild"| build
    build --> test["lsdk-autotest"]
    flash --> test
```

**典型路径**：环境自检 → 编译 → 烧录 → 抓日志 → AT 验证 → （自动测试门禁）→ 迭代。

**新功能路径**（从 0 加 demo/AT 命令）：`lsdk-new-feature`（目录骨架 + core seam
→ Makefile 挂载 → 接入校验器 → 契约用例）→ 编译 → 烧录 → 日志 → AT 验证 →
分层测试门禁。每一步的入口与判据都在 `lsdk-new-feature` 技能里。

## 使用方式

- **WorkBuddy（本仓库）**：本目录即项目级技能发现路径，重启会话后自动出现在
  技能列表中，按任务自动匹配或显式点名（如"用 lsdk-flash 烧录这个包"）。
- **其它客户端（Codex / Claude / Cursor / Copilot / Gemini / Trae / Cline …）**：
  默认直接读取本目录；旧客户端需要独立发现根时，再显式使用 `--extra-root`：

  ```bash
  python .agents/tools/contextpack/sync_skill_roots.py --check   # 门禁：缺/漂移 → exit 1
  python .agents/tools/contextpack/sync_skill_roots.py --apply   # 刷新四个规则桥接
  python .agents/tools/contextpack/sync_skill_roots.py --apply --extra-root .codex/skills
  ```

  默认不生成技能投影：所有客户端优先从 `.agents/skills` 读取；旧客户端需要独立发现根时，
  使用 `--extra-root <path>` 显式生成。
  各技能共同遵守的通用约定见 `AGENT_CONTRACT.md`（缺参必问、假信号反例、
  阻塞上报、机器出口）；规则入口以仓库根 `AGENTS.md` 为准。
- **同步到其他分支**：本目录全部为新增文件，可用
  `git checkout <branch> -- .agents/skills` 检出到目标分支。
- **换电脑 / 给同事用**：本目录随仓库版本化，目标机器 `git pull` 即可，无需
  打包拷贝。新机器环境准备与跨机器四个差异点（COM 号 / Python 解释器 /
  烧录仅 Windows / 模组底包）见 `lsdk-env-setup` 技能。

## 维护规则

1. 每个技能保持独立：自带完整的前提、命令与出口，不依赖"先加载另一个技能"；
   确需协同时直接写出对方的具体命令。
2. `SKILL.md` 保持精炼（建议 < 200 行）：深度资料进 `references/`，可执行脚本进
   `scripts/`；仓库已有文档（`docs/`、`tools/flashtools/FLASH_USAGE.md`）用相对
   路径链接，不整段复制。
3. front-matter 使用 `name` / `display_name_zh` / `display_name_en` /
   `description` / `description_en` / `version`；description 必须带触发词
   （中英关键词），写清适用范围与不适用范围。
4. 文档纪律：不写绝对路径、不写死 COM 号（用 `COMx` 占位）、解释器用 `python`
   通用表述；端口一律按描述字符串识别。
5. 新增事实（实测黄金样本、新开关、新退出码）必须同步进对应技能，并保持与
   `docs/` 下报告一致；拿不准的标注"未实测"，不推演。
6. 交付前 `git status` 自查：除新增 untracked 文件外，不应出现新的 `M` 条目。
7. 每次改动后跑工具包自带的两个校验器（均在 `.agents/tools/` 下，随技能
   一起版本化）：`validate_toolkit.py`（结构/命名/文档纪律/跨技能互引/版本一致）
   与 `check_links.py`（引用完整性）；再跑
   `python .agents/tools/contextpack/sync_skill_roots.py --check` 确认投影未漂移。
   三个脚本本身就是三层验证：结构与版本、引用完整性、投影一致性。
