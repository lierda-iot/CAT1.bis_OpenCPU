# boot_splash host tests

纯宿主 Unity 测试，只编译 `boot_splash_core.h`，不依赖 LCD、VPU 或 RTOS。

## 跑法

```powershell
.\build.bat -C examples\L_CT4IT02_1698W\tests host-test MODULE=splash
```

或直接：

```powershell
tools\msys64\usr\bin\make.exe -C examples/L_CT4IT02_1698W/demo/src/boot_splash/test test
```

## 覆盖

16 例：面板/整帧常量、320×240 居中、全幅、零/超界、奇数差取整、矩形边界、
字节数溢出、分带计数/行数/首行、GIF duration 钳位、pacing、needs_clear、
source_fits、背光 300ms/10 档、boot 播放 3.5 s 停止边界。

默认整帧的 259200 B 与 sha256 由 `logo_asset.py --check` 和 L2 产物用例锁定，
不在宿主测试里重复读 259200 B 文件。
