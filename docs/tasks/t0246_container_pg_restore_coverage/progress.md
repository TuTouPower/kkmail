---
tid: "t0246"
slug: "container_pg_restore_coverage"
title: "补主镜像内 pg_restore 跨库恢复直接覆盖"
kind: "entry"
created_at: "2026-12-13T00:19:51+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0246_container_pg_restore_coverage"
worktree: ""
review_level: "single"
review_limit: "5"
verify_limit: "5"
diff_anchor: "c912fbbdac7bae391a27ab0a364f84c053551511"
spec_source_sha: "c912fbbdac7bae391a27ab0a364f84c053551511"
depends_on: ""
conflicts_with: ""
spec: "mail_sync_and_storage"
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-13T09:57:32+08:00 | promoted: draft -> todo (review_level=single)

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-13T10:14:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0246_gen_f0001|minor|已修|种子数据同时写入 accounts/folders/messages 各 1 行，目标库计数断言非零|tests/mail_core/test_backup_container_permissions.py|
|t0246_gen_f0002|minor|已修|恢复前后分别取源库计数，断言源库未被修改|tests/mail_core/test_backup_container_permissions.py|
|t0246_gen_f0003|minor|已修|恢复容器显式 `--user 10001:999` 并断言容器内 `uid=10001`|tests/mail_core/test_backup_container_permissions.py|
|t0246_gen_f0004|minor|已修|断言导出包内含 `backup.kkbak` 密封成员|tests/mail_core/test_backup_container_permissions.py|
|t0246_gen_f0005|minor|撤回|样板复制属测试结构建议；抽出共享 fixture 会扩大本 task 文件改动范围，现有两用例各自独立可读|n/a|

### Round 2 (2026-12-13T10:18:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0246_gen_f0001|minor|已修|Round 2 复核已消除|tests/mail_core/test_backup_container_permissions.py|
|t0246_gen_f0002|minor|已修|源库计数快照移到恢复命令之前采集，恢复后再比对；progress 表述与代码一致|tests/mail_core/test_backup_container_permissions.py|
|t0246_gen_f0003|minor|已修|Round 2 复核已消除|tests/mail_core/test_backup_container_permissions.py|
|t0246_gen_f0004|minor|已修|Round 2 复核已消除|tests/mail_core/test_backup_container_permissions.py|
|t0246_gen_f0005|minor|撤回|Round 2 同意撤回|n/a|

### Round 3 (2026-12-13T10:22:00+08:00)

Round 3 零 finding；f0002 已消除。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`scripts/run-mail-core-tests.sh run -k test_backup_container_permissions` 3 passed（含新增镜像内恢复用例）。
- 黑盒：`npm --prefix src/frontend run test:e2e` 既有 33 项；本 task 未改前端，复用 t0245 已通过结果。
- review：Round 1 PASS（5 minor）→ Round 2 复核后 f0002 补修 → Round 3 PASS（0 finding），`review_scope=ok`。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 主镜像内 `pg_restore` 跨库恢复获得直接 Docker 集成覆盖；无遗留。

### 长期文档闭环

- specs_index: not_applicable: 纯测试覆盖扩展，不改变对外契约。
