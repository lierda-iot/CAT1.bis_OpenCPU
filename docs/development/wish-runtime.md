# 许愿任务先形成可检查计划，再按证据交付

> 范围：宿主任务链已实现；自动化宿主测试与真机验证分开记录。
> 适用：维护许愿任务的开发者及 AI 助手；用户入口仍是六问需求卡。
> 什么时候读我：需要复跑任务、解释为何阻塞、核对一次交付或中断后恢复时。

## 1. 需求到计划

AI 把自然语言整理成已有的[六问需求卡](../product/PRODUCT_INTENT_CARD.md)，再明确选择有限配方。
`task_plan.py` 不猜测任意自然语言；公开树当前只保留开机图（logo）配方，已有页面与中文文案配方随对应内部示例一起退役。
板型来自已确认的信息；缺板型、缺字或配方外能力输出阻塞，不能默认套用示例模组。

例如需求卡已保存为 `out/intent.md`，规范化请求保存为 `out/request.json`：

```json
{
  "schema": "lsdk-task-request/1",
  "recipe": "logo",
  "parameters": {"mode": "gif", "asset": null},
  "board": {
    "confirmed": true,
    "project": "L_CT4IT02_1698W",
    "modem": "NT26F9D0",
    "modem_pkg": "F9D_A"
  }
}
```

示例仅适用于已确认的 V01。V02 使用 `NT26F8D0` 与 `F8D_A`；未知时先确认丝印。
实际操作来自配方及源码出处，不能给这块板凭空增加方向键。

```text
python .agents/tools/product/task_plan.py out/intent.md --request out/request.json --output out/task-plans/example.json
python .agents/tools/product/wish.py plan --plan out/task-plans/example.json --run-id example
python .agents/tools/product/wish.py run --plan out/task-plans/example.json --run-id example-host
python .agents/tools/product/wish.py status --run-id example-host
python .agents/tools/product/wish.py resume --run-id example-host
```

派生结果固定排序，记录卡片、配方、能力、配置、工具接口与环境摘要。相同输入产生相同计划。
计划中的命令是参数数组；`wish.py` 重新派生并核对固定入口，默认只执行无硬件预检。
源码、工具、卡片、目标或证据变化会使相关下游失效；不会复用先前的完整交付结论。

### 1.1 无设备时先看素材，不提前宣称交付

开机图配方增加显式 `preview` 子命令。它只调用已有素材转换器：GIF 经现有 Pillow
逐帧解码后保留原始动画字节；静态图沿用 100×60 → 3× → 360×360 RGB565 流程，
再输出可打开的 PNG。默认素材另核资产清单；不构建 C、不启动模拟器、不访问端口。
不安装新依赖；GIF 解码器缺失、素材损坏或超出有界解码预算时明确阻塞，不静默换图。

规范化请求例如（无需为素材预览填写未知板型）：

```json
{"schema":"lsdk-task-request/1","recipe":"logo","parameters":{"mode":"gif"}}
```

将请求保存为 `out/logo-request.json` 后：

```text
python .agents/tools/product/wish.py preview --card docs/product/examples/boot-logo-card.md --request out/logo-request.json --run-id logo-preview
python .agents/tools/product/wish.py status --run-id logo-preview
python .agents/tools/product/wish.py preview --run-id logo-preview
```

也可用 `preview --plan out/task-plans/example-logo.json --run-id logo-preview` 读取当前有效的
logo 计划。结果在 `out/wish-logo-preview/receipt.json` 的 `preview` 字段，状态卡给出本轮
文件路径、run/intent、已完成层级及缺口。`preview` 退出 0 只表示素材预览生成成功；
需求计划仍可能因板型未确认而阻塞，交付摘要保持 `complete=false`，对应 `status` 可退出 2。

预览 metadata 独立于 `records`，标记 `scope=asset-only`、`hardware_verified=false` 和
`simulator_verified=false`，不填充 Build/Host/Device 的 PASS，也不满足人工验收项。
它绑定当前 run/intent/input、来源、输出与转换器摘要；来源、输出或转换器变化后，
`status` 只报告 `stale` 并撤销可用路径，不重新生成图像。需要重新派生并生成时显式运行
同 run 的 `preview`，不隐式重复构建、恢复设备写入或授予安装权限。

`status` 使用已验证 planned checkpoint 固定的计划摘要，只核对来源/环境哈希，不重新派生
计划或调用静态素材转换器。旧 checkpoint 缺少该固定摘要时返回阻塞并撤销完成态，需显式
`resume`（宿主预检）或 `preview`（仅素材）重新验证；不能为了旧记录兼容而自动渲染。

此分支只支持 logo；其他配方返回明确阻塞。真实固件播放器、屏幕方向/亮度、声音、
动画时序及触摸交互均仍待构建和设备验证，不能由浏览器里的素材图推断通过。

## 2. 严格交付不能把必需检查跳过为成功

最小交付契约可先独立生成，不依赖配方器：

```text
python .agents/tools/product/delivery_contract.py --intent out/intent.md --out out/contract.json
```

默认每条 Q6 验收句需要人工观察。维护者可为可自动断言的验收项选择 `build`、`host`、`boot`、
`at` 或 `golden`，必须保留验收句映射、证据类型与适用理由。空集合、漏项、降为可选都会拒绝。
工具只验证映射完整，不能代替人判断自然语言里有无隐含要求。

设备操作继续交给现有 `vibe.py`；在已有设备安装授权的会话中，固定包并显式选择严格契约：

```text
python tools/flashtools/flash_cli/vibe.py out/bundle/payload/firmware.binpkg --delivery-contract out/contract.json --run-id example --spec tools/flashtools/flash_cli/specs/identity.json --out out/device-example
```

设备安装会写固件。执行前应已有相应授权，并确认包与板型；本次代码落地没有执行这一步。
严格模式不自动挑最新产物；可用 `--artifact-bundle` 固定通过对应关系检查的归档。
`--device-id` 接收 USB 序列号的 SHA256 标识（`usb-` 前缀），不把序列号或实际端口写进证据。
多个 AT 设备须明确选择；每个子工具使用同一已选端口。设备执行器使用跨进程互斥，异常退出会释放锁。

严格退出码为 `0` 全部必需项满足、`1` 断言失败或漏验、`2` 输入/环境/适用性/基础设施阻塞。
子工具原始退出码另存。缺 spec、损坏 spec、无截图、golden 零比较及所需操作没观察均不能完整 PASS。
`--no-flash` 可诊断当前设备，但不能据此证明设备对应所给包。普通诊断保留跳过行为，输出覆盖缺口。

## 3. PASS 引用本轮执行记录

结果记录 `lsdk-execution-record/1` 保存轮次、需求摘要、类型、检查名、执行参数、退出码、时间与证据摘要。
状态卡按 Build、Host、Device 分别引用；人工观察另标动作、时间、方法及本次固件，不冒充机器测试。
验收单中已勾选项引用对应的验收 ID。语法与完整规则见[输出质量契约](output-quality.md)。

```text
## 证据在哪
- Run: example
- Intent: <需求卡 SHA256>
- 执行：out/wish-example/receipt.json#host-result-id

## 四行体检
- Build: NOT RUN
- Host tests: PASS
- Device tests: NOT RUN
- Unverified: 固件构建、设备显示和交互待验
```

`check_claims.py` 只核对记录，不执行文档里的任意命令。无关文件、复跑命令、旧轮次记录或被修改的日志不能支撑机器 PASS。
本地回执是可审计材料，不是对恶意修改本机文件的签名证明。

人工观察输入使用 `lsdk-manual-observation/1`：填写 `run_id`、`acceptance_ids`、`status`、
`action`、`method`、带时区的 `observed_at`、`firmware_sha256`、`device_id` 和证据路径列表 `files`。
记录器只保留人明确提供的观察，不代替用户看屏；必须引用同轮已通过烧录后检查的设备回执：

```text
python .agents/tools/product/delivery_contract.py --contract out/contract.json --observation out/observation.json --device-receipt out/device-example/verdict.json --out out/observed.json
python .agents/tools/product/wish.py resume --run-id example --artifact-bundle out/bundle --device-id <设备摘要> --receipt out/device-example/verdict.json --receipt out/observed.json
```

## 4. 受控构建与资源预检

`artifact_bundle.py build` 受控执行既有构建入口，记录输入快照、实际工具链、有效配置及产物集合。
固件、ELF、MAP 与日志必须来自同一次构建关系；首次导入一组文件哈希不能证明它们配套。
Windows 仍用 `build.bat`，Linux 用 `make`；命令先经开关组合校验。
共享 `gccout` 要求空的目标目录与互斥，不自动删除另一会话的产物。

```text
python .agents/tools/build/artifact_bundle.py --help
python .agents/tools/build/artifact_bundle.py verify out/bundle
python .agents/tools/product/resource_audit.py out/resources.json --json
```

归档只有全部证明通过才允许严格复用；中断、混入旧 ELF、摘要漂移、未知 schema 或缺转换证明会阻塞。
ELF/MAP 标为本地调试载荷，可能含编译器写入的路径；归档元数据与对外文本使用相对路径和 `COMx`。
已对既有本地产物执行只读 vendor 提取与 objcopy 重放，并验证错 ELF、截断包会被拒绝。
本次没有运行完整真实受控构建；旧产物内容吻合不等于本次构建认证，也不证明设备对应关系。

资源请求 `lsdk-resource-request/1` 选择既有素材登记，引用文件使用 `{path, sha256}`；
字体复用已有生成器与公共全字库；子集由页面持有，检查字形、回落链与页面控件绑定。动态内容声明有限字符集；未知范围保持未验。
圆屏矩形检查只证明声明的几何范围，真实排版与可见性仍需本轮设备证据。
MAP 的静态占用与 runtime 峰值、最大连续空闲块分别报告，缺测量值不会填零。
资源审计退出码 `0/1/2/3` 分别表示通过、断言失败、输入错误、证据不全。

## 5. 恢复与页面退出

`out/wish-<轮次>/state.json` 保存原子检查点，`receipt.json` 列出已完成和待验项。
`wish.py` 复用受控归档和严格设备回执；自身不再复制构建、烧录与验包逻辑。
同一次任务导入结果必须匹配轮次、需求、固件和设备。中断设备写入只能先只读确认，不自动重烧。
重试最多两次，只适用于有依据的临时性失败或条件变化；测试断言失败不盲目重试。

页面沿用现有 `ui_page` / `ui_nav`；同步页面保持立即退出，异步页面登记生命周期侧表。
UI owner 等待 generation 匹配的停止确认，确认前保留旧页面所有权；超时进入失败态，不能强制回收后继续。
接入方式与队列重投边界见[页面生命周期](../../examples/L_CT4IT02_1698W/ui/docs/page_lifecycle.md)。

## 6. 验证范围

实现检查登记在 `.agents/tools/gates/check_all.py` 的 `GATES`，不能由历史 PASS 替代本轮运行。
六个真实黄金会话仍记在[结果台账](golden-results.md)；未运行保持 `NOT RUN`。
T1–T6 的确定性计划、耗时与缺口记录在内部实施记录；模拟 helper 只验证判定逻辑。
没有本轮真机记录时，500 次页面切换、两小时稳定性和端到端提效目标均为 **NOT RUN**。

需要采集计划耗时基线时，使用固定卡片和请求，保留全部样本：

```text
python .agents/tools/product/benchmark_plan.py --card out/intent.md --request out/request.json --samples 100 --out out/plan-benchmarks/example.json
```

冷组计时包含新 CLI 进程启动和完整 JSON 读取；热组是持久 worker 往返，明确排除启动时间。
两组分开报告，样本不足、执行失败或输入变化不能写成性能目标通过；设备和端到端耗时另测。
