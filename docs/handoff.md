# 项目交接记录（最新）

本文件只保留当前有效一节，过时交接历史由 Git 提交记录保留。

## 2026-12-10T01:53:10+08:00 agent → developer

- 当前焦点：在不改动任何产品功能、后端与桌面主进程的前提下，基于 `ui-motion-craft` 完成前端全量视觉光学与物理动效重构，并同步更新 [`DESIGN.md`](../DESIGN.md) 与 [`src/frontend/ARCHITECTURE.md`](../src/frontend/ARCHITECTURE.md)；全部变更收敛为 `main` 单一 commit。
- branch：`main`
- head_commit：`86b4decb`（工作区含未提交的全量前端重构与文档同步 `git diff`）
- 当前基线摘要：
    - 后端与数据契约基线（零改动）：Alembic 单一基线 `20261204_0001`（30 张 ORM 表）、`schemas/openapi.json`、翻译服务端点规范化与私网开关隔离（`t114`）、翻译 API 密钥 `CredentialStore` 密文存储（`t115`）、全局精简界面文案（`t116`）、TanStack Query Scope 缓存隔离、Zustand `mail-ui-storage` 持久化结构及 DOMPurify + `srcDoc` `iframe` 沙箱边界保持原状。
    - 设计系统与动效原语（[`DESIGN.md`](../DESIGN.md)、`src/frontend/src/design-system/`）：升级深浅色中性层级、同心圆角尺度（`6px`–`18px`）、多层发丝光学阴影（`--shadow-card` / `--shadow-popover` / `--shadow-pill`）与物理过渡令牌，清理业务组件内联十六进制色值与 `transition: all`；引入 `motion/react` 与 `@number-flow/react`，通过 `motionTokens.ts` 与 `motion.tsx` 提供 `GlidingPill`、`RollingNumber`、`SmoothHeight`、`CollapseDisclosure`、`IconSwap`、`AnimatedChevron` 原语，并在 `App.tsx` 顶层注入 `<MotionConfig reducedMotion="user">`；`usePopover.ts` 新增 `computePopoverTransformOrigin` 将弹层形变原点绑定至触发锚点，`PopoverSurface.tsx` 实现 `scale(0.96) + blur(4px)` 入场与 `120ms` 非对称退场；`CollapseDisclosure` 改用 `ResizeObserver` 实测像素高度（弃 `height: 'auto'`），wrapper 与 `SmoothHeight` 加 `flexShrink: 0`——修复 flex column 容器内 `overflow: hidden` 子项自动最小尺寸为 0、被收缩致远程图片提示条不可见的回归（E2E 实测定位）。
    - 组件模块化与交互编排（`src/frontend/src/components/`）：
        - `Sidebar.tsx` 拆分为 `components/sidebar/{sidebarUtils.ts,AccountFolders.tsx,SidebarGroupSection.tsx}`，接入旋转披露箭头、未读数 `tabular-nums` 滚动计数与分组锚点菜单，保留 `24px`/`48px` 缩进与 `SB10`–`SB24` `data-ui` 编号；
        - `MessageList.tsx` 筛选栏（`ML20`–`ML22`）接入共享 `layoutId` 滑块胶囊，总数/未读/多选计数接入滚动数字，状态提示条接入高度平滑披露，右键菜单绑定点击坐标 `transformOrigin`，虚拟滚动槽位维持零布局弹簧开销；
        - `MessageReader.tsx` 工具栏（`MR02`/`MR03`/`MR11`）接入 `IconSwap`，远程图片提示条（`MR12`）与分裂菜单接入平滑披露与锚点弹层，附件芯片升级为光学卡片表面；
        - `SettingsModal.tsx` 拆分为 `components/settings/{SettingsAccountsSection.tsx,SettingsGroupsSection.tsx,SettingsGeneralSection.tsx,settingsShared.tsx,settingsUtils.ts}`，左侧导航（`ST10`–`ST12`）、主题选中环（`ST06`）与分段控件（`ST07` 及正文深色渲染）接入共享 `layoutId` 滑移高亮，翻译服务切换、`settings_account_form.tsx` 多阶段表单与 `credential_help.tsx` 同心圆步骤弹窗接入 `SmoothHeight`，设备码倒计时接入 `RollingNumber`；
        - `LoginPage.tsx`（自适应高度与错误物理抖动）、`CopyAddress.tsx`（`Copy → Check` 形变与高亮扫掠）、`ColumnResize.tsx`（0ms 跟手拖拽 + 居中光学指示条与全局光标锁定）、`AccountIcon.tsx`（首字母徽标微内高光环）及 `ErrorBoundary.tsx` / `UiReferenceOverlay.tsx` 完成统一光学对齐。
- 验证状态：
    - 已实测通过：前端 Vitest（62 files / 703 passed，含新增 `src/design-system/motion.test.tsx` 与 `ColumnResize.test.tsx` 光学拖拽生命周期用例）、`npm run lint`（`oxlint --deny-warnings`，146 files，0 warnings / 0 errors）、`npm run build`（`tsc -b && vite build`）、`npm run openapi:check`、`npm run css:check`（19 项 `node:test` 令牌、禁原生 `<select>` 与响应式断点/工具栏布局门禁全部通过）、`python3 scripts/check_doc_sensitive.py --check`（43 files 零违规）及 `git diff --check`。
    - Playwright E2E 已复核（`npm --prefix src/frontend run test:e2e`）：32 passed，含 `reader_toolbar` 360px 双主题与 `smoke` t068 远程图片菜单链路；初次运行暴露上述 `CollapseDisclosure` 收缩回归，修复后全绿。
- 下一步：提交本次前端重构（含 `CollapseDisclosure` 修复）为单一 commit。
