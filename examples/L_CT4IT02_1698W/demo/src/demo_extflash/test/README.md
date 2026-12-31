# demo_extflash 核心逻辑单元测试

## 作用

两种形态（raw 擦写 / LittleFS 文件）共享两段纯逻辑：

- 填充模式 `buffer[i] = seed + i*step`（raw 用 step 1，fs 用 step 3）；
- tick 耗时计算（`uint32_t` 回绕减法）。

这些逻辑被抽到 header-only 的 [`demo_extflash_core.h`](../demo_extflash_core.h)，
生产 `.c` 只调用内联实现，行为不变。测试在主机端直接验证，不需要 RTOS tick、
GPIO 或 Flash 硬件。

## 如何触发

单独运行：

```sh
make -C examples/L_CT4IT02_1698W/demo/src/demo_extflash/test test
```

通过总入口运行（模块名 `extflash`）：

```sh
make -C examples/L_CT4IT02_1698W/tests host-test MODULE=extflash
```

冒烟门（模块内单用例快捷校验）：

```sh
make -C examples/L_CT4IT02_1698W/tests host-test-smoke MODULE=extflash
```

> 注：Unity 当前 `-n` 参数可解析但不跳过执行；只看单个用例请配合
> `grep '<用例名>.*PASS'` 使用。

查看用例清单 / 清理产物：

```sh
make -C examples/L_CT4IT02_1698W/demo/src/demo_extflash/test list-tests
make -C examples/L_CT4IT02_1698W/demo/src/demo_extflash/test clean
```

## 用例与断言

### test_fill_pattern_sequence_and_wrap

同一个 helper 覆盖两种形态：step 1 是 raw 序列（seed `0x31` 时 `buf[0]=0x31`、
`buf[5]=0x36`、`buf[15]=0x40`；seed `0xFE` 验证 255→0 的 `uint8_t` 回绕）；step 3 是
fs 序列（seed `0x41` 时 `buf[2]=0x47`、`buf[5]=0x50`；seed `0xFE` 时 `buf[3]=0x07`）；
`NULL` 缓冲调用不崩溃、不写内存。

### test_tick_elapsed_forward_and_wraparound

普通正差（1000→900 为 100）、零耗时，以及 `0xFFFFFFF0 → 0x10`（回绕后 32）、
`0xFFFFFFFF → 0`（完整一圈 1）的回绕减法语义。
