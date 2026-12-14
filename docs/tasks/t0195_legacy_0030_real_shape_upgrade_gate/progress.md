---
tid: "t0195"
slug: "legacy_0030_real_shape_upgrade_gate"
title: "补齐 LEGACY 真实 0030 形状（accounts.sync_status）经 narrow conversion 升级到 head 的正向 PG 用例"
kind: "entry"
created_at: "2026-11-12T11:22:04+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "direct"
resolution: ""
branch: ""
worktree: ""
review_level: ""
review_limit: "5"
verify_limit: "5"
diff_anchor: ""
spec_source_sha: ""
depends_on: ""
conflicts_with: ""
spec: ""
note: "已验证闭环：t077 从根因修正 LEGACY 夹具忠实重放 0001 历史 DDL、删除 f006 豁免补丁并把全量校验归位到升级后（原 fix_ref: t0077）"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：t077；resolution=resolved；reason=已验证闭环：t077 从根因修正 LEGACY 夹具忠实重放 0001 历史 DDL、删除 f006 豁免补丁并把全量校验归位到升级后
- 迁移来源：原 p076

## Review 处置

无

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：已验证闭环：t077 从根因修正 LEGACY 夹具忠实重放 0001 历史 DDL、删除 f006 豁免补丁并把全量校验归位到升级后（历史 pending resolved 迁移）
- 黑盒：历史直修迁移，无独立黑盒重跑
- review：无（delivery_mode=direct，历史 pending resolved 迁移）
- AC 判定：草稿直修不适用

### 结果摘要

- 原 pending `p076` 已闭环（resolved）：已验证闭环：t077 从根因修正 LEGACY 夹具忠实重放 0001 历史 DDL、删除 f006 豁免补丁并把全量校验归位到升级后（原 fix_ref: t0077）

### 长期文档闭环

- specs_index: not_applicable: 历史 pending p076 迁移
