---
pid: "p120"
slug: "sync_poll_interval_test_leak"
status: "closed"
resolution: "obsolete"
reason: "按用户要求关闭，保持当前 200ms 轮询间隔不变"
---
# p120 同步计划轮询默认间隔为迁就组件测试降到 200ms，应恢复 1000ms 并在测试注入间隔

- 现象：t113 为消除前端组件测试 `waitFor` 默认 1000ms 与 `SYNC_POLL_INTERVAL_MS` 1000ms 同额导致的并行负载竞态，把生产常量 `src/frontend/src/api/sync.ts` 的 `SYNC_POLL_INTERVAL_MS` 从 `1_000` 降到 `200`，并在注释里以「组件测试 waitFor 超时窗口」作为设计依据。
- 影响：`waitForSyncPlan` 无 deadline，长同步期间活跃 plan 的轮询频率提升 5 倍；`SettingsModal` 批量同步按账号并发 `waitForSyncPlan`，N 个账号约 5N req/s 打向 `GET /api/mail/sync/plans/{id}`。当前为本地同源后端，量级可接受，但把测试时序诉求固化进生产常量属泄漏的抽象，后续调大账号批量时成为隐性负载。
- 根因：测试侧 `waitFor`（`src/frontend/src/test/render.tsx`，默认 1000ms）与生产默认轮询间隔同额；正确修法是测试注入更短 `pollIntervalMs`（或提高相关 `waitFor` 超时），而不是降低生产默认。t113 受 review 轮次上限约束，先以 200ms 维持门禁稳定并记录于此（review finding `t113_code_f017`）。
- 测试缺口：组件测试未显式注入 `pollIntervalMs`，依赖生产默认值；应在 MessageList/SettingsModal 的 plan 轮询用例传 `pollIntervalMs: 50`（或把等待断言超时提到 3000ms），从而与生产默认解耦。
- 线索：`src/frontend/src/api/sync.ts`（常量与 `waitForSyncPlan`）、`src/frontend/src/components/MessageList.test.tsx` / `SettingsModal.test.tsx`（plan 轮询用例）、`docs/tasks/t113_sync_scope_and_deferred_settlement/review_code.md` Round 5 `t113_code_f017`。
- 处理：resolution=obsolete；reason=按用户要求关闭，保持当前 200ms 轮询间隔不变
