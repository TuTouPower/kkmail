# Task review t0260（reviewer_focus: 测试）

- task：`t0260_verification_code_copy`
- spec：`docs/tasks/t0260_verification_code_copy/task.md`
- diff_anchor：`eee1c77475c66c1c13c9d5e02348b08338be76ca`
- target：`git diff eee1c77475c66c1c13c9d5e02348b08338be76ca`
- round：1
- reviewed_at：2026-12-30T13:22:11+08:00

reviewed_scope: 05363c827586ad80

## Findings

### t0260_test_f0001 - 详情加载前的列表候选可代替详情结果通过断言

- 严重度：important
- 锚点：AC-0001、AC-0008
- 位置：`tests/e2e/full_stack.spec.ts:795-803`、`src/frontend/src/components/MessageReader.tsx:357`
- 问题：列表与阅读器只检查序号 1 按钮可见，聚合只点击第一条。详情请求尚未完成时，阅读器直接展示已选记录候选。即便详情返回另一串码或打开另一封带码邮件，断言仍能通过。组件测试使用固定候选，无法验证跨入口一致或原信身份。
- 建议：按目标记录定位，等原信正文加载后核对唯一正文或邮件 ID。切换明文，核对列表和详情均显示样本码 001234，保留聚合复制反馈断言。

## 结论

- 改测方向复核：无。仅新增测试与隔离 IMAP 样本。未删减、反转或屏蔽断言，未延长重试。剪贴板替身限浏览器边界，PG 条件跳过仅针对未配置数据库环境。
- 本轮新发现：1 条
- 未进表的提示：可补充带远程图片的列表请求监测、日志脱敏和超过 24 小时样本。
- 总体判断：`.scratch/e2e_t0260/final_stack.log` 确认真实服务及 Chromium 共 13 项通过。详情候选和原信身份仍缺有效断言。仅静态复核，未重跑。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VOID，re_verified。`verification_codes.test.tsx:8-20` 验证前导零和复制反馈，跨入口一致性受 f0001 影响。
- AC-0002：TICK-VALID，re_verified。`test_local_codes` 覆盖订单、电话、日期、历史引用与多码，组件测试验证未点击不写入。
- AC-0003：TICK-VALID，re_verified。`verification_codes.test.tsx:8-20` 核对隐藏与拒绝反馈，静查 `verification_codes.py:54-74` 本地取材无出站或日志。
- AC-0004：TICK-VALID，re_verified。`test_recent_across_enabled_inboxes` 核对正文补齐前后，`verification_codes.tsx:11` 空候选不渲染。
- AC-0005：TICK-VALID，re_verified。`test_recent_across_enabled_inboxes` 独立于列表分页查询两账号，核对顺序与停用移除。
- AC-0006：TICK-VALID，re_verified。`test_confirmed_alias_requires_unique_visible_match` 和双账号测试验证地址回退及分别保留，`verification_codes.tsx:42-45` 展示来源、时间和复制。
- AC-0007：TICK-VALID，re_verified。双账号测试核对到期时刻，`test_quoted_html_and_ambiguous_periods` 排除无关时限，聚合复用受测选择组件。
- AC-0008：TICK-VOID，re_verified。双账号测试核对未读、停用和目录移除，`full_stack.spec.ts:802-803` 未辨别原信身份，见 f0001。

coverage = 8 / 8

verdict: FAIL

## Round 2 (2026-12-30T13:36:39+08:00)

reviewed_scope: 20b6f0f0845f524e

### Findings

无。

### 结论

- 前轮 finding 复核：t0260_test_f0001 已消除。`tests/e2e/full_stack.spec.ts:795-808` 先核对列表遮码和明文，打开原信后核对主题、正文及候选。正文来自详情响应，列表候选无法提前通过。
- 改测方向复核：强化断言，新增日期、历史引用和重复码时限回归测试。无迁就实现、删测、放宽等待或跳过交互。
- 本轮新发现：0 条
- 未进表的提示：无
- 总体判断：静查改动及 `.scratch/e2e_t0260/verified.log`，真实服务和 Chromium 13 项通过，包含本次验证码交互。未重跑。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`full_stack.spec.ts:797-808` 核对列表和正文加载后候选均为 001234，`verification_codes.test.tsx:8-20` 核对选择写入及成功、失败反馈。
- AC-0002：TICK-VALID，re_verified。`test_local_codes` 与 `test_dates_quoted_html_and_repeated_code_expiry` 覆盖数字反例和历史引用，组件测试验证多码需点击。
- AC-0003：TICK-VALID，re_verified。`full_stack.spec.ts:797-801` 验证遮码切换，组件测试验证无预写和错误不回显，静查本地识别及 HTML 转文本无联网或日志。
- AC-0004：TICK-VALID，re_verified。`test_recent_across_enabled_inboxes` 验证补正文后从空到可复制，`verification_codes.tsx:11` 无候选不显示按钮。
- AC-0005：TICK-VALID，re_verified。`test_recent_across_enabled_inboxes` 验证独立查询两账号、时间倒序和停用后消失，查询不依赖当前页。
- AC-0006：TICK-VALID，re_verified。双账号测试和 `test_confirmed_alias_requires_unique_visible_match` 验证同来源分别保留及别名回退，`verification_codes.tsx:42-45` 展示来源、地址、时间和复制。
- AC-0007：TICK-VALID，re_verified。`test_dates_quoted_html_and_repeated_code_expiry` 与 `test_quoted_html_and_ambiguous_periods` 验证明示时限和无关时限，聚合与单封共用受测复制组件。
- AC-0008：TICK-VALID，re_verified。`full_stack.spec.ts:805-808` 验证打开原信后主题、样本正文和候选，双账号测试验证未读状态、停用及移除。

coverage = 8 / 8

verdict: PASS

## Round 3 (2026-12-30T15:03:00+08:00)

reviewed_scope: e20a274d04081f61

### Findings

### t0260_test_f0002 - 重开目标缺少真实浏览器刷新验证

- 严重度：important
- 锚点：AC-0003，重开目标及端到端实景黑盒核查要求，`docs/specs/inbox_ui_and_search.md:151`。
- 位置：`tests/e2e/full_stack.spec.ts:790-809`、`src/frontend/src/components/verification_codes.test.tsx:23-37`。
- 问题：`.scratch/e2e_t0260/reopened.log` 记录真实 Chromium 13 项通过，但显隐用例在阅读器显示明文时结束。即使刷新仍显示明文，重开前版本也能通过这条黑盒验证。新单测有效核对本地存储和旧偏好恢复，但重载模块无法证明真实页面刷新后恢复遮码。
- 建议：在明文断言后刷新同一浏览器页面，核对同一邮件按钮恢复“复制码”、近期视图隐藏选项重新选中，保留真实进程结果。

### 结论

- 前轮 finding 复核：t0260_test_f0001 已消除，原信主题、正文与候选断言保留。第二轮无新增 finding。
- 改测方向复核：新增持久化回归单测，保留旧断言。模拟旧存储后同时核对主题和显隐值，能区分正常偏好恢复与忽略全部存储。未发现弱化、内部替身或跳过交互。
- 本轮新发现：1 条
- 未进表的提示：无
- 总体判断：新增单测触达生产存储逻辑，重开目标仍缺同一浏览器刷新证据。静态复核，未重跑。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`full_stack.spec.ts:797-808` 核对列表、原文和详情候选，`verification_codes.test.tsx:8-20` 验证前导零和复制反馈。
- AC-0002：TICK-VALID，re_verified。`test_local_codes` 与 `test_dates_quoted_html_and_repeated_code_expiry` 核对数字及引用反例，多码点击前未写入。
- AC-0003：TICK-VOID，re_verified。`verification_codes.test.tsx:23-37` 核对不持久化及忽略旧显隐值，真实浏览器未验证刷新后遮码，见 f0002。
- AC-0004：TICK-VALID，re_verified。`test_recent_across_enabled_inboxes` 对比正文补齐前后结果，`verification_codes.tsx:11` 空候选无按钮。
- AC-0005：TICK-VALID，re_verified。`test_recent_across_enabled_inboxes` 独立查询两个账号，核对收信顺序和停用移除。
- AC-0006：TICK-VALID，re_verified。双账号测试与 `test_confirmed_alias_requires_unique_visible_match` 验证同来源分别保留及地址回退，`verification_codes.tsx:42-45` 展示来源、时间与复制。
- AC-0007：TICK-VALID，re_verified。`test_dates_quoted_html_and_repeated_code_expiry` 与 `test_quoted_html_and_ambiguous_periods` 区分明确及无关时限，聚合与单封共用候选组件。
- AC-0008：TICK-VALID，re_verified。`full_stack.spec.ts:805-808` 验证原信主题、正文和候选，双账号测试验证未读、停用和移除。

coverage = 8 / 8

verdict: FAIL

## Round 4 (2026-12-30T15:04:07+08:00)

reviewed_scope: ee51e1cbdf72a688

### Findings

无。

### 结论

- 前轮 finding 复核：t0260_test_f0001 已消除，原信加载后候选与身份断言保留。t0260_test_f0002 已消除，`.scratch/verify_reload.cjs:9-22` 在同一 Chromium 页面由遮码切到明文，刷新后核对列表、显隐选项和近期记录，`.scratch/e2e_t0260/combined.log:49-50` 记录前后断言通过。
- 改测方向复核：补充独立浏览器实测。既有断言完整，未清空存储、替换页面或模拟接口。等待仅用于加载邮件，未放宽断言。
- 本轮新发现：0 条
- 未进表的提示：无
- 总体判断：核对完整差异、隔离运行脚本、全栈 13 项及补充刷新实测记录。静态复核通过，未重跑。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`full_stack.spec.ts:797-808` 验证列表与详情候选一致，`verification_codes.test.tsx:8-20` 验证指定码、前导零及两种反馈。
- AC-0002：TICK-VALID，re_verified。`test_local_codes` 和 `test_dates_quoted_html_and_repeated_code_expiry` 覆盖数字、历史引用反例，多候选等待点击。
- AC-0003：TICK-VALID，re_verified。`.scratch/verify_reload.cjs:12-22` 验证同页刷新恢复遮码，`verification_codes.test.tsx:8-37` 验证不预写、失败不回显、不持久化和旧偏好恢复，静查本地提取路径无出站或日志。
- AC-0004：TICK-VALID，re_verified。`test_recent_across_enabled_inboxes` 核对补正文前后变化，`verification_codes.tsx:11` 空候选隐藏入口。
- AC-0005：TICK-VALID，re_verified。`test_recent_across_enabled_inboxes` 独立于列表分页核验双账号顺序及停用后结果。
- AC-0006：TICK-VALID，re_verified。双账号测试及 `test_confirmed_alias_requires_unique_visible_match` 核对同来源不同地址和歧义回退，`verification_codes.tsx:42-45` 展示来源、时间及复制。
- AC-0007：TICK-VALID，re_verified。`test_dates_quoted_html_and_repeated_code_expiry` 与 `test_quoted_html_and_ambiguous_periods` 核对时限，刷新实测验证列表与聚合遮码一致，复制共用已测组件。
- AC-0008：TICK-VALID，re_verified。`full_stack.spec.ts:805-808` 核对原信主题、正文和候选，双账号测试核对未读、停用及移除。

coverage = 8 / 8

verdict: PASS

## Round 5 (2026-12-30T15:16:59+08:00)

reviewed_scope: a4b66eb6d9cefd31

### Findings

无。

### 结论

- 前轮 finding 复核：t0260_test_f0001、t0260_test_f0002 均已消除。原信身份断言保留，同页刷新后遮码再次实测通过。
- 改测方向复核：相对 `6ad8af45` 仅调整近期记录分隔线变量，测试未变。无删测、弱化断言或跳过交互。
- 本轮新发现：0 条
- 未进表的提示：无
- 总体判断：`.scratch/e2e_t0260/reload.log:27-32` 记录全栈 13 项及附加检查通过。`.scratch/verify_reload.cjs:14-19` 对真实记录断言分隔线为 1px 实线，浅色实测颜色与 `src/frontend/src/design-system/tokens.css:99` 一致。深色仅静查变量定义。未重跑。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`full_stack.spec.ts:797-808` 核对列表和详情候选，`verification_codes.test.tsx:8-20` 核对指定码、前导零和复制反馈。
- AC-0002：TICK-VALID，re_verified。`test_local_codes` 与 `test_dates_quoted_html_and_repeated_code_expiry` 验证数字反例和历史引用，组件测试验证多码需点选。
- AC-0003：TICK-VALID，re_verified。`.scratch/verify_reload.cjs:20-28` 核对刷新恢复遮码，`verification_codes.test.tsx:8-37` 核对无预写、错误不回显及不持久化，本地提取路径无联网或日志。
- AC-0004：TICK-VALID，re_verified。`test_recent_across_enabled_inboxes` 核对正文补齐前后结果，`verification_codes.tsx:11` 空候选不展示入口。
- AC-0005：TICK-VALID，re_verified。`test_recent_across_enabled_inboxes` 独立于列表分页查询两账号，核对顺序和停用后结果。
- AC-0006：TICK-VALID，re_verified。双账号测试与 `test_confirmed_alias_requires_unique_visible_match` 覆盖同来源分别保留和地址回退，`verification_codes.tsx:39-45` 展示来源、时间和复制操作。
- AC-0007：TICK-VALID，re_verified。`test_dates_quoted_html_and_repeated_code_expiry` 和 `test_quoted_html_and_ambiguous_periods` 区分明确及无关时限，聚合与单封共用选择组件，实测刷新后同步遮码。
- AC-0008：TICK-VALID，re_verified。`full_stack.spec.ts:805-808` 核对原信主题、正文与候选，双账号测试验证未读、停用和移除。

coverage = 8 / 8

verdict: PASS
