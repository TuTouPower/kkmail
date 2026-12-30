---
tid: "t0253"
slug: "basic_composer"
title: "基础写信、草稿、发件箱与已发送结果"
kind: "entry"
created_at: "2026-12-30T10:38:19+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0253_basic_composer"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "6b8c49742b596dcebbbee230eb99d78a4c78adab"
spec_source_sha: "52fb1494124eced9db38ffc5abd14f606b14edf2"
depends_on: "t0250"
conflicts_with: "t0259,t0260,t0264"
spec: "inbox_ui_and_search,mail_sync_and_storage"
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

新增草稿、文件引用和发件箱，保留 10 秒取消和旧版本保护。触发状态变化与账号切换的回归场景已纳入测试。旧测试中固定要求两版迁移与 17 张表的三个独立用例已删除，因新草稿与附件表引入第三个增量版本。替代用例在 test_outgoing.py 重新核对完整版本链、元数据和历史队列禁用范围。test_t099_migration_executor.py 验证旧库升级、空表降级和有数据时拒绝降级。

真实 Graph 验证发现原有校验会拒绝首次访问，修正为只允许初始投递端点并真正禁止跟随重定向。新增回归测试先复现受理误判，再验证带真实网关的调用能到达受控端点。仅向用户已授权的本人邮箱发信。

提交阻塞：第二轮代码与测试评审均 PASS，finish 在写入前退出。四个真实证据路径之间的中文顿号被模板解析为文件名的一部分。仅在内存中换成逗号后，原 validate_e2e_evidence_dir 检查通过。冻结的黑盒声明未改。收到授权后由主仓 recovery inspect / resume t0253 接续，在本工作区仅更正证据分隔符、重新冻结派审，通过后 finish。无需重复真实投递。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-30T12:05:54+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0253_code_f0001|important|已修|串行保存，旧请求不得确认新输入|composer.tsx|
|t0253_code_f0002|important|已修|独立上传与重试，不重传已保存文件|composer.tsx|
|t0253_code_f0003|important|已修|按图片标识双向同步引用和文件|lib/composer.ts|
|t0253_code_f0004|important|已修|依据服务端撤销期限隐藏入口，点击再检查|composer.tsx|
|t0253_code_f0005|important|已修|编辑失败项时先生成可提交草稿|composer.tsx|
|t0253_code_f0006|important|已修|保留原提交摘要，重试限制与新结果分开|api/outgoing.py|
|t0253_code_f0007|important|已修|处理链接前感叹号与标签长度|application/outgoing.py、lib/composer.ts|
|t0253_code_f0008|minor|遗留|查询效率后续整理|t0270|
|t0253_code_f0009|minor|遗留|响应类型后续补强|t0270|
|t0253_code_f0010|minor|遗留|文件和发送分支拆分|t0270|
|t0253_code_f0011|minor|遗留|编辑器职责拆分|t0270|
|t0253_test_f0001|important|已修|关闭客户端后运行真实后台计时并核对时间|test_outgoing_pg.py|
|t0253_test_f0002|important|已修|反复打开已发送不重复写入|composer.test.tsx|
|t0253_test_f0003|important|已修|延迟回执时输入第二版，验证保存状态|composer.test.tsx|
|t0253_test_f0004|important|已修|双文件单项失败只重传失败项|composer.test.tsx|
|t0253_test_f0005|important|已修|核对新表数和移除表集合|test_outgoing.py|

### Round 2 (2026-12-30T12:11:48+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0253_code_f0012|minor|遗留|保存分支随编辑器职责整理一并拆分|t0270|

### Round 3

Round 3 零 finding。按用户授权仅修正黑盒声明中三处路径分隔符，四份证据复核通过。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：隔离 PostgreSQL 及迁移、回收、网关、投递定向测试 47 项通过，新增发件箱结果及隐私断言后重跑 test_outgoing_pg 9 项通过。第二轮后端 51 项及前端定向 66 项通过，build、lint、css:check、OpenAPI 同步和文档敏感检查通过。
- 黑盒：scripts/run_full_stack_e2e.py 启动隔离数据库、Worker、FastAPI 与 Chromium，验证写信、附件、最小化、刷新续写、手机布局。另用当前生成器与投递通道完成 Gmail、微软各一封本人自发自收并检查收件箱。证据见 .scratch/e2e_t0253/round_two.log，.scratch/e2e_t0253/scope.md，.scratch/e2e_t0253/gmail_delivery.log，.scratch/e2e_t0253/graph_consented_delivery.log。
- review：第 3 轮代码和测试均通过，真实投递回执单独归档。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 交付基础写信、本地草稿、附件和可撤销提交，支持查看受理结果与已发送目录。维护建议见 t0270。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
