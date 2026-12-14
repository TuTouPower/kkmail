---
tid: "t0248"
slug: "backup_service_entrypoint_missing"
title: "部署备份服务 command 无入口点导致密封备份容器无法启动"
kind: "bug"
created_at: "2026-12-13T06:13:04+08:00"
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
note: "2026-12-13 t0243 合入后部署实测：deploy_embedded.sh 在密封备份容器创建阶段失败（exec: -c not found in PATH）。根因：docker-compose.embedded.yml backup 服务 command 为 [-c, ...]（意图以 python3 -c 执行），但 Dockerfile.mail-core 无 ENTRYPOINT（仅 CMD uvicorn），compose command 覆盖 CMD 后容器直接 exec -c。现网旧容器未切换仍 healthy。"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 复现：t0243 合入后部署实测失败（`exec: "-c": executable file not found in $PATH`，见 `.scratch/deploy_t0243b.log`）；渲染 compose 确认 backup 服务无 entrypoint。新增 `test_backup_service_entrypoint_is_python3` 先红（entrypoint 为 None）。
- 根因：`Dockerfile.mail-core` 无 ENTRYPOINT（仅 CMD uvicorn），backup 服务 `command: ["-c", ...]` 覆盖 CMD 后直接 exec `-c`。同类扫描：compose 内仅 backup 服务以 `-c` 开头，无其他同类。
- 修复：`docker-compose.embedded.yml` backup 服务新增 `entrypoint: ["python3"]`；`tests/scripts/test_deploy_embedded.py` 新增拓扑断言测试（渲染维护 profile 后断言 entrypoint 为 `["python3"]` 且 command 首项为 `-c`）。
- 验证：`tests/scripts/test_deploy_embedded.py` 10 passed；真实运行 `docker compose --profile maintenance run --rm backup` 输出 `{"members_checked": 3, "status": "ok", "verified": true}`（修复前同路径创建容器即失败）。
- 2026-12-13T06:15:15+08:00 | finished: draft -> done (delivery_mode=direct; base=2afe15a4ef8f)

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round N (YYYY-MM-DDThh:mm:ss+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0000_code_f0000|critical/important/minor|已修/遗留/撤回|一句话|文件:行 / tNNNN|

无 finding 时写“Round N 零 finding”。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`.venv/bin/python -m pytest tests/scripts/test_deploy_embedded.py -q` → 10 passed（含新增拓扑入口点断言，先红后绿）；`git diff --check` 通过
- 黑盒：`docker compose -f docker-compose.embedded.yml --profile maintenance run --rm backup` 真实启动备份容器并完成密封备份，输出 `{"members_checked": 3, "status": "ok", "verified": true}`、退出码 0（修复前创建阶段即失败）；合入后完整部署另行实测
- review：无（delivery_mode=direct，跳过独立审阅）
- AC 判定：草稿直修不适用

### 结果摘要

- backup 服务补 `entrypoint: ["python3"]`，`command: ["-c", ...]` 恢复为 `python3 -c` 语义；部署脚本密封备份门禁可达。新增拓扑层回归断言防复发。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。

- specs_index: not_applicable: 仅修正 compose 服务入口点配置与部署拓扑测试断言，未改变长期规格行为（部署手册原已要求密封备份闭环，本修复使其可达）。
