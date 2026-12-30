# Task review t0269（reviewer_focus: 测试）

- task：`t0269_sender_oauth_complexity`
- spec：`docs/tasks/t0269_sender_oauth_complexity/task.md`
- diff_anchor：`a392fc05b1e51f07900d43ef798aea52ed3a7557`
- target：`git diff a392fc05b1e51f07900d43ef798aea52ed3a7557`
- round：1
- reviewed_at：2026-12-30T17:59:30+08:00

reviewed_scope: 7e1ee516c046936e

## Findings

### t0269_test_f0001 - 前端声称运行命令未含直接覆盖 OAuth 字段的两份账号表单测试

- 严重度：minor
- 锚点：AC-0004
- 位置：`docs/tasks/t0269_sender_oauth_complexity/progress.md:55`；`src/frontend/src/components/provider_account_form.test.tsx:229-242`；`src/frontend/src/components/microsoft_account_form.test.tsx:141-149,188-199`；`src/frontend/src/components/settings_account_form.tsx:32`
- 问题：声称的前端运行集（countdown/alias/settings_redesign/SettingsModal 51 passed）不含 `provider_account_form.test.tsx` 与 `microsoft_account_form.test.tsx`，而后两份正是输入 `refresh_token`/`client_id`/`client_secret` 并断言提交载荷的既有测试（alias 拆分由 included 的 `settings_account_alias.test.tsx` 覆盖，graph 编辑渲染与清除 secret 提交由 included 的 `SettingsModal.test.tsx:1248-1255` 部分覆盖）。另：全仓前端测试无直接断言 `required` 属性的用例，`settings_account_form.tsx:32` 的 required 公式与基线逐字一致（`!hasAccount` 对应基线 `!account`，其余子句不变），只能靠 diff 核验。故 AC-0004「前端账号表单测试全部通过」在声称命令层面证据不完整，但被测 handler 在仓库既有测试中真实覆盖、无假绿，不阻断。
- 建议：补跑并记录后两份文件结果，或修正 AC-0004 证据表述为实际运行集；可选给 required 公式加一条属性断言。

### t0269_test_f0002 - 黑盒证据真实但与 OAuth 字段拆分的相关性有限，基线失败无留存日志

- 严重度：minor
- 锚点：AC-0004 黑盒部分
- 位置：`.scratch/e2e_t0269/full_stack.log:1-34`；`tests/e2e/full_stack.spec.ts:702-728`；`tests/e2e/provider_account_forms.spec.ts:21,40,53`；`docs/tasks/t0269_sender_oauth_complexity/progress.md:56`
- 问题：`full_stack.log` 为真实 FastAPI+Worker+PostgreSQL+Chromium 16 passed，证据真实存在；但其中触及本次修改组件的仅 IMAP 添加账号（test 2）与编辑对话框打开、发信设置失败不修改账号（test 9，`full_stack.spec.ts:702-728`），未在真实浏览器驱动拆出的 `OauthCredentialFields` 输入/校验，OAuth 路径的真实租户验证属契约区已批准「有意不测」。`provider_account_forms.spec.ts` 报告 1 passed、2 failed（Client ID 标签不可见，主仓基线同签名）——失败点 `provider_account_forms.spec.ts:21` 位于简化添加表单，不在本次拆分 hunk 内，判定为既有基线失败、透明披露且未被计作 AC-0004 正证据，处理可接受；但 `.scratch/e2e_t0269/` 未留存该基线运行日志，reviewer 只读无法独立复验「同签名」声称。OAuth 字段与别名的正证据实际来自既有 jsdom 测试与后端 PG 回归。
- 建议：留存基线失败日志或在收尾报告注明其为非证据项；基线失败本身另立 follow-up（见结论）。

## 结论

- 改测方向复核：无。diff 零测试文件改动（仅 4 个源文件与 task 文档），无删/反转/弱化断言、`.skip`/`.only`、恒真断言、mock 误用、条件跳过或阈值掩盖命中。
- 后端覆盖核查（静态查证断言本身）：reauthorize 身份核对有真实断言——同邮箱异 user_id 拒绝且原凭据不变（`tests/mail_core/test_microsoft_oauth.py:162-166`）、设备码异身份失败保留原 refresh 且仅保存后替换（`tests/mail_core/test_microsoft_oauth.py:423-434`）；缺 scope 提前失败——缺 Mail.ReadWrite 参数化用例（`:192-206`）、发信补授权缺 Mail.Send 时拒绝、PATCH 拒绝、凭据快照相等且发信未启用，批准后才启用（`:515-525`）；profile 失败——mail 为空/缺 id/缺 refresh 参数化及缺邮箱（`:192-206,437-450`）；凭据编辑回滚——失败 PATCH 后 display_name 未落库且 refresh 不变、confidential 升级拒绝后 config 不变（`tests/mail_core/test_provider_accounts_pg.py:30-35,45-53`），INVALID 恢复（`tests/mail_core/test_account_credentials_unit.py:181-206`）。声称的 `-k "microsoft_oauth or provider_account or oauth_transport or account_credentials"` 子串匹配上述文件，mock 仅在外部 transport 边界（`set_oauth_http_hooks`），与「有意不测」政策一致。
- 本轮新发现：2 条
- 未进表的提示：无
- 总体判断：无 critical/important；核心鉴权路径（reauthorize 身份、缺 scope、profile 失败、凭据回滚）均有真实可信的既有回归覆盖且断言未削弱，仅前端运行证据口径与黑盒相关性有 minor 缺口。
- 系统性 follow-up：建议新建 draft「provider_account_forms E2E 基线失败修复」（slug `provider_account_forms_baseline_failure`，非阻断），承接 `tests/e2e/provider_account_forms.spec.ts:21` Client ID 可见性基线失败；`task.py list` 未见等价既有 tid。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。创建/重复邮箱/reauthorize 身份拒绝与原凭据不变均有真实 PG API 断言（`tests/mail_core/test_microsoft_oauth.py:137-189,404-434`），声称 83 passed 集覆盖该文件。
- AC-0002：TICK-VALID，re_verified。缺 Mail.Send 拒绝且凭据与发信开关不变、批准后才启用（`tests/mail_core/test_microsoft_oauth.py:515-525`），失败回退断言完整。
- AC-0003：TICK-VALID，re_verified。凭据 patch 原子性与回滚断言（`tests/mail_core/test_provider_accounts_pg.py:15-35`）、INVALID 恢复（`tests/mail_core/test_account_credentials_unit.py:181-206`），声称运行集包含两文件。
- AC-0004：TICK-VALID，trust_prior。依赖声称的 51 passed 前端运行集、`full_stack.log` 真实全栈 16 passed 及仓库既有未改动的 provider/microsoft 账号表单测试断言（reviewer 已静态查证 handler 覆盖，但声称命令未含后两份文件、无 required 直接断言，见 t0269_test_f0001）。

coverage = 3 / 4

verdict: PASS
