---
pid: "p121"
slug: "translation_loopback_endpoint_denied"
status: "closed"
resolution: "transferred"
reason: "已核实根因与范围并转交该 task；凭据引用观察拆至 p122"
fix_ref: "t114"
---
# p121 翻译服务无法配置本地回环端点且设置反馈跨卡片重复

- 现象：在「设置 → 通用 → 翻译服务」填入本机 OpenAI 兼容端点 `http://127.0.0.1:7864/v1/chat/completions` 并保存，接口返回 400：`invalid translation_endpoint: target host '127.0.0.1' is a private or loopback address (SSRF protection)`。同一错误同时出现在「时间与同步」和「翻译服务」两张卡片的反馈区（截图可见两处红字）。用户按界面提示在「凭据引用」填入了真实密钥 `wbk_...`，保存成功后也不会成为可用凭据。
- 影响：
    - 自托管/桌面场景下最常见的本地模型服务（LM Studio、Ollama、vLLM 等监听回环）无法通过应用内设置启用，只能改部署环境变量；与 t105 AC-004「用户填入后无需改部署环境变量即可启用服务端翻译」及 `docs/blueprint/conventions.md:297`「可由部署环境变量或应用内设置配置」冲突。
    - 报错是英文内部术语（SSRF protection），没有说明放行方式和影响，属于不可操作提示；用户无法从界面得知 `MAIL_CORE_ALLOW_PRIVATE_HOSTS` / `MAIL_CORE_PROXY_ALLOW_CIDRS`。
    - 设置反馈作用域 `general` 被多张卡片共用，任一卡片保存失败/成功会在所有绑定该作用域的卡片重复显示，误导用户以为是另一卡片出错。
- 根因：
    1. **端点静态校验默认拒绝回环**：`src/mail_core/accounts/settings_store.py:42-48` 用 `OutboundSecurityPolicy.from_config()` 校验写入，`allow_private_hosts` 来自部署配置且默认 `False`（`src/mail_core/config/models.py:10`、`loader.py:59`）；`src/mail_core/net/policy.py:109-116` 的 `_enforce_public_host_syntax` 对私网/回环字面量直接抛 `NetworkSecurityError`。`src/mail_core/translation/service.py:50-54` 创建服务、`:90` 建连时复用同一策略，因此只能在显式配置下放行。t106 AC-010 要求私网/回环仅按显式配置放行，这是既有安全边界；缺陷在于产品承诺「应用内可配置」却没有提供等价的应用内显式放行入口和提示，而本地端点又是主要使用场景。
    2. **反馈作用域共用**：`src/frontend/src/components/SettingsModal.tsx` 以 `Scope` 作为 feedback 键；翻译表单调用 `report('general', ...)`（`:581`），而 `feedback.general` 在「时间与同步」（`:550`）与「翻译服务」（`:589`）各渲染一次 `<Status>`。「远程图片放行」移除失败也写入 `general`（`:85`），同样会重复出现在两张卡片。已确认同类位点：`general` 作用域共有 3 个写入点、2 个渲染点。
    3. 凭据引用（未确认是否属缺陷）：`translation_credential_ref` 只做空白校验，任意字符串都会作为公开设置明文入库并由 GET 回显；`:586` 提示「只填引用名」，但 `wbk_...` 这类真实密钥被接受。使用时 `CompositeCredentialStore._pick` 把非 `env:`/`keyring:` 引用路由到 DB store，查不到则 503。设计允许 DB 引用名，无法直接判定「必须带 scheme」，因此单列观察、不计入已确认范围。
- 测试缺口：
    - 后端现有用例只断言私网端点被拒（`tests/mail_core/test_settings_store.py:215-230`），没有覆盖「用户通过受支持的配置路径放行本地端点」；`tests/mail_core/test_translation_service.py:284` 直接用 `allow_private_hosts=True` 构造配置，绕过设置写入，不能证明用户可达。也没有断言拒绝错误是否可操作。
    - 前端 t111 用例只用 `toContain` 断言错误文本存在（`SettingsModal.test.tsx:252-277` 等），从不计数、不校验反馈落在触发卡片；重复渲染因此可以通过。需补组件级用例：分别触发「时间与同步」「翻译服务」「远程图片放行」的失败/成功，断言错误节点恰为 1 且位于触发卡片；再断言另一卡片无该文案。
    - 若新增应用内放行开关，需补：默认关闭仍拒绝、开启后仅放行翻译端点、关闭后已存端点在使用时 fail-closed 且零出站、错误提示可操作；前后端契约测试同步。
- 线索：
    - 后端最小复现：`.scratch/repro_translation_endpoint.py`。实测默认拒绝；`MAIL_CORE_ALLOW_PRIVATE_HOSTS=1` 与 `MAIL_CORE_PROXY_ALLOW_CIDRS=127.0.0.1/32` 均可放行。
    - 前端最小复现：`.scratch/frontend_repro/duplicate_feedback.test.tsx` + `.scratch/vitest.repro.config.ts`。在 `src/frontend` 执行 `npx vitest run --config ../../.scratch/vitest.repro.config.ts`，输出 `duplicate-error nodes with SSRF text: 2`，两处分别为「时间与同步」「翻译服务」。
    - 代码：`settings_store.py:42-48`、`net/policy.py:109-116`、`translation/service.py:50-54,90`、`config/models.py:10,85-89`、`SettingsModal.tsx:85,550,581,589,586`。
- 处理：t114；resolution=transferred；reason=已核实根因与范围并转交该 task；凭据引用观察拆至 p122
