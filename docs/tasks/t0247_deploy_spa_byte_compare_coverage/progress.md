---
tid: "t0247"
slug: "deploy_spa_byte_compare_coverage"
title: "补部署脚本 SPA 字节比对逻辑直接单测"
kind: "entry"
created_at: "2026-12-13T01:35:03+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0247_deploy_spa_byte_compare_coverage"
worktree: ""
review_level: "single"
review_limit: "5"
verify_limit: "5"
diff_anchor: "c912fbbdac7bae391a27ab0a364f84c053551511"
spec_source_sha: "c912fbbdac7bae391a27ab0a364f84c053551511"
depends_on: ""
conflicts_with: ""
spec: "testing_quality"
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-13T09:57:33+08:00 | promoted: draft -> todo (review_level=single)

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-13T10:11:40+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0247_gen_f0001|minor|已修|审计范围明确限定被 `/assets/` 正则捕获的引用；删除不可达 startswith/absolute 分支，仅保留 `..` 防御|scripts/spa_verify.py:38 / task.md AC-0002|
|t0247_gen_f0002|minor|已修|用例改名为无捕获 assets 场景并断言唯一消息；另覆盖非 `/assets/` 不入审计|tests/scripts/test_spa_verify.py:128|
|t0247_gen_f0003|minor|已修|新增 `read_image_file` 失败包装与 `main()` 返回 1 的用例|tests/scripts/test_spa_verify.py:143|

### Round 2 (2026-12-13T10:19:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0247_gen_f0001|minor|已修|不可达分支已删；审计范围声明已加入范围区，AC-0002 正文同步修正|task.md:41|
|t0247_gen_f0002|minor|已修|Round 2 复核已消除|tests/scripts/test_spa_verify.py:128|
|t0247_gen_f0003|minor|已修|Round 2 复核已消除|tests/scripts/test_spa_verify.py:143|
|t0247_gen_f0004|minor|已修|AC-0002 正文改为「被捕获 /assets/\*、可捕获 assets、`..` 越界」，与实现和范围声明一致|task.md:41|

### Round 3 (2026-12-13T10:24:00+08:00)

Round 3 零 finding；f0004 已消除，f0001 闭合。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`pytest tests/scripts/test_spa_verify.py tests/scripts/test_deploy_embedded.py` 19 passed。
- 黑盒：本 task 不改变运行时行为；沿用 t0245 已通过的 Playwright 33 项。
- review：Round 1 PASS（3 minor）→ Round 2 补修 AC 正文 → Round 3 PASS（0 finding），`review_scope=ok`。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- SPA 字节校验可独立单测，覆盖一致/漂移/缺失/越界分支；无遗留。

### 长期文档闭环

- specs_index: not_applicable: 纯部署校验覆盖扩展，不改变对外契约。
