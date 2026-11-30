---
pid: "p117"
slug: "sync_request_complete_on_deferred_successor"
status: "closed"
resolution: "transferred"
reason: "已核实根因与范围并转交该 task"
fix_ref: "t113"
---
# p117 同步请求在任务容量/限流/分页延后到后继时被提前结算完成

- 现象：容量、限流、租约冲突或分页未耗尽时，`SyncRequestTarget` 在原始 job 完成时被结算 complete，即使实际工作由后继 job 继续。生产：后台请求 `871aba51-6df8-40d2-9ad3-ae06d29dc4d3` 的账号 target `a23b7bae-3eb4-483f-9576-a326ac1947ed` 链接 `9c654c87-3041-4922-837b-a0551c7a5b14` 在 12:59:49Z 随 discovery job `bb798744-8e42-41bd-8ee9-5343f5fc7dcd` 完成而 complete；`bb798744` 返回 `capacity_unavailable` 并派发后继 `e34e2727-8e9d-4c58-9f81-7a40665c622d`；后台请求于 13:03:02Z complete，但 sent delta `07ddd50b-a9d0-408f-9b28-7659643db14c` 直到 13:04:29Z 才写入消息。`.scratch/repro_sent_manual_sync_scope.py` 已稳定复现：请求 state=complete，原 job done，target link complete，后继 discovery job 仍 pending。
- 影响：所有在 job 处于 PENDING 时绑定的 sync target（即正常 `create_sync_request` 的初始链接）在 job 因 capacity/rate-limit/lease-busy/unexhausted 派发后继时都会提前 complete。主请求会提前 `inbox_ready`/complete，前端停止旋转并失效列表；后台请求 `background_state=complete`，`pollBackgroundSync` 停止，用户看不到「后台正在同步其余文件夹」，实际数据仍未落库。影响 delta、metadata、folder-discovery 的全部延后路径，不限 Gmail 或 sent。已确认同类位点：
    - `src/mail_core/sync/execution.py:110-127` `migrate_waiting_links` 只迁移 `needs_successor=True` 的链接；`bind_target` 在 `:69-70` 仅当 job 已 CLAIMED 才置 true。
    - `src/mail_core/sync/jobs.py:548` `needs_successor` 计算与 `:574-589` 后继创建/链接迁移。
    - `src/mail_core/sync/engine.py:247-286` discovery capacity/rate-limited followup；`:506-526` metadata lease-busy；`:656-696` metadata capacity/rate-limited；`:771-780` metadata unexhausted。
    - `src/mail_core/sync/delta.py:499-516` lease-busy；`:663-705` rate-limited/capacity；`:574-591` fencing followup；`:431-440` unexhausted paging。
    - `src/mail_core/worker/handlers.py:200-239` `_evaluate_result` 对 `followup_scheduled` 调 `complete_job`，未区分「本次执行未完成、延后到后继」与「仅为新 target 续跑」。
- 根因：产品缺陷（请求结算语义）。`needs_successor` 只表达「target 绑定到已 CLAIMED job 时需要下一轮」，不表达「当前执行未完成、已延后到后继」。`complete_job` 用 `_queue_next`/`_followup_needed`/`has_more` 创建后继，但只迁移 `needs_successor` 链接；PENDING 绑定的初始链接被 `settle_job_links` 置 complete，target/request 提前终态。需引入「本次执行未完成/延后到后继」的显式结果标记（或等价机制），在创建后继时迁移该 job 的全部 open links；仅为新 target 的 `has_waiting_links` 后继仍只迁移 `needs_successor` 链接，避免把已满足的首个请求拖到后继。`reschedule_job` 同 row 控制延后已正确保持链接 open，不在此范围。
- 测试缺口：`test_sync_successor_binding_backfill.py` 只覆盖 CLAIMED 绑定的 `needs_successor` 链接；`test_sync_execution_tracking.py:201-255` 覆盖 happy path/CLAIMED 后继，未覆盖 PENDING 绑定 + capacity/rate-limit/lease-busy/unexhausted 延后。应补 PG 集成测试：对 discovery、metadata、delta 每条延后路径，请求创建后 claim job、触发延后，断言 request 仍 queued/running、link 迁移到后继且 `needs_successor=false`；运行后继后断言 complete；保留「首个请求 complete、后到请求等后继」现有语义。
- 线索：`.scratch/repro_sent_manual_sync_scope.py`（D2 输出：request complete / original done / successor pending / link complete on original）；生产 ID 如上。
- 处理：t113；resolution=transferred；reason=已核实根因与范围并转交该 task
