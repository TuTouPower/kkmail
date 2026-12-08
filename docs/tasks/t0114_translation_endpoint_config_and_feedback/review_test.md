# Task review t114（reviewer_focus: 测试）

- task：`t114_translation_endpoint_config_and_feedback`
- spec：`docs/tasks/t114_translation_endpoint_config_and_feedback/task.md`
- diff_anchor：`b7ece98110e55e12284f5a6684e9d572345b4ac8`
- target：`git diff b7ece98110e55e12284f5a6684e9d572345b4ac8`
- round：1
- reviewed_at：2026-12-05T05:28:00+08:00

reviewed_scope: b000bf52b9255f32

## Findings

本轮未发现需要立项阻断的测试缺陷（0 finding）。以下为三项核心维度的审查核验记录：

- **测试可信度（真实契约 vs Mock 边界）**：
    - `tests/mail_core/test_settings_store.py` 直接调用真实的设置校验与规范化逻辑，仅在边界层观测 `session.add.call_count == 0` 与 `socket.getaddrinfo` 零调用以证明失败路径「零写入、零出站」，未 mock 被测规范化或安全校验函数本身。
    - `tests/mail_core/test_translation_service.py` 同时提供真实 `ThreadingHTTPServer` 用例与基于 `socket.socketpair()` 的协议栈测试，后者驱动真实 `urlopen_outbound -> dial_tcp -> OutboundSecurityPolicy -> BaseHTTPRequestHandler` 链路及 FastAPI `TestClient` 路由（`/api/mail/translation/limits`、`/api/mail/messages/{id}/translate`），在沙盒禁绑 TCP 端口约束下依然覆盖了真实字节流协议栈与安全策略闭环，而非退化为 mock 出站客户端。
    - `src/frontend/src/components/SettingsModal.test.tsx` 挂载完整 `SettingsPage` 多卡片树并通过真实 DOM 交互断言 `.settings-feedback` 节点归属与数量；`src/frontend/src/lib/translationProvider.test.ts` 验证真实 403 `translation_private_target_blocked` 响应体的错误透出契约。
- **AC 覆盖度**：`AC-0001` 至 `AC-0006` 均有单元、协议栈路由集成与前端组件用例交叉覆盖；spec 声明的「有意不测」（真实多厂商推理端矩阵、多用户 SSRF 分级、翻译质量与多语言）边界清晰，未侵蚀核心安全与契约覆盖。
- **危险模式与改测方向扫描**：全量测试改动未见恒真断言、静默删减断言、`.skip`/`.only` 残留或弱化失败条件；`test_settings_store.py` 整体移除 2 个旧契约用例并附明确注释说明旧契约（`/v1` 不自动补全、报错为英文 `SSRF protection`）已被 `t114` 新契约取代，同时新增 4 组参数化/边界测试，完全符合 TDD 旧契约替换规范。

## 结论

- **改测方向复核**：合规。`test_settings_store.py` 删除的 `test_update_settings_rejects_invalid_translation_endpoint` 与 `test_update_settings_normalizes_valid_translation_endpoint` 均属于旧产品契约，采用整函数替换并附书面理由，新用例对 URL 变体、语法错误、未知路径、中文可操作报错及零写入/零 DNS 解析的断言严密度显著高于旧测。
- **本轮新发现**：0 项阻断或需入表缺陷。
- **未进表的提示**：`tests/mail_core/test_translation_api.py` 中的 `@_db_required` 端到端用例与 `test_translation_service.py` 中的 `ThreadingHTTPServer` 真 TCP 绑定用例受实施环境 Seatbelt 沙盒限制尚未在宿主机实跑，尽管 `socket.socketpair()` 已在沙盒内等价验证了 HTTP 协议栈与 FastAPI 路由逻辑，建议在非沙盒宿主环境补跑一次完整 PG 套件以闭环运行时证据。
- **总体判断**：测试设计与实现扎实，针对沙盒网络受限场景采用 `socket.socketpair()` 穿透真实 `urlopen_outbound` 与 `OutboundSecurityPolicy` 的做法保证了高可信度，私网放行隔离性（IMAP / 远程图片 / OAuth 全局默认策略不受影响）与 fail-closed 行为均得到严格验证，准予通过。
- **系统性 follow-up**：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。静态复核 `test_t114_normalizes_translation_endpoint_variants` 7 组参数化输入输出断言及 `SettingsModal.test.tsx`、`test_translation_api.py` 保存后规范化 `/v1/chat/completions` 回显断言，覆盖全部要求变体。
- AC-0002：TICK-VALID，re_verified。静态复核 `test_t114_rejects_invalid_endpoint_syntax_without_outbound` 与 `test_t114_rejects_unrecognized_translation_endpoint_paths_without_outbound`，确认非法语法与未知路径均抛可操作 `ValueError` 且 `session.add` 与 `socket.getaddrinfo` 零调用。
- AC-0003：TICK-VALID，re_verified。静态复核 `test_t114_private_endpoint_rejected_with_actionable_chinese_until_allowed` 与 `SettingsModal.test.tsx`，确认默认关闭时拒绝私网/回环地址、返回含「允许私有/回环端点」的中文提示且零入库零出站。
- AC-0004：TICK-VALID，re_verified。静态复核 `test_translation_service.py`（`socketpair` 真实协议栈 + 路由及 `ThreadingHTTPServer`）、`SettingsModal.test.tsx` 与 `translationProvider.test.ts`，确认开启后可保存持久化并完成本地翻译，关闭后路由返回 403 `translation_private_target_blocked`、前端透出可区分中文错误且零出站。
- AC-0005：TICK-VALID，re_verified。静态复核 `test_translation_service.py` 两项集成测试，确认翻译私网开关开启时 `validate_imap_host`、`fetch_safe_remote_image` 与 `OutboundSecurityPolicy.from_config` 仍按全局默认策略拒绝私网与回环目标。
- AC-0006：TICK-VALID，re_verified。静态复核 `SettingsModal.test.tsx` 多卡片同屏交互断言，确认时间与同步、远程图片放行、翻译服务三张卡片触发反馈时仅当前卡片渲染唯一 `.settings-feedback` 节点且跨卡零重复。
- AC-0007：TICK-VALID，trust_prior。审查会话采信实施轮前端全量门禁、后端 94 项单测/`socketpair` 协议栈测试、OpenAPI 与模板契约实跑通过记录，`@_db_required` PG 套件与真 TCP 绑定测试已完成代码静态核验并待宿主非沙盒环境复跑。

coverage = 6 / 7

verdict: PASS
