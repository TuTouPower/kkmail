---
tid: "t0106"
slug: "unified_egress_security_boundary"
title: "统一出站网络强制安全边界与端点校验"
kind: "entry"
created_at: "2026-11-30T16:57:20+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0106_unified_egress_security_boundary"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "4846e00d7d77a0b09a0c6122b0fdaceb457760e8"
spec_source_sha: "4846e00d7d77a0b09a0c6122b0fdaceb457760e8"
depends_on: "t0110"
conflicts_with: "t0110"
spec: "account_connection,inbox_ui_and_search"
note: "来源：2026-11-30 十天累计改动审阅；出站策略可选、直连回退、代理目标规范化与端点配置校验缺口"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

### 规格审阅处置（2026-11-30，基线 f6010a33）

- X01：采纳。t106 依赖 t110 作为共享 full PG 基线，t110 未合入前不宣称 full PG 全绿。
- X02：采纳。t106 与 t110 登记冲突（settings_store/translation service 相邻）。
- X03：采纳。测试策略写明 full PG、test_cmd、blackbox_verify 的命令与取证口径。
- 106-01：采纳。选择把所有 HTTP(S) 调用点（含远程图片代理）纳入统一网关；图片使用 direct-only 策略配置，不再保留第三套出站实现。
- 106-02：采纳。明确直连/SOCKS5 本地解析、CONNECT/SOCKS5h 代理解析信任边界、策略不满足时 fail-closed，以及代理优先级与 allow CIDRs。
- 106-03：采纳。增加每跳重定向校验、跨源 Authorization 剥离、非法端口、存量 DB/环境端点与静态/建连双层校验。
- 106-04：采纳。选择拒绝全部 SVG（415），不实现允许子集，不保留静态扫描放行路径；同步修订 active spec。
- 106-05：采纳。补 TLS 成功/名称不符/自签失败三对照；隧道使用可判定时限并覆盖内侧 EOF、外侧 EOF、重复关闭资源计数。
- 未采纳项：无。

### 实施（2026-11-30）

- 统一网关：`urlopen_outbound` 删除 stdlib 回退与 `_urlopen_fn` 旁路，只接受 http(s)；静态拒绝 userinfo、非法端口、私网字面量与非规范数字 IPv4，重定向逐跳重新校验并在跨源跳转剥离 `Authorization`。OAuth、翻译、Graph HTTP、远程图片代理全部走该网关。
- 配置权威：`MailCoreConfig` 新增标准代理快照与 `proxy_allow_cidrs`；`net` 层不再直读 `os.environ`，超时/私网/CIDR 来自程序化配置。代理优先级与 `proxy_mode=direct` 保持既定顺序。
- 代理边界：直连与 socks5 校验全部解析地址；CONNECT/SOCKS5h 支持 `require_local_address_validation` fail-closed；`127.1`、十进制/十六进制/八进制/尾点数字 IPv4 统一拒绝。
- 远程图片：`fetch_safe_remote_image` 改为 direct-only 网关注入，保留 token、大小、MIME、标准端口与 3 跳限制；SVG 一律 415，删除静态扫描。active spec 同步移除 SVG 放行。
- 翻译端点：`update_public_settings` 与 `TranslationService` 创建/使用共用 `validate_http_url`；静态非法与“解析到私网”使用不同异常，非法配置不发起出站请求。
- TLS/隧道：`DialedIMAP4_SSL` 无显式上下文时创建 `ssl.create_default_context()`；HTTPS 代理泵线程写侧 30s 有界超时，任一侧 EOF/失败关闭 peer/outer，重复关闭安全。
- 测试：扩展 `test_net_outbound.py`、`test_net_resilience.py`、`test_remote_image_proxy.py`、`test_translation_service.py`、`test_settings_store.py`、`test_config.py`，覆盖 AC-001..AC-007、AC-009、AC-010；`test_all_http_call_sites_use_the_unified_gateway` 守护单出口；`test_net_modules_do_not_read_os_environ_directly` 守护配置权威。
- 旧测试处置：SVG 静态扫描与 `_connect_with_fallback` 的测试随对应实现整体删除（本 task 明确改为 SVG 全拒、图片不再保留独立出站实现），删改理由见本段；OAuth/翻译测试的 `urllib.request.urlopen` 注入改为生产网关调用点注入，属于实现架构变化的测试适配；远程图片 SSRF 断言由被删独立实现的错误文本改为统一网关的错误文本。
- 文档：新增 `docs/blueprint/decisions/20261130_single_egress_security_boundary.md`，更新 architecture/conventions/testing、account_connection 与 inbox_ui_and_search spec。

### 全量 PG 取证与失败定性（2026-12-01）

- `04:58` 全量 run（isolated compose project/ports，避开其他 worktree 默认端口冲突）：2535 passed、6 failed、4 skipped。
- 6 个失败逐项定性为测试夹具隔离伪失败，非本 task 代码问题：
    - `test_backup_restore_drill_live.py` 2 例：`scripts/test_pg_client/pg_dump` 硬编码容器名 `kkmail_test-postgres-1`，isolated 项目容器名为 `kkmail_test_t106_gate-postgres-1`，报 `No such container`。
    - `test_imap_protocol_suite.py` 4 例：套件硬编码 `MAIL_CORE_IMAP_PORT` 默认 1143，而 runtime 会剥离 `MAIL_CORE_*` 环境变量，isolated 容器映射到 1153，连接被拒。
- 官方默认项目全量 run 多次被其他 worktree 的共享 `kkmail_test` 会话 reaper 中途关闭容器打断（数据库 `shutting down`），不属于产品失败。
- 干净窗口用官方默认项目/端口复跑上述 6 例：`6 passed, 2539 deselected in 20.88s`（run `2b8001351c754a13bd8dd5644b412950`，stage=tests passed），确认备份恢复与 IMAP 协议套件在真实默认夹具下全部通过。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round 1 (2026-12-01T02:03:30+08:00)

code reviewer PASS（4 minor），test reviewer PASS（5 minor）。

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0106_code_f0001|minor|已修|架构/约定 blueprint 的 SVG 静态扫描放行描述改为全拒 415|docs/blueprint/architecture.md、docs/blueprint/conventions.md|
|t0106_code_f0002|minor|遗留|URL 校验函数复杂度收敛属纯结构重构，行为已由 t106 测试锁定|t0236|
|t0106_code_f0003|minor|已修|远程图片 URL 端口越界转为 SSRFSecurityError，避免 500|src/mail_core/security/remote_image_proxy.py|
|t0106_code_f0004|minor|已修|翻译目标被拒时返回固定文案，不回显内部解析地址|src/mail_core/translation/service.py|
|t0106_test_f0001|minor|已修|新增 per-attempt 超时行为级断言|tests/mail_core/test_net_outbound.py|
|t0106_test_f0002|minor|已修|新增存量 DB 非法翻译端点使用端 503 且零出站测试|tests/mail_core/test_translation_api.py|
|t0106_test_f0003|minor|已修|SVG 集成测试改用真实 validate_remote_url 与标准端口路由|tests/mail_core/test_remote_image_proxy.py|
|t0106_test_f0004|minor|已修|新增 SOCKS5 混合 DNS 全地址校验用例|tests/mail_core/test_net_resilience.py|
|t0106_test_f0005|minor|已修|autouse 隔离清理 MAIL_CORE_ALLOW_PRIVATE_HOSTS|tests/conftest.py|

### Round 2 (2026-12-01T03:00:00+08:00)

code/test 双 reviewer 重审 PASS，零新 finding；Round 1 的 8 条已修 finding 均以当前 diff 复核确认消除，f002 按计划转 p118。

Round 2 零 finding。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：全量 PG 有效用例 2541 passed（isolated 全量 2535 passed + 6 个项目隔离伪失败用例在官方默认容器/端口复跑 6 passed；4 skipped）；`test_cmd`（模板 389 passed/1 skipped、前端 661 passed + tsc + build、桌面 packaged smoke、敏感扫描 0 违规）全通过；定向网络/图片/翻译/设置测试通过
- 黑盒：`npm --prefix src/frontend run test:e2e` → 29 passed
- review：full code/test reviewer Round 1 PASS（9 minor，8 已修 + f002→p118），Round 2 重审 PASS 零新 finding（`task.py review-status` overall=PASS, round=2）
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 出站 HTTP(S) 统一为 `urlopen_outbound` 单网关：OAuth、翻译、Graph/HTTP、远程图片代理均强制策略；图片 direct-only；非 http(s)/userinfo/非法端口/非规范数字 IPv4/私网字面量静态拒绝，重定向逐跳校验并剥离跨源 Authorization。
- 配置收口到 `MailCoreConfig`，net 层不再直读环境变量；代理优先级、CIDR 放行、程序化超时与私网开关均有参数化/注入测试。
- `DialedIMAP4_SSL` 默认安全 TLS；HTTPS 代理泵线程写侧有界超时并双侧回收；SVG 全拒 415，active spec 同步。
- 遗留：无。

### 长期文档闭环

- specs_index: 已登记 `account_connection`、`inbox_ui_and_search` 的 front matter `tasks`。
- 新增 `docs/blueprint/decisions/20261130_single_egress_security_boundary.md`；更新 `architecture.md`、`conventions.md`、`testing.md`、`src/mail_core/README.md`、`config/.env.example`。
- 无正式 spike、无遗留 finding。
