# Task review t0287（reviewer_focus: 代码）

- task：`t0287_storage_app_usage_only`
- spec：`docs/tasks/t0287_storage_app_usage_only/task.md`
- diff_anchor：`9363ff58dd2fd6f474b3641c6eda6c508bcfdcd5`
- target：`git diff 9363ff58dd2fd6f474b3641c6eda6c508bcfdcd5`
- round：1
- reviewed_at：2027-01-02T00:38:03+08:00

reviewed_scope: b6be76c7d2e57c56

## Findings

无。

## 结论

- 前轮 finding 复核：本轮为首轮，无前轮 finding。
- 本轮新发现：0 条
- 未进表的提示：无（diff 触及实现文件 `src/frontend/src/components/settings/storage_overview.tsx` 50 行、`src/mail_core/blobs/storage_overview.py` 63 行，均远低于阈值；函数圈复杂度低）
- 总体判断：存储统计链路从模型、接口、OpenAPI、生成类型到界面完整去除整盘字段与文件系统容量探测，去重用量为首要数值、失败态隐藏旧值且可重试、统计只读且配额保护保持，无阻塞问题。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/mail_core/blobs/storage_overview.py:12-18,55-63` 的 `StorageOverview` 仅含 logical/unique/saved/drafts/outbox/accounts，`disk_info` 与 `shutil`/容量读取已删除；`src/mail_core/api/accounts.py:493-497` 不再依赖 `blob_root()`；`schemas/openapi.json`、`src/frontend/src/api/generated/schema.ts` 与 `tests/mail_core/test_openapi_contract.py:56-62` 均确认契约无 disk/DiskUsage；`tests/mail_core/test_storage_overview.py:101-119` 在 blob_root 不存在且禁用 os.walk/scandir/listdir/statvfs 与 shutil.disk_usage 下两次 GET 返回 200。
- AC-0002：TICK-VALID，re_verified。`src/frontend/src/components/settings/storage_overview.tsx:29-37` 先展示 `去重后用量`（unique，primary 样式），保留按引用合计、去重节省、草稿附件、本地发件箱附件及含/不含口径说明；整盘卡片、`<progress>`、磁盘未知提示已删除；组件测试 `storage_overview.test.tsx:28-32,34-69` 与全栈测试 `tests/e2e/full_stack.spec.ts:1055-1096` 在加载/成功/无数据/失败态均断言无进度条与整盘文案、响应键精确为六项。
- AC-0003：TICK-VALID，re_verified。`src/mail_core/blobs/storage_overview.py:23-52` `_USAGE` 以 messages 表为原信唯一来源（不 JOIN MessageLocation），共享内容按 `content_sha256` 取 `MAX(size_bytes)` 去重、logical 按引用求和、saved = logical - stored；草稿/发件箱引用 account_id 为 NULL，mail 聚合只统计收信账号：raw+attachment 合计与 attachment 占比；`tests/mail_core/test_storage_overview.py:42-83` 用跨目录、重复引用、空账号、draft/waiting 发件文件数据断言 logical=1000、unique=400、saved=600、drafts=outbox=100、账号合计 800/附件 200 且空账号为 0。
- AC-0004：TICK-VALID，re_verified。`storage_overview.tsx:41-46` 无账号显示「暂无账号」，空账号 total=0 显示 0 B 且附件占比为「—」；`storage_overview.tsx:27-28` 以 `query.isError || !usage` 显示「存储统计未知，请稍后刷新」，结合 @tanstack/query-core 5.106.0 失败时 `status` 置 `"error"` 的行为，刷新失败隐藏旧数据不冒充当前结果，按钮在非请求态可重试并在成功后呈现最新快照；`storage_overview.test.tsx:72-83,86-113,115-139` 覆盖空账号、初始失败重试与刷新失败隐藏旧值再重试。
- AC-0005：TICK-VALID，re_verified。`storage_overview.py:23-52` 统计仅为单条只读 SELECT，无写入与清理调用；`tests/mail_core/test_storage_overview.py:65-96` 在禁用文件遍历与容量探测下断言仅执行两条 WITH/SELECT、session 无 new/dirty/deleted、隔离目录内容与目录大小不变、reserved 字节不变，并验证 `quota.reserve_quota` 超硬上限仍抛 `QuotaExceededError`；`src/mail_core/blobs/quota.py` 未改动。

coverage = 5/5

verdict: PASS
