# Task spec

## 背景

`t0244` Round 2 代码审阅遗留（`t0244_code_f0007`，`minor`）：收件别名清洗与账户 OAuth 入口中存在多个圈复杂度 ≥ 15 的函数，校验规则、参数解析与编排分支混在同一函数内，后续改动容易遗漏分支：

- `src/mail_core/accounts/oauth_flow.py` `consume_oauth_flow_for_create`：一次性校验流程归属、过期、消费状态、intent、provider、分组、邮箱与离线凭据，并内联组装 provider 配置。
- `src/mail_core/mail/application/accounts.py` `update_account_app`：`prefetched_aliases` 的三元条件表达式混合 OAuth 与手动凭据两条路径。
- `src/mail_core/mail/domain/recipient_aliases.py` `_clean_addr_spec` / `extract_provider_aliases`：长度/字符/域段/本地段规则与 profile 字段遍历写在单一条件链中。

本 task 只做内部结构拆分，不改变任何别名业务规则、OAuth 协议或对外接口。

## 契约区

### 范围

- 将 `_clean_addr_spec` 的地址形态校验拆为长度/字符/本地段/域段的小型纯函数，由单一编排函数保持原有拒绝规则与返回语义。
- 将 `extract_provider_aliases` 的 profile 字段收集按来源拆为单一职责 helper，保持 `mail` / `userPrincipalName` / `otherMails` / `smtp:` proxyAddresses 的清洗、去重、剔除主邮箱与排序结果不变。
- 将 `consume_oauth_flow_for_create` 的流程校验与 provider 配置组装拆为清晰编排：流程归属/过期/消费态/intent/provider/分组校验、staged 凭据校验、配置合并分别落在独立 helper。
- 将 `update_account_app` 的 `prefetched_aliases` 解析提取为独立函数，保持「显式传入优先、无 OAuth 且带 access_token 时预取、其余为空」的既有语义与副作用时机。
- 拆分后各函数 McCabe 圈复杂度低于 15；不新增公开导出，不改变函数签名。

### 非范围

- 不修改收件别名清洗规则、去噪条件、故障兜底或 `fault_exempt` 语义。
- 不修改 OAuth 授权/交换协议、凭据存储结构、数据库 schema 或 Graph/IMAP 请求端点。
- 不新增功能、配置项或依赖。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [ ] AC-0001：OAuth 新建账户时，收件别名校验规则保持既有拒绝语义（控制字符、替换字符、空白、引号/括号/反斜杠/逗号/冒号/分号、域段 `/?#`、本地段与域段首尾点、连续点、超长地址均被拒绝），创建后账户 `recipient_addresses` 与拆分前一致；个人账号别名端点返回 400 时账户仍可创建。
- [ ] AC-0002：Graph 全量/增量同步与手动重新授权路径的别名提取结果不变：`mail`、`userPrincipalName`、`otherMails`、`smtp:` proxyAddresses 仍被清洗去重并剔除主邮箱，非 `smtp:` 方案与损坏字段被忽略；重复同步不重复产生 `account.updated`。
- [ ] AC-0003：`consume_oauth_flow_for_create`、`update_account_app`、`_clean_addr_spec`、`extract_provider_aliases` 拆分后对外 HTTP/OpenAPI 契约与既有调用签名不变，`t0244` 的别名/OAuth 单元与 PG 集成测试全部保持通过。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- 全部 AC 可自动测试：AC-0001 由 `test_t0244_recipient_aliases_unit.py` 与 `test_t0244_recipient_aliases_pg.py` 的清洗/创建用例验证；AC-0002 由 Graph 全量/增量同步与重新授权用例验证；AC-0003 由 `export_openapi.py --check` 与既有后端全量 PG 套件验证。

## 上下文区

- 关联 spec：docs/specs/account_connection.md
- 来源：`t0244` Round 2 review finding `t0244_code_f0007`

### 有意不测

- 不新增别名规则的正反例矩阵；现有 `t0244` 测试已覆盖规则边界，本 task 为无行为变化的内部拆分。

### 测试策略

- 纯重构：以既有 `t0244` 单测与 PG 集成测试作为行为基线，拆分后全量复跑；对新增 helper 的纯函数分支由既有边界用例间接覆盖。
- 用复杂度检查确认目标函数拆分后不再触发高圈复杂度门禁。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 无。别名规则、OAuth 流程与 Graph profile 字段均已在当前代码库与 `t0244` 测试中核实。

### 风险与回退

- 风险：拆分 OAuth 流程校验时若改变异常类型或抛出顺序，可能影响 API 错误状态码。
- 回退：纯内部重构，无数据库迁移；单次实现 commit 可整体 `git revert`。

### 依赖与约束

- 依赖：`t0244`（别名清洗规则与测试基线）。
- 冲突：无。
- 约束：single review；零行为变化、零接口变化、零新增依赖。

### Finalization 时更新的 blueprint

- 无长期 spec 变更：纯内部复杂度收敛，不改变对外行为，`specs_index: not_applicable: 纯内部重构无对外契约变化`。
