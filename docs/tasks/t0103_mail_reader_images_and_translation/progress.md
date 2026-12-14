---
tid: "t0103"
slug: "mail_reader_images_and_translation"
title: "优化邮件阅读：精简图片提示与正文一键翻译"
kind: "entry"
created_at: "2026-11-29T17:39:52+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0103_mail_reader_images_and_translation"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "2efb3931a4cd259773381fc46f55fca41d950f3c"
spec_source_sha: "2efb3931a4cd259773381fc46f55fca41d950f3c"
depends_on: ""
conflicts_with: ""
spec: "inbox_ui_and_search"
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-11-29：按用户确认的方向，翻译采用「浏览器端侧 Translator API 优先 + 可配置服务端点回退」双路径。端侧仅在 `Translator`/`LanguageDetector` 可用且语言包 `available` 时使用；`downloadable/downloading/unavailable`、检测失败、单步超时（8s）或任意异常一律回退服务端，正文不出设备。
- 远程图片提示改为紧凑分裂按钮 + 发件人放行菜单，MR12~MR15 新编号已登记 `uiReference.ts`。
- 一次性 spike 验证回退协议契约（`.scratch/translation_spike.py`，六项 PASS）；端侧 API 契约以 Chrome 官方文档为准，用 stub 组件测试验证分流。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round 1 (2026-11-29T18:30:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0103_code_f0001|important|已修|切信时清除 loading 态翻译条目，避免 A→B→A 后卡在「翻译中…」且按钮禁用|`MessageReader.tsx` 切信 effect|
|t0103_code_f0002|important|已修|抽取 `protectLiterals`/`restoreLiterals` 共享规则，端侧路径同样保护 URL 与验证码|`mailTranslation.ts`、`browserTranslation.ts`|
|t0103_test_f0001|important|已修|端侧各步骤加 8s 有界超时，失败回退服务端；E2E 注入禁用浏览器 AI 确定覆盖回退；补 availability 挂起回退测试|`browserTranslation.ts`、`smoke.spec.ts`、`browserTranslation.test.ts`|

### Round 2 (2026-11-29T18:40:00+08:00)

Round 2 零 finding（code + test 双 PASS）。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：前端 vitest 617 项通过（含浏览器端侧翻译、分流、占位保护、切信不卡 loading）；模板契约 389 passed；后端 translation/config/openapi/remote_image/message_detail 定向 137 passed；敏感文档扫描 0 违规；OpenAPI 生成一致性通过；`tsc -b`、`npm run build`、`npm run lint` 全绿
- 黑盒：`npm run test:e2e` 27 passed（翻译用例确定性走回退路径，图片代理与真实解码回归通过）
- review：full 级 code + test 双 reviewer Round 2 PASS，零 finding；Round 1 三条 important finding 全部已修并复验
- AC 判定：见 `task.md` 行内打勾（AC-001~AC-009 全勾选）

### 结果摘要

- 远程图片拦截提示精简为单行状态 + 「加载图片」分裂按钮，防追踪说明收进状态提示，发件人长期放行移入相邻菜单，Escape 关闭并恢复焦点。
- 翻译入口落在发件人行，优先用浏览器端侧 Translator API（正文不出设备），不支持/模型未就绪/超时/失败时回退到可配置服务端点；两条路径共用可见文字片段提取与 URL/验证码占位保护，译文原位写回同一净化+沙箱渲染链路。
- AC-009 `[deploy]` 真实端侧浏览器与配置服务冒烟依赖运行环境；自动证据覆盖生产调用/渲染契约与分流，待操作者在支持 Translator API 的桌面浏览器与配置端点上做一次合成邮件冒烟。

### 长期文档闭环

- 已在 `docs/specs/inbox_ui_and_search.md` front matter `tasks` 登记 t103；已更新 `docs/blueprint/conventions.md` 第十六节（翻译数据边界、原位渲染、图片提示交互）与 config/README 回退服务说明。
