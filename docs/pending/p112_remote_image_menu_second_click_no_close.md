---
pid: "p112"
slug: "remote_image_menu_second_click_no_close"
status: "closed"
resolution: "transferred"
reason: "已核实范围与根因，转交 t104 建立统一菜单原语、箭头 toggle 收起与移除问号"
fix_ref: "t104"
---
# p112 远程图片下拉箭头二次点击不收起菜单

- 现象：2026-11-30 用户实报并附截图（App Store 邮件，发件人 appstore@insideapple.apple.com）。「远程图片已拦截」提示条右侧「加载图片」旁的三角箭头 `▾`（aria-label「更多图片选项」）展开出「始终加载此发件人的图片」菜单后，再次点击该箭头，菜单不收起。用户原话「加载图片右边的那个三角形按钮，再点一下，就不会收回『始终加载此发件人的图片』」。
- 影响：用户无法通过重复点击箭头收起菜单，只能改用 Escape、点菜单项、切信或点菜单外区域；不符合常见下拉菜单 toggle 直觉。任何含远程图片且 `can_allow_sender=true` 的邮件均复现（当前默认部署即如此）。桌面与移动端均受影响。
- 根因：（交互状态缺陷 + 规格冲突，前端）
    1. `src/frontend/src/components/MessageReader.tsx:179` 状态 `imageMenuOpen`；`:208-213` `openImageMenu` 只 `setImageMenuOpen(true)` 无 toggle；`:792` 三角按钮 `onClick={openImageMenu}`。⇒ 二次点击不会经 handler 关闭（机制 1）。
    2. `:188-206` 菜单打开时注册原生 capture 监听；`:197-199` `onPointerDown` 只判断 `imageMenuRef`（菜单面板），不含兄弟节点 `imageMenuTriggerRef`（`:785`）。菜单已开时再点三角：pointerdown(capture) 判为外部 → `setImageMenuOpen(false)` → 菜单卸载；随后 click → `openImageMenu` → `setImageMenuOpen(true)` → 菜单重挂。净结果仍展开并伴随闪烁（机制 2）。
    3. 规格冲突：`docs/blueprint/conventions.md:286` 明确「箭头只展开菜单，Escape 关闭并把焦点恢复到箭头」。即「二次点击不收起」是既定设计，非单纯笔误；若按用户期望改为 toggle，须同步修订该约定，不能只改代码。机制 2 的 pointerdown 漏判 trigger 属与规格无关的实现缺陷。
    4. 同类位点扫描：
        - `Sidebar.tsx:1204-1207` 分组菜单用真 toggle，`:648` 外部点击守卫同时含 menu 与 trigger —— 正确范式，可对齐。
        - `Select.tsx:51-54,187` / `:33,127` 同样「只 setOpen(true)」，但根 `rootRef` 含 trigger，点 trigger 不被判外部，故无闪烁；二次点击同样不收起 —— 属同一交互语义家族，吃不准是否一并纳入，单列不算已确认。
        - `MessageList.tsx:413-432` 右键菜单触发方式不同，无需 trigger toggle。
- 修复方向建议（未实施）：先裁决规格取向——(a) 维持「只展开、Escape 关闭」并修掉机制 2 的闪烁（守卫加 `!imageMenuTriggerRef.current?.contains(target)`，对齐 Sidebar `:648`），或 (b) 改为 toggle（`setImageMenuOpen(v => !v)`）+ 守卫补 trigger + 修订 `conventions.md:286`。二选一，避免只打补丁。
- 测试缺口：`src/frontend/src/components/MessageReader.test.tsx:663-700` 只覆盖展开 + Escape 关闭；`tests/e2e/smoke.spec.ts:202-214` 同样只有展开 + Escape；均无二次点击断言，故漏过。建议补组件测试「连点两次箭头 → `[role=menu]` 为 null、`aria-expanded=false`、焦点回箭头」；若选 (a) 则改断言为「二次点击仍展开但无闪烁」并保留 Escape 关闭路径。同类位点 `Select.tsx` 按裁决决定是否补测。
- 线索：`.scratch/repro_remote_image_menu_toggle.md`（代码追踪复现，含事件顺序与规格冲突）；代码 `MessageReader.tsx:179,188-213,785,792`；约定 `docs/blueprint/conventions.md:286`。本轮只读取证，未改生产代码，未运行测试。
- 处理：t104；resolution=transferred；reason=已核实范围与根因，转交 t104 建立统一菜单原语、箭头 toggle 收起与移除问号
