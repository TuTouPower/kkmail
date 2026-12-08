# Task spec

## 背景

t089 建立统一出站 Dialer 后仍保留两条传输路径：`urlopen_outbound` 仅在存在代理或环境代理命中时走自定义 opener，无代理直连回退到 stdlib `urlopen`；`security_policy` 因此是调用方可选参数，不是出站不变量。直连 HTTP 完全绕过 SSRF 策略与建连预算，`file://` 也能被读取；远程图片代理又自行解析 DNS、审查全部地址、直连并处理 TLS/重定向，完全没有经过 `urlopen_outbound` 或 `dial_stream`，形成第三套出站实现。代理目标校验只用 `ipaddress.ip_address()`，`127.1`、`2130706433`、`0x7f000001` 等系统解析器可接受的写法会漏过；HTTP CONNECT/SOCKS5h 由代理解析域名，本地语法校验无法保证代理侧解析结果；重定向仍按首跳代理计算且每跳未重新校验；`translation_endpoint` 来自可写设置却没有 scheme/host 校验。导出的 `DialedIMAP4_SSL` 默认继承 stdlib 不校验证书的 TLS 上下文；HTTPS 代理泵线程写侧无超时；远程图片 SVG 静态扫描只覆盖部分事件属性与外部引用；`MailCoreConfig` 的出站超时与私网开关没有运行时消费者。

根因不是若干独立漏点，而是出站安全策略被建模成“某些路径的可选参数”，而不是所有出口的强制不变量；目标规范化、代理信任边界、重定向、TLS、超时与端点校验分散在多个模块或完全缺失。按开发铁律，把所有 HTTP(S) 出站调用点（OAuth token、翻译、Graph/HTTP provider、远程图片代理）纳入同一强制网关；图片保留固定直连语义但作为网关的 direct-only 策略配置，不再保留第三套实现。无旁路、无兼容层。

## 契约区

### 范围

- 统一出站网关：所有 HTTP(S) 调用点经同一 opener/dialer 与强制 `OutboundSecurityPolicy`；删除 http(s) 的 stdlib 回退；非 http/https scheme 一律拒绝。远程图片代理使用 direct-only 策略配置（禁止任何代理、校验全部解析地址、限制重定向/大小/MIME），业务 MIME 与缓存策略不扩展。
- 目标校验：直连与 SOCKS5 校验所有解析地址；HTTP CONNECT/SOCKS5h 明确为“代理解析”模式，只允许显式受信代理、拒绝私网/回环语法目标与非规范数字 IPv4；需要本地地址保证的策略在这些模式下 fail-closed。数字缩写 IPv4 规范化或拒绝。
- 重定向：每一跳重新校验 scheme、host、port、代理与安全策略；跨源重定向剥离 `Authorization`；非法端口/降级 scheme 拒绝。
- 翻译端点：设置写入与服务创建共用同一静态 URL 校验与建连时地址校验；拒绝 `file://`、userinfo、非法端口；私网/回环仅按显式配置放行；存量 DB/环境端点在使用时同样 fail-closed。
- 配置单一权威：`outbound_connect_timeout_s`、`outbound_per_attempt_timeout_s`、`allow_private_hosts` 由 net 层实际消费；明确账号级 explicit proxy、`MAIL_CORE_OUTBOUND_PROXY`、标准环境代理、`NO_PROXY`/`MAIL_CORE_NO_PROXY`、`proxy_mode=direct`、`MAIL_CORE_PROXY_ALLOW_CIDRS` 的优先级；net 层不再直接读 `os.environ`。
- 安全 TLS 默认：`DialedIMAP4_SSL` 无显式上下文时创建 `ssl.create_default_context()`，禁止无校验默认。
- HTTPS 代理隧道：泵线程写侧使用有界超时；任一侧 EOF/关闭时关闭 peer/outer 套接字；重复关闭不泄漏线程/fd。
- SVG：本 task 直接拒绝所有 SVG（415），不实现允许子集，不保留静态扫描放行路径；同步修订 active spec 的 MIME/415 契约。

### 非范围

- IMAP 协议解析、同步状态机与账户健康语义。
- 代理认证 UX、代理供应商兼容性扩展。
- 远程图片大小上限、缓存策略与正文图片提取规则。
- 部署网络拓扑与容器网络。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：OAuth token、翻译、Graph/HTTP provider、远程图片代理全部经统一出站网关并强制 `OutboundSecurityPolicy`；无代理直连访问 `http://127.0.0.1` 返回安全错误而不是实际拨号；`file://` 与其它非 http(s) scheme 被拒绝；图片路径仍保持 direct-only（不使用任何代理）。
- [x] AC-0002：代理模式按信任边界验收：直连与 SOCKS5 校验全部解析地址；HTTP CONNECT/SOCKS5h 只允许显式受信代理，拒绝私网/回环语法目标与非规范 IPv4；需要本地地址保证的策略在代理解析模式下 fail-closed。受控 DNS/代理分别覆盖直连、SOCKS5、CONNECT、SOCKS5h。
- [x] AC-0003：翻译端点设置在写入与服务创建时执行同一静态校验：拒绝 `file://`、含 userinfo 的 URL 与非法 scheme/端口；存量 DB/环境端点在使用时同样拒绝非法目标；非法配置不会发起任何出站请求。
- [x] AC-0004：`outbound_connect_timeout_s`、`outbound_per_attempt_timeout_s`、`allow_private_hosts` 通过程序化配置注入后真实改变拨号行为；账号级 explicit proxy、`MAIL_CORE_OUTBOUND_PROXY`、标准环境代理、`NO_PROXY`/`MAIL_CORE_NO_PROXY`、`proxy_mode=direct`、`MAIL_CORE_PROXY_ALLOW_CIDRS` 的优先级有参数化测试；net 层不存在绕过配置的环境变量直读。
- [x] AC-0005：`DialedIMAP4_SSL(host)` 未显式传入上下文时执行证书链与主机名校验；受信且名称匹配成功、受信但名称不符失败、非受信自签失败三种对照均覆盖。
- [x] AC-0006：HTTPS 代理隧道在代理停止读取且任一侧关闭后，泵线程在可判定时限内退出，peer/outer 套接字均关闭；内侧先 EOF、外侧先 EOF、重复关闭三种场景下线程与 fd 计数不增长。
- [x] AC-0007：所有 SVG 响应返回 415，服务端不再调用 SVG 静态扫描或放行 SVG；active spec 的 MIME 支持列表与 415 契约同步更新。
- [x] AC-0008：后端完整 PG 套件、网络定向测试与项目门禁全量通过；门禁命令与取证口径按 `docs/blueprint/testing.md` 与本 task 测试策略执行。
- [x] AC-0009：重定向每一跳重新校验 scheme/host/port/代理/安全策略；跨源重定向剥离 `Authorization`；非法端口或 https→http 降级被拒绝；首跳合法、后续跳非法的请求不完成最终连接。
- [x] AC-0010：设置写入与使用端区分静态 URL 校验和建连时地址校验；静态合法但解析到私网的存量端点在使用时返回安全错误且无实际拨号；两类错误可区分。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- 全部 AC 可自动测试。AC-0002 使用受控 DNS 与本地假代理；AC-0005 使用显式允许回环的 TLS 夹具与测试自签证书，避免默认私网策略先拒绝；AC-0006 使用假套接字或受控代理模拟停止读取；AC-0009 使用受控重定向服务器。

## 上下文区

- 关联 spec：docs/specs/account_connection.md
- 来源：2026-11-30 十天累计改动审阅（`8b183109..d3d2df8a`）；已实测 `urlopen_outbound("file:///etc/hosts")` 成功读取、`validate_target_for_proxy("127.1")` 返回原值、远程图片路径不经过统一网关。Codex 审阅 106-01..106-05 已纳入本规格（见 progress.md「规格审阅处置」）。

### 有意不测

- 真实公网代理供应商与真实证书链：由受控代理、受控 DNS 与测试证书替代。
- 真实第三方图片服务器：用本地 HTTP/TLS fixture 验证 direct-only、重定向与 MIME/415 契约。
- 浏览器端远程图片渲染：只在服务端代理边界验证。

### 测试策略

- 门禁口径：后端 full PG 用 `scripts/run-mail-core-tests.sh run`；模板/前端/桌面/敏感扫描用 `docs/blueprint/testing.md` 的 `test_cmd`；黑盒用 `blackbox_verify`。未执行项必须在 `progress.md` 记录命令、跳过原因与替代证据。
- 扩展 `tests/mail_core/test_net_outbound.py`、`test_net_resilience.py`：全部调用点、直连策略、scheme/端口、数字 IPv4、代理模式矩阵、重定向、配置优先级、TLS 默认、隧道清理。
- 设置层测试覆盖 `update_public_settings`、翻译服务构造与存量 DB/环境端点的拒绝。
- 配置测试断言 net 模块不再读取 `os.environ`。
- 远程图片测试覆盖 direct-only 策略与 SVG 415。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 无。现网调用点、代理优先级与图片 direct-only 产品契约已在仓库内核实。

### 风险与回退

- 风险：图片路径纳入网关可能改变现有直连/重定向行为；CONNECT/SOCKS5h 的信任边界会限制部分代理部署；拒绝全部 SVG 属产品行为变更；统一直连网关可能改变无代理环境的超时/错误类型。
- 回退：撤回实现 commit，恢复 t089 的出站实现与图片独立路径；配置键与设置端点保持原值；SVG 恢复静态扫描并同步回退 spec。

### 依赖与约束

- 依赖 t110 作为共享 full PG 基线（翻译 API 测试签名修复）；t110 合入前不得宣称 full PG 全绿。
- 约束：默认拒绝私网/回环；不得为兼容历史行为保留无策略直连或第三套出站实现；图片必须 direct-only 且经同一目标校验；端点校验必须在设置写入与服务调用两处共同生效。

### Finalization 时更新的 blueprint

- `docs/blueprint/decisions/YYYYMMDD_single_egress_security_boundary.md`：记录单出口强制策略、代理信任边界、每跳重定向、数字 IPv4 规范化与端点校验决策。
- `docs/blueprint/architecture.md`：出站网络单一网关、图片 direct-only 策略与 TLS/代理职责。
- `docs/blueprint/conventions.md`：安全基线新增“无旁路传输、端点必须经策略校验、SVG 一律 415”。
- `docs/specs/inbox_ui_and_search.md`：远程图片 MIME 支持列表移除 SVG，415 契约为全拒。
