---
tid: "t0294"
slug: "persist_verification_hide_preference"
title: "将验证码隐藏偏好保存到后端并跨刷新保持"
kind: "entry"
created_at: "2027-01-02T13:19:35+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0294_persist_verification_hide_preference"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "cf278952f1f6ce460e2c7d5c763806f0dbb94cf9"
spec_source_sha: "cf278952f1f6ce460e2c7d5c763806f0dbb94cf9"
depends_on: ""
conflicts_with: ""
spec: "inbox_ui_and_search"
note: "来源：用户反馈，隐藏验证码刷新后丢失"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2027-01-02T13:36:55+08:00 | promoted: draft -> todo (review_level=full)
- 2027-01-02T14:10:00+08:00 | 实现：后端新增鉴权/CSRF 偏好接口与 `app_settings` 版本化文档，前端认证后读取服务端权威偏好、串行合并写入、首次迁移本地旧偏好、失败提示与重试；合并 t0293 的 `local_outbox.test.tsx` 等待条件修正并更新全栈验证码遮码断言。
- 2027-01-02T14:25:00+08:00 | review 轮次 1 修复：侧栏批量展开/折叠目录与删除分组清理统一经 store action 排队写回服务端，补充组件与真实后端刷新恢复断言；读取失败期间保留偏好修改并在重试加载后合并补发；补充非法组合载荷原子性、列表/阅读器/会话历史即时遮码与切换不触发额外验证码查询测试。
- 2027-01-02T14:10:00+08:00 | 验证：`scripts/run-mail-core-tests.sh run -k test_preferences` 17 passed；`npm test` 全量前端单测/OpenAPI/CSS 检查通过；`npx tsc -b`、`npm run lint`、`npm run build` 通过；stub 端到端 60 passed；全栈端到端 21 passed（证据 `.scratch/e2e_t0294/full_stack.log`、`.scratch/e2e_t0294/stub_e2e_all.log`）。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2027-01-02T14:25:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0294_code_f0001|important|已修|侧栏批量展开/折叠与删除分组清理改由 store action 排队写回服务端，并补组件与全栈刷新恢复断言|src/frontend/src/store/mailStore.ts:201|
|t0294_code_f0002|minor|已修|读取失败期间保留并合并偏好补丁，重试加载后应用并补发 PATCH|src/frontend/src/store/preferences.ts:269|
|t0294_test_f0001|important|已修|批量展开/删除分组经统一写回通道，新增偏好写回单测与全栈刷新恢复用例|src/frontend/src/store/preferences_sync.test.ts:302|
|t0294_test_f0002|minor|已修|新增读取失败期间修改偏好并在重试后补发 PATCH 的恢复测试|src/frontend/src/store/preferences_sync.test.ts:277|
|t0294_test_f0003|minor|已修|非法载荷参数补充合法字段与非法字段组合并断言原有偏好均未变化|tests/mail_core/test_preferences.py:200|
|t0294_test_f0004|minor|已修|补充列表/阅读器标题/会话历史即时遮码切换与验证码查询计数不变断言|src/frontend/src/components/MessageList.test.tsx:131|

### Round 2 (2027-01-02T14:32:00+08:00)

Round 2 零 finding（代码与测试两路独立 review 均为 PASS，7/7 AC `TICK-VALID`）。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足 / 未满足
- 测试：`scripts/run-mail-core-tests.sh run -k test_preferences` 19 passed；`cd src/frontend && npm test`（vitest 803 tests + openapi/css 检查）、`npx tsc -b`、`npm run lint`、`npm run build` 通过。
- 黑盒：真实 FastAPI + Worker + PostgreSQL + SPA 全栈端到端 22 passed，覆盖首次迁移、服务端权威、跨刷新/重新登录/独立浏览器上下文恢复、隐藏验证码跨刷新保持、侧栏账号目录批量展开跨刷新保持、偏好写入失败提示与重试成功；证据 `.scratch/e2e_t0294/full_stack.log`。stubApi 浏览器端到端全部 12 个 spec 共 60 passed；证据 `.scratch/e2e_t0294/stub_e2e_all.log`。
- review：代码与测试两路独立 review 第 2 轮均为 PASS，前轮 6 条 finding 全部修复并复核消除，本轮零 finding，7/7 AC `TICK-VALID`；见 `review_code.md`、`review_test.md`。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 全部 AC 已完成并通过两路独立评审；无遗留 finding。后端偏好存储、首次迁移、服务端权威与故障恢复实现完成；隐藏验证码偏好跨刷新与跨浏览器保持。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
