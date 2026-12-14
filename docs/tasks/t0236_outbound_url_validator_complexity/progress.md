---
tid: "t0236"
slug: "outbound_url_validator_complexity"
title: "出站 URL 校验函数圈复杂度收敛"
kind: "entry"
created_at: "2026-12-01T07:14:35+08:00"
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
note: "在 main 拆分 validate_http_url 为 \\_parse_url_parts/\\_validate_url_scheme_and_auth/\\_validate_url_host_and_port/\\_enforce_public_host_syntax 并让 validate_remote_url 复用 validate_http_url 与 \\_STANDARD_SCHEME_PORTS（各函数 McCabe 复杂度 2~7）（原 fix_ref: main）"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：main；resolution=resolved；reason=在 main 拆分 validate_http_url 为 \_parse_url_parts/\_validate_url_scheme_and_auth/\_validate_url_host_and_port/\_enforce_public_host_syntax 并让 validate_remote_url 复用 validate_http_url 与 \_STANDARD_SCHEME_PORTS（各函数 McCabe 复杂度 2~7）；t106 相关 7 个单测文件 172 passed, 6 skipped，contract 测试 389 passed, 1 skipped，doc sensitive 检查通过
- 迁移来源：原 p118

## Review 处置

无

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：在 main 拆分 validate_http_url 为 \_parse_url_parts/\_validate_url_scheme_and_auth/\_validate_url_host_and_port/\_enforce_public_host_syntax 并让 validate_remote_url 复用 validate_http_url 与 \_STANDARD_SCHEME_PORTS（各函数 McCabe 复杂度 2~7）（历史 pending resolved 迁移）
- 黑盒：历史直修迁移，无独立黑盒重跑
- review：无（delivery_mode=direct，历史 pending resolved 迁移）
- AC 判定：草稿直修不适用

### 结果摘要

- 原 pending `p118` 已闭环（resolved）：在 main 拆分 validate_http_url 为 \_parse_url_parts/\_validate_url_scheme_and_auth/\_validate_url_host_and_port/\_enforce_public_host_syntax 并让 validate_remote_url 复用 validate_http_url 与 \_STANDARD_SCHEME_PORTS（各函数 McCabe 复杂度 2~7）（原 fix_ref: main）

### 长期文档闭环

- specs_index: not_applicable: 历史 pending p118 迁移
