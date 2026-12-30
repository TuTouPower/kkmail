# Task review t0259（reviewer_focus: 代码）

- task：`t0259_search_result_tools`
- spec：`docs/tasks/t0259_search_result_tools/task.md`
- diff_anchor：`18d61c4c3bbd68ccee5d8f1304ff5aa3583991e5`
- target：`git diff 18d61c4c3bbd68ccee5d8f1304ff5aa3583991e5`
- round：1
- reviewed_at：2026-12-30T12:55:43+08:00

reviewed_scope: b2ea297b74c13454

## Findings

### t0259_code_f0001 - 高亮落在字段标签

- 严重度：important
- 锚点：AC-0001
- 位置：`src/mail_core/mail/application/search.py:178`、`src/frontend/src/components/search_tools.tsx:10`
- 问题：搜索“正文”，仅正文含“请见正文附件”。返回“正文 · 请见正文附件”后只标记标签中第一个“正文”，邮件内实际匹配文字未高亮。
- 建议：分离标签与摘录，仅对摘录定位高亮。

### t0259_code_f0002 - 快筛返回遗漏原筛选

- 严重度：important
- 锚点：AC-0002
- 位置：`src/frontend/src/components/MessageReader.tsx:337`、`src/frontend/src/components/MessageList.tsx:556`、`src/frontend/src/components/MessageList.tsx:583`
- 问题：普通搜索选“全部”并滚至第二页，进入同发件人后切至“已标记”，再返回。仅恢复关键词和像素值，仍按“已标记”查询，原列表和滚动位置无法恢复。
- 建议：记录并同时恢复原筛选和排序，原列表高度可用后定位。

### t0259_code_f0003 - 旧标签页重新启用已关闭的历史

- 严重度：important
- 锚点：AC-0003
- 位置：`src/frontend/src/components/search_tools.tsx:38`、`src/frontend/src/components/search_tools.tsx:44`、`src/frontend/src/components/search_tools.tsx:49`
- 问题：同时打开两个标签页，A 清空并停用历史，B 搜索普通关键词并停留超过 1.2 秒。B 仍按挂载时状态记录，整份覆盖浏览器存储，恢复已删历史和开启状态。收藏也会被旧快照覆盖。
- 建议：同步同源存储变更，写入前重新核对最新开关，按操作合并变更，停用或清空时取消待记录任务。

### t0259_code_f0004 - 已变为目录容器的收藏仍可执行

- 严重度：important
- 锚点：AC-0004
- 位置：`src/frontend/src/components/search_tools.tsx:34`、`src/mail_core/mail/application/queries.py:282`、`src/frontend/src/components/sidebar/AccountFolders.tsx:167`
- 问题：收藏后原目录变为不可选择的容器，统计仍返回同一 ID 和 selectable=false。侧栏禁用该目录，收藏只查 ID，仍会切换并执行查询，无失效提示。
- 建议：恢复前同时校验目录归属、ID 与可选择状态。

### t0259_code_f0005 - 刷新挤出已选行后操作静默漏项

- 严重度：important
- 锚点：AC-0005、AC-0006、AC-0007
- 位置：`src/frontend/src/components/MessageList.tsx:460`、`src/frontend/src/components/MessageList.tsx:483`、`src/frontend/src/components/MessageList.tsx:564`
- 问题：300 封只加载 50 封并全选。新信到达后刷新首页，原第 50 封被挤出。界面仍显示已选 50，操作只取当前可见集合交集，实际处理 49 封，成功后清空选择。只选原末行时按钮直接无响应。
- 建议：保留选中时邮件快照，按选中 ID 执行，无法处理的 ID 明确标为失败并支持重试。

### t0259_code_f0006 - 后续批次覆盖更新的单封操作

- 严重度：important
- 锚点：AC-0008
- 位置：`src/frontend/src/components/MessageList.tsx:468`、`src/frontend/src/components/MessageList.tsx:355`、`src/frontend/src/api/queries.ts:659`
- 问题：选 9 封已标星邮件批量标星，前 8 封请求延迟时，右键第 9 封取消标星并成功。旧批次此后才为第 9 封分配更新序号并重新标星。选中数组检查发生在写入之后，无法防止覆盖。
- 建议：点击时为全体目标登记顺序，限制并发时保留该顺序，派发前跳过已被新操作替代的任务。

### t0259_code_f0007 - 改选后部分失败信息丢失

- 严重度：important
- 锚点：AC-0008
- 位置：`src/frontend/src/components/MessageList.tsx:482`、`src/frontend/src/components/MessageList.tsx:606`、`src/frontend/src/components/MessageList.tsx:659`
- 问题：A、B 批量操作中勾选 C，A 成功、B 失败。选中数组变更导致直接返回，失败提示与明细均不显示。若两项均失败后点击其中一项，另一项随选择变化从失败区消失。
- 建议：将失败明细与当前勾选分离。同范围独立保留失败结果及单项重试，切换范围清理旧反馈，禁止迟到结果覆盖新选择。

### t0259_code_f0008 - 大函数继续增加分支

- 严重度：minor
- 锚点：圈复杂度 ≥15 且分支增加
- 位置：`src/frontend/src/components/MessageList.tsx:41`、`src/frontend/src/components/MessageReader.tsx:334`、`src/frontend/src/api/queries.ts:640`、`src/mail_core/api/mail.py:627`
- 问题：按条件、短路和三元手算，MessageList、MessageReader、setReadOptimistic、api_search 均已达到 15 个独立执行路径，本轮增加快筛、显示或刷新分支。
- 建议：按搜索导航、选中操作、刷新策略分离职责。

## 结论

- 本轮新发现：8 条。静态核对正确性、安全、接口契约、性能、维护性、异常处理及文档规格。参数绑定、文本渲染、分页排名、OpenAPI 同步未发现其他阻断项。未运行测试。
- 未进表的提示：净增超限文件为 `src/frontend/src/api/queries.ts` 684 行，`src/frontend/src/components/MessageList.tsx` 738 行，`src/frontend/src/components/MessageReader.tsx` 439 行，`src/mail_core/api/mail.py` 1116 行，`src/frontend/src/components/MessageList.test.tsx` 1381 行，`src/frontend/src/components/MessageReader.test.tsx` 1641 行，`tests/e2e/full_stack.spec.ts` 759 行。生成契约不计。applySelection、search_messages_page、search_messages_with_total 手算 CC ≥10，建议简化。
- 总体判断：选择快照、写入顺序、失败处理和搜索恢复存在可观察缺陷。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VOID，re_verified。f0001 标签抢占高亮。
- AC-0002：TICK-VOID，re_verified。f0002 返回未恢复原筛选。
- AC-0003：TICK-VOID，re_verified。f0003 旧页面覆盖关闭状态。
- AC-0004：TICK-VOID，re_verified。f0004 不可选择目录通过校验。
- AC-0005：TICK-VOID，re_verified。f0005 选中数与实际操作集合不一致。
- AC-0006：TICK-VOID，re_verified。f0005 刷新后丢失点击时已选行。
- AC-0007：TICK-VOID，re_verified。f0005 被挤出当前页的选中邮件漏写。
- AC-0008：TICK-VOID，re_verified。f0006、f0007 旧批次覆盖新操作且失败反馈可能丢失。

coverage = 8 / 8

verdict: FAIL

## Round 2 (2026-12-30T13:03:49+08:00)

reviewed_scope: fa6831e055843a3d

### Findings

### t0259_code_f0009 - 连续单删会重新记录已经删除的查询

- 严重度：important
- 锚点：AC-0003
- 位置：`src/frontend/src/components/search_tools.tsx:57-64`、`src/frontend/src/components/search_tools.tsx:98`
- 问题：历史包含 invoice 与 receipt，当前搜索 invoice。依次删除 invoice、receipt。第二次删除令 cancelled 从 invoice 变为 receipt，记录副作用随之重启。即使没有再次查询，1.2 秒后 invoice 也会回到历史。相反，仅删除 invoice 然后搜索其他词再主动搜索 invoice 时，旧取消标记仍阻止这次新查询入库。
- 建议：将取消限定在当前计时任务。清空或删除当前词时取消该任务，删除其他词不重启计时，切换查询后按新查询重新计时。

### t0259_code_f0010 - 全选后所有请求同时启动，整表缓存重复遍历

- 严重度：minor
- 锚点：性能与资源
- 位置：`src/frontend/src/components/use_selection.ts:42`、`src/frontend/src/api/queries.ts:266`、`src/frontend/src/api/queries.ts:598`
- 问题：加载 N 封全选后逐封扫描和更新列表缓存，总开销至少为 O(N²)。按单封调用也使读操作内部的批次大小限制失去作用。未测得实际阻塞，因此仅提示性能风险。
- 建议：一次登记所有目标顺序并合并缓存变更，网络提交限制并发，保留每封结果。

### 结论

- f0001 已消除。`src/frontend/src/components/search_tools.tsx:10` 从标签之后匹配。
- f0002 已消除。`src/frontend/src/components/MessageReader.tsx:337` 和 `src/frontend/src/components/MessageList.tsx:530` 保存和恢复筛选、排序及滚动位置。
- f0003 已消除。`src/frontend/src/components/search_tools.tsx:45-62` 监听跨页变更且写前重读开关。另见 f0009。
- f0004 已消除。`src/frontend/src/components/search_tools.tsx:35` 复核归属与可选状态。
- f0005 已消除。`src/frontend/src/components/use_selection.ts:29` 保留暂离列表的已选邮件。
- f0006 已消除。`src/frontend/src/components/use_selection.ts:42` 同时登记各邮件操作，后续单封写入按序执行。
- f0007 已消除。`src/frontend/src/components/use_selection.ts:46-50` 独立保留失败结果且改选后不覆盖选择。
- f0008 部分改善。多选逻辑已提取，前轮列出的大函数仍有新增分支，维持 minor。
- 本轮新发现：2 条。静态复核安全、正确性、契约、性能、架构、异常处理及文档，未执行测试。
- 未进表的提示：净增超限文件为 `src/frontend/src/api/queries.ts` 684 行、`src/frontend/src/components/MessageList.tsx` 713 行、`src/frontend/src/components/MessageReader.tsx` 439 行、`src/mail_core/api/mail.py` 1116 行、`src/frontend/src/components/MessageList.test.tsx` 1402 行、`src/frontend/src/components/MessageReader.test.tsx` 1641 行、`tests/e2e/full_stack.spec.ts` 759 行。生成契约排除。applySelection、search_messages_page、search_messages_with_total 手算 CC ≥10。
- 总体判断：单删后可能自动恢复历史，阻断本轮。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/frontend/src/components/search_tools.tsx:10-13` 跳过标签，以文本节点渲染实际匹配。
- AC-0002：TICK-VALID，re_verified。`src/mail_core/search/index.py:299` 完整地址匹配，f0002 对应的查询恢复已补齐。
- AC-0003：TICK-VOID，re_verified。f0009 连续删除导致当前词自动重新入库。
- AC-0004：TICK-VALID，re_verified。`src/frontend/src/components/search_tools.tsx:65-91` 点击校验后恢复范围，原排名和游标逻辑保持。
- AC-0005：TICK-VALID，re_verified。`src/frontend/src/components/MessageList.tsx:539-546` 按已选 ID 显示计数、四个动作、删除及取消。
- AC-0006：TICK-VALID，re_verified。`src/frontend/src/components/use_selection.ts:24-36` 依据已选 ID 保留旧行，排除后到行。
- AC-0007：TICK-VALID，re_verified。`src/frontend/src/components/use_selection.ts:42-44` 按已选邮件写入，更新共享缓存并刷新列表与统计，未知计数处理未变。
- AC-0008：TICK-VALID，re_verified。`src/frontend/src/components/use_selection.ts:42-55` 登记全部写入，分离单项重试及新选择。

coverage = 8 / 8

verdict: FAIL

## Round 3 (2026-12-30T13:06:56+08:00)

reviewed_scope: 44f09d2f2d74b7d3

### Findings

无新增。

### 结论

- f0001 已消除。`src/frontend/src/components/search_tools.tsx:10` 跳过字段标签。
- f0002 已消除。`src/frontend/src/components/MessageReader.tsx:337`、`src/frontend/src/components/MessageList.tsx:530` 成对保存、恢复搜索状态。
- f0003 已消除。`src/frontend/src/components/search_tools.tsx:45-68` 写前读取最新开关并监听其他标签页变更。
- f0004 已消除。`src/frontend/src/components/search_tools.tsx:35` 校验目录可选性及账号。
- f0005 已消除。`src/frontend/src/components/use_selection.ts:29` 保留被挤出页面的已选行。
- f0006 已消除。`src/frontend/src/components/use_selection.ts:42` 同次登记所有目标操作。
- f0007 已消除。`src/frontend/src/components/use_selection.ts:46-50` 分开处理失败清单和新选择。
- f0008 仍有复杂度问题，minor，已核对 t0271 跟踪范围。
- f0009 已消除。`src/frontend/src/components/search_tools.tsx:62-68`、`src/frontend/src/components/search_tools.tsx:102` 删除当前词直接取消计时，删除另一词不会重启，切换后再次查询仍可正常记录。
- f0010 仍有逐封扫描成本，minor，已核对 t0271 跟踪范围。
- 本轮新发现：0 条。静态复核安全、正确性、接口、性能、架构、异常及规格，未运行测试。
- 未进表的提示：净增超限文件为 `src/frontend/src/api/queries.ts` 684 行、`src/frontend/src/components/MessageList.tsx` 713 行、`src/frontend/src/components/MessageReader.tsx` 439 行、`src/mail_core/api/mail.py` 1116 行、`src/frontend/src/components/MessageList.test.tsx` 1402 行、`src/frontend/src/components/MessageReader.test.tsx` 1641 行、`tests/e2e/full_stack.spec.ts` 759 行。生成契约排除。applySelection、search_messages_page、search_messages_with_total 手算 CC ≥10。
- 总体判断：八项验收实现均成立，未解决项仅两项 minor。
- 系统性 follow-up：`docs/tasks/t0271_search_selection_cleanup/task.md:5`。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/mail_core/mail/application/search.py:176` 定位原文，`src/frontend/src/components/search_tools.tsx:10` 在标签后匹配并渲染文本。
- AC-0002：TICK-VALID，re_verified。`src/mail_core/search/index.py:299` 匹配完整地址，`src/frontend/src/components/MessageReader.tsx:334` 保留复制及位置快照，返回恢复筛选、关键词与滚动位置。
- AC-0003：TICK-VALID，re_verified。`src/frontend/src/components/search_tools.tsx:63-68`、`src/frontend/src/components/search_tools.tsx:98-102` 过滤敏感内容，停用、清空及单删能阻止待写入记录恢复。
- AC-0004：TICK-VALID，re_verified。`src/frontend/src/components/search_tools.tsx:69-95` 命名、删除及点击后校验恢复范围，原排名、游标条件保留。
- AC-0005：TICK-VALID，re_verified。`src/frontend/src/components/MessageList.tsx:539-546` 展示计数及六个操作，取消不提交请求。
- AC-0006：TICK-VALID，re_verified。`src/frontend/src/components/use_selection.ts:24-36` 根据选中 ID 保留快照，后到行不加入。
- AC-0007：TICK-VALID，re_verified。`src/frontend/src/components/use_selection.ts:42-44` 仅写选中邮件，刷新共享列表及统计，未知值处理未变。
- AC-0008：TICK-VALID，re_verified。`src/frontend/src/components/use_selection.ts:42-55` 独立收集失败并支持单项重试，改选后迟到结果不覆盖新选择。

coverage = 8 / 8

verdict: PASS
