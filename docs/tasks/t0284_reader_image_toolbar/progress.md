---
tid: "t0284"
slug: "reader_image_toolbar"
title: "精简阅读器邮件头，按授权状态显示图片图标，按关联邮件显示会话切换"
kind: "entry"
created_at: "2027-01-01T18:49:58+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0284_reader_image_toolbar"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "fa6c71c09a968135aa8e9c4c6ba329d1c918e903"
spec_source_sha: "8dddfcf819c9700e9b3307533d58aec16b935420"
depends_on: ""
conflicts_with: "t0282,t0287"
spec: "inbox_ui_and_search,mail_account_navigation_and_read_state"
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2027-01-01T19:04:17+08:00 | promoted: draft -> todo (review_level=full)
- 2027-01-01T21:27:23+08:00 | t0284 实施完成：后端详情与远程图片代理共用授权判定并补齐单封/发件人授权依据；阅读器改为操作行单一三态图片图标及菜单，移除正文横幅与旧分态；清理发件人省略号菜单与完整地址快筛，普通搜索保留完整发件地址命中；移除账户信息折叠区并按收件人标注账号，保留合法地址复制与手机换行；会话按钮按同账号确认的关联邮件显隐并覆盖失败、快速切信与模式恢复；同步 OpenAPI/生成类型、两份 spec、conventions/architecture 及组件/后端/stub/全栈测试。证据 `.scratch/e2e_t0284/`。说明：全量后端套件仍存在基线无关的 `test_application_exports` 失败（`search.match_contexts` 未导出，本 task 未触及该导出现状），已运行相关靶向 PG 套件。
- 2027-01-02T00:16:00+08:00 | 第一轮 review 修复：抽取图片放行共享请求生命周期；smoke 与 reader_toolbar 宽松为打开菜单后重新读取 srcdoc 并监听 `/remote-images`/外部请求为 0，组件测试补充菜单打开期间 srcdoc 不含代理地址；后端搜索测试恢复精确 `total == 1`/结果列表断言并隔离无关地址夹具。重跑前端全量 780 passed、后端靶向 67 passed、OpenAPI 7 passed、stub 39/24 passed、完整真实全栈 17 passed 及静态检查。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2027-01-02T00:05:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0284_code_f0001|minor|已修|抽取图片放行共享请求生命周期，消除两条授权路径重复|src/frontend/src/components/MessageReader.tsx:143-170|
|t0284_test_f0001|important|已修|菜单打开后重读 srcdoc 并监听请求为 0，组件测试补充菜单期间 srcdoc 断言|tests/e2e/smoke.spec.ts:245-292 / tests/e2e/reader_toolbar.spec.ts:62-110 / src/frontend/src/components/MessageReader.test.tsx:749-762|
|t0284_test_f0002|important|已修|恢复搜索精确 `total == 1` 与结果列表断言并隔离无关地址夹具|tests/mail_core/test_search_recipients.py:136-147|

### Round 2 (2027-01-02T00:21:14+08:00)

Round 2 零 finding。

### Round 3 (2027-01-02T00:23:22+08:00)

Round 3 零 finding。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：前端全量 vitest 78 文件 / 780 项通过；后端靶向 PG 套件 67 项通过（`remote_image/message_detail/search_recipients/full_sender_address_search/search_pagination/api_search_validation/search_docstring`，含搜索精确 `total == 1` 与结果列表断言；单独复验 1 项通过）；OpenAPI 契约与导出测试 7 项通过；`tsc -b`、`npm run openapi:check`、CSS token 与布局契约检查通过。证据 `.scratch/e2e_t0284/frontend_vitest.log`、`.scratch/e2e_t0284/backend_targeted.log`、`.scratch/e2e_t0284/backend_round2_search.log`、`.scratch/e2e_t0284/checks.log`。
- 黑盒：真实 FastAPI + Worker + PostgreSQL + Dovecot IMAP 全栈 Playwright 17 项通过（认证/CSRF、真实 IMAP 同步、真实回复链与同址独立通知、默认会话与单封切换、完整发件地址搜索上下文与原信打开、验证码/附件/存储/批量等）；真实 Vite 构建 stub Playwright 全量 39 项及 `message_navigation/reader_toolbar/smoke` 24 项通过（360/1440 深浅主题三态图片图标尺寸非空灰色线条、菜单键盘与焦点、无正文横幅、菜单打开期间 srcdoc 不变且无 `/remote-images`/外部请求、未放行零远程请求、代理图片真实解码、无发件人菜单、手机长地址换行与账号标注、完整发件地址搜索命中上下文/翻页/打开原信）。证据 `.scratch/e2e_t0284/stub_e2e.log`、`.scratch/e2e_t0284/message_navigation_reader_smoke.log`、`.scratch/e2e_t0284/full_stack.log`、`.scratch/e2e_t0284/api.log`、`.scratch/e2e_t0284/worker.log`、`.scratch/e2e_t0284/summary.md`。
- review：full 级独立代码与测试 review 共 3 轮；Round 3 两份报告均 `verdict: PASS`，8 条 AC 均 `TICK-VALID/re_verified`，前轮 2 条 important 与 1 条 minor 已修复并复核，无未解决 finding。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 全部 8 条 AC 满足并经独立 code/test reviewer Round 2 PASS；无遗留 follow-up。

### 长期文档闭环

- 已更新 [`docs/specs/inbox_ui_and_search.md`](../../../docs/specs/inbox_ui_and_search.md)、[`docs/specs/mail_account_navigation_and_read_state.md`](../../../docs/specs/mail_account_navigation_and_read_state.md)、[`docs/blueprint/conventions.md`](../../../docs/blueprint/conventions.md)、[`docs/blueprint/architecture.md`](../../../docs/blueprint/architecture.md) 及 OpenAPI/生成类型；`spec` 已登记两个 active slug。
