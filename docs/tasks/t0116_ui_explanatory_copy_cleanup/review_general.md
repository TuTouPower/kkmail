# Task review t116（reviewer_focus: 通用）

- task：`t116_ui_explanatory_copy_cleanup`
- spec：`docs/tasks/t116_ui_explanatory_copy_cleanup/task.md`
- diff_anchor：`d4636926927b6006473e8b6b5d396156068cbf8f`
- target：`git diff d4636926927b6006473e8b6b5d396156068cbf8f`
- round：1
- reviewed_at：2026-12-05T07:02:00+08:00

reviewed_scope: 28d3f5e6144a3bba

## Findings

本轮全量审查无阻塞或非阻塞缺陷（0 findings）。关键核查维度记录如下：

- 规格合规与 `#01`–`#49` 逐条落地准确性：`src/frontend/src/components/SettingsModal.tsx` 完整覆盖 `#01`–`#28`，移除了通用、分组管理、外观、远程图片放行、元素序号浮层、时间与同步、翻译服务、登录安全各处的冗余页头/卡片 `<p>`、主题修饰词（`清爽明亮` / `适合低光环境` / `匹配系统外观`）、字段下方 `<small>` 说明及白名单行重复的 `<small>已放行</small>`，空状态精确收敛为 `暂无已放行的发件人` 与 `暂无分组`，账户列表空状态完整保留 `没有匹配的账户` / `还没有添加账户` 主文案，`#11`「唤出快捷键」将 `{formatShortcut(uiReferenceShortcut || getDefaultShortcut())}` 移至右侧动作区并引用已声明语义变量 `var(--muted)`、无 `当前快捷键：` 前缀且保留自定义态下的「恢复默认」按钮；`src/frontend/src/components/settings_account_form.tsx` 完整覆盖 `#29`–`#39` 且未触碰 `src/frontend/src/components/credential_help.tsx` 与 `src/frontend/src/lib/account_providers.ts`（`#49` 独立凭据帮助弹窗原样保留），移除了弹窗头部副标题、Zoho 常驻提示、Microsoft `start` 阶段 Azure 说明与 `paste` 阶段底部弹窗拦截提示、自定义 OAuth 顶部与设备码冗余步骤说明，Proton 提示精简为单句 `Proton 邮箱不支持直连公网 IMAP。`，Microsoft `paste` 引导精简为单句 `完成微软授权后，将浏览器跳转后的完整 localhost 网址粘贴到下方：`，勾选 `clearClientSecret` 时精准移除了首条通用废话并完整保留 `clearClientSecret && clientType === 'confidential'` 机密客户端风险告警，高级配置项收敛为纯标签 `自定义 Client ID`、`令牌端点`、`已授权范围`；`src/frontend/src/components/LoginPage.tsx`、`src/frontend/src/components/MessageList.tsx`、`src/frontend/src/components/MessageReader.tsx`、`src/frontend/src/components/ErrorBoundary.tsx`、`src/mail_core/api/oauth_routes.py`、`src/desktop/windowOptions.js` 与 `src/desktop/main.js` 精确落地 `#40`–`#48`（登录页移除 `多账号邮箱 · mail-core` 与环境变量提示，列表无账户分支 `ML13` 输出 `暂无账户` 且保留搜索无果 `没有匹配的邮件` 与常规空文件夹 `没有邮件`，阅读器 `MR10` 仅保留 `<strong>未选择邮件</strong>`、`MR12` 移除悬停 `title` 并收敛 `aria-label="远程图片已拦截"`、`empty-body-placeholder` 移除 5 处后台 Worker 架构小字并保留状态主标题与重试/拉取按钮，错误边界移除说教与免责声明段落并保留主标题、恢复按钮与剪贴板诊断路径脱敏，OAuth 回调落地页收敛为 `<p>可关闭此页面并返回 kkmail。</p>` 且保留 CSP nonce 与 HTML 转义，桌面端通过纯函数 `createInitialPasswordDialogOptions(password)` 输出精简修正后的初始密码提示 `登录后可在「设置 → 通用」中修改密码。`）。
- 可访问性、`data-ui` 稳定性与代码卫生：所有既有 `data-ui` 锚点（`ST06`、`ST07`、`ST08`、`ST16`、`ST17`、`ST18`、`LG01`–`LG04`、`ML13`、`MR10`、`MR12` 等）、表单 `htmlFor`/`id` 绑定、按钮 `aria-label`/`aria-pressed`、对话框 `aria-labelledby="account-dialog-title"`、输入框 `placeholder` 以及 `t114`/`t115` 翻译私网开关与 `API 密钥` 密码框均完整保留；同步清理了 `settings_account_form.tsx` 中因移除 `#34` 而不再读取的 `msAuthUrl` state 以及 `LoginPage.tsx` 中未使用的 `isDesktop` 变量，`oxlint --deny-warnings` 与 `tsc -b` 零告警通过。
- 测试可信度与改测合规性：5 处耦合旧冗余文案的历史测试（`SettingsModal.test.tsx`、`microsoft_account_form.test.tsx`、`LoginPage.test.tsx`、`ErrorBoundary.test.tsx`、`MessageReader.test.tsx`）均按规范采用整函数替换并附 `t116 replacement note` 书面说明，完整保留了 OAuth URL 参数构造、分裂按钮键盘/外部点击交互、单封放行重写及错误堆栈路径裁剪等原业务行为断言；全部 8 个测试文件真实挂载目标组件或调用生产纯函数/路由渲染，逐项覆盖 `#01`–`#49` 的精简后文案、空状态、`MR12` 属性收敛与旧文案零残留断言，且 `tests/e2e/*.ts` 全量 12 个端到端测试文件经核查无旧文案定位器耦合。
- 长期文档一致性：`docs/blueprint/conventions.md` 第十六节与 `docs/specs/inbox_ui_and_search.md` 已同步登记 `t116` 并更新 `MR12` 无悬停 `title`、`aria-label="远程图片已拦截"` 及全局界面简洁说明契约，文档格式与敏感信息检查均零违规。

## 结论

改动严格遵循 `docs/tasks/t116_ui_explanatory_copy_cleanup/task.md` 与 `p123` 49 项核准清单，前端、后端 OAuth 回调页、桌面端弹窗、单元/契约测试及长期规范文档保持高度一致，无行为退化、可访问性缺失或代码残留问题。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。逐行核验 `src/frontend/src/components/SettingsModal.tsx` 与 `SettingsModal.test.tsx` 改动，确认 `#01`–`#28` 冗余文案已全部移除、空状态精简为 `暂无已放行的发件人` 与 `暂无分组`，且「唤出快捷键」在右侧通过 `var(--muted)` 展示当前键值且无 `当前快捷键：` 前缀。
- AC-0002：TICK-VALID，re_verified。核验 `src/frontend/src/components/settings_account_form.tsx`、`microsoft_account_form.test.tsx` 与 `provider_account_form.test.tsx` 并确认 `credential_help.tsx`/`account_providers.ts` 零改动，`#29`–`#39` 精简文案、机密客户端清除密钥告警保留、纯高级字段标签与 `#49`「如何获取凭据」帮助弹窗均符合裁决。
- AC-0003：TICK-VALID，re_verified。核验 `LoginPage.tsx`、`MessageList.tsx`、`MessageReader.tsx`、`ErrorBoundary.tsx`、`src/mail_core/api/oauth_routes.py`、`src/desktop/windowOptions.js`、`src/desktop/main.js` 及对应单测，`#40`–`#48` 全部精简文案、`MR12` 属性收敛与核心交互/安全转义均准确生效。
- AC-0004：TICK-VALID，trust_prior。沙盒内已实跑通过前端 Vitest（60 files / 676 passed）、`npm run css:check`、`npm run openapi:check`、`scripts/export_openapi.py --check`、`npm run build`、`npm run lint`、桌面端 Node 纯函数单测、后端 `pytest` 64 passed 及文档格式/敏感门禁，且核查 `tests/e2e/*.ts` 零旧文案定位器耦合；仅 Playwright 本地 WebServer 与 Electron 子进程因 macOS Seatbelt 沙盒拦截本地 TCP 端口绑定与 Mach 端口注册未在沙盒内拉起，采信宿主闭环结果。

coverage = 3 / 4

verdict: PASS
