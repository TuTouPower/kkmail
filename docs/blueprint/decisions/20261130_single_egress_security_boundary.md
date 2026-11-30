# 20261130 单一出站安全边界与端点校验

## 背景

t089 建立统一 Dialer 后仍保留“有代理走自定义 opener、无代理回退 stdlib `urlopen`”的双路径，`OutboundSecurityPolicy` 因此只是部分调用方的可选参数；直连 HTTP、非 HTTP scheme、远程图片代理各自形成旁路。代理目标校验依赖 `ipaddress.ip_address()`，系统解析器接受的 `127.1`、`2130706433`、`0x7f000001` 可绕过私网判断；重定向按首跳代理计算且不重新校验；`translation_endpoint` 可写入任意 scheme；`DialedIMAP4_SSL` 未显式建安全 TLS 上下文；HTTPS 代理泵线程写侧无超时；SVG 静态扫描天然不可穷举。

## 决策

1. **强制单出口**：所有 HTTP(S) 出站固定经 `mail_core.net.http_client.urlopen_outbound` → `dial_stream`。删除 stdlib `urlopen` 回退与调用方注入旁路；非 `http`/`https` scheme、userinfo、缺失/非法端口在静态解析阶段即拒绝。远程图片代理不再自行 DNS/TLS/重定向，改用同一网关并固定 `proxy_mode="direct"`，保留自身大小、MIME、重定向上限与 token 校验。

2. **代理信任边界**：直连与 `socks5` 在本地解析并校验全部地址后 Pin-IP 建连；`http`/`https` CONNECT 与 `socks5h` 属代理解析模式，目标只能做静态语法/私网字面量/非规范数字 IPv4 校验，代理端点本身按运维显式配置视为受信。`OutboundSecurityPolicy.require_local_address_validation=True` 时，代理解析模式一律 fail-closed，不假装完成本地地址校验。

3. **数字 IPv4 拒绝非规范写法**：`127.1`、十进制整数、十六进制、八进制与尾点写法在 `validate_hostname_syntax` 统一解析为规范地址并拒绝原拼写，避免“语法校验放行、系统解析器落到回环/私网”的分歧。

4. **每跳重定向**：通用重定向处理器对每一跳重新执行 scheme/端口/私网站点/代理选择与安全策略校验，禁止 `https → http` 降级；跨源跳转剥离 `Authorization`；代理在建连时按当前跳的 host/port 重新解析，不再沿用首跳结果。

5. **配置单一权威**：`MailCoreConfig` 承载 `outbound_connect_timeout_s`、`outbound_per_attempt_timeout_s`、`allow_private_hosts`、`proxy_allow_cidrs` 与标准代理环境快照；`net` 层只消费配置对象，不再直读 `os.environ`。优先级固定为 `proxy_mode=direct` → 账号显式代理 → `NO_PROXY`/`MAIL_CORE_NO_PROXY` → `MAIL_CORE_OUTBOUND_PROXY` → 标准 `HTTPS_PROXY`/`HTTP_PROXY`/`ALL_PROXY`。

6. **端点双层校验**：设置写入（`update_public_settings`）与服务创建/使用共用 `validate_http_url` 静态校验；建连时再由 Dialer 对全部解析地址执行策略校验。静态非法（`file://`、userinfo、非法端口/私网字面量）与“静态合法但解析到私网”分别映射不同错误，非法配置绝不发起出站请求。

7. **TLS 与隧道资源**：`DialedIMAP4_SSL` 无显式上下文时创建 `ssl.create_default_context()`，默认执行证书链与主机名校验；HTTPS 代理桥泵线程写侧设置有界超时，任一侧 EOF、写失败或关闭时同时关闭 peer/outer，重复关闭不泄漏线程与 fd。

8. **SVG 全拒**：远程图片代理对 SVG 一律返回 415，不实现白名单子集，不再保留静态扫描放行路径；active spec 的 MIME 列表同步移除 SVG。

## 影响

- `urlopen_outbound` 成为唯一 HTTP(S) 出口；测试中旧的 `urllib.request.urlopen` 注入统一改为网关注入。
- 依赖标准环境代理的部署仍可使用，但 CONNECT/SOCKS5h 的安全保证明确为“代理侧解析”；需要本地地址保证的调用方必须设置 fail-closed 策略。
- 远程图片保持 direct-only 与既有 SSRF/大小/MIME 契约；SVG 从“静态扫描后放行”改为全拒。
- 设置写入非法翻译端点会返回 4xx 校验错误；存量 DB/环境非法端点在翻译请求时 fail-closed。
