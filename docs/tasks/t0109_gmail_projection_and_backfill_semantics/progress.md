---
tid: "t0109"
slug: "gmail_projection_and_backfill_semantics"
title: "Gmail 派生投影成员生命周期与标签回填语义"
kind: "entry"
created_at: "2026-11-30T16:57:20+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0109_gmail_projection_and_backfill_semantics"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "4846e00d7d77a0b09a0c6122b0fdaceb457760e8"
spec_source_sha: "4846e00d7d77a0b09a0c6122b0fdaceb457760e8"
depends_on: "t0110"
conflicts_with: "t0108"
spec: "mail_sync_and_storage"
note: "来源：2026-11-30 十天累计改动审阅；Important 成员只增不减、host 配置漏判 Gmail、回填全失败仍写完成标记"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

### 规格审阅处置（2026-11-30，基线 f6010a33）

- X01：采纳。t109 依赖 t110 作为共享 full PG 基线。
- X02：采纳。t109 与 t108 登记冲突（迁移头与同步写路径）。
- X03：采纳。测试策略写明 full PG、test_cmd、blackbox_verify 的命令与取证口径。
- 109-01：采纳。补 Gmail delta 旧 UID 的 `X-GM-LABELS` 重读入口，parser/DTO 区分未提供/截断、明确空列表、包含标签三态，并验收统计与通知。
- 109-02：采纳。补“仍有另一物理位置必须保留”对照，并清理升级前已存在的 view-only 记录。
- 109-03：采纳。选择版本化完成状态：旧版本/历史错误完成记录视为未完成并参与默认重跑，不依赖破坏性清空；部分完成允许幂等重放，若跳过成功目录则持久化逐目录状态。
- 109-04：采纳。Gmail 判定改为邮箱域名或精确 host 白名单，禁止 `gmail` 子串；历史迁移冻结，新增迁移处理 host-only 存量目录及 checkpoint/队列/位置/统计。
- 未采纳项：无。

### 实施记录（2026-11-30）

- 标签三态：`RemoteMessageMeta.labels` 改为 `tuple|None`；IMAP `_parse_gm_labels` 对未提供/未闭合响应返回 `None`，明确空列表返回 `()`。`sync_label_view_memberships` 统一执行“保留/清除/替换”，metadata 与 delta upsert/flag 三条入口共用，并同步 view 统计与 outbox 通知。
- 旧 UID 标签重读：Gmail capability 下 `_fetch_flags_for_uids` 的 FETCH 增加 `X-GM-LABELS`，受控 200 UID 批量；MODSEQ 与无 CONDSTORE sweep 都走同一入口，FETCH 失败按既有重试/跳过边界处理，缺失标签仅保留现状。
- 物理位置权威：新增 `mail/storage/message_lifecycle.py`；delta delete 与 reconcile batch 在无物理容器位置时删除 view 残留、消息并发出 `MESSAGE_REMOVED`，另有物理位置时保留。reconcile 末批清理账号内升级前 view-only 消息。
- Gmail 身份：`folder_views.is_gmail_account` 只按邮箱域名或精确 host 白名单；配置读取与 provider 工厂一致（`imap_host` 优先、空白回落 `host`）。新增迁移 `20261130_0011` 仅处理 0004/0007 漏判的 host-only 账号，转换聚合目录并清理其 checkpoint、瞬态队列、patrol、stats、view 成员位置；物理容器状态保留。历史迁移未改写。
- 回填完成：新增 `accounts.label_backfill_version`；`is_label_backfill_complete` 要求时间戳与当前算法版本同时匹配。失败目录返回 `failed` 且不写完成状态；运行开始先失效版本、保留历史时间戳；默认重跑全部目录，幂等依赖既有 upsert，不引入逐目录状态。
- 测试：扩展 `test_imap_gm_labels.py`、`test_gmail_label_views.py`、`test_gmail_label_backfill.py`、`test_gmail_label_views_discovery.py`、`test_t092_orthogonal_folder_lifecycle.py`，新增 `test_t109_gmail_identity_migration.py`。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round 1 (2026-12-01T01:40:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0109_test_f0001|important|已修|AC-001 通知断言改为清除前记录事件水位，仅接受清除后新增的 view `folder.stats_updated`；delta 用例新增 `message.upserted` 与 view 统计事件断言，移除阶段不通知会失败|tests/mail_core/test_gmail_label_views.py:323|
|t0109_test_f0002|minor|已修|新增 metadata 协议 stub→parser→`apply_metadata_page` 三态整链：缺标签保留、完整快照不含 Important 清除、含 Important 重新加入|tests/mail_core/test_gmail_label_views.py:506|
|t0109_test_f0003|minor|已修|迁移测试断言存活消息在转换 view 的旧位置被删除、INBOX 位置保留，并保留历史 done 任务|tests/mail_core/test_t109_gmail_identity_migration.py:230|
|t0109_code_f0001|minor|已修|账号级 view-only 清理改为预取孤儿位置后批量删除，去除逐消息 N+1 查询；按目录重复扫描保留为 reconcile 收敛语义|src/mail_core/mail/storage/message_lifecycle.py:109|
|t0109_code_f0002|minor|撤回|`apply_delta_page` 复杂度属既有结构，本 task 已把标签替换收敛到共享 helper；无行为缺陷，不在本 task 扩大重构范围|—|
|t0109_code_f0003|minor|已修|模块 docstring 改为历史增量只读 flags、当前 delta 已重读标签的表述|src/mail_core/sync/label_backfill.py:1|
|t0109_code_f0004|minor|已修|迁移 SQL 与 runtime 对齐空白/尾点归一化，迁移夹具改用带空白的 host-only 配置；运行时单测补空白 host 用例|20261130_0011...py:46 / test_gmail_label_views_discovery.py:139|

### Round 2 (2026-12-01T05:05:48+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0109_code_f0005|minor|已修|A366 注释改为允许完整 labels 快照，保留任意未知键丢弃的原意|src/mail_core/sync/delta.py:79|
|t0109_code_f0006|minor|已修|旧 UID 标签快照移除唯一 view 位置后，flag 路径立即按物理位置判定并删除零位置遗留消息、发 `MESSAGE_REMOVED`；新增 legacy view-only 用例|src/mail_core/sync/delta.py:291 / tests/mail_core/test_gmail_label_views.py:568|

### Round 3 (2026-12-01T05:20:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0109_code_f0007|minor|已修|reconcile 批删除改为一次预取全部孤儿位置后批量删除与发事件，恢复 B5b 批量口径，不再逐消息查库|src/mail_core/mail/storage/message_lifecycle.py:50 / src/mail_core/sync/reconcile.py:95|
|t0109_code_f0008|minor|已修|`_fetch_flags_for_uids` docstring 明确同时读取 `X-GM-LABELS`|src/mail_core/providers/imap.py:1257|

### Round 4 (2026-12-01T05:45:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0109_code_f0009|minor|撤回|delta delete 分支本就按 page.change 顺序逐条处理并逐条查询既有 Message/位置；本 task 新增的 helper 查询与该既有结构同阶，批量重构会改变既有 delete 事件顺序语义，无行为缺陷，不在本 task 扩大范围|—|

### Round 5 (2026-12-01T08:10:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0109_code_f0010|minor|撤回|决策文档为背景说明而非行为契约：旧身份缺陷概括为运行时仅 `imap_host` 子串，未否定既有的邮箱域名判定；reconcile 句的主语与“清理”宾语在上下文中明确。已在第 5 轮审查上限内，避免仅因措辞再失效 review，不修改长期文档；实现与 AC 不受影响|—|

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`scripts/run-mail-core-tests.sh run`（并发会话隔离到 compose project `kkmail_test_t109`，端口 15437/1145；临时运行器补丁已恢复）最终 2514 passed, 2 skipped（`/dev/shm` 不可写、Electron OAuth 显式模式）；`test_cmd` 模板 389 passed/1 skipped、前端 661 passed + tsc/build、桌面通过、敏感扫描 0 违规
- 黑盒：`npm --prefix src/frontend run test:e2e` 29 passed
- review：见 Review 处置（Round 1 important 已修，Round 2/3/4 minor 已修或撤回，Round 5 f010 撤回理由已登记，最终 review PASS）
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 标签快照三态替换、旧 UID 标签重读、物理位置权威删除与 reconcile 存量清理、Gmail 精确身份与迁移、版本化回填完成语义均已落地；无遗留 finding。

### 长期文档闭环

`docs/specs/mail_sync_and_storage.md` front matter 已登记 t109；blueprint `domain.md`、`conventions.md`、`testing.md` 与决策 `20261130_gmail_projection_snapshot_semantics.md` 已更新。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
