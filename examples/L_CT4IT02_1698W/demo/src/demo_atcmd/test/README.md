# demo_atcmd 核心逻辑单元测试

## 作用

`demo_atcmd` 只含一个纯逻辑点：`AT+DEMOAT=<index>` 的索引解析。它被抽到
header-only 的 [`demo_atcmd_core.h`](../demo_atcmd_core.h)，生产侧
[`demo_atcmd.c`](../demo_atcmd.c) 在 SET 分支调用；测试在主机端直接验证，
不需要 RTOS、AT 端口或任何硬件。

解析规则：只接受纯十进制、无符号、无前后空格、无尾随字符，且结果必须落在
`[0, count)`。逐位累加时一旦 `>= count` 立即拒绝，因此超长数字不会溢出。

## 如何触发

单独运行：

```sh
make -C examples/L_CT4IT02_1698W/demo/src/demo_atcmd/test test
```

通过总入口运行（模块名 `atcmd`）：

```sh
make -C examples/L_CT4IT02_1698W/tests host-test MODULE=atcmd
```

冒烟门：

```sh
make -C examples/L_CT4IT02_1698W/tests host-test-smoke MODULE=atcmd
```

查看用例清单 / 清理产物：

```sh
make -C examples/L_CT4IT02_1698W/demo/src/demo_atcmd/test list-tests
make -C examples/L_CT4IT02_1698W/demo/src/demo_atcmd/test clean
```

## 用例

| 用例 | 断言 |
| --- | --- |
| `test_parse_index_accepts_boundaries` | `0`、`2`（count=3）和带前导零的 `0002` 均接受 |
| `test_parse_index_rejects_empty_and_signs` | 空串、空格、`+1`、`-1` 均拒绝，且不改写输出参数 |
| `test_parse_index_rejects_trailing_garbage` | `1x`、`1 `、`1.0` 均拒绝 |
| `test_parse_index_rejects_out_of_range` | `3`、`10`（count=3）和 `count=0` 均拒绝 |
| `test_parse_index_rejects_overlong_digits` | 32 个 `9` 被拒绝且不回绕 |
