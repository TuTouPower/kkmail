---
tid: "t0200"
slug: "deploy_bootstrap_circular_dependency"
title: "部署引导自举循环依赖：pin_base_images.sh 依赖未固定且需 daemon 拉取的 alpine:latest"
kind: "bug"
created_at: "2026-11-20T20:31:47+08:00"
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
note: "根因修复：pin_base_images.sh 改为宿主侧校验和固定的 skopeo 按 digest 直导 docker-daemon，移除 alpine:latest 引导容器与 daemon 侧 registry 拉取（原 fix_ref: main）"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：main；resolution=resolved；reason=根因修复：pin_base_images.sh 改为宿主侧校验和固定的 skopeo 按 digest 直导 docker-daemon，移除 alpine:latest 引导容器与 daemon 侧 registry 拉取；lock 固定工具版本/URL/各平台 SHA256，trust policy 入库。红绿：移除两个 base tag 后旧脚本失败（daemon 拉取 alpine:latest i/o timeout），新脚本成功恢复两个 tag；bash -n、新增静态守卫 4 passed、模板契约 388 passed/1 skipped、敏感扫描通过、md/diff check 干净。
- 迁移来源：原 p082

## Review 处置

无

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：根因修复：pin_base_images.sh 改为宿主侧校验和固定的 skopeo 按 digest 直导 docker-daemon，移除 alpine:latest 引导容器与 daemon 侧 registry 拉取（历史 pending resolved 迁移）
- 黑盒：历史直修迁移，无独立黑盒重跑
- review：无（delivery_mode=direct，历史 pending resolved 迁移）
- AC 判定：草稿直修不适用

### 结果摘要

- 原 pending `p082` 已闭环（resolved）：根因修复：pin_base_images.sh 改为宿主侧校验和固定的 skopeo 按 digest 直导 docker-daemon，移除 alpine:latest 引导容器与 daemon 侧 registry 拉取（原 fix_ref: main）

### 长期文档闭环

- specs_index: not_applicable: 历史 pending p082 迁移
