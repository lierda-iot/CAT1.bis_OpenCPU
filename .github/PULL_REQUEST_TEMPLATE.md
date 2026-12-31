# Pull Request

## 这次交付的是什么

<!-- 一句话：谁在什么场景下看到什么。链接需求卡（docs/product/intent/ 或 out/intent/）。 -->

- 需求卡：
- 验收单：

## 交付证据（五项分开写，不许合并）

| 项 | 结果 | 说明 |
| --- | --- | --- |
| Build | PASS / FAIL / NOT RUN | 用的哪档（`build` / `all`）、产物时间戳 |
| Host tests | PASS / FAIL / NOT RUN | `python .agents/tools/gates/check_all.py` 的门数与结论 |
| Device tests | PASS / FAIL / NOT RUN | 哪块板、烧的哪个包、看到什么 |
| Unverified | — | 没验的板级、仪器或人工检查，逐条列 |
| Blockers | — | 卡住的事项；没有写"无" |

## 自查

- [ ] 需求卡六问已答，"明确不做"已写
- [ ] 验收单四问已勾，证据路径存在
- [ ] UI 来源已申报（`新做` / `复用 demo:<名称>` + 改动三处）
- [ ] 没有提交密钥、设备凭证、客户数据或原始隐私日志
- [ ] `python .agents/tools/gates/check_all.py` 输出 `ALL_GATES_PASS`
