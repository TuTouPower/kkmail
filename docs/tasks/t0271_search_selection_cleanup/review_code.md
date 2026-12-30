# Task review t0271（reviewer_focus: 代码）

- task：`t0271_search_selection_cleanup`
- spec：`docs/tasks/t0271_search_selection_cleanup/task.md`
- diff_anchor：`61eeb812a049db704b7ec5cef22722e8c255e635`
- target：`git diff 61eeb812a049db704b7ec5cef22722e8c255e635`
- round：3
- reviewed_at：2026-12-30T21:01:23+08:00

reviewed_scope: 3e6468a5b4e2d973

## Findings

Round 3 零 finding

## Round 3 (2026-12-30T21:01:23+08:00)

reviewed_scope: 3e6468a5b4e2d973

### 前轮 finding 复核

- t0271_code_f0001（批量意图先登记后限流）：已消除且保持。`queries.ts:634-637` 失败收集模式用 `targets.map((item) => postReadInOrder(item, nextRead))` 同步登记全部逐封请求，`postReadInOrder`（`queries.ts:559-568`）在首个 await 前写入 `pendingReadRequests`；旗标侧 `scheduleFlagOperation`（`queries.ts:683-690`）同步写入 `pendingFlagRequests`，`flagOptimisticMany`（`queries.ts:722-726`）在点击栈内按序登记；`queries.batch_selection.test.ts:93-141` 断言同封 m59 批量与后续单封的提交顺序 `true` 后 `false` 且最终缓存值正确。
- t0271_code_f0002（旗标单次缓存索引）：已消除。`flagOptimisticMany`（`queries.ts:708-719`）用一次 `buildCachedMailIndex()` 取前态，再以一次 `patchCachedMail` 批量写入；`bench_result.txt:1-4` 记录读状态 30.45ms→7.81ms、旗标 99.31ms→3.75ms，与 `progress.md:34,82` 一致。
- t0271_code_f0003（职责拆分）：已消除。`MessageList` 搜索输入与列表查询分别抽到 `use_search_input.ts`、`use_mail_list_queries.ts`（`MessageList.tsx:59,76` 调用），`MessageReader` 翻译状态与处理抽到 `use_reader_translation.ts`（`MessageReader.tsx:106` 调用），后端 `api_search` 拆出 `_search_account_ids`/`_search_filter_kwargs`/`_search_page_out`（`mail.py:603,619,641`），原查询键、参数映射、去重与回退分支保持原样。
- t0271_code_f0004（共享回滚逻辑）：已消除。`rollbackReadTargets`（`queries.ts:575-588`）同时用于失败收集模式（`queries.ts:636`）与传统分批模式（`queries.ts:654`），仍保留修订号比对与全量状态一致检查并返回是否需失效列表。
- t0271_code_f0005（旗标去重保序）：已消除。`flagOptimisticMany`（`queries.ts:701-706`）按 `mailKey` 去重且保留首次出现顺序，测试 `queries.batch_selection.test.ts:75-79` 断言失败项顺序 `['m3','m115']` 与成功项缓存状态。
- t0271_code_f0006（常量统一与非导出）：已消除。`isCjkTrigger` 在 `use_search_input.ts:6` 保持模块私有，读批次统一复用 `MUTATION_BATCH_SIZE`（`batch.ts:1`、`queries.ts:639-640`）。
- t0271_code_f0007（未知分组 404）：已消除。`api_search` 的 `try` 起于 `mail.py:675`，`_search_account_ids` 调用（`mail.py:676`）位于 `except LookupError`（`mail.py:693-694`）保护内；`enabled_account_ids` 对未知分组抛 `LookupError`（`accounts/service.py:549-551`）；`tests/mail_core/test_api_search_validation.py:41-58` 经 `api_search(q="cats", group_id=...)` 真实入口断言 `HTTPException.status_code == 404`，直接覆盖该回归。
- t0271_code_f0008（死代码与再导出清理）：已消除。`batch.ts` 仅保留 `MUTATION_BATCH_SIZE`、`ConcurrencyLimiter`、`mutationLimiter`（`batch.ts:1-26`）；全仓 grep `runInBatches`/`SEARCH_MIN_CHARS`/`SEARCH_DEBOUNCE_MS` 仅命中 `use_search_input.ts` 自身；`MessageList.tsx` 已移除未使用的 `mailCore` 导入、`hasMailId` 与列表常量再导出，无悬空导入。
- t0271_code_f0009（文档测量数值一致）：已消除。`task.md:65`、`progress.md:34,82` 与 `.scratch/e2e_t0271/bench_result.txt:1-6` 逐项一致（读 30.45 vs 7.81、3.9x；旗标 99.31 vs 3.75、26.5x）；全栈证据 `full_stack.log:33` 为 17 passed，与 `progress.md:76` 一致。
- t0271_code_f0010（`scheduleFlagOperation` 共享）：已消除。单封与批量共用同一入队/串行/回滚/清理函数（`queries.ts:671-698`）；每 key 组链通过 `previous.catch(() => {})` 串行，失败仅在修订号匹配时回滚 `priorFlagged`；仅当 `pendingFlagRequests.get(key) === run` 时清理并触发单封末次完成后的列表失效（`queries.ts:730-740`），后续同封操作排队时不会提前清理或失效；批量返回按原顺序的 rejected 项（`queries.ts:728`），`use_selection.ts:21-22` 透传失败列表。
- 回归扫描：`flagOptimisticMany` 批量提交后延迟至全部 settle 才失效列表（`queries.ts:727`），`deferRefresh=true` 由 `use_selection.ts:38` 统一失效列表与统计；删除路径按成功 id 批量 `removeCachedMailByIds`（`use_selection.ts:12-19`），部分失败保留原顺序；`queries.ts` 与 `use_selection.ts` 无新增未 await 或吞错路径（列表失效沿用了 `.catch(() => {})` 既有容错语义）。`useReaderTranslation` 抽取后的指纹、缓存水合、重置 effect 与 `handleTranslate` 闭包逐段对照均等价，`useMailListQueries` 的查询键、参数与 `getNextPageParam` 与抽取前一致，既有测试未改预期。

### 7 视角体检

- 安全：diff 未新增外部输入拼接、日志泄密或认证路径；后端搜索参数仍经受控 `Query` 校验与既有查询层，`_search_filter_kwargs` 仅做键值透传。
- 正确性/并发：读、旗标按 key 串行链保持同封写顺序，跨 key 共享 `ConcurrencyLimiter` 上限 50，无死锁或互相等待的嵌套调用；批量去重、rollback 修订号与列表失效时点均已核对。
- 契约/Breaking：公开签名新增的 `failuresOut` 参数与 `flagOptimisticMany` 均为前端内部导出，无 API/配置/schema 变更；后端 `api_search` 响应模型与错误码（400/404）保持。
- 性能资源：批量路径一次 `buildCachedMailIndex` 遍历加一次批量 patch，网络提交受共享限流；无循环查库或新增无界查询。
- 架构可维护性：职责拆分后 `MessageList` 616 行（本 task 净减 109 行）、`MessageReader` 384 行；新增 hook 与 `batch.ts` 均小而聚焦，无未使用导出。
- 健壮性可观测：失败项逐项回报、失败回滚与错误信息保留；`scheduleFlagOperation` 与 `postReadInOrder` 的 finally 清理在异常路径可达。
- 文档规格：`task.md` 上下文区未知契约已从 `UNVERIFIED-SPIKE` 改为已核实结论，测量与全栈证据数值和落盘文件一致；已知测试证据见测试侧报告，不重复复核。

## 结论

- 前轮 finding 复核：t0271_code_f0001 ~ t0271_code_f0010 均已消除或保持有效，Round 2 修复（f0007 404 try 范围与单测、f0008 死代码清理、f0009 数值同步、f0010 `scheduleFlagOperation` 共享与末次失效语义）经本轮代码与证据复核均成立，无修不彻底或回退。
- 本轮新发现：0 条。
- 未进表的提示：
    - 文件过大：`src/mail_core/api/mail.py` 1223 行（实现源码 ≥800 阈值，本 task 净增约 28 行）；`src/frontend/src/api/queries.ts` 740 行（实现源码 ≥400 阈值，本 task 净增约 54 行）；`tests/e2e/full_stack.spec.ts` 1020 行（测试源码 ≥600 阈值，本 task 净增 91 行）。按降级规则仅提示，未形成可观测缺陷，不进 finding 表。
    - 复杂度：`use_reader_translation.ts` 的 `handleTranslate` 手算圈复杂度偏高（原样从 `MessageReader` 抽取，未新增分支），`queries.ts` 的 `setReadOptimistic` 原有分支密集且本轮仅增一个失败收集分支；均未产生可观测缺陷，仅作后续拆分提示。
- 总体判断：当前 diff 无未解决 critical / important，Round 2 修复全部真实落地，判 PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`.scratch/e2e_t0271/bench_result.txt:1-6` 记录 200 封全选复测读状态 30.45ms vs 7.81ms（3.9 倍）、旗标 99.31ms vs 3.75ms（26.5 倍），复测优于基线；`queries.ts:589-656` 批量读一次准备与批量写缓存、`queries.ts:700-728` 旗标单次 `buildCachedMailIndex` 与单次 `patchCachedMail` 真实支撑合并为一次遍历。
- AC-0002：TICK-VALID，re_verified。`batch.ts:1-26` 共享并发上限 50，`queries.ts:559-568,634-637,671-698` 逐封排队并在原顺序提交；`queries.batch_selection.test.ts:47-83,93-141` 与 `use_selection.test.tsx:55-94` 断言完整 id 提交顺序、并发 1\<max≤50、逐项失败按原顺序保留/回滚与重试；`tests/e2e/full_stack.spec.ts:935-1018` 真实后端用例覆盖设为已读单项失败重试、标星与删除，`full_stack.log:33` 17 passed 含该用例。
- AC-0003：TICK-VALID，re_verified。`MessageList.tsx` 搜索输入/列表查询拆分到 `use_search_input.ts` 与 `use_mail_list_queries.ts`（`MessageList.tsx:59,76`），`MessageReader` 翻译拆分到 `use_reader_translation.ts`（`MessageReader.tsx:106`），`api_search` 拆出三个辅助函数（`mail.py:603,619,641`）；`use_selection.ts` 选中快照与失败重试语义保持，`progress.md:75-76` 记录既有 vitest 154 passed 与全栈 17 passed（含搜索/选择回归用例），无断言的既有测试被削弱。
- AC-0004：TICK-VALID，re_verified。测量确认开销显著（AC-0001 证据），条件「无显著开销」分支不触发；测量证据按要求保留在 `.scratch/e2e_t0271/bench_result.txt`，并驱动合并更新与并发限制实现。

coverage = 4 / 4

verdict: PASS
