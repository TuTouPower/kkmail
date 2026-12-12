# Task spec

## 背景

全仓前端审视发现收件箱列表、侧栏统计与弹层交互存在四处明确的逻辑缺陷与架构分叉：

1. **客户端二次日期重排摧毁全文检索相关度**：后端 `search/index.py` 已按 `ts_rank` 相关度与复合游标排序返回分页，但 `src/frontend/src/components/MessageList.tsx:324-332` 对 `raw`（含搜索结果）无条件执行 `.sort((a, b) => compareMailDates(...))`，不仅完全抹杀搜索相关度权重，还在翻页加载后续低相关但日期更新的页面时引发列表视口乱跳；
2. **侧栏统计预热分支空转与三处重复统计扇出**：`Sidebar.tsx:200` 调用 `fetchGlobalStats(signal)` 未传 `includeFolders=true`，导致 `if (response.folder_stats_by_account)` 缓存预热逻辑永远不触发；同时 `MessageList.tsx` 与 `Sidebar.tsx` 各自维护了 N 账号并发 `folder-stats` 回退循环与三处重复的故障账号豁免公式；
3. **正文深浅色分类双份公式冲突**：后端 `blobs/archive.py`（Rec.709 亮度阈值 `0.32`）与前端 `lib/mailBody.ts`（Rec.601 亮度阈值 `0.6`）并存且算法不一致；
4. **违背单一弹层原语契约的多套关闭状态机**：`docs/blueprint/conventions.md` 明确要求统一由 `usePopover` 管理弹层外部点击、Escape 退出与焦点恢复，但 `MessageList.tsx`（右键菜单）、`sidebarUtils.ts`（`useScopedSearchDismiss`）与 `Sidebar.tsx`（分组菜单/新建分组表单）仍各自手写全局 `pointerdown`/`keydown`/`focusout` 监听器。

本 task 一次性修复前端搜索排序与统计预热缺陷，删减前端镜像业务推导与重复状态机，同时保持现有 `DESIGN.md` 视觉外观与物理动效保真不变。

## 契约区

### 范围

- **修复搜索列表排序语义并消除冗余客户端重排**：
    - 搜索态（`searching === true`）严格保留后端返回的 `ts_rank` 相关性顺序与复合游标分页顺序，不再在前端按日期重排；
    - 常规列表态信任后端 Keyset 游标全序（含缺失日期置底与唯一 ID 次级定序），仅保留必要的乐观筛选一致性，避免客户端重排与服务端排序基准漂移。
- **收口单请求统计与文件夹缓存预热，删除前端多账号回退扇出**：
    - 侧栏 `Sidebar.tsx` 请求 `/api/mail/stats?include_folders=true` 真正触发全量启用账号的目录统计缓存预热；
    - 统一由后端统计接口提供权威全局/分组/单账号总数与三态未读数（含故障账号豁免语义），删除 `MessageList.tsx` 与 `Sidebar.tsx` 中重复的 N 账号并发 `folder-stats` 降级扇出循环、`FOLDER_STATS_CONCURRENCY` 并发池及客户端重复的故障账号豁免与三态求和代码（若 `src/frontend/src/lib/concurrency.ts` 再无其他引用一并删除）。
- **统一邮件深浅色分类单一真相源**：
    - 收敛前后端重复的 HTML 亮度分类逻辑为唯一一致的算法与权威落点，消除前后阈值与色彩空间不一致导致的深色反转误判。
- **统一弹层外部点击与 Escape 层级闭环**：
    - 将邮件列表右键菜单、侧栏分组操作菜单及局部浮层表单的外部点击关闭、Escape 逐层退出与焦点恢复统一收口至设计系统 `usePopover` / `PopoverSurface` 原语（或复用的共享底层 dismiss hook），消除多套互相打架的全局 `window`/`document` 事件监听；保持所有视觉外观、`data-ui` 稳定编号与动效原语不变。

### 非范围

- 不改变任何视觉设计 Token、色彩层级、圆角阴影、动效曲线或三栏响应式布局几何。
- 不改变侧栏账号局部搜索的交互行为（多组同时打开、点击导航项不吞点击、关闭恢复原展开态均保持不变）。
- 不在本 task 内改动后端数据库结构、同步引擎或收件别名提取逻辑（归属 `t0243` / `t0244`）。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [ ] AC-0001：在搜索框输入关键词后，邮件列表严格按照服务端返回的相关度顺序展示；加载第二页及后续搜索结果时，新条目稳定追加在已有列表之后，即使后续页存在日期更新的邮件也不得重排跳入列表上方；清空搜索返回常规收件箱视图后，列表按当前正序/倒序时间规则正常展示。
- [ ] AC-0002：页面加载侧栏全局统计时通过单次含目录明细的统计请求完成启用账号目录缓存预热，展开侧栏任意账号目录树直接命中已预热统计且不再触发 N 账号并发逐个拉取 `folder-stats` 的回退扇出；故障账号豁免与三态未知计数（`—`）在全局、分组、单账号与目录视图下与服务端响应严格一致。
- [ ] AC-0003：深色模式下邮件正文浅色/深色/纯文本分类仅存在单一权威计算路径，深色邮件不被误反转、浅色富文本默认智能反转且 `MR11` 单信原色切换行为保持完整一致。
- [ ] AC-0004：邮件列表右键菜单、侧栏分组操作菜单、新建/重命名分组浮层与阅读器图片菜单共用统一弹层关闭原语：点击外部安全收起、按 `Escape` 优先关闭当前最内层浮层且不级联误关外层设置面板、焦点按无障碍契约正确归还，窄屏视口自动翻转不裁剪。
- [ ] AC-0005：前端全量 Vitest、`tsc -b`、`vite build`、`oxlint --deny-warnings`、`openapi:check`、`css:check` 及 Playwright E2E（含 360px 几何门禁与全部既有交互用例）100% 通过。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- 全部 AC 可自动测试。AC-0001 由新增多页不同相关度/不同日期搜索排序 Vitest 用例与 Playwright E2E 验证；AC-0002 由网络请求拦截计数与三态统计单测验证；AC-0003 由 `mailBody` / `MessageReader` 双主题单测验证；AC-0004 由组件键盘/外部点击测试与 Playwright `settings_workspace` / `sidebar_tree` E2E 验证；AC-0005 由全套前端门禁命令验证。

## 上下文区

- 关联 spec：docs/specs/inbox_ui_and_search.md
- 来源：用户 2026-12-12 架构审视决策与 `review/01_problems_and_defects.md` 前端缺陷核查

### 有意不测

- 跨浏览器（Safari/Firefox）独立渲染引擎差异：按 `docs/blueprint/testing.md` 口径以 Chromium Playwright E2E 与 Vitest jsdom 为自动化门禁基线。

### 测试策略

- 搜索排序回归测试：构造第 1 页高相关度旧邮件与第 2 页低相关度新邮件，断言渲染顺序严格保持 `[第 1 页..., 第 2 页...]`，且不触发客户端日期重排。
- 统计请求收敛测试：断言侧栏初始化仅发出 1 次带 `include_folders=true` 的统计请求、展开多个账号文件夹时不发重复 `folder-stats` 请求；覆盖故障账号（`credential_state=invalid` / `connectivity_state=unreachable`）与 `null` 未知计数场景。
- 浮层与动效回归：验证列表右键菜单、侧栏分组菜单、局部搜索框点击外部及 `Escape` 关闭与焦点恢复；确认 `CollapseDisclosure`、`PopoverSurface` 与 360px 窄屏几何门禁无回归。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 无。`/api/mail/stats?include_folders=true`、`/api/mail/search` 游标顺序及 `usePopover` 原语均已在当前代码库中核实。

### 风险与回退

- 风险：移除前端 `MessageList` 的客户端二次 `.filter()` 时，需确保在「未读视图」或「已标记筛选」中乐观更新状态后不破坏既有读状态点击体验（保留不破坏服务端排序的轻量状态同步语义）。
- 风险：改造侧栏局部搜索与分组菜单的外部点击收起时，须保证“先点击侧栏导航项切换视图再收起搜索框”的既有交互不被吞掉。
- 回退：纯代码重构，无数据库迁移，单次实现 commit 可直接 `git revert`。

### 依赖与约束

- 依赖：`t0243`（消费其收敛后的后端统计接口与重生成的 OpenAPI Schema）。
- 冲突：`t0244`（均触及前端 `Sidebar` / `SettingsModal` 及 OpenAPI 生成文件，须串行执行）。
- 约束：single review；零视觉外观改动、零新增业务功能、保留全部 `data-ui` 稳定编号与无脚本安全沙箱。

### Finalization 时更新的 blueprint

- `docs/specs/inbox_ui_and_search.md`：明确搜索结果严格遵循服务端相关度顺序、单请求目录统计预热及统一弹层原语范围，登记本 task。
- `docs/blueprint/conventions.md`：确认所有浮层/右键菜单遵循 `usePopover` 单一状态机及深浅色分类单一真相源。
