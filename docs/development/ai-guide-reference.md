# AI Agent 工作手册：操作参考

> 适用：需要查具体入口命令、跑批/专家流程或块目录的 AI agent；先读 [ai-guide.md](ai-guide.md)。

**路由补充**：

- **烧录词映射**："烧录/刷机/下载固件/更新应用/固化到设备"都按设备安装处理，走 `flash.py`
  或 `vibe.py`；旧文档里的 `make burn`/`download.py` 不改变此工作流，不直接调 ROM 层下载、
  不猜偏移。
- **写命令前先验开关**：`check_app_combo.py --command "<整条编译命令>"` 把 11 条 `$(error)`
  约束静态化（app 模式无应用、皮肤缺主人、ES8375 争用、睡眠独占、extflash 抢窗口、
  `_EN=1` 只认 y/n 等），0.1 秒出结论、不用工具链。
- **问/看/跑（`python .agents/tools/lsdk/cli.py`，任何终端、任何 Agent 可用，只读）**：

| 动词 | 回答什么 | 例子 |
| --- | --- | --- |
| `ask` | 一个对象的五层证据缺哪层 | `ask demo:ui_kit`（加 `--digest` 少输出） |
| `gates` | 门表与上一批结果 | `gates --audit` |
| `why` | 上一批红在哪、怎么复跑 | `why` / `why "sim build"` |
| `show` | 一页的参考帧 PNG（带 `frame:` 指纹） | `show demo:pomodoro` |
| `caps` | 能力能不能上屏/模拟器拒画什么 | `caps` / `caps --audit` |
| `gallery` | 所有真实帧的一页报告 | `gallery --write` |
| `brief` | 从记录草拟四段状态卡 | `brief`（`--out` 才写盘） |
- **跑批独占**：跑批用 `python .agents/tools/gates/check_all.py`（`--only sim` 只走模拟器轨道）；
  **同一检出同时只允许一个批**，第二个会等 30 s 后 exit 3——并发的两个批都会给出错的结论。
- **三专家阶段状态**（规格确认 → 构建 → 独立审查 → 虚拟测试 → 真机测试）：用
  `python .agents/tools/product/expert_flow.py` 记录 `record --phase build|review|sim|device` 与
  `handoff`；规格重新确认或新构建会让下游报告自动 `STALE`，不能拿来交付。
  `start` 起步，`confirm-spec --confirm` 需要用户确认，`status --json`/`final-read` 看当前状态与未验项。
  `set-inputs --kind code|wiring --path ...` 声明内容白名单，源码/接线变动会使旧构建及下游 STALE；
  `assign --role reviewer --executor ... --routing pipeline` 记录执行者，pipeline 的审查必须换执行者，
  solo 的同执行者 self-review 不能 `signed-off`；`record-publish` 把发布绑定到当前构建。
  `question`/`answer` 管阻塞问题（未答不能确认/构建）；`dispatch --to-role ...` 生成只含规格/构建/问题
  与允许写入范围的最小交接包，不传聊天全文。
  **板卡选择是所有新专家任务的第一步**：先运行 `python -B .agents/tools/product/expert_flow.py boards --json`，让用户从当前 source-checked catalog 选择 `L_CT4IT02_1698W_V01` 或 `L_CT4IT02_1698W_V02`，再运行 `select-board --slug <slug> --target-id <id> --confirm`。未选择目标时 `next` 返回 `user/select-board`，规格评审、确认、构建和交接都会阻塞；选择只证明用户指定的目标，不证明当前设备身份。V02 自动绑定 `NT26F8D0`/`F8D_A`、`LIOT_BOARD_EC718_L_CT4IT02_HW_V02=1` 和 `identity_v02.json`。目标 profile 来源漂移会使选择失效并让下游阶段显示 `STALE`。`NT26FxDx_OpenKit` 尚未进入当前 catalog，属于下一阶段 onboarding，不得生成其 build/flash/device 命令。
  `record-review --status PASS|FAIL --issues-file ...` 记录分级审查（blocking→toFix 并生成 handoff，advisory→worthALook）；
  FAIL 必须由新构建修复后才能 PASS，旧构建审查自动 STALE。
  固件专家记录构建时用 `record --phase build --build-id ... --build-kind product|bench|unknown` 区分产品构建与 bench；
  `product` 还必须通过 `--artifact-bundle <bundle>` 绑定当前经验证的产物包，且 `--build-id` 等于 bundle run ID；bundle 只证明 host 构建，不证明设备身份。默认 `unknown` 不得推断为产品包，测试专家不能用 bench/unknown 构建记录 Device PASS。旧记录按 unknown 保守显示。
  `set-checklist --file ...` 安装逐功能真机清单（`evidence_kind` 支持 `ui_bench`/`at`/`log`/`human`/`other`）。`ui_bench` 需匹配 `bench_expect`；`at` 需 `acceptance_id` 与当前 strict `vibe.py` 的 AT record 匹配；`log` 还需规格中的精确 `evidence_match` 子串与该轮 boot log 相符；`human` 需 `delivery_contract.py observe` 回执绑定同一 vibe run、当前 package、USB 身份，variant 项还要求 `variant_id` 一致。AT/log/human 的 PASS 和 FAIL 都用 `record-check --status PASS|FAIL --vibe-receipt ...`，人工观察额外传 `--manual-record ...`；失败记录还必须来自顶层 FAIL 的 strict vibe 回执，日志 FAIL 要证明 success marker 缺失。缺设备或未执行使用 `BLOCKED`/`NOT RUN`，不要伪造 FAIL。任意 `--evidence` 仅可补充材料，不能单独令这些类型 PASS/FAIL；未分类 `other` 无 PASS verifier。状态会重验每条证据，记录、收据或日志变化即 STALE。当前 build 的 blocking 项未 PASS 时 device PASS 被拒绝；换构建后旧清单项自动 `STALE`。真机动作统一走 `lsdk-ui-bench`/`ui_bench.py`。
  sim 阶段 PASS 必须通过 `record --phase sim --sim-receipt <out/records/sim/.../receipt.json>` 消费现有
  `run.py`/`judge.py` 的成功帧比较收据；只验证 `lsdk-execution-record/1`、记录 schema、执行退出码、帧摘要及证据文件哈希，
  不把模拟器证据提升为设备证据。收据改变会撤销 sim PASS，并使依赖它的 device PASS 变为 STALE。
  真机阶段记录 PASS 还必须用 `record --phase device --vibe-receipt <out/vibe-.../verdict.json>` 消费成功且 coverage complete 的 strict `vibe.py` 收据；收据的 PASS boot/AT record 必须绑定当前 package SHA256 与稳定 USB ID（`usb-<sha256(serial)>`）。普通日志或旧 vibe 收据不能替代；`status` 会重验 bundle 和收据，文件/包变化即撤销为 STALE。`--evidence` 可作补充，不能单独授权 device PASS。
  `status --json` 每阶段的 `evidence_scope` 同时列出 `proves` 与 `does_not_prove`，用于区分 host bundle、代码审查、模拟器帧比较与设备 boot/AT 的证据边界。
  `record-check --ui-bench-json <file>` 可直接接受成功的 `lsdk-ui-bench/1` JSON（文件本身入证据，
  可选再附截图/日志），要求清单项 `evidence_kind=ui_bench`，`ok=false` 会被拒绝。
  `set-features --file ...` 记录产品功能清单；状态随规格与当前构建自动为 `draft/built/stale`。
  `checklist-from-features --slug ...` 可直接把功能清单展开成 NOT RUN 真机检查项（保留 `evidence_kind`/
  `expect` 与 `feature_id`），测试专家无需再手抄一份清单。
  隔离 worktree 中的 testing 专家不得写回 `state.json`，改用 `checklist-export --slug <slug> --out out/expert/<slug>/checklists/candidate.json --json` 生成可审阅候选；它沿用同一规格派生规则并保持 `NOT RUN`，不会安装清单或记录阶段结论。
  `next --slug ... --json` 返回当前唯一建议的下一角色/动作（user answer → product confirm → firmware build
  → reviewer review → sim → testing checklist/device），避免多个 Agent 抢同一阶段。
  `orchestrate --slug <slug> [--execute] [--resume <dispatch-id>] --json` 是 `next` + `dispatch` + 既有 adapter 的统一入口：默认只生成当前责任角色的 packet 和 NOT RUN adapter receipt；产品阶段输出 `manual-product` receipt，要求用户交互，不会自动确认规格；其他可执行阶段只有 `--execute` 才启动 reviewer 的只读 Codex 或 firmware/testing 的隔离 worktree；中断后用 `--resume` 复用并重新校验同一 packet，输入漂移会拒绝恢复。它永不自动写入 phase verdict/PASS，执行结果必须由调用方审阅后用原 packet/session 记录。
  `dispatch --to-role ... --out <packet.json>` 输出 `lsdk-expert-handoff/2` 客户端无关 packet（含 `dispatch_id`、`input_sha256`）；确认的 v2/v3 结构化规格还携带 `lsdk-wiring-view/1`，按 variant 列出来源哈希绑定的目标、硬件、连接端点和原文摘录。该视图只证明声明与来源匹配，`physical_verified=false`，不证明实际接线、电气兼容或运行时行为。旧 v1 packet 仅当角色合同和其他输入仍与当前完全匹配，且当前没有来源核对接线视图时兼容；否则重新派发。
  外部执行后记录阶段时带 `--dispatch-packet <packet.json> --session-id <opaque-token> --executor <opaque-id>`。packet 单次消费；输入/角色/接线来源变更会拒绝旧 packet，packet 文件漂移会使阶段 STALE。失败后重新派发产生新 packet；当前协议负责校验交接回传，尚不自动启动外部 Agent 或重试。
  reviewer 可用 `python -B .agents/tools/product/expert_dispatch.py --packet <packet.json>` 先验证 packet 并写 NOT RUN receipt；只有显式加 `--execute` 才启动本机 `codex exec`，固定 read-only sandbox/ephemeral/no-subagents。`--retries` 默认 0、最多 2；adapter exit 0 只表示回复已返回，不等同审查 PASS。查看 findings 后用 `record-review` 加 `--dispatch-packet`、receipt 中的 `session_id`、`--executor codex-reviewer` 手工记录结论。执行会把 reviewer packet 与仓库上下文发送给本机已配置的 Codex CLI/model。
  signed-off 交接可用 `python -B .agents/tools/product/expert_delivery.py --slug <slug> [--manual <repository-relative-doc>]` 生成 `out/expert/<slug>/delivery/manifest.json` 与 `README.md`；可重复传 `--manual`。它重验并列出 spec/manual/source/build/package/review/sim/device/checklist 证据哈希，固定为 local handoff，明确第三方许可未评估，不构成 release approval。后续用 `expert_delivery.py --check <manifest.json>` 复核当前 evidence/delivery ID，输入或 receipt 变化后必须重生成。
  `check-writes --slug <slug> --role <role> --path ...` 对照角色允许写入范围检查越界改动
  （product 只能写产品文档/本 run 状态，reviewer 只写审查报告，testing 只写证据/清单）；返回违规路径。
  `agent-prompt --slug <slug> --role product|firmware|reviewer|testing [--out <md>]` 渲染自包含的角色任务书
  （当前规格/构建/问题/允许路径/完成条件）；`dispatch` JSON 也携带 `lsdk-expert-role-contract/1`
  的角色目标、输入、交付物和边界，避免不同客户端各自补全专家职责；任意 subagent、普通 shell 或其它 AI 客户端都读同一份协议。
  新项目可用 `lsdk-product-spec/1` JSON 写 target、硬件需求、feature/可观察 acceptance、范围、安全与来源；
  多板/多屏产品可用 `lsdk-product-spec/3` 分别列出 variants 的目标、硬件与连线来源，acceptance 可绑定全部或指定 variant；
  `review-spec --slug <slug> --spec <file> --out out/expert/<slug>/reports/spec-review.json --json` 生成只读评审页。
  评审页 `status=BLOCKED` 表示板卡/硬件未知、来源失效或验收不可观察；命令退出 0 仅表示评审结果生成。
  只有 `READY_FOR_USER_CONFIRMATION` 后，用户看过评审内容再显式 `confirm-spec --review-sha256 <review_sha256> --confirm`；
  规格或其引用来源改变会使旧摘要不匹配。已有 Markdown 规格兼容旧确认流程，但不会获得结构化事实追踪。
  状态卡还要与专家状态对照：`python .agents/tools/product/check_claims.py <card.md> --expert <slug>`，
  三行 PASS 若对应阶段已 STALE/未验或未 `signed_off` 会被账本拒绝。
- **块目录与预检**：`python .agents/tools/catalog/catalog.py --brief`（只读派生索引，生成物
  `docs/generated/BLOCKS.json` 不手改）；从目录挑已有块组成产品后先跑
  `python .agents/tools/catalog/validate.py --blocks <id,id> --mode app|demo --json`，它复用
  `check_app_combo` 的静态约束，不改源码、不编译；未知块/板卡会给出问题而不是默认值。
