# L_CT4IT02_1698W FOTA2 差分升级示例说明

更新时间：2026-11-17

## 1. 示例文件

- 源文件：`examples/L_CT4IT02_1698W/demo/src/demo_fota/demo_fota.c`
- 核心逻辑：`examples/L_CT4IT02_1698W/demo/src/demo_fota/demo_fota_core.h`
- 入口函数：`liot_fota_demo_thread(void *argv)`
- 升级源配置：`/fota.cfg`（可选，一行 URL）
- 升级记录：`/fota.run`（demo 自动读写，勿手改）

## 2. 示例用途

- 内部文件系统里的 `.par` 差分升级（`FILE:` 通道）
- HTTP 通道升级（外网下载，设备上不放包）
- 用"版本串是否变化"判定升级成败
- 升级成功后自愈：清掉旧包与 `/fota.cfg`，不再每次开机重试
- 异常输入拦截：包缺失、空间不足、命名冲突、截断包、损坏包、基线不匹配

升级为两段式：应用侧校验通过 → 自动复位 → bootloader 打补丁 → 再次复位进新版本。

## 3. 当前固定配置

- 通道：`/fota.cfg` 里的一行 URL 优先，否则用默认 `FILE:/fota.par`
- 协议：`FILE:`、`http://`、`ftp://`（`https://` 会被拒绝）
- 等待：开机 3 s；`FILE:` 再等 2 s；网络再等 20 s
- 卡死判定：按"无进展"计时，`FILE:` 30 s、网络 120 s，进度一动就续期
- 空间裁决：余量 ≥ 包体积 + 32 KiB 判 `ok`，< + 8 KiB 直接拒绝
- 升级后自动复位：`enable = 1`

## 4. 编译

```powershell
.\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A BUILD_MODE=demo HWDEMO_FOTA_EN=y
```

- 开关 `HWDEMO_FOTA_EN=y`（`config` 默认 `n`）；漏掉不报错，但固件只有约 22 KB
- 生效判据：`FLASH` 约 172 KB + 存在 `liot_fota_demo_thread` 符号
- 出包：`config` 里 `APP_VERSION` 改一次版本编一次，得到两份 `.bin`，
  `FotaToolkit.exe -d <cfg> APP <out.par> A.bin B.bin`

## 5. 运行方式

上电自动执行，无需 AT 命令触发。两种投包方式：

**`FILE:` 通道**——包必须在设备文件系统里：

```text
lfsutil -i fs.bin -w -f /fota.par -F <本地 .par>          # 注入镜像
FlashToolCLI flasherase 0x719000 0xBE000 --erasetype 0 --stor_type ap_flash
FlashToolCLI burnbatch --imglist flexfile0                 # 写回
```

**HTTP 通道**——FS 根目录放 `/fota.cfg`，一行直链：

```text
http://<host>/<uid>/par_a5b5.par
```

## 6. 预期结果

### 6.1 成功日志（`FILE:` 通道）

```
fota url: FILE:/fota.par
pkg size=397                          ← 真实字节数
space: ok                             ← 空间裁决
fota progress=0 … 99                  ← 有进度（网络通道没有）
fota: verified, rebooting...          ← 唯一成功信号
（复位打补丁后重启）
current version: …appV02
fota: last attempt applied, retry #1
fota: version …appV01 -> …appV02
fota: stale pkg removed: /fota.par    ← 自动清包
fota: cfg cleared: /fota.cfg
fota: nothing to do, already applied  ← 约 5 秒收工
```

### 6.2 成功日志（HTTP 通道）

网络通道没有进度回调，`fota ret=0` 也可能被复位窗口吞掉，只看复位后的版本：

```
fota url: http://…/par_a5b5.par
wait net 20000 ms
fs free=761856
（下载 + 升级 + 自动复位，全程无 progress）
current version: …appV02              ← 成功判据
fota: last attempt applied, retry #1
fota: cfg cleared: /fota.cfg          ← 远端包删不掉，只清 cfg
fota: nothing to do, already applied
```

### 6.3 失败与拦截日志

```
pkg not found: /fota.par                  ← 包不在文件系统
pkg name conflict                         ← 包名撞上 FotaDelta.par
space: no-space                           ← 余量不足
fota: stalled at pct=99 for 30000 ms      ← FILE：包不可用
fota: stalled at pct=0 for 120000 ms      ← 网络：无任何回调
net channel: no progress callback at all
check url reachable, or remove /fota.cfg
```

### 6.4 判定成功的三条

1. `AT+CGMR` 版本串变成新版（`…appV02`）
2. `ATI` 底包身份未变（`Lierda, F9D_A F9D_A_V0101`）
3. 再复位一次仍是新版

耗时：几百字节的差分包约 9–10 s（含复位与打补丁）。

## 7. 验证状态

| 项 | 结果（2026-11-17 真机） |
| --- | --- |
| `FILE:` 通道升级（A→B、B→A 双向） | 通过，397 B / 398 B 包，各 9–10 s |
| HTTP 通道升级（外网真下载） | 通过 |
| 升级成功后自愈 | 通过，约 5 s |
| 异常输入拦截（14 个用例） | 通过 |
| 底包身份与文件系统保留 | 通过 |
| 纯逻辑宿主单测 | 16/16 通过 |

## 8. 使用限制

- 只支持 `FILE:` / `http://` / `ftp://`，`https://` 会被拒绝；`ftp://` 尚未实测
- 包必须匹配设备**当前**固件：改一行代码哈希就变，差分包必须同批重出
- 包名不能是 `FotaDelta.par`（库内部落盘名，会边读边写毁掉自己）
- 网络通道"下载失败"与"包不匹配"在应用侧无法区分，都表现为版本不变
