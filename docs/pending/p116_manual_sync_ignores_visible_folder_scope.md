---
pid: "p116"
slug: "manual_sync_ignores_visible_folder_scope"
status: "closed"
resolution: "transferred"
reason: "已核实根因与范围并转交该 task"
fix_ref: "t113"
---
# p116 手动立即同步忽略当前可见文件夹/分类作用域，非收件箱文件夹只能等后台发现与巡检

- 现象：2026-11-30 20:57 CST（12:57:02Z）用户在 Gmail 网页发送邮件；在 kkmail 点击「立即同步」后收件箱正常，但「已发邮件」列表长时间没有该邮件，直到 21:04:29 CST（13:04:29Z）才入库，延迟约 7.5 分钟。当时前端发起的是 `POST /api/accounts/sync-all`（`scope={"all": true}`，request `13a29749-8a52-4600-ad79-e0e83b1ef955`）；关联后台请求 `871aba51-6df8-40d2-9ad3-ae06d29dc4d3` 在 13:03:02Z 已显示 complete，但 sent delta `07ddd50b-a9d0-408f-9b28-7659643db14c` 直到 13:04:14Z 才被认领、13:04:29Z 才写入消息。
- 影响：所有非收件箱文件夹/分类的手动同步都不会在前台立即刷新，包括已发送、草稿、废纸篓、垃圾邮件、自定义文件夹，以及「已发送」等全局收藏分类和分组分类；它们只能依赖 A21 后台目录发现（priority 60）或 20 分钟全夹巡检。多账号或连接容量受限时后台发现可被延迟数分钟，用户看到「同步完成」但目标文件夹仍为空。已确认同类位点：
    - `src/frontend/src/components/MessageList.tsx:551-578` `syncCurrentScope` 只按 `accountId`/`groupId`/else 分支，忽略已解析的 `folderId` 与 `folderRole`；账号视图和文件夹视图都调用 `api.syncAccount(accountId)`，分组视图也逐账号调用 `api.syncAccount`，全局收藏分类视图走 `api.syncAll()`。
    - `src/frontend/src/api/client.ts:388-390` `syncAccount` 无 folder 参数；`src/mail_core/api/accounts.py:329-376` 两个手动同步端点均不接受 `folder_id`/`folder_role`。
    - 应用层 `src/mail_core/mail/application/sync_requests.py:181-282` 已支持 `folder_id`/`folder_role` 目标解析，`:294-325` folder-scoped delta 已使用前台 priority 20；但 HTTP API 不可达。
    - A21 账号级 delta 在 `sync_requests.py:264-276` 解析为 inbox-only，非收件箱文件夹只进入 `:452-518` 的后台请求。
    - `src/frontend/src/components/SettingsModal.tsx:315-327` 的设置页「立即同步」与单账号同步也走同一 inbox-only 账号级端点；若产品预期是同步整个账号，同样受影响（需在 task 中明确设置页作用域语义）。
- 根因：产品缺陷（前端/API 作用域映射缺失），非邮件服务器慢。手动同步按钮没有把「当前可见视图」映射为同步目标；后端 A21 又将账号级 delta 收窄为收件箱。非收件箱文件夹因此没有前台同步入口，只能等待后台目录发现或巡检。生产只读验证：`resolve_sync_targets(account_id=...)` 只返回 inbox target；`resolve_sync_targets(folder_id=sent)` 才返回 sent target。该实例有 40 个启用账号，12:55–13:07Z 日志出现 1254 次 `ProviderCapacityUnavailable`；后台发现 `bb798744-8e42-41bd-8ee9-5343f5fc7dcd` 在 12:59:49Z 因容量延后，后继 `e34e2727-8e9d-4c58-9f81-7a40665c622d` 直到 13:04:14Z 才完成，放大了延迟。容量风暴是环境/负载放大因素，不是本缺陷根因；可见文件夹的 priority 20 前台 delta 不受后台发现优先级影响。
- 测试缺口：前端 `MessageList.test.tsx` 无「同步按钮请求作用域随视图变化」断言（folder/favorite/group/account/all）；后端 `test_accounts_api_pg.py:48-50` 只做 202 冒烟，未断言 folder-scoped 请求目标；`test_sync_inbox_first.py` 与 `test_sync_backend_sync_requests.py` 覆盖账号级 inbox 优先和后台解耦，但未覆盖「从非收件箱文件夹发起手动同步应在前台同步该文件夹」。应补：前端按视图断言 POST 路径与 `folder_id`/`folder_role` 参数；后端 API 契约测试断言 `folder_id`/`folder_role` 透传并解析到对应 target、priority 20；E2E 在 sent 文件夹点同步后新邮件可见。
- 线索：`.scratch/repro_sent_manual_sync_scope.py`（D1 输出：account-level targets 只有 inbox，folder-scoped targets 才是 sent）；生产请求/任务 ID 如上。
- 处理：t113；resolution=transferred；reason=已核实根因与范围并转交该 task
