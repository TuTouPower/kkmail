# Task review t0259（reviewer_focus: 测试）

- task：`t0259_search_result_tools`
- spec：`docs/tasks/t0259_search_result_tools/task.md`
- diff_anchor：`18d61c4c3bbd68ccee5d8f1304ff5aa3583991e5`
- target：`git diff 18d61c4c3bbd68ccee5d8f1304ff5aa3583991e5`
- round：1
- reviewed_at：2026-12-30T12:54:59+08:00

reviewed_scope: b2ea297b74c13454

## Findings

无。

## 结论

- 改测方向复核：无。既有混合缓存用例保留非邮件缓存、渲染及无告警断言，`src/frontend/src/components/MessageReader.test.tsx:196` 仅补齐详情 HTTP 响应，排除无关 404。
- 危险模式扫描：未删改断言、跳过测试、压制错误或放宽超时。按钮存在性另有四动作请求断言，浏览器文本输入与点击分开执行。测试替身限于网络、时钟及浏览器观察器。
- 黑盒：核对 `.scratch/e2e_t0259/retry_stack.log`，独立数据库、FastAPI、Worker 和 Chromium 启动，含 `tests/e2e/full_stack.spec.ts:735` 在内共 12 项通过。静态审查未重跑。
- 本轮新发现：0 条。
- 未进表的提示：浏览器用例未直接量测跨页返回滚动距离、有效收藏跨范围恢复及选中数。列表用例以两页验证选择快照，未模拟新信插入。跨账号四动作核对请求目标，未同时观察刷新后的详情与目录。迟到回执回归覆盖单信意图，未直接模拟批量操作途中改选。
- 总体判断：八条验收均有真实行为测试或实景证据，未发现阻断项。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/frontend/src/components/search_tools.test.tsx:8` 核对字面高亮且无图片节点，`test_exact_sender_and_literal_match_context` 核对收件人及空命中。
- AC-0002：TICK-VALID，re_verified。`tests/mail_core/test_search_recipients.py:127` 排除同名后缀地址，`tests/e2e/full_stack.spec.ts:751` 点击快筛再返回原词，`src/frontend/src/components/MessageReader.test.tsx:550` 验证复制。
- AC-0003：TICK-VALID，re_verified。`src/frontend/src/components/search_tools.test.tsx:13` 验证敏感词过滤，随后通过计时、删除、清空及重挂载验证停用。
- AC-0004：TICK-VALID，re_verified。`tests/e2e/full_stack.spec.ts:745` 命名并重新调用收藏，`missing account cannot expand a saved search` 验证失效提示、范围不变与删除，`src/frontend/src/components/MessageList.test.tsx:250` 验证跨页顺序。
- AC-0005：TICK-VALID，re_verified。`src/frontend/src/components/MessageList.test.tsx:1313` 核对四个入口及取消后无写请求，`tests/e2e/full_stack.spec.ts:755` 核对工具栏开关。
- AC-0006：TICK-VALID，re_verified。`freezes selected rows across pagination and allows cancelling without mutation` 等待第二页加载后断言仅保留第一页 ID。
- AC-0007：TICK-VALID，re_verified。`src/frontend/src/components/MessageList.test.tsx:1352` 四组请求核对目标、状态及未选行排除，`src/frontend/src/api/mailCore.mutations.test.ts:117` 及相邻用例验证目录和未知值。
- AC-0008：TICK-VALID，re_verified。`keeps only failed targets selected for retry across accounts` 核对 409 后失败主题和剩余选择，`src/frontend/src/api/mailCore.mutations.test.ts:593` 复核旧失败不覆盖较新标星意图。

coverage = 8 / 8

verdict: PASS

## Round 2 (2026-12-30T13:03:12+08:00)

reviewed_scope: fa6831e055843a3d

### Findings

无。

### 结论

- 前轮 finding 复核：测试审阅首轮零发现。新增回归覆盖字段名与正文同词、历史记录写入前关闭、新信挤出已选行。
- 改测方向复核：无。新增用例核对文本位置、浏览器存储及实际请求路径。既有混合缓存用例仅补充 HTTP 响应。未发现削弱断言、跳过交互、扩大超时或替换被测逻辑。
- 黑盒：核对 `.scratch/e2e_t0259/round_two.log`，独立数据库、FastAPI、Worker 与 Chromium 运行记录完整，含 `tests/e2e/full_stack.spec.ts:735` 在内共 12 项通过。本轮仅静态审查。
- 本轮新发现：0 条。
- 未进表的提示：未直接量测跨页返回滚动距离、有效收藏跨范围恢复、选中数，以及批量更新期间改选和单项重试后的最终界面。跨账号用例核对操作目标，刷新一致性另有单信缓存回归。
- 总体判断：八项均有行为证据，未发现阻断项。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/frontend/src/components/search_tools.test.tsx:8` 与第 56 行核对标签安全和中文摘录位置，`test_exact_sender_and_literal_match_context` 核对无命中返回空映射。
- AC-0002：TICK-VALID，re_verified。`tests/mail_core/test_search_recipients.py:127` 区分同名地址，`tests/e2e/full_stack.spec.ts:751` 验证返回原词，`src/frontend/src/components/MessageReader.test.tsx:550` 验证复制。
- AC-0003：TICK-VALID，re_verified。`src/frontend/src/components/search_tools.test.tsx:13` 起验证敏感词、单删、清空和停用，`a pending timer respects another tab disabling history` 验证延迟写入遵守最新开关。
- AC-0004：TICK-VALID，re_verified。`tests/e2e/full_stack.spec.ts:745` 命名并恢复收藏，`missing account cannot expand a saved search` 验证失效提示、范围保留及删除，`src/frontend/src/components/MessageList.test.tsx:250` 核对翻页顺序。
- AC-0005：TICK-VALID，re_verified。`src/frontend/src/components/MessageList.test.tsx:1313` 核对四个操作与取消后零写入，`tests/e2e/full_stack.spec.ts:755` 验证工具栏显隐。
- AC-0006：TICK-VALID，re_verified。`retains the original last selected row after a new arrival replaces it` 在新信替换末行后仍只向原两封发出标星请求，另有翻页选择快照回归。
- AC-0007：TICK-VALID，re_verified。`src/frontend/src/components/MessageList.test.tsx:1352` 核对四动作请求状态和跨账号目标，`src/frontend/src/api/mailCore.mutations.test.ts:117` 及相邻测试验证目录和未知统计。
- AC-0008：TICK-VALID，re_verified。`keeps only failed targets selected for retry across accounts` 验证部分失败提示及剩余选择，`src/frontend/src/api/mailCore.mutations.test.ts:593` 验证迟到失败保留新标星意图。

coverage = 8 / 8

verdict: PASS

## Round 3 (2026-12-30T13:06:29+08:00)

reviewed_scope: 44f09d2f2d74b7d3

### Findings

无。

### 结论

- 前轮 finding 复核：前两轮测试审阅均无 finding。本轮新增连续删除记录回归。先删除当前词再删除另一词，推进时钟 1300 ms，超过自动记录延迟 1200 ms，断言当前词未重新出现。旧逻辑会在第二次删除后重新计时，该用例能区分修复前后行为。
- 改测方向复核：无。未删改既有预期、跳过交互、压制错误或放宽超时。时钟替身触发组件自身计时逻辑，未替换删除操作。
- 黑盒：核对 `.scratch/e2e_t0259/round_three.log`，独立数据库、FastAPI、Worker 与 Chromium 真实进程记录完整，含 `tests/e2e/full_stack.spec.ts:735` 在内共 12 项通过。连续删除由组件测试验证，本轮静态审查未重跑。
- 本轮新发现：0 条。
- 未进表的提示：跨页滚动位置、有效收藏跨范围恢复、选中数、批量刷新后详情与统计一致性、批量处理中改选及单项重试完成状态仍可补充直接交互断言。
- 总体判断：八项均有行为证据，未发现阻断项。
- 系统性 follow-up：无新增。既有性能与整理事项见 t0271。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/frontend/src/components/search_tools.test.tsx:8` 与第 56 行验证标记安全和中文摘录位置，`test_exact_sender_and_literal_match_context` 验证收件人字段与无命中。
- AC-0002：TICK-VALID，re_verified。`tests/mail_core/test_search_recipients.py:127` 核对同名异址，`tests/e2e/full_stack.spec.ts:751` 验证快筛返回原词，`src/frontend/src/components/MessageReader.test.tsx:550` 验证复制。
- AC-0003：TICK-VALID，re_verified。`src/frontend/src/components/search_tools.test.tsx:13` 起验证敏感词、单删、清空及停用，第 73 行连续删除后等待计时结束检查当前词未回填。
- AC-0004：TICK-VALID，re_verified。`tests/e2e/full_stack.spec.ts:745` 命名并恢复收藏，`missing account cannot expand a saved search` 核对失效提示、范围不变和删除，`src/frontend/src/components/MessageList.test.tsx:250` 验证翻页顺序。
- AC-0005：TICK-VALID，re_verified。`src/frontend/src/components/MessageList.test.tsx:1313` 核对四动作入口和取消后零写入，`tests/e2e/full_stack.spec.ts:755` 验证多选工具栏显隐。
- AC-0006：TICK-VALID，re_verified。`retains the original last selected row after a new arrival replaces it` 核对新信替换末行后只操作原两封，另有分页快照回归。
- AC-0007：TICK-VALID，re_verified。`src/frontend/src/components/MessageList.test.tsx:1352` 核对四动作请求及跨账号范围，`src/frontend/src/api/mailCore.mutations.test.ts:117` 和相邻用例验证相关目录、未知计数。
- AC-0008：TICK-VALID，re_verified。`keeps only failed targets selected for retry across accounts` 验证部分失败后仅选中失败项并展示主题，`src/frontend/src/api/mailCore.mutations.test.ts:593` 核对迟到失败保留新标星意图。

coverage = 8 / 8

verdict: PASS
