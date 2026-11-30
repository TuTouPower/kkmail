---
tid: "t110"
slug: "translation_pipeline_contract"
title: "翻译管道单一输入契约与配置真相"
status: "backlog"
branch: ""
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: ""
spec_source_sha: ""
depends_on: ""
conflicts_with: "t106,t111"
note: "来源：2026-11-30 十天累计改动审阅；前后端片段契约分叉、目标语言配置不生效、拉丁语误判、超时未透传、t103 API 测试失效"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

### 规格审阅处置（2026-11-30，基线 f6010a33）

- X01：采纳。基线 `test_translation_api.py` 因零参替身与 `config=` 调用不匹配为 2 failed；t110 是共享 full PG 基线，先修复该签名，其他 task 依赖本任务。
- X02：采纳。t110 与 t111、t106 登记冲突（前端翻译/设置与后端端点相邻）。
- X03：采纳。测试策略写明 full PG、test_cmd、blackbox_verify 的命令与取证口径。
- 110-01：采纳。定义有效限额来源、Python/JS 码点统一计量、单段切分与回填、非 BMP、边界、失败/切取取消。
- 110-02：采纳。明确纯文本/空白/控制字符语义，隐私验收落在阅读器提取与实际外发内容，保留 textContent 写回安全测试。
- 110-03：采纳。浏览器内部语言标记 `zh` 与 API `zh-CN` 分开；LanguageDetector 可用才用且不触发下载，保留已知语言对下载契约；自测与正文路径分开反馈。
- 110-04：采纳。环境/DB 共用校验，区分服务端整批时限、客户端等待余量与分批总时限。
- 110-05：采纳。删除边界限定运行时字段、公开设置、部署示例与 active spec；保留 API `target_lang`，历史文档不扫描，存量 DB 键清理并拒绝再次写入。
- 未采纳项：无。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round N (YYYY-MM-DDThh:mm:ss+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t000_code_f001|critical/important/minor|已修/遗留/撤回|一句话|文件:行 / pNNN / tid|

无 finding 时写“Round N 零 finding”。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足 / 未满足
- 测试：待执行时填写
- 黑盒：待执行时填写
- review：待执行时填写
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 待执行时填写；遗留只写引用，不复制正文

### 长期文档闭环

在 active spec 的 front matter `tasks` 清单中登记当前 tid（`task.py specs list --json`）；无长期 spec 变更时写 `- specs_index: not_applicable: 具体原因`。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
