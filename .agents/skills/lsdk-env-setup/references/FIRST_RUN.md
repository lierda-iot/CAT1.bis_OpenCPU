# 首编四前置：短路径 / gcc / FlashToolCLI / 端口

> 新机器从 `git clone` 到第一次成功编译/烧录，只有这四件事会"伪装成别的问题"。
> 命令在仓库根执行；`check_env.py` 会先报出这四件事的当前状态。

## 1. 仓库路径要短

- **事实（2026-11-19 实测）**：85 字符的检出路径下，gcc 的依赖文件（`.d`）路径
  畸形，编译必失败；同一份代码换到盘符根下的短目录即通过。
- 做法：检出放短目录（如盘符根下 `lsdk`），不要放在多层嵌套的项目目录里。
- `check_env.py` 的 `checkout path length` 是 **WARN**：超过 70 字符就提示，
  不等于"一定失败"，但值得先换路径再排别的问题。

## 2. ARM GCC 工具链是懒解压

- 仓库只带 `tools/toolchain/gcc-arm-none-eabi-windows.7z`；`_checkGcc_` 在
  `build.bat` 的 `all` 目标（`check` 阶段）才解压到 `tools/toolchain/gcc/`。
- 判据：`tools/toolchain/gcc/bin/arm-none-eabi-gcc.exe` 存在。
- 编译仍报 `arm-none-eabi-gcc: not found` 时手动解压（一条命令）：

  ```powershell
  tools\7z\7z.exe x -y tools\toolchain\gcc-arm-none-eabi-windows.7z -o tools\toolchain
  ```

- 不要因为目录空就重解压整套 `tools/msys64` 或判定"本机不能编译"。

## 3. FlashToolCLI 首次使用会自动解压 `.7z`

- 仓库发布的是 `FlashToolCLI_V4.1.23_260807.7z`。`download.py` 的
  `check_and_extract` 会优先用仓库自带的 `tools/7z/7z.exe` 自动解压 `.7z`，
  旧环境只有 `.zip` 时仍兼容。
- 如需手动解压到 `tools/flashtools/`，解压后必须是
  `FlashToolCLI_V*/FlashToolCLI.exe`：

  ```powershell
  tools\7z\7z.exe x -y tools\flashtools\FlashToolCLI_V4.1.23_260807.7z -o tools\flashtools
  ```

- 有多个 `FlashToolCLI_V*` 目录时 flash.py 会报歧义：只留一个，或显式
  `--tool-dir`。

## 4. AT 口 VID/PID 随批次变

- 黄金样本（2026-10-15/16）：AT `3505:0003`、QD `17D1:0001`。
- 2026-11-19 实测新批次 AT 口枚举为 **`3505:0000`**；flash.py 自动探测按
  VID/PID 双条件校验，会以"不是 Lierda AT 口"拒绝。
- 处理：加 `--no-vidpid` 跳过 VID/PID 校验；端口仍按描述字符串识别
  （`Lierda At Port`），不要写死 COM 号。

## 现象 → 处置速查

| 现象 | 真因 | 处置 |
| --- | --- | --- |
| gcc 报依赖文件/`.d` 路径畸形 | 检出路径过长 | 换短路径重新检出/重编 |
| `arm-none-eabi-gcc: not found` | gcc 未解压（懒解压未触发） | 跑一次 `build.bat` 的 `all`，或按 §2 手动解压 |
| `FlashToolCLI.exe not found` | 自动解压失败或解压目录被清理 | 重新运行 download.py/flash.py；仍失败按 §3 手动解压 |
| 自动探测拒绝 AT/QD 口 | 新批次 VID/PID（AT `3505:0000`） | 加 `--no-vidpid`；仍失败用 `list_ports.py` 看描述 |
| 烧录后行为异常 / `ATI` 是另一底包 | MODEM/MODEMPKG 与板卡 V01/V02 不匹配 | V01=`NT26F9D0`/`F9D_A`，V02=`NT26F8D0`/`F8D_A`，按版本重编重烧 |
