---
tid: "t0102"
slug: "patrol_auth_lease_fencing"
title: "巡检 AUTH 凭据失效按租约世代结算"
kind: "entry"
created_at: "2026-11-29T11:41:03+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0102_patrol_auth_lease_fencing"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "0c56f76ea4076f7ac2ebf7446bc33e6ade03e09d"
spec_source_sha: "2638ab942bc2c40604b0ec08fbae7b21f6a1717c"
depends_on: "t0101"
conflicts_with: ""
spec: "mail_sync_and_storage"
note: "来源 p111；用户裁决 (b)，全量门禁通过后闭环 p106-p109 及 p111"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 用户裁决 p111 选 (b)。正式 PG 红灯（运行 `428c70c32f6e4b05bf4ffdf86761a629`）两条 AUTH 交错均失败，晚到旧持有者将 `credential_state` 写成 `invalid`，此前目录记录断言通过。
- 把 `_set_cooldown` 返回值作为 AUTH 凭据副作用的准入。冷却更新与凭据失效由同一短事务提交。AUTH 路径先锁账号行，保留账号删除与 patrol 状态级联的加锁顺序。
- 参数化原交错保留 TRANSPORT 覆盖并新增两条 AUTH；补当前半开与无租约 AUTH 的有效结算，核对凭据、同步开关、冷却和目录记录。
- `scripts/run-mail-core-tests.sh run -k "test_t097 or test_t095_patrol or test_t096_migration_and_patrol or test_migration_validation"` 49 通过（运行 `742b9ebade234c189c53bc6bd1ac08b3`），两条红灯均通过。两套 Compose 配置检查、26 项 UI 黑盒、敏感文档扫描均通过。
- 第 1 轮代码复审发现首探测成功提前删行导致三世代交错漏洞。停止旧全量（运行 `6fa867ca621145f9ae5c633eea0f15c4`，主动中断并清理），暂撤本 task 两个 AC。三世代交错在旧实现上复现凭据误失效（运行 `1a1be02dbb3a44adab6e78da4ea143eb`）。
- 保留租约至账号最后一个所选目录，移除依赖本地记忆和空行的旧 token 回插。有效持有者同轮先成功、后 AUTH 或 TRANSPORT 仍通过同一 token 正常结算。
- 最终迁移与巡检组合 51 通过（运行 `7ea512434ba8421da2d984e68678d4cb`），两套 Compose 配置、UI 黑盒 26 项及敏感文档扫描重验通过。恢复本 task 两个 AC。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round 1 (2026-11-29T12:31:37+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0102_code_f0001|important|已修|半开租约保留到账号本轮最后一个所选目录，旧 token 遇缺行或不同 token 一律拒绝。新增三世代交错先红后绿。|src/mail_core/sync/patrol.py:544|

### Round 2 (2026-11-29T12:37:54+08:00)

Round 2 零 finding。代码与测试复审均 PASS，各自独立验证 2/2 AC。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：链尾正式 PG 全量 2458 通过、0 失败、2 项环境条件跳过（运行 `b184660c36c0465a95cf58bbe969327e`，退出码 0）。p106、p107、p108 正式定向分别 49、91、51 通过，双 Compose `config --quiet` 通过。
- 黑盒：`npm --prefix src/frontend run test:e2e` 26 通过。正式 PG 回归覆盖真实巡检入口、目录记账与账号凭据和同步状态。
- review：第 1 轮发现 `t0102_code_f0001`，已补真实交错红灯并修复。第 2 轮代码和测试均 PASS，范围指纹 `8a22fa22a2e5f5ca`。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 按裁决 (b) 将 AUTH 凭据副作用与冷却结算绑定，当前租约贯穿账号本轮所选目录。三条晚到 AUTH 交错先红后绿。p106-p109 和 p111 已按正式 PG 验证结果经 pending.py 关闭。

### 长期文档闭环

在 active spec 的 front matter `tasks` 清单中登记当前 tid（`task.py specs list --json`）；无长期 spec 变更时写 `- specs_index: not_applicable: 具体原因`。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
