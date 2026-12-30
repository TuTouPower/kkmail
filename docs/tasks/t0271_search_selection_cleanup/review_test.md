# Task review t0271（reviewer_focus: 测试）

- task：`t0271_search_selection_cleanup`
- spec：`docs/tasks/t0271_search_selection_cleanup/task.md`
- diff_anchor：`61eeb812a049db704b7ec5cef22722e8c255e635`
- target：`git diff 61eeb812a049db704b7ec5cef22722e8c255e635`
- round：3
- reviewed_at：2026-12-30T20:57:16+08:00

reviewed_scope: 3e6468a5b4e2d973

## Findings

Round 3 零 finding

## Round 3 (2026-12-30T20:57:16+08:00)

reviewed_scope: 3e6468a5b4e2d973

### 前轮 finding 复核

- t0271_test_f0005（测量叙述同步）：已消除。`task.md:65`、`progress.md:34`、`progress.md:82` 均为读状态 30.45ms vs 7.81ms（3.9x）、旗标 99.31ms vs 3.75ms（26.5x），与 `.scratch/e2e_t0271/bench_result.txt:1-6` 逐项一致；3.9/26.5 倍率与文件内 ratio 行一致。
- t0271_test_f0006（补读/删除顺序与并发断言）：已消除。`queries.batch_selection.test.ts:100-118` 新增批量读 60 项后对同封 m59 单封读的时序断言，验证 `m59:true` 先于 `m59:false` 且最终缓存为未读；`use_selection.test.tsx:72-92` 删除用例新增 `concurrency.max <= 50` 且 `> 1`，同时保留完整 `trash` 提交顺序、部分失败（m2/m55）保留、成功项缓存移除与逐次重试递减断言。断言直接观察网络请求序列与缓存状态，非恒真。
- 既有 important 修复保持：`full_stack.spec.ts:935-1018` 真实后端批量用例仍覆盖设为已读（真实路由注入一次 409 后单项重试成功）、标星与删除，`full_stack.log:31` 第 17 项通过；`queries.batch_selection.test.ts:19-42` fetch stub 仍校验端点、POST 方法与请求载荷字段，并断言并发上限/顺序/失败顺序；`use_selection.test.tsx` 删除部分失败与重试断言完整。

### 改测方向复核

无。diff 内既有测试文件仅两处改动：`tests/mail_core/test_api_search_validation.py` 追加新用例，`tests/e2e/full_stack.spec.ts` 只在 fixture 前置脚本追加 `Trash` 创建（容错幂等）与新用例，未修改任何既有断言或预期。新增三条前端/后端用例均对应 Round 2 修复方向，不迁就实现。

### 本轮新问题扫描

- `test_search_unknown_group_maps_to_404`（`tests/mail_core/test_api_search_validation.py:41-58`）：经 `api_search(q="cats", group_id=...)` 真实入口触发，仅有 DB 边界 `enabled_account_ids` 抛 `LookupError`，断言 `HTTPException.status_code == 404`，确实命中 `mail.py:675-695` 的 try/except 映射；若辅助函数移出 try 会直接抛 `LookupError` 使该用例失败，非空壳断言。
- 前端新单测只 stub 全局 `fetch`（系统边界），调用生产导出函数与渲染 Hook，不 mock 内部模块；并发断言基于真实 `mutationLimiter` 与 fetch stub 的在途计数，`> 1` 可区分串行实现。危险模式扫描（恒真断言、删/反转 expect、注释断言、弱化断言、skip/only、静默错误、条件断言）均未命中；新增测试文件无 `eslint-disable`/`@ts-ignore`/`# type: ignore`。
- 全栈证据：`full_stack.log:9,31,33` 记录 17 passed（含新增批量选择用例），证据文件与 `progress.md:76` 描述一致；`.scratch/e2e_t0271/bench_result.txt` 与 `bench.test.ts` 方法一致（真实生产函数 + 200 封样本）。

### 结论

- 前轮 finding 复核：t0271_test_f0005、f0006 均已消除；此前 important 级测试修复保持有效。
- 改测方向复核：无。
- 本轮新发现：0 条。
- 未进表的提示：`tests/e2e/full_stack.spec.ts:47` fixture 脚本新增的 `make_msgid` 导入未在前置脚本内使用，属无害残留；`.scratch/e2e_t0271/bench.test.ts:56-57` 重复写入读倍率行，均不影响覆盖与证据可信度。
- 总体判断：Round 3 新增测试与证据真实可触达生产逻辑，无未解决 critical/important，判 PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`.scratch/e2e_t0271/bench_result.txt` 记录 200 封全选复测读状态 30.45ms→7.81ms、旗标 99.31ms→3.75ms，`queries.ts` 批量读与 `flagOptimisticMany` 经单次 `buildCachedMailIndex` 遍历且由基准脚本真实调用生产函数产出。
- AC-0002：TICK-VALID，re_verified。`queries.batch_selection.test.ts` 与 `use_selection.test.tsx` 断言完整 id 提交顺序、并发 max>1 且 ≤50、逐项失败保留/回滚与重试，`full_stack.spec.ts:935-1018` 真实后端用例覆盖单封失败重试/标星/删除且 `full_stack.log:31` 通过。
- AC-0003：TICK-VALID，re_verified。拆分后的 `MessageList`/`MessageReader`/`use_selection` 既有测试未被修改，`progress.md:75` 记录相关 vitest 154 passed，`full_stack.log:25` 搜索与已加载选择回归用例通过。
- AC-0004：TICK-VALID，re_verified。测量确认开销显著故实施合并与并发限制（条件另一分支不适用），测量证据按要求保留在 `.scratch/e2e_t0271/bench_result.txt`。

coverage = 4 / 4

verdict: PASS
