# Task spec

## 背景

- 现象：`npm --prefix src/frontend run test:e2e -- provider_account_forms.spec.ts` 2 例失败（1 passed）：选择 Microsoft 供应商后 `getByLabel('Client ID', {exact:true})` 不可见/不存在，错误页快照显示简化微软授权流程（「微软授权登录」按钮与折叠的「自定义 Client ID」）。
- 影响：快捷 E2E 中账号表单 Microsoft 路径无浏览器级回归信号；主仓基线同命令同签名失败，非 t0269 引入。
- 根因：待实施期定位。当前可验证线索为新建 Microsoft 账户走简化流程分支，标准凭据字段不在该分支渲染，与用例预期不一致；需核对简化门禁、stubApi 元数据与用例时序后定性为产品缺陷或用例过期。
- 测试缺口：该 spec 本身即覆盖位点（:21、:40）；定位后须在同一 spec 或账号表单快速 E2E 层补足断言，禁止以 jsdom 单测替代。
- 线索：t0269 实施期 `.scratch/e2e_artifacts/provider_account_forms-*` 错误上下文；主仓 2026-12-30 同命令复现 2 failed / 1 passed。来源 t0269_test_f0002。
