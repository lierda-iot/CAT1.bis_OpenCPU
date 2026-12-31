# location 用例功能与使用说明

- 模块目录：`examples/L_CT4IT02_1698W/app/src/app_location/test`
- 被测 seam：`location_core_utils.{c,h}`（坐标文本）与 `location_ui_layout.h`（页面几何）
- 用例总数：5
- 运行全部：`make -C examples/L_CT4IT02_1698W/tests host-test MODULE=location`
- 单模块：`make -C examples/L_CT4IT02_1698W/app/src/app_location/test test`
- 单用例二进制：`app/src/app_location/test/out/location_core_utils_test`

说明：坐标格式化测试只做字符串算术；布局测试把页面使用的纯数值常量交给
`ui_disc_within()`（与圆屏显示裁剪同一份实现）检查，不依赖 LVGL 显示或面板。

> 注：Unity 当前 `-n` 参数可解析但不跳过执行，下列「单独运行」命令会跑完整个
> 二进制并打印所有用例结果；若要只看目标用例，请配合 `grep '<用例名>.*PASS'` 使用。

## 1. test_coordinate_positive_negative_direction

- 被测函数：`location_format_coordinate`
- 功能：e7 定点坐标格式化为 `度.7位小数 方向`，负值切换 N/S 或 E/W 方向字符并取绝对值。
- 输入与期望：
  - `302741500` + N/S → `30.2741500 N`
  - `-302741500` + N/S → `30.2741500 S`
  - `1201551000` + E/W → `120.1551000 E`
  - `-1201551000` + E/W → `120.1551000 W`
- 单独运行：`app/src/app_location/test/out/location_core_utils_test.exe -n test_coordinate_positive_negative_direction`

## 2. test_compact_format_no_space_negative

- 被测函数：`location_format_coordinate_compact`
- 功能：紧凑格式（无方向字符、无空格），负号自带在数值前。
- 输入与期望：`1201551000` → `120.1551000`；`-1201551000` → `-120.1551000`；`0` → `0.0000000`。
- 单独运行：`app/src/app_location/test/out/location_core_utils_test.exe -n test_compact_format_no_space_negative`

## 3. test_boundary_and_truncation

- 被测函数：`location_format_coordinate`
- 功能：极端负值（`INT32_MIN`）不产生溢出，且输出经取绝对值截断到 7 位小数。
- 输入与期望：`INT32_MIN` + N/S → `214.7483648 S`；`-9999999` + N/S → `0.9999999 S`。
- 单独运行：`app/src/app_location/test/out/location_core_utils_test.exe -n test_boundary_and_truncation`

## 4. test_ui_layout_inside_round_panel

- 被测常量：`location_ui_layout.h`
- 功能：标题、卡片、按钮、地名结果、状态行和两行坐标的矩形四角都在圆屏可见圆内。
- 单独运行：`app/src/app_location/test/out/location_core_utils_test.exe -n test_ui_layout_inside_round_panel`

## 5. test_ui_layout_spacing_and_touch_target

- 被测常量：`location_ui_layout.h`
- 功能：固定卡片内的间距、卡片与主按钮的 14 px 间距、至少 44 px 触控目标不回归。
- 单独运行：`app/src/app_location/test/out/location_core_utils_test.exe -n test_ui_layout_spacing_and_touch_target`
