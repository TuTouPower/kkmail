---
tid: "t0119"
slug: "translation_client_cache"
title: "翻译结果浏览器本地缓存"
kind: "entry"
created_at: "2026-12-06T02:32:24+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0119_translation_client_cache"
worktree: ""
review_level: "single"
review_limit: "5"
verify_limit: "5"
diff_anchor: "a756d565c5af798c77d871c3de08a6a0af513505"
spec_source_sha: "a756d565c5af798c77d871c3de08a6a0af513505"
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

- 新增 `src/frontend/src/lib/translationCache.ts`：以单键 `kkmail.translation.cache.v1` 保存按邮件 ID 索引的条目，含 `body_type + 正文` 的 FNV-1a 指纹、译文、目标语言、引擎与 `updatedAt`；条目上限 50、总字符上限 2,000,000，超限按 `updatedAt` 淘汰最旧。
- `MessageReader` 翻译成功后写缓存并记录指纹；选中邮件且正文可用时按当前指纹读取缓存，命中直接进入 `done` 态、不发起翻译请求；指纹不匹配删除旧条目并回到原文。`showingTranslation` 额外校验指纹，避免正文变化后仍显示旧译文。
- 译文展示时再次点击翻译按钮在原文/译文间切换（沿用既有 `showOriginal`），缓存命中时同样可用；`localStorage` 读写异常全部吞掉，翻译仅保留内存态。
- 后端无生产代码与 schema 变更；新增 DB 测试断言翻译后消息详情与翻译前一致且不含译文，确认无持久化。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round 1 (2026-12-06T03:10:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0119_gen_f0001|minor|已修|`bodyFingerprint` 改为 `useMemo`，仅在邮件 ID、正文或正文类型变化时重算，避免翻译进度高频重渲染时重复哈希整封正文。|`src/frontend/src/components/MessageReader.tsx`|
|t0119_gen_f0002|minor|已修|补充 `localStorage.getItem` 抛错用例，验证读取异常时静默返回空缓存。|`src/frontend/src/lib/translationCache.test.ts`|

Round 1 verdict PASS，2 条 minor 均已修复。

### Round 2 (2026-12-06T03:25:00+08:00)

Round 2 零 finding。首轮 2 条 minor 复核为已消除，AC-001 ~ AC-006 全部 `TICK-VALID`，verdict PASS。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足 / 未满足
- 测试：前端 `npm test` 61 files / 697 passed，`npx tsc -b` 通过，`npm run lint` 0 warnings，`npm run build` 通过；后端新增 DB 用例 `does_not_persist_translation` passed；模板契约与敏感扫描按门禁执行。
- 黑盒：`npm --prefix src/frontend run test:e2e` 32 passed；后端 DB 用例 `test_translate_endpoint_does_not_persist_translation` passed；真实浏览器验证（临时容器 + 生产库）翻译缓存写入后刷新重开同一邮件仍显示译文且翻译 POST 保持 1 次，原文/译文切换正常。
- review：Round 1 PASS（2 minor 已修）；Round 2 PASS，0 新 finding，AC 6/6 `TICK-VALID`
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 译文改存浏览器 `localStorage`，刷新/重挂载可恢复并切换原文；后端翻接口保持无状态，不写数据库。无遗留 finding。

### 长期文档闭环

在 active spec 的 front matter `tasks` 清单中登记当前 tid（`task.py specs list --json`）；无长期 spec 变更时写 `- specs_index: not_applicable: 具体原因`。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。

- specs_index: `docs/specs/inbox_ui_and_search.md` front matter `tasks` 已加入 `t119`，正文补充浏览器缓存与原文/译文切换契约。
