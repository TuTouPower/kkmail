# Task review t0287（reviewer_focus: 测试）

- task：`t0287_storage_app_usage_only`
- spec：`docs/tasks/t0287_storage_app_usage_only/task.md`
- diff_anchor：`9363ff58dd2fd6f474b3641c6eda6c508bcfdcd5`
- target：`git diff 9363ff58dd2fd6f474b3641c6eda6c508bcfdcd5`
- round：1
- reviewed_at：2027-01-02T00:37:20+08:00

reviewed_scope: b6be76c7d2e57c56

## Findings

本轮零 finding。

## 结论

- 前轮 finding 复核（Round N≥2 才写）：无（Round 1）。
- 改测方向复核：无迁就实现的改测。删除 `tests/mail_core/test_storage_overview.py::test_unavailable_disk_is_unknown_without_creating_root` 与旧前端 `unknown disk, empty account, and failed refresh never show fabricated amounts` 均因 spec 明确移除整盘统计并要求替换依赖磁盘总量或未知提示的失效用例；新测试覆盖新语义并保留去重、账号占比、空账号、失败重试异常覆盖。无原地改旧预期、无删断言、无 `.skip`/`.only`/静默忽略/条件跳过弱化断言。
- 本轮新发现：0 条
- 未进表的提示：无
- 总体判断：测试改动真实触达生产实现（后端经真实 PostgreSQL 查询并禁用 `os.walk/scandir/listdir`、`os.statvfs`、`shutil.disk_usage`，前端经组件渲染 + 注入 `fetch` 网络边界，全栈经真实 FastAPI/Worker/PostgreSQL/IMAP/Chromium），断言精确、无危险模式，5 条 AC 均有可信支撑，`.scratch/e2e_t0287/` 证据文件齐全且与修改目标一致，PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`tests/mail_core/test_storage_overview.py::test_storage_api_does_not_probe_disk_on_open_or_refresh` 两次 GET `/api/settings/storage` 在禁用容量探测与目录遍历、`MAIL_CORE_BLOB_ROOT` 指向不存在路径时均返回 200 且响应键集合精确为 `logical/unique/saved/drafts/outbox/accounts`；`tests/mail_core/test_openapi_contract.py::test_storage_overview_contract_excludes_disk_usage` 断言 OpenAPI 无 `disk` 且无 `DiskUsage`；全栈 `tests/e2e/full_stack.spec.ts:1055` 断言初始与刷新 JSON 无 `disk`；`npm run openapi:check` 验证生成 `schema.ts` 与 OpenAPI 一致（`.scratch/e2e_t0287/frontend_test.log`）。
- AC-0002：TICK-VALID，re_verified。`src/frontend/src/components/settings/storage_overview.test.tsx` 加载态断言 `role=status` 文本且 `expectNoDiskStatistics`（无 `progress`、无「磁盘/数据所在/整盘」、无 NaN/Infinity），成功态断言首个主数值节点为 `去重后用量1.5 KB`、`按引用合计2.5 KB`、`去重节省1 KB`、`草稿附件512 B`、`本地发件箱附件256 B` 及口径说明文案；空数据与失败态同样走 `expectNoDiskStatistics`；全栈测试断言无 `progress`、无磁盘文案（`.scratch/e2e_t0287/full_stack.log` 17 passed，api.log 三次 GET 200）。
- AC-0003：TICK-VALID，re_verified。后端测试构造同一邮件挂 `inbox`/`archive` 两个 `MessageLocation`、共享 blob 多引用、草稿与 waiting 发件箱文件，断言 `logical=1000`、`unique=400`、`saved=600`、`drafts=outbox=100`、账号 `total=800`/`attachments=200`、空账号为 0，且 SQL 仅 2 条只读语句；前端断言账号 `1.6 KB`/`附件占比 25%`、空账号 `0 B` 与 `—`、刷新后 `附件占比 50%`（`storage_overview.test.tsx`）。
- AC-0004：TICK-VALID，re_verified。`shows empty state when no accounts exist` 断言无账号显示 `暂无账号` 且 `去重后用量0 B`；`initial failure is explicit and retry shows latest statistics`、`failed refresh hides previous totals and retry shows the new snapshot` 断言 `role=alert` 含 `存储统计未知`、旧账号与旧数值 `去重后用量/1.5 KB` 被隐藏、刷新按钮可重试、重试后显示最新账号与 `去重后用量3 KB`/`附件占比 50%`；全栈测试用 503 路由拦截验证真实页面同样行为（`full_stack.spec.ts:1076-1089`）。
- AC-0005：TICK-VALID，re_verified。`test_duplicates_and_locations_and_read_only` 在 `os.walk/scandir/listdir/statvfs` 与 `shutil.disk_usage` 全部禁止访问下执行统计，校验仅 2 条 `SELECT/WITH` SQL、session 无脏改、配额预留字节与归档目录用量不变、哨兵文件内容与目录项不变，并断言超限 `reserve_quota` 抛 `QuotaExceededError`；后端靶向套件含 `quota` 用例 27 项通过（`.scratch/e2e_t0287/backend_targeted_summary.json`）。

coverage = 5 / 5

verdict: PASS
