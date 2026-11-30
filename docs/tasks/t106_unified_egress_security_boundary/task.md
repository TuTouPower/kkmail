# Task spec

## 背景

t089 建立统一出站 Dialer 后仍保留两条传输路径：`urlopen_outbound` 仅在存在代理或环境代理命中时走自定义 opener，无代理直连回退到 stdlib `urlopen`；`security_policy` 因此是调用方可选参数，不是出站不变量。结果是直连 HTTP 完全绕过 SSRF 策略与建连预算，`file://` 也能被读取；`translation_endpoint` 来自可写设置却没有 scheme/host 校验，成为新的绕过入口。代理目标校验只用 `ipaddress.ip_address()`，`127.1`、`2130706433`、`0x7f000001` 等系统解析器可接受的写法会漏过；导出的 `DialedIMAP4_SSL` 默认继承 stdlib 不校验证书的 TLS 上下文；HTTPS 代理泵线程写侧无超时；远程图片 SVG 扫描只覆盖部分事件属性与外部引用；`MailCoreConfig` 的出站超时与私网开关没有运行时消费者。

根因不是若干独立漏点，而是出站安全策略被建模成“某些路径的可选参数”，而不是唯一出口的强制不变量；目标规范化、TLS、代理、超时与端点校验分散在多个模块。按开发铁律，彻底移除旁路传输与第二套环境读取，让所有出站流量经过同一个强制安全网关；不保留兼容层。

## 契约区

### 范围

- 统一 `urlopen_outbound`：http/https 无论是否配置代理都经 `dial_stream` 与同一 opener；删除 http(s) 的 stdlib 回退；非 http/https scheme 一律拒绝。
- `OutboundSecurityPolicy` 变为强制策略：默认拒绝私网/回环（显式允许除外），直连 DNS Pin-IP 与代理目标校验使用同一规范化实现；数字缩写 IPv4 规范化或拒绝。
- 翻译端点：设置写入与服务创建共用同一 URL/目标校验；拒绝 `file://`、userinfo、非法端口；私网/回环仅按显式配置放行。
- 安全 TLS 默认：`DialedIMAP4_SSL` 无显式上下文时创建 `ssl.create_default_context()`，禁止无校验默认。
- HTTPS 代理隧道：泵线程写侧使用有界超时；任一侧 EOF/关闭时同时关闭 peer/outer 套接字并让线程退出。
- 远程图片 SVG：改为可证明安全的允许清单校验，拦截 `@import`、带 scheme 的 `url(...)`、全部 `on*` 事件属性；无法保证安全时直接拒绝 SVG。
- 配置单一权威：`outbound_connect_timeout_s`、`outbound_per_attempt_timeout_s`、`allow_private_hosts` 由 net 层实际消费；net 层不再直接读 `os.environ`，环境读取只留在 config loader。

### 非范围

- IMAP 协议解析、同步状态机与账户健康语义。
- 代理认证 UX、代理供应商兼容性扩展。
- 远程图片代理的协议与缓存策略，仅收紧 SVG 校验。
- 部署网络拓扑与容器网络。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNN`。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [ ] AC-001：无代理直连的 http(s) 请求也经过统一出站网关并强制 `OutboundSecurityPolicy`；默认策略下访问 `http://127.0.0.1` 返回安全错误而不是实际拨号；`file://` 与其它非 http(s) scheme 被拒绝。
- [ ] AC-002：代理目标校验拒绝 `127.1`、`2130706433`、`0x7f000001`、`0177.0.0.1` 等非规范 IPv4 写法，同时保留合法点分四段地址与域名；直连与代理路径判定一致。
- [ ] AC-003：翻译端点设置在写入与服务创建时执行同一校验：拒绝 `file://`、含 userinfo 的 URL 与非法 scheme；私网/回环地址只有显式允许时才可用；非法配置不会发起任何出站请求。
- [ ] AC-004：`outbound_connect_timeout_s`、`outbound_per_attempt_timeout_s`、`allow_private_hosts` 通过程序化配置注入后真实改变拨号行为；net 层不存在绕过它们的环境变量直读。
- [ ] AC-005：`DialedIMAP4_SSL(host)` 未显式传入上下文时执行证书链与主机名校验；测试用自签名证书在无显式信任时连接失败。
- [ ] AC-006：HTTPS 代理隧道在代理停止读取且内层关闭后，泵线程在有限时间内退出，peer/outer 套接字均关闭；重复压力运行不累积线程或 fd。
- [ ] AC-007：SVG 校验拒绝含 `@import`、带 scheme 的 CSS `url(...)`、`onbegin`/`onfocus` 等事件属性的载荷；安全 SVG 仍可代理返回。
- [ ] AC-008：后端完整 PG 套件、网络定向测试与项目门禁全量通过。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- 全部 AC 可自动测试。AC-006 使用假套接字或受控代理模拟停止读取，断言线程退出与 fd 关闭；AC-005 使用测试自签名证书。

## 上下文区

- 关联 spec：docs/specs/account_connection.md
- 来源：2026-11-30 十天累计改动审阅（`8b183109..d3d2df8a`）；已实测 `urlopen_outbound("file:///etc/hosts")` 成功读取、`validate_target_for_proxy("127.1")` 返回原值、`StructuredFailure` 与翻译输入拒绝行为。

### 有意不测

- 真实公网代理供应商与真实证书链：由 AC-005 的受控证书与现有网络测试替代。
- 浏览器端远程图片渲染：SVG 只在服务端代理边界验证。

### 测试策略

- 新增/扩展 `tests/mail_core/test_net_outbound.py`、`test_net_resilience.py`：直连策略、scheme 拒绝、数字 IPv4、配置注入、TLS 默认、隧道清理、SVG 载荷。
- 设置层测试覆盖 `update_public_settings` 与翻译服务构造的端点拒绝。
- 配置测试断言 net 模块不再读取 `os.environ`。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 无。现网调用点与传输契约已在仓库内核实。

### 风险与回退

- 风险：统一直连网关可能改变现有无代理环境的超时/错误类型；SVG 收紧可能拒绝历史邮件中的合法图片；私网显式放行配置若语义不清会误伤本地推理端点。
- 回退：撤回实现 commit，恢复 t089 的出站实现；配置键与设置端点保持原值，用户数据不受影响。

### 依赖与约束

- 无外部依赖。
- 安全约束：默认拒绝私网/回环；不得为兼容历史行为保留无策略直连；端点校验必须在设置写入与服务调用两处共同生效。

### Finalization 时更新的 blueprint

- `docs/blueprint/decisions/YYYYMMDD_single_egress_security_boundary.md`：记录单出口强制策略、数字 IPv4 规范化与端点校验决策。
- `docs/blueprint/architecture.md`：出站网络单一网关与 TLS/代理职责。
- `docs/blueprint/conventions.md`：安全基线新增“无旁路传输、端点必须经策略校验”。
