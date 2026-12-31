# demo_button_touchtest：五环触摸自检与校准网格

> 开关：`HWDEMO_BUTTON_TOUCHTEST_EN=y`，默认 `n`。
> 页面任务：`liot_button_touchtest`（16 KB 栈），代码位于
> `demo/src/demo_button/demo_button_touchtest.c`，纯几何/判定规则在
> `demo_button_touchtest_core.h`。
> 本页**不注册 PWRKEY 回调**，不接管长按关机；`HWDEMO_BUTTON_PWRKEY_EN` 可同时开。

## 1. 为什么是独立页面

`demo_button_pwrkey` 只做按键黑匣子，`demo_button_touchkey` 只画按键事件；触摸自检需要
LCD + BL6178 + LVGL 指针设备。把三者拆开，任何一项出问题都能单独关掉开关，不影响其余功能。

本页复用已有共享栈，不复制底层初始化：

| 能力 | 复用入口 |
| --- | --- |
| LCD / LVGL / 绘图缓冲 / 截图挂接 | `ui_panel_begin("[touchtest]")` |
| BL6178、坐标映射、LVGL 指针输入、滑动识别 | `ui_touch_begin("[touchtest]", cb)` |
| 台架注入与抓帧（仅 bench 开关） | `ui_control_at_service()` |

`ui_panel_begin()` 和 `ui_touch_begin()` 都是单实例，所以本页在 Makefile 里与其它屏幕/触摸
demo 编译期互斥：`HWDEMO_LCD_EN`、`HWDEMO_BUTTON_TOUCHKEY_EN`、
`HWDEMO_AUDIO_METER_EN`、`HWDEMO_LVGL_PHOTO_LFS_EN`、`HWDEMO_BATTERY_UI_LVGL_EN`、
`HWDEMO_SLEEP_EN`。同时打开会在 make 阶段报错，不会链接出“双主人”固件。

## 2. 屏上内容与操作

经典模式（开机默认）：

- 五个 45 px 圆环：中心 + 四个对角目标；最外面 1 px 圆是圆形屏裁剪参考线。
- 白色圆点跟手，位置按点大小夹在面板内。
- 顶部显示 `x=<x> y=<y> r=<dist>`：坐标是 `ui_touch` 旋转映射后的 UI 坐标，`r` 是到中心的
  整数距离（向下取整）。
- 底部显示 `p=<按压次数> hit=<命中数>/5 <状态>`；状态为 `idle/down/up/lost`。
- 按到某个圆环的半径内时，该环变绿并只计一次。

校准网格模式：

- 在经典模式下**向左滑**进入；向右滑退出回经典模式。触摸页不会关闭/重启，也不改 PWRKEY。
- 5×5 网格按 `inner_limit` 过滤后为 21 点，另加左右两个箭头中心点 `(68,217)` / `(292,217)`
  （360×360 面板；其他面板按 `width * 68 / 360`、`height * 217 / 360` 缩放），共 23 点。
- 一次只亮一个黄环和中心标记；每个目标需要按 3 次。每次松手判定：
  `error <= 8 px` 为 `centered`，`error <= 圆环半径` 为 `hit`，其余为 `miss`。
- 日志输出每次按压的 `dx/dy/error/verdict`，每目标三次后输出平均 `dx/dy`，全部完成后输出
  `grid done points=.. c=.. h=.. m=..`。

实现不新增图片、字体、NVRAM、AT 命令；使用共享绘图缓冲（360×40×2×2 B = 57,600 B 堆）
和已有 LVGL 内置字体。

## 3. 编译

统一经 `build.bat`（Windows）：

```powershell
# 默认 V02 示例，不需要写 HW_V02=1。
.\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A BUILD_MODE=demo HWDEMO_BUTTON_TOUCHTEST_EN=y

# 台架验证版：额外启用现有 AT+UI 注入和 AT+SCRSHOT 抓帧（只给台架用，默认 n）
.\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A BUILD_MODE=demo HWDEMO_BUTTON_TOUCHTEST_EN=y HWDEMO_ATCMD_UI_EN=y

# 与按键 demo 共存（触摸页不注册按键回调，可同时验证长按行为）
.\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A BUILD_MODE=demo HWDEMO_BUTTON_TOUCHTEST_EN=y HWDEMO_BUTTON_PWRKEY_EN=y DEMO_BUTTON_PWRKEY_LONGPRESS_POWEROFF=0

# 预期失败：同时打开另一个屏幕/触摸 demo
.\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A BUILD_MODE=demo HWDEMO_BUTTON_TOUCHTEST_EN=y HWDEMO_BUTTON_PWRKEY_EN=y HWDEMO_BUTTON_TOUCHKEY_EN=y
```

改 `HWDEMO_*_EN` 必须用 `all` 全编；`build` 增量不跟踪 `-D` 变化，会拿旧 `.o` 链接。
V01 板必须显式传 `LIOT_BOARD_EC718_L_CT4IT02_HW_V02=0`，并改用
`MODEM=NT26F9D0 MODEMPKG=F9D_A`。

## 4. 台架命令

仅 `HWDEMO_BUTTON_TOUCHTEST_EN=y HWDEMO_ATCMD_UI_EN=y` 镜像带这些命令；普通触摸测试镜像没有新增
AT 命令。

```text
AT+UI?                                  # 查看注入可用性
AT+UI=down,180,180                      # 按下中心
AT+UI=move,230,180                      # 拖动，圆点跟手
AT+SCRSHOT=2                            # 抓半屏 PNG（默认 scale=2）
AT+UI=up,230,180                        # 松手，圆点隐藏，状态变 up
AT+UI=slide,300,180,80,180              # 向左滑入校准网格
AT+UI=slide,80,180,300,180              # 向右滑回经典模式
```

`AT+UI=slide` 走 `ui_touch_inject()` 的同一队列和 `ui_swipe` 规则；与真实手指的差别只是坐标来源。
`AT+SCRSHOT` 需要页面线程持续调用 `ui_control_at_service()`，本页主循环已按 5 ms 周期调用。
因为本页主循环不使用 LVGL timer，抓帧请求置位后还要在 `ui_control_at_shot_armed()` 为真时调用
`lv_refr_now(NULL)` 强制走共享 flush；缺少这一步会看到 `[ui-at] shot failed written=0`。

> 2026-12-18 真机修复：`ui_touch.c` 的注入环 consumer 曾用自增 `tail` 而不取模，第 4 次
> `AT+UI=tap`（注入 8 个采样点、producer head 回绕）后页面任务会卡在 `while (tail != head)`，
> 日志停止、随后看门狗复位。现 consumer 也按 `% UI_TOUCH_INJ_RING` 回绕，L0 契约锁定。

日志前缀 `[touchtest]`，示例：

```text
[touchtest] page=360x360 ring=45 dot=20
[touchtest] corner=(75,75) grid=23
[touchtest] ready
[touchtest] page ready
[touchtest] down x=180 y=180
[touchtest] target=0 hit=1/5
[touchtest] up x=180 y=180
```

单条 `liot_trace` 动态参数不超过 4 个；没有逐点 MOVE 日志，只有按下/松手、命中、网格判定和汇总。

## 5. 测试与验证

宿主纯逻辑测试（12 条，Unity）：

```powershell
.\build.bat -C examples\L_CT4IT02_1698W\tests host-test MODULE=touchtest
```

覆盖：360/240/小面板几何、非法尺寸回退、目标坐标、圆点夹取、圆环边界命中（半径 22 含边界）、
中心距离、内限、网格 360/240 坐标与数量、centered/hit/miss 边界、极端坐标溢出保护、NULL 安全。

L0 契约：`l0_button_touchtest_demo`（`tests/autotest/l0/pages.py`），检查默认开关、Makefile 挂载
与互斥守卫、任务唯一创建、core 无 LVGL/平台符号、页面不重复初始化/不接管按键/台架 service
有开关保护、文档与宿主测试存在。

本地已验证（2026-12-17，V01 仅做编译，未烧录）：

| 项 | 结果 |
| --- | --- |
| `host-test MODULE=touchtest` | 12/12 PASS |
| `host-test MODULE=pwrkey` / `MODULE=touchkey` | 12/12 PASS / 7/7 PASS |
| `run_autotest.py --level static` | 129 pass，exit 0 |
| 新功能 + 台架构建（`HWDEMO_BUTTON_TOUCHTEST_EN=y HWDEMO_ATCMD_UI_EN=y`） | exit 0，`build_touchtest_demo.log`；页面 `.c` 无告警；页面对象 text=4,208 B / bss=394 B |
| 默认 demo 回归构建 | exit 0，`build_default_after_touchtest.log`；map/日志中无 `demo_button_touchtest` 或 `HWDEMO_BUTTON_TOUCHTEST_EN` |
| 互斥组合 | `TOUCHTEST=y` + `TOUCHKEY=y` 或 `UI_KIT=y` 均 make 阶段 exit 2 并报 `owns the panel and touch` |

真机/台架证据：**尚未执行（NOT RUN）**。落地后应按以下项目补记录：

| 项 | 判据 |
| --- | --- |
| 上电 | 日志出现 `page=360x360 ring=45 dot=20`、`corner=(75,75) grid=23`、`ready`、`page ready`；屏上五环+参考圆可见 |
| 手指按中心/四角目标 | 圆点跟手、坐标与距离变化；命中环变绿，`target=<idx> hit=..` 各一次 |
| 松手 | 圆点隐藏、状态 `up`；不残留按下态 |
| 左滑/右滑 | 左滑进入 `grid start points=23 repeats=3 tol=8 ring=22`；右滑回到经典模式；不触发关机 |
| 网格三点重复 | 每目标 3 次，日志 `grid idx=.. rep=..`、`dx/dy/err`、`avg`；完成后 `grid done` |
| 台架注入/抓帧 | `AT+UI=down/move/up` 与 `AT+SCRSHOT=2` 有 down/up 日志和完整 `SCRSHOT_V1 ... END` 帧 |
| 资源 | 记录启动 heap total/free/min；连续操作无下降/卡死/看门狗复位；任务栈高水位有余量 |
| 回归 | 默认 demo、`PWRKEY_EN=y`、`PWRKEY_EN=y TOUCHKEY_EN=y`、`UI_KIT_EN=y`、app 默认构建均成功且既有行为/日志不变 |

## 6. 触摸芯片版本检测（2026-12-20）

启动、自动升级完成并初始化触摸后，页面读取 `0xB6..0xB8` 的固件三元组并对照镜像内置
`bl_fw.h` 的 `bin_fwid_arr/bin_arg_id_arr/bin_pjid_arr`，输出：

```text
[touchtest] tp fw_main=1 fw_argu=4 prj_id=1
[touchtest] tp latest=yes expected=1.4/1
```

- `latest=yes` 仅在升级后回读的三元组和内置期望一致时打印；不一致打印 `latest=no`，
  读取失败打印 `tp chip_info=unavailable`。版本读取失败不影响触摸工作。
- 启动打印一次；第一次成功触摸时用缓存结果再补打一次（防止 USB 重枚举丢启动日志），
  之后不重复、不周期打印。
- 实现只读 helper：`components/driver/tp/bl6178/bl6178_info.h` +
  `bl6178_read_version()`/`bl6178_get_builtin_fw_info()`、`ui_touch_get_chip_info()`；
  未修改现有 `ui_touch` 触摸读取/滑动状态机、BL6178 旧 `get_ic_info`/`bl6178_init`、升级流程或
  `demo_lcd`。
- 2026-12-20 COM10 V01 真机：`ctp_bl_ts_init:Read chipID success:chipID = 23`；
  `fwID=1 argID=4 prjID=1`；`fw_checksum=0xaf68, fw_bin_checksum=0xaf68`；`NONE_UPDATE`；
  `[touchtest] tp fw_main=1 fw_argu=4 prj_id=1`；`[touchtest] tp latest=yes expected=1.4/1`。
