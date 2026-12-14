---
tid: "t0196"
slug: "quality_gate_false_positives_and_lock_drift"
title: "质量门禁误报与依赖锁漂移：扫描语义模型不一致、归档被扫、lock 校验拿当下最新当基线"
kind: "bug"
created_at: "2026-11-12T15:21:53+08:00"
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
note: "已从根因重构：扫描器统一值形态模型+归档分流、lock 改离线自洽校验、补负向 true-positive 测试、同步 testing.md 基线（原 fix_ref: t0078）"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：t078；resolution=resolved；reason=已从根因重构：扫描器统一值形态模型+归档分流、lock 改离线自洽校验、补负向 true-positive 测试、同步 testing.md 基线；test_cmd 四项全绿
- 迁移来源：原 p077

## Review 处置

无

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：已从根因重构：扫描器统一值形态模型+归档分流、lock 改离线自洽校验、补负向 true-positive 测试、同步 testing.md 基线（历史 pending resolved 迁移）
- 黑盒：历史直修迁移，无独立黑盒重跑
- review：无（delivery_mode=direct，历史 pending resolved 迁移）
- AC 判定：草稿直修不适用

### 结果摘要

- 原 pending `p077` 已闭环（resolved）：已从根因重构：扫描器统一值形态模型+归档分流、lock 改离线自洽校验、补负向 true-positive 测试、同步 testing.md 基线（原 fix_ref: t0078）

### 长期文档闭环

- specs_index: not_applicable: 历史 pending p077 迁移
