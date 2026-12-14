---
tid: "t0116"
slug: "ui_explanatory_copy_cleanup"
title: "全局界面冗余解释性文案与内部话术清理"
kind: "entry"
created_at: "2026-12-05T04:32:12+08:00"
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
depends_on: "t0115"
conflicts_with: ""
spec: "inbox_ui_and_search"
note: "来源 p123；落地已审批的 49 项界面解释性文案清理并同步 conventions 与测试断言"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

### 实施笔记（2026-12-05，main）

- 设置页文案清理与快捷键右置（`src/frontend/src/components/SettingsModal.tsx`，`#01`–`#28`）：移除「通用 / 分组管理」主标题副标题、各卡片副标题、主题卡片形容词（「清爽明亮 / 适合低光环境 / 匹配系统外观」）、各表单项及开关下方同义复读与内部机制小字（含翻译服务卡片）、白名单行内重复「已放行」标签、账户空状态副文案与分组行内提示；将远程图片白名单空状态精简为 `暂无已放行的发件人`、分组空状态精简为 `暂无分组`；「唤出快捷键」移除左侧 `当前快捷键：` 前缀小字，保留标题于左侧并在右侧直接渲染快捷键键值与可选「恢复默认」按钮。
- 账户添加/编辑弹窗清理（`src/frontend/src/components/settings_account_form.tsx`，`#29`–`#39`、`#49`）：移除弹窗头部副标题、Zoho 常驻提示框、Microsoft 简化授权顶部说明与底部弹窗拦截提示（同步移除不再读取的 `msAuthUrl` 状态以保持 `oxlint --deny-warnings` 零告警）、自定义 OAuth 顶部说明、设备码技术说明与箭头步骤文案、清除 Secret 附言；Proton 提示精简为 `Proton 邮箱不支持直连公网 IMAP。`；Microsoft 第 2 步粘贴引导精简为单句 `完成微软授权后，将浏览器跳转后的完整 localhost 网址粘贴到下方：`；高级折叠区字段标题精简为纯标签 `自定义 Client ID`、`令牌端点`、`已授权范围`；独立按需弹窗 `credential_help.tsx` 与 `account_providers.ts`（`#49`）原样保留。
- 登录页、列表、阅读器、错误边界、OAuth 回调页与桌面端初始密码弹窗（`#40`–`#48`）：`LoginPage.tsx` 移除 `多账号邮箱 · mail-core` 副标题与底部环境提示块（同步移除未用 `isDesktop` 变量）；`MessageList.tsx` 无账户空状态精简为 `暂无账户`；`MessageReader.tsx` 未选信状态仅保留 `未选择邮件`、「远程图片已拦截」横幅移除防追踪悬停 `title` 并将 `aria-label` 收敛为 `远程图片已拦截`、正文未归档/同步中/失败/配额暂停占位卡片移除全部 5 句后台 Worker 次级小字；`ErrorBoundary.tsx` 移除上下两段说教与免责声明段落；`src/mail_core/api/oauth_routes.py` 回调落地页说明精简为 `可关闭此页面并返回 kkmail。`；`src/desktop/windowOptions.js` 抽出纯函数 `createInitialPasswordDialogOptions` 供 `src/desktop/main.js` 调用，将 `detail` 精简修正为 `登录后可在「设置 → 通用」中修改密码。`。
- 测试替换理由：将耦合已删除旧文案的 5 处历史测试（`SettingsModal.test.tsx` 默认超时小字断言、`microsoft_account_form.test.tsx` 三行粘贴步骤断言、`LoginPage.test.tsx` 两条环境变量/桌面提示断言、`ErrorBoundary.test.tsx` 技术细节免责声明断言、`MessageReader.test.tsx` 防追踪 `title`/`aria-label` 断言）整函数替换为 `t116` 新契约测试并保留原有业务行为断言，新增覆盖全部 `#01`–`#49` 的前后端与桌面端单测（先红后绿）。
- 环境边界记录：当前 macOS Seatbelt 沙盒拦截本地 TCP `bind`/`connect` 与 Electron Mach port 注册，Playwright 本地 WebServer 与 Electron 进程级测试未在沙盒内拉起，已通过前端全量 Vitest（60 files, 676 passed）、`css:check`（含布局断点契约）、`openapi:check`、`tsc -b && vite build`、`oxlint --deny-warnings`、桌面端 Node 纯函数单测、后端 FastAPI TestClient OAuth 回调测试及 E2E 脚本零旧文案耦合扫描完成沙盒内全量验证。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round 1 (2026-12-05T07:02:00+08:00)

Round 1 零 finding：独立 general reviewer 判定 PASS，全部 `AC-001`～`AC-004` 复核为 `TICK-VALID`。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：前端 Vitest 全量 60 test files / 676 passed；`npm --prefix src/frontend run lint`（`oxlint --deny-warnings` 0 warnings / 0 errors）、`npm --prefix src/frontend run css:check`（CSS token、无原生 select 及 360px/700px 布局断点契约检查）、`npm --prefix src/frontend run openapi:check` 与 `python3 scripts/export_openapi.py --check`（47 paths 零漂移）、`npm --prefix src/frontend run build`（`tsc -b && vite build`）全部通过；桌面端 Node 纯函数单测（`paths.test.js`、`hardening.test.js`、`logRotation.test.js`、`desktopLog.test.js`、`windowOptions.test.js`、`packLinux.test.js`）全部通过；后端 `KKMAIL_TEST_MODE=unit PYTHONPATH=src .venv/bin/pytest --no-cov tests/mail_core/test_oauth_callback_csp.py tests/mail_core/test_clean_slate_invariants.py tests/mail_core/test_settings_store.py tests/mail_core/test_config.py -q` 64 passed, 2 skipped；`python3 .repo_template/scripts/md_format.py --changed` 与 `python3 scripts/check_doc_sensitive.py docs --check`（43 files 0 violations）全部通过。
- 黑盒：Vitest 真实组件挂载交互验证覆盖全部 49 项裁决（设置页、添加/编辑账户与凭据帮助弹窗、登录页、邮件列表、阅读器、错误边界）及 FastAPI TestClient OAuth 回调页验证通过，且 `tests/e2e/*.ts` 全量 12 个文件扫描确认零旧文案耦合定位器；Playwright 本地 WebServer 与 Electron 子进程受 macOS Seatbelt 沙盒拦截本地 TCP 端口绑定与 Mach 端口注册限制未在沙盒内拉起。
- review：Round 1 `review_general.md` = PASS（0 finding，`reviewed_scope: 28d3f5e6144a3bba`）。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 按 `p123` 已审批的 49 项清单完成全局冗余解释性文案与内部话术清理：精简设置页（通用、外观、远程图片放行、元素序号浮层、时间与同步、翻译服务、登录安全、账户与分组管理）、添加/编辑账户弹窗、登录页、邮件列表、邮件阅读器、错误边界、OAuth 回调落地页与桌面初始密码弹窗文案，将「唤出快捷键」键值移至右侧展示，原样保留「如何获取凭据」按需帮助弹窗，并同步修订历史耦合单测与长期规范文档。
- 遗留：无。

### 长期文档闭环

- `docs/specs/inbox_ui_and_search.md`：front matter `tasks` 登记 `t116`，同步更新界面简洁说明与远程图片拦截横幅（`MR12`）无悬停科普 `title`、`aria-label="远程图片已拦截"` 契约。
- `docs/blueprint/conventions.md`：第十六节纳入 `t116` 并同步更新远程图片拦截提示条属性与全局界面简洁说明约定。
