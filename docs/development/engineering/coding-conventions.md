# C 代码约定：每条规矩背后的硬件事实

> 适用：在 `examples/L_CT4IT02_1698W` 里写或改 C 代码（含 demo、driver、app）。

这份文档不重复"要写英文注释"这类条目式规定，而是回答**为什么**——
因为不知道原因的规矩，第一个赶工期的人就会绕过去。

## 1. 回调栈只有 512 B（不是"建议"）

**事实**：PWRKEY 回调跑在 `pwrKeyTask` 上，栈 **512 字节**
（`demo/src/demo_button/demo_button_pwrkey.c:31`，另一处 `:116` 再次写明）。

违反后的症状，按出现顺序：

1. 打一条日志 → 格式化缓冲加上栈开销 → **压栈溢出**，表现为随机重启或死机；
2. 在回调里做 LVGL 操作 → 跨任务访问，画面花屏；
3. 在回调里 `malloc` → 堆碎片 + 不可预测延迟，长按 REPEAT 时事件堆积。

**规矩**：回调只做「翻译 + 入队」，所有实际工作放到页面线程/定时器里。
`demo_progress_bar_ui.c:343` 的注释写的就是这条。

判断一个函数能不能放进回调，看三个问题：有栈上大数组吗（>128 B 要说明栈预算）？
有日志吗？有分配吗？任一为"是"，就得挪出去。

## 2. 日志最多 4 个动态参数

**事实**：`liot_trace` 单条日志最多 4 个动态参数（工程 `AGENTS.md` §3）。
历史上 8、9 参数"偶尔能过"，正是它危险的地方——**在别人的板子上过、在你的板子上崩**。

```c
/* 好：两个字段，两条日志 */
liot_trace("buf_len=%u\n", len);
liot_trace("first4=0x%x 0x%x 0x%x 0x%x\n", b0, b1, b2, b3);

/* 不好：8 个 %02X，偶尔能过 */
liot_trace("first8=%02X %02X %02X %02X %02X %02X %02X %02X\n", ...);
```

配套两条：`LIOT_PRINTF` 自带 `\r\n`（别重复写换行），直接调 `liot_trace` 时自己补 `\n`。

## 3. 不要依赖 64 位格式化输出

关键业务路径不用 `%lld` / `%llu` / `PRIu64` / `SCNu64`：时间戳、尺寸、索引、计数
**优先用 32 位变量**（工程 `AGENTS.md` §2）。这类问题不会在编译期报错，
只在特定值上打出半截数字——比崩溃更难查。

## 4. 字符串放在哪里：注释英文，日志与 UI 按产品需要

| 种类 | 语言 | 依据 |
| --- | --- | --- |
| C/H 注释、`Makefile` 注释 | **英文**（半角标点） | 工程 `AGENTS.md` §7 |
| `liot_trace` 运行日志 | 按产品需要 | 同上（约束只管注释） |
| UI 文案 | 按产品需要——但**本板没有中文字库** | 见下 |

UI 文案的现实：屏上字库只有 Montserrat，没有中文字形，写中文会显示**空白**
（`docs/product/board-contract.md`）。所以"加个中文界面"不是改文案，是 L3 的字库工程。

## 5. 纯逻辑与视图分开（core seam）

**事实**：一个能上宿主测试的模块长这样——

```text
demo_progress_bar_core.c   ← 纯逻辑：百分比、步长、钳位、不回绕；无 SDK 依赖
demo_progress_bar_core.h   ← 唯一对外接口
demo_progress_bar_ui.c     ← LVGL 视图 + 按键队列 + 定时器；调 core
```

好处是可验证：`host-test MODULE=progress_bar` → `8 Tests 0 Failures`，**不需要板子**。
这也是"先切一小片"那条流水线能落地的前提。

**规矩**：纯计算不要写在 `*_ui.c` 里；core 不得 `#include` LVGL 或 SDK 头。

## 6. 资源有唯一所有者与明确生命周期

本仓三个真实的所有权约定：

| 资源 | 所有者 | 事实依据 |
| --- | --- | --- |
| 屏 | **一份** `lvgl_init` | 两处定义并存是已知坑（内部踩坑纪实已归档） |
| PWRKEY | 注册回调的那个模块 | 注册即摘掉出厂关机（内部踩坑纪实已归档） |
| NVRAM arena | `demo_kv`（512 B），其他模块只能错开 offset | 见内部踩坑纪实（NVRAM 单次写入 ≤512 B） |

**规矩**：加一个新外设/新页面时，先回答"它和谁抢"。抢的东西要写进需求卡，
不要等编译期 `$(error)` 或运行期复位才被发现。

## 7. 模块边界与文件长度

- 公开接口最小化：能 `static` 就 `static`，头文件只放别人真的要用的东西；
- 避免循环依赖：A 需要 B 的回调时，用注册函数而不是互相 `#include`；
- 单文件实践上 ≤1500 行：不是为了好看，是为了让 agent 一次能读完全文
  （上下文预算见 [`development/vibe-coding-architecture.md`](../vibe-coding-architecture.md) §5）；
- 领域值与上限用命名常量（`DEMO_KV_ARENA_SIZE`、`DEMO_BUTTON_PWRKEY_LONGPRESS_MS`），
  不散落魔法数——魔法数无法被 `_Static_assert` 与门禁检查。

## 8. 编译期能挡住的，不要留到运行期

本仓已有的三道编译期拦截，值得照抄：

```c
_Static_assert((int)LIOT_PWRKEY_LONGPRESS == (int)DEMO_BUTTON_PWRKEY_EV_LONGPRESS, "event id mismatch");   /* demo_button_pwrkey.c:94 */
#if (DEMO_BUTTON_PWRKEY_LONGPRESS_MS < 1) || (DEMO_BUTTON_PWRKEY_LONGPRESS_MS > 32767)
#error "must stay within 1..32767 (stored in a signed 16-bit field)"                                 /* demo_button_pwrkey.c:84 */
#endif
```

再加一条构建期：`check_app_combo.py` 把 `$(error)` 组合约束在 0.1 秒内静态化。

## 9. 不覆盖

- 不覆盖上游/vendor 代码风格：不为了统一风格重写既有代码（根 `AGENTS.md` 工程规则）。
- 不覆盖 app 形态的菜单/返回栈设计（`app/src/` 有自己的一套）。
- 内存预算的精确数字（堆余量、栈水位）本轮**未实测**，需要时用 `liot_trace` 打出来再写。
