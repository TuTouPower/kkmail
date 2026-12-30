# Task review t0260（reviewer_focus: 代码）

- task：`t0260_verification_code_copy`
- spec：`docs/tasks/t0260_verification_code_copy/task.md`
- diff_anchor：`eee1c77475c66c1c13c9d5e02348b08338be76ca`
- target：`git diff eee1c77475c66c1c13c9d5e02348b08338be76ca`
- round：1
- reviewed_at：2026-12-30T13:22:45+08:00

reviewed_scope: 05363c827586ad80

## Findings

### t0260_code_f0001 - HTML 历史邮件旧码进入候选

- 严重度：important
- 锚点：AC-0002、AC-0004
- 位置：`src/mail_core/mail/application/verification_codes.py:63`、`src/mail_core/mail/domain/html_text.py:43`
- 问题：只有 HTML 正文 `<p>收到</p><div>From: A</div><p>OTP: 123456</p>` 时，无 blockquote 或 gmail_quote 标记。转换后各段拼成一行，行首引用规则无法命中 From，旧码进入三个复制入口。
- 建议：识别专用 HTML 提取保留段落边界，在折叠空白前切除历史区。

### t0260_code_f0002 - 点分日期年份被推荐

- 严重度：important
- 锚点：AC-0002、AC-0004
- 位置：`src/mail_core/mail/application/verification_codes.py:13`、`src/mail_core/mail/application/verification_codes.py:30`
- 问题：主题「验证码」，正文「2026.12.30」时，年份满足数字两侧边界，跨行间隔只有空白，所得唯一候选为 2026。
- 建议：校验完整日期跨度并排除重叠候选，保留普通验证码末尾句号。

### t0260_code_f0003 - 失败提示与删除确认回显验证码

- 严重度：important
- 锚点：AC-0003
- 位置：`src/frontend/src/components/MessageList.tsx:585`、`src/frontend/src/components/MessageList.tsx:367`、`src/frontend/src/components/MessageReader.tsx:269`
- 问题：关闭隐藏，批量操作含「OTP: 001234」主题邮件失败，错误提示内重试按钮直接显示验证码。开启隐藏后，列表与阅读器删除确认仍直接插入原始主题。
- 建议：错误区域无条件遮码，删除确认遵循隐藏设置。

### t0260_code_f0004 - 主题与正文重复同码时丢失明确有效期

- 严重度：important
- 锚点：AC-0007
- 位置：`src/mail_core/mail/application/verification_codes.py:38`
- 问题：主题 `OTP 001234`，正文 `OTP 001234. Valid for 5 minutes.`。去重后 partition 只取首次出现，时限前额外存在正文 OTP 和数字，无法通过相邻性检查。
- 建议：按实际匹配位置检查时限，再对复制候选去重。

## 结论

- 本轮新发现：4 条。静态核对安全、正确性、契约、性能、架构、健壮性、文档与规格，未执行测试。
- 未进表的提示：净增超阈值文件为 `src/mail_core/api/mail.py` 1132 行、`src/frontend/src/api/queries.ts` 686 行、`src/frontend/src/components/MessageList.tsx` 720 行、`src/frontend/src/components/MessageReader.tsx` 451 行、`tests/e2e/full_stack.spec.ts` 804 行。生成契约排除。identify 手算 CC 约 14，建议拆出时限判断。
- 总体判断：引用、日期、隐私与有效期问题阻断验收。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/mail_core/api/mail.py:586`、`src/mail_core/api/mail.py:706` 共用提取器，`src/frontend/src/components/verification_codes.tsx:12` 按点击复制字符串并反馈。
- AC-0002：TICK-VOID，re_verified。f0001、f0002 确认历史引用和日期误报。
- AC-0003：TICK-VOID，re_verified。f0003 确认错误提示与删除确认泄露明文。
- AC-0004：TICK-VOID，re_verified。`src/mail_core/mail/application/verification_codes.py:66` 支持正文补齐，但 f0001、f0002 仍产生无可靠候选的复制入口。
- AC-0005：TICK-VALID，re_verified。`src/mail_core/mail/application/verification_codes.py:83` 按账号启用状态、有效收件箱、24 小时范围倒序独立查询。
- AC-0006：TICK-VALID，re_verified。`src/mail_core/mail/application/verification_codes.py:76` 按唯一已知地址回退，`src/frontend/src/components/verification_codes.tsx:39` 逐信展示来源、地址、时间与操作。
- AC-0007：TICK-VOID，re_verified。f0004 确认重复出现同码时遗漏明示时限。
- AC-0008：TICK-VALID，re_verified。`src/frontend/src/components/verification_codes.tsx:36` 刷新重查，按邮件 ID 打开原信，展开视图无已读写入。

coverage = 8 / 8

verdict: FAIL

## Round 2 (2026-12-30T13:36:22+08:00)

reviewed_scope: 20b6f0f0845f524e

### Findings

无新增。

### 结论

- t0260_code_f0001 已消除。`src/mail_core/mail/domain/html_text.py:24` 为识别保留段落边界，其他调用默认行为不变。`src/mail_core/mail/application/verification_codes.py:69` 启用该模式，From 引用可被行首规则切除。
- t0260_code_f0002 已消除。`src/mail_core/mail/application/verification_codes.py:26` 在候选扫描前排除年首、年尾两种点分日期。
- t0260_code_f0003 已消除。`src/frontend/src/components/MessageList.tsx:585` 失败提示强制遮码，`src/frontend/src/components/MessageList.tsx:367` 与 `src/frontend/src/components/MessageReader.tsx:269` 删除确认遵循隐藏设置。
- t0260_code_f0004 已消除。`src/mail_core/mail/application/verification_codes.py:37` 与第 44 行分别记录、遍历匹配位置，重复同码可取正文相邻时限。
- 本轮新发现：0 条。静态核对安全、正确性、契约、性能、架构、健壮性、文档与规格，未执行测试。
- 未进表的提示：净增超阈值文件为 `src/mail_core/api/mail.py` 1132 行、`src/frontend/src/api/queries.ts` 686 行、`src/frontend/src/components/MessageList.tsx` 720 行、`src/frontend/src/components/MessageReader.tsx` 451 行、`tests/e2e/full_stack.spec.ts` 809 行。排除生成契约。identify 圈复杂度约 14，建议独立处理时限。
- 总体判断：前轮四项阻断均已消除，未发现新增阻断。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/mail_core/api/mail.py:586`、`src/mail_core/api/mail.py:706` 共用识别结果，`src/frontend/src/components/verification_codes.tsx:12` 复制所选原始字符串并反馈。
- AC-0002：TICK-VALID，re_verified。`src/mail_core/mail/application/verification_codes.py:25` 排除引用和点分日期，数字还需通过边界与提示词校验，多个候选分别点击。
- AC-0003：TICK-VALID，re_verified。`src/frontend/src/components/verification_codes.tsx:19` 仅点击写入，失败提示无明文，f0003 路径已遮码，后端本地提取不访问远程资源。
- AC-0004：TICK-VALID，re_verified。`src/mail_core/mail/application/verification_codes.py:65` 按当前正文或已有摘要重新识别，`src/frontend/src/components/verification_codes.tsx:11` 无候选不渲染。
- AC-0005：TICK-VALID，re_verified。`src/mail_core/mail/application/verification_codes.py:87` 独立按启用账号、有效收件箱和 24 小时窗口倒序查询。
- AC-0006：TICK-VALID，re_verified。`src/mail_core/mail/application/verification_codes.py:80` 仅用唯一已知地址，否则回退主账号，`src/frontend/src/components/verification_codes.tsx:39` 按邮件 ID 展示来源、地址、时间与复制操作。
- AC-0007：TICK-VALID，re_verified。`src/mail_core/mail/application/verification_codes.py:44` 按明确相邻时限估算过期时间，`src/frontend/src/components/verification_codes.tsx:46` 复用同一隐藏与候选组件。
- AC-0008：TICK-VALID，re_verified。`src/frontend/src/components/verification_codes.tsx:36` 刷新重查有效记录，按 ID 打开原信，展开不写读状态。

coverage = 8 / 8

verdict: PASS

## Round 3 (2026-12-30T15:02:33+08:00)

reviewed_scope: e20a274d04081f61

### Findings

无新增。

### 结论

- t0260_code_f0001 仍已消除。`src/mail_core/mail/application/verification_codes.py:69` 保留 HTML 段落边界再判断引用。
- t0260_code_f0002 仍已消除。`src/mail_core/mail/application/verification_codes.py:26` 排除点分日期。
- t0260_code_f0003 仍已消除。`src/frontend/src/components/MessageList.tsx:585` 强制遮住失败项主题中的候选，列表与阅读器删除确认遵循显隐状态。
- t0260_code_f0004 仍已消除。`src/mail_core/mail/application/verification_codes.py:44` 逐个检查重复码对应的时限。
- 重开修复已核实。相对 `ed3692d8`，`src/frontend/src/store/mailStore.ts:169` 加载旧设置后强制隐藏，第 170 至 182 行保存字段不含显隐开关，保留其他界面设置。与 `docs/specs/inbox_ui_and_search.md:151` 一致。
- 本轮新发现：0 条。静态核对安全、正确性、契约、性能、架构、健壮性、文档与规格，未运行测试。
- 未进表的提示：净增超阈值文件为 `src/mail_core/api/mail.py` 1132 行、`src/frontend/src/api/queries.ts` 686 行、`src/frontend/src/components/MessageList.tsx` 720 行、`src/frontend/src/components/MessageReader.tsx` 451 行、`tests/e2e/full_stack.spec.ts` 809 行。生成契约排除。identify 圈复杂度约 14。
- 总体判断：刷新恢复隐藏，旧设置无法重新开启明文显示。未发现新增阻断。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/mail_core/api/mail.py:586` 与第 706 行共用提取器，`src/frontend/src/components/verification_codes.tsx:12` 按所选字符串复制并反馈。
- AC-0002：TICK-VALID，re_verified。`src/mail_core/mail/application/verification_codes.py:25` 过滤引用、日期和缺少提示词的数字，候选分别提供复制操作。
- AC-0003：TICK-VALID，re_verified。`src/frontend/src/store/mailStore.ts:121` 默认隐藏，第 169 行恢复时忽略旧显隐值，`src/frontend/src/components/verification_codes.tsx:19` 仅点击复制，失败显示通用提示。识别仅读本地数据。
- AC-0004：TICK-VALID，re_verified。`src/mail_core/mail/application/verification_codes.py:65` 依据当前正文或摘要提取，`src/frontend/src/components/verification_codes.tsx:11` 空候选无入口。
- AC-0005：TICK-VALID，re_verified。`src/mail_core/mail/application/verification_codes.py:87` 独立查询启用账号有效收件箱内最近 24 小时来信，按收信时间倒序。
- AC-0006：TICK-VALID，re_verified。`src/mail_core/mail/application/verification_codes.py:80` 仅采纳唯一已知地址，`src/frontend/src/components/verification_codes.tsx:39` 按邮件 ID 展示来源、地址、时间和复制操作。
- AC-0007：TICK-VALID，re_verified。`src/mail_core/mail/application/verification_codes.py:44` 依据明确时限估算过期时间，`src/frontend/src/components/verification_codes.tsx:46` 共用候选组件与临时显隐状态。
- AC-0008：TICK-VALID，re_verified。`src/frontend/src/components/verification_codes.tsx:36` 刷新时重新查询，按 ID 打开原信，展开不写入已读状态。

coverage = 8 / 8

verdict: PASS

## Round 4 (2026-12-30T15:04:09+08:00)

reviewed_scope: ee51e1cbdf72a688

### Findings

无新增。

### 结论

- t0260_code_f0001 已消除。`src/mail_core/mail/application/verification_codes.py:69` 保留段落边界供引用过滤。
- t0260_code_f0002 已消除。`src/mail_core/mail/application/verification_codes.py:26` 提取前排除点分日期。
- t0260_code_f0003 已消除。`src/frontend/src/components/MessageList.tsx:585` 对失败项强制遮码，两个删除确认均遵循显隐开关。
- t0260_code_f0004 已消除。`src/mail_core/mail/application/verification_codes.py:44` 从每个匹配位置判断明确时限。
- 本轮新发现：0 条。交付实现与第三轮一致。静态复核安全、正确性、契约、性能、架构、健壮性及文档与规格。`.scratch/e2e_t0260/combined.log` 记录 Chromium 点击显示后刷新，开关重新勾选，列表和近期记录恢复遮码。本轮仅查阅既有证据，未运行测试。
- 未进表的提示：净增超阈值文件为 `src/mail_core/api/mail.py` 1132 行、`src/frontend/src/api/queries.ts` 686 行、`src/frontend/src/components/MessageList.tsx` 720 行、`src/frontend/src/components/MessageReader.tsx` 451 行、`tests/e2e/full_stack.spec.ts` 809 行。排除生成契约。identify 圈复杂度约 14。
- 总体判断：旧显隐值无法覆盖默认隐藏状态，刷新证据与实现一致。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/mail_core/api/mail.py:586` 与第 706 行共用识别器，`src/frontend/src/components/verification_codes.tsx:12` 复制原始字符串并反馈结果。
- AC-0002：TICK-VALID，re_verified。`src/mail_core/mail/application/verification_codes.py:25` 过滤引用和日期，其他数字需匹配提示词，多个候选分别选择。
- AC-0003：TICK-VALID，re_verified。`src/frontend/src/store/mailStore.ts:169` 恢复状态强制隐藏，持久化字段排除开关，`src/frontend/src/components/verification_codes.tsx:19` 仅点击时复制，失败提示无明文。识别仅读本地内容。
- AC-0004：TICK-VALID，re_verified。`src/mail_core/mail/application/verification_codes.py:65` 依据现有正文或摘要识别，`src/frontend/src/components/verification_codes.tsx:11` 空候选不显示按钮。
- AC-0005：TICK-VALID，re_verified。`src/mail_core/mail/application/verification_codes.py:87` 独立查询启用账号有效收件箱内 24 小时来信并按收信时间倒序返回。
- AC-0006：TICK-VALID，re_verified。`src/mail_core/mail/application/verification_codes.py:80` 确认唯一地址或回退主账号，`src/frontend/src/components/verification_codes.tsx:39` 按邮件 ID 分别展示来源、地址、时间和复制入口。
- AC-0007：TICK-VALID，re_verified。`src/mail_core/mail/application/verification_codes.py:44` 校验明确时限，`src/frontend/src/components/verification_codes.tsx:46` 复用候选组件和临时显隐状态。
- AC-0008：TICK-VALID，re_verified。`src/frontend/src/components/verification_codes.tsx:36` 刷新重新查询有效记录，按 ID 打开原信，展开时无读状态写入。

coverage = 8 / 8

verdict: PASS

## Round 5 (2026-12-30T15:16:46+08:00)

reviewed_scope: a4b66eb6d9cefd31

### Findings

无新增。

### 结论

- t0260_code_f0001 已消除。`src/mail_core/mail/application/verification_codes.py:69` 保留 HTML 段落供引用过滤。
- t0260_code_f0002 已消除。`src/mail_core/mail/application/verification_codes.py:26` 提取前排除点分日期。
- t0260_code_f0003 已消除。`src/frontend/src/components/MessageList.tsx:585` 失败项强制遮码，删除确认按显隐设置遮码。
- t0260_code_f0004 已消除。`src/mail_core/mail/application/verification_codes.py:44` 逐个匹配位置检查时限。
- 相对 `6ad8af45`，实现仅改 `src/frontend/src/components/verification_codes.tsx:39` 记录分隔线。此前漏查未定义变量，本轮确认 `src/frontend/src/design-system/tokens.css:65` 与第 99 行分别定义深浅主题的 `--line`。`.scratch/e2e_t0260/reload.log:30` 至第 32 行记录 Chromium 浅色主题分隔线为 1px 实线，刷新后恢复遮码。深色主题仅静态核对。
- 本轮新发现：0 条。已静态复核安全、正确性、契约、性能、架构、健壮性与文档规格，未重跑测试。
- 未进表的提示：净增超阈值文件为 `src/mail_core/api/mail.py` 1132 行、`src/frontend/src/api/queries.ts` 686 行、`src/frontend/src/components/MessageList.tsx` 720 行、`src/frontend/src/components/MessageReader.tsx` 451 行、`tests/e2e/full_stack.spec.ts` 809 行。排除生成契约。identify 圈复杂度约 14。
- 总体判断：未定义 CSS 变量已修复，既有行为保持。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/mail_core/api/mail.py:586` 与第 706 行共用识别器，`src/frontend/src/components/verification_codes.tsx:12` 复制所选字符串并反馈。
- AC-0002：TICK-VALID，re_verified。`src/mail_core/mail/application/verification_codes.py:25` 过滤引用、日期与缺少提示词的数字，多个候选分别点击。
- AC-0003：TICK-VALID，re_verified。`src/frontend/src/store/mailStore.ts:169` 强制恢复隐藏且不保存开关，`src/frontend/src/components/verification_codes.tsx:19` 点击才复制，失败提示无明文，识别只读本地数据。
- AC-0004：TICK-VALID，re_verified。`src/mail_core/mail/application/verification_codes.py:65` 根据现有正文或摘要提取，`src/frontend/src/components/verification_codes.tsx:11` 无候选不显示入口。
- AC-0005：TICK-VALID，re_verified。`src/mail_core/mail/application/verification_codes.py:87` 独立查询启用账号有效收件箱 24 小时内来信，按收信时间倒序。
- AC-0006：TICK-VALID，re_verified。`src/mail_core/mail/application/verification_codes.py:80` 唯一确认地址以外回退主账号，`src/frontend/src/components/verification_codes.tsx:39` 按邮件 ID 分行展示来源、地址、时间与复制入口。
- AC-0007：TICK-VALID，re_verified。`src/mail_core/mail/application/verification_codes.py:44` 仅按明确时限估算过期时间，`src/frontend/src/components/verification_codes.tsx:46` 复用候选与显隐组件。
- AC-0008：TICK-VALID，re_verified。`src/frontend/src/components/verification_codes.tsx:36` 刷新重查有效记录，按 ID 打开原信，展开无已读写入。

coverage = 8 / 8

verdict: PASS
