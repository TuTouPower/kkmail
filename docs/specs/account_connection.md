---
slug: account_connection
status: active
---
# 账户连接与供应商技术规范 (Account Connection Specification)

本文档定义 kkmail 多账号连接管理、供应商协议适配、OAuth 授权流程与凭据安全技术规范。

______________________________________________________________________

## 一、 支持的供应商协议与接入边界

系统支持通过标准 **IMAP** 与 **Microsoft Graph API** 接入邮件服务（后端 `AllowedProvider = ["imap", "graph", "memory", "stub"]`）。

|提供商类别|接入协议|认证机制|接入要求与限制|
|---|---|---|---|
|**Google (Gmail)**|`imap`|应用专用密码|强制经由标准 IMAP (`imap.gmail.com:993`) 接入；系统不提供 Gmail API 与 Google OAuth 链路，不接受 `provider=gmail`。|
|**Microsoft 365 / Outlook**|`graph`|OAuth 2.0 / Device Code|统一通过 Microsoft Graph REST API 接入；系统拒绝可识别的 Microsoft IMAP 直连。|
|**主流 IMAP 服务商**|`imap`|口令 / 授权码|QQ/Foxmail、网易 (163/126)、iCloud、Yahoo、Zoho 内置连接参数与帮助引导。|
|**自定义邮箱**|`imap`|口令 / 应用密码|支持用户自定义主机名、端口与 SSL/TLS 模式。|

______________________________________________________________________

## 二、 Google (Gmail) 接入规范

1. **协议路径**：
    - 接入方式严格限定为标准 IMAP + 应用专用密码，连接主机固定为 `imap.gmail.com`，端口固定为 `993`（强制启用 SSL/TLS）。
    - 前端表单仅要求用户输入邮箱地址与 16 位 Google 应用专用密码，连接参数置于高级网络配置并自动预填。
2. **虚拟文件夹优化**：
    - Gmail 账号下的派生只读视图（`\All` 与 `\Important`）在正交模型下固定标记为 `kind='view'`（`remote_state='active' | 'missing'`，不进物理邮件容器拉取与巡检队列），避免全量邮件重复拉取；详见 `docs/specs/mail_sync_and_storage.md`。

______________________________________________________________________

## 三、 Microsoft Graph 接入与认证规范

系统提供极简授权（公共客户端）、浏览器 PKCE 授权与设备码登录三种接入模式：

### 1. 新增账户极简授权（默认推荐模式）

- **客户端凭据**：采用系统内置公共 Client ID（`9e5f94bc-e8a4-4e73-b8be-63364c29d753`，支持通过环境变量 `MICROSOFT_CLIENT_ID` 覆盖），固定重定向 URI 为 `http://localhost:8080`。
- **两态交互流**：
    - **发起态**：前端引导用户跳转至 Microsoft 官方授权端点；
    - **换码态**：用户授权完成后，复制地址栏完整重定向 URL 粘贴回前端，由服务端 `POST /api/accounts/oauth/exchange-redirect-url` 接口无 Secret 安全换取令牌。
- **身份核验**：服务端换码后调用 Graph `/me` 端点核查真实邮箱与 ID，以核验结果为准创建账户，杜绝凭据与邮箱身份错配。

### 2. 浏览器 PKCE 与设备码接入（自备应用 / 编辑重新授权）

- **浏览器 PKCE**：支持企业自备 Entra 机密应用，通过标准 PKCE 握手并经受信任的 HTTPS 回调地址（`MAIL_CORE_PUBLIC_ORIGIN` + 固定回调路径）完成交换。运行时恒为 Web（t0242 已移除 Electron 桌面端动态端口 localhost 回调）；无可信 Origin 时浏览器登录不可用，仅剩粘贴重定向链接简化流与设备码两种模式。
- **设备码登录 (Device Code)**：
    - 用户无法访问回调或处于无浏览器环境时使用；
    - 服务端向 Microsoft 端点申请设备码并下发官方验证 URI 及短 User Code；
    - 轮询均在服务端受控执行并遵循单进程锁与指数退避，有效期不超过供应商上限与本地 10 分钟。长 Device Code 严禁返回前端。
- **令牌与权限要求**：请求委托权限 `Mail.ReadWrite`、`User.Read`、`offline_access`；不信任未经核验的 UPN，必须校验真实邮箱与收件箱可达性。
- **静态别名可选读取与平滑降级（t0244，依据 spike s0001 / finding d0004）**：授权核验成功后，以已存 `access_token` 独立可选请求 `/me?$select=mail,userPrincipalName,otherMails,proxyAddresses`，仅采纳 `smtp:`/`SMTP:` 条目及其他合法地址，清洗排除主邮箱后以 `source='provider'` 写入 `account_aliases`（创建账户与重新授权两条落库路径均执行；入站增量另走统一信封提取）。基础身份核验的 `/me?$select=id,mail` 保持不变：个人消费者账号对扩展字段为 HTTP 200 静默省略（非 400），组织账号需 `$select` 才返回 `proxyAddresses`，`otherMails` 另需本应用未持有的 `User-Mail.ReadWrite.All`——任何失败（400、超时、缺字段、非 smtp 条目）一律全吞降级为空集，绝不阻断授权、身份核验或收信。

______________________________________________________________________

## 四、 通用 IMAP 接入与配置规范

1. **连接与安全配置**：
    - 默认强制开启 TLS 证书与主机名验证（保留目标域 SNI）；特殊私有部署支持显式禁用 SSL/TLS（仅允许回环主机，端口 143）。
    - 出站连接统一经 `src/mail_core/net/` 单一网关解析代理策略与建连：支持账号配置可选字段 `outbound_proxy`（`http` / `https` / `socks5` / `socks5h`，DTO 永不回显）与 `proxy_mode`（`auto` / `direct`），并回落到集中配置 `MAIL_CORE_OUTBOUND_PROXY` / `MAIL_CORE_NO_PROXY` 及标准环境变量 `HTTPS_PROXY` / `HTTP_PROXY` / `ALL_PROXY` / `NO_PROXY`；`outbound_connect_timeout_s`、`outbound_per_attempt_timeout_s`、`allow_private_hosts` 与 `MAIL_CORE_PROXY_ALLOW_CIDRS` 由 `MailCoreConfig` 统一注入，`net` 层不直读环境变量。
    - SSRF 防护严格区分受信任代理端点与远端目标：直连与 `socks5` 在 TCP 建连前完成 DNS 解析并校验全部 IP 后按 Pin-IP 直连，消除 DNS Rebinding TOCTOU 与事后 `getpeername()` 误伤；HTTP CONNECT/SOCKS5h 由代理解析，禁止私网/回环目标字面量与非规范数字 IPv4（`127.1`、`2130706433`、`0x7f000001` 等），同时放行位于私网或回环的受信任代理端点；翻译服务的专用开关 `translation_allow_private_hosts` 仅作用于翻译服务出站，绝不放宽 IMAP、OAuth/Graph 与远程图片代理的全局私网阻断边界；`DialedIMAP4_SSL` 无显式上下文时默认执行证书链与主机名校验。
    - 服务端与目录交互时，对包含空格及非 ASCII 字符的 mailbox 名称自动实施双引号转义。
2. **登录名规范（渐进披露）**：
    - 默认情况下登录名隐式回落至完整邮箱地址；
    - 勾选“使用自定义登录名”后暴露独立输入框；未勾选时新建请求不传递 `imap_user`，编辑时传空串清除旧配置；当已存账户的登录名与邮箱不同时，表单自动勾选并回显。

______________________________________________________________________

## 五、 凭据安全与事务锁序

1. **凭据安全存储与更新**：
    - 所有明文密码与 OAuth Refresh Token 经 `CredentialStore` 由主密钥派生加密持久化于 `credential_secrets` 表；
    - 账户信息读取时严格过滤凭据字段，DTO 永不回显明文密码或 Token；
    - 账户编辑仅对非空提交字段进行合并，空字段保留原密文，避免误清空。
2. **并发控制与死锁防护锁序**：
    - 为避免账户编辑、侧栏排序调整与后台 Token 轮换并发死锁，涉及组织与账户状态的写事务统一遵循全局锁序：
        $$\text{Sidebar 组织级 Advisory Lock} \longrightarrow \text{Account 行级锁} \longrightarrow \text{Credential / OAuth 流程锁}$$
    - 令牌轮换与编辑统一走加密行锁（`credential_edit` 协议），阻止旧内存快照覆写最新 Token。

## 可选发信权限

- 收信账号创建和升级默认关闭发信。仅登录网页会话可配置发件身份，通用 API Key 无发信管理权限。启用失败不移除原收信授权，暂停同步的账号不可作为发件人。
- 普通邮箱在编辑页单独填写 SMTP 主机、端口、用户名与应用密码或授权码。常用域名可预填连接信息。默认隐式 TLS，也可强制 STARTTLS。测试连接仅执行握手和认证，不发送邮件。新配置通过校验再加密保存。主机、端口、加密方式或用户名变化时必须重新提供凭据。收信密码不会自动转交发信服务器。
- 微软账号启用发信时通过现有设备码或浏览器入口重新授权，额外申请委托权限 Mail.Send。原账号和应用身份、权限和回调均核验通过，且用户保存后才更新授权。用户拒绝或账号不匹配不替换原授权。普通只读写邮件的重新授权或手动替换凭据会关闭发信。
- 目前只列出已启用账号的主地址，收件别名不授予代发资格。关闭发信不会删除收件。默认发件账号不可用时需要重新选择。
