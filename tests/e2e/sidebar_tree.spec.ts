import { test, expect } from '@playwright/test'
import { setupStubApi } from './stubApi'

test.describe('侧栏账号文件夹树布局与交互 (AC-001 ~ AC-004)', () => {
  const accounts = [
    {
      id: 'acc-1',
      email: 'alpha@example.com',
      provider: 'imap',
      sync_state: 'idle',
      sync_enabled: true,
    },
    {
      id: 'acc-2',
      email: 'beta@example.com',
      provider: 'imap',
      sync_state: 'idle',
      sync_enabled: true,
    },
    {
      id: 'acc-3',
      email: 'gamma-long-address-user-account-overflow-test@very-long-subdomain.example.com',
      provider: 'imap',
      sync_state: 'idle',
      sync_enabled: true,
    },
  ]

  const folderStatsByAccount = {
    'acc-1': [
      { folder_id: 'f-inbox', role: 'inbox', name: '收件箱', total_count: 10, unread_count: 2, remote_id: 'INBOX' },
      { folder_id: 'f-sent', role: 'sent', name: '已发送', total_count: 5, unread_count: 0, remote_id: 'Sent' },
      { folder_id: 'f-work', role: 'other', name: '工作邮件', total_count: 0, unread_count: 0, remote_id: 'Work' },
      {
        folder_id: 'f-work-p1',
        role: 'other',
        name: '项目归档',
        total_count: 0,
        unread_count: 0,
        remote_id: 'Work/P1',
        parent_remote_id: 'Work',
      },
    ],
    'acc-2': [
      { folder_id: 'f-inbox-2', role: 'inbox', name: '收件箱', total_count: 3, unread_count: 0, remote_id: 'INBOX' },
    ],
    'acc-3': [
      {
        folder_id: 'f-long',
        role: 'other',
        name: '超级超长的测试目录名称用于测试椭圆截断以及绝不横向撑开侧边栏容器边界',
        total_count: 1,
        unread_count: 0,
        remote_id: 'LongFolder',
      },
    ],
  }

  test('AC-001: 展开账号时文件夹树垂直排在标题下方，后续账号位于整棵树下方，无错位或遮挡', async ({ page }) => {
    await setupStubApi(page, { authedInitially: true, accounts, folderStatsByAccount })
    await page.goto('/')

    const acc1Row = page.locator('.tree-account-block[data-drop-list="master"]').filter({ hasText: 'alpha@example.com' })
    const acc2Row = page.locator('.tree-account-block[data-drop-list="master"]').filter({ hasText: 'beta@example.com' })
    await expect(acc1Row).toBeVisible({ timeout: 10000 })
    await expect(acc2Row).toBeVisible()

    // 展开账号 1
    const toggle1 = acc1Row.locator('.tree-disclosure')
    await toggle1.click()

    const tree1 = acc1Row.locator('.tree-folder-list')
    await expect(tree1).toBeVisible()
    await expect(tree1.getByText('工作邮件')).toBeVisible()

    // 获取账号 1 头部、文件夹树与账号 2 头部的真实几何包围盒
    const acc1HeaderBox = await acc1Row.locator('.tree-account-row').boundingBox()
    const tree1Box = await tree1.boundingBox()
    const acc2HeaderBox = await acc2Row.locator('.tree-account-row').boundingBox()

    expect(acc1HeaderBox).not.toBeNull()
    expect(tree1Box).not.toBeNull()
    expect(acc2HeaderBox).not.toBeNull()

    // 1. 文件夹树位于账号 1 标题正下方
    expect(tree1Box!.y).toBeGreaterThanOrEqual(acc1HeaderBox!.y + acc1HeaderBox!.height - 2)

    // 2. 文件夹树水平靠左，不横向排到账号标题右侧
    expect(tree1Box!.x).toBeLessThan(acc1HeaderBox!.x + 35)

    // 3. 账号 2 标题位于整棵文件夹树的正下方，无纵向遮挡
    expect(acc2HeaderBox!.y).toBeGreaterThanOrEqual(tree1Box!.y + tree1Box!.height - 2)
  })

  test('AC-002: 两个账号可同时展开且独立折叠，多级目录与错误提示在所属账号下方呈现', async ({ page }) => {
    const customStats = {
      ...folderStatsByAccount,
      'acc-2': { error: '目录同步网络错误' },
    }
    await setupStubApi(page, { authedInitially: true, accounts, folderStatsByAccount: customStats })
    await page.goto('/')

    const acc1Row = page.locator('.tree-account-block[data-drop-list="master"]').filter({ hasText: 'alpha@example.com' })
    const acc2Row = page.locator('.tree-account-block[data-drop-list="master"]').filter({ hasText: 'beta@example.com' })
    await expect(acc1Row).toBeVisible({ timeout: 10000 })

    // 同时展开两个账号
    await acc1Row.locator('.tree-disclosure').click()
    await acc2Row.locator('.tree-disclosure').click()

    await expect(acc1Row.locator('.tree-folder-list')).toBeVisible()
    // acc-2 失败提示展示在 acc-2 下方
    const errorStatus = acc2Row.getByText('文件夹加载失败')
    await expect(errorStatus).toBeVisible()

    const acc2HeaderBox = await acc2Row.locator('.tree-account-row').boundingBox()
    const errorBox = await errorStatus.boundingBox()
    expect(errorBox!.y).toBeGreaterThanOrEqual(acc2HeaderBox!.y + acc2HeaderBox!.height - 2)

    // 折叠账号 1，账号 2 的错误状态依然保持展开
    await acc1Row.locator('.tree-disclosure').click()
    await expect(acc1Row.locator('.tree-folder-list')).not.toBeVisible()
    await expect(errorStatus).toBeVisible()
  })

  test('AC-003: 桌面侧栏与 760px 抽屉中长名称不撑出容器，点击目录准确导航', async ({ page }) => {
    await setupStubApi(page, { authedInitially: true, accounts, folderStatsByAccount })
    await page.goto('/')

    // 1. 桌面视口测试 (1200x800)
    await page.setViewportSize({ width: 1200, height: 800 })
    const acc3Row = page.locator('.tree-account-block[data-drop-list="master"]').filter({ hasText: 'gamma-long-address' })
    await expect(acc3Row).toBeVisible({ timeout: 10000 })
    await acc3Row.locator('.tree-disclosure').click()

    const sidebar = page.locator('aside.sidebar')
    const sidebarBox = await sidebar.boundingBox()
    const longEmailSpan = acc3Row.locator('.tree-account-select .tree-label').first()
    const longFolderBtn = acc3Row.locator('.tree-folder-row').filter({ hasText: '超级超长的测试目录名称' })

    await expect(longFolderBtn).toBeVisible()
    const longEmailBox = await longEmailSpan.boundingBox()
    const longFolderBox = await longFolderBtn.boundingBox()

    // 元素右边界不能超出侧边栏右边界
    expect(longEmailBox!.x + longEmailBox!.width).toBeLessThanOrEqual(sidebarBox!.x + sidebarBox!.width + 2)
    expect(longFolderBox!.x + longFolderBox!.width).toBeLessThanOrEqual(sidebarBox!.x + sidebarBox!.width + 2)

    // 2. 点击目录准确导航至该 folder_id
    const acc1Row = page.locator('.tree-account-block[data-drop-list="master"]').filter({ hasText: 'alpha@example.com' })
    await acc1Row.locator('.tree-disclosure').click()
    const workFolderBtn = acc1Row.locator('.tree-folder-row').filter({ hasText: '工作邮件' })
    await workFolderBtn.click()

    // 验证导航标题更新为对应文件夹名称
    await expect(page.locator('.list-title').getByText('工作邮件')).toBeVisible()

    // 3. 移动端抽屉视口测试 (375x667)
    await page.setViewportSize({ width: 375, height: 667 })
    const drawerOpenBtn = page.locator('.sidebar-expand-btn')
    await expect(drawerOpenBtn).toBeVisible({ timeout: 5000 })
    await drawerOpenBtn.click()
    await expect(sidebar).toBeVisible()
    const drawerBox = await sidebar.boundingBox()
    const drawerLongFolderBox = await longFolderBtn.boundingBox()
    expect(drawerLongFolderBox!.x + drawerLongFolderBox!.width).toBeLessThanOrEqual(drawerBox!.x + drawerBox!.width + 2)
  })

  test('AC-004: 鼠标操作正常，Tab 键盘可获焦且 Enter/Space 可触发，aria-expanded 一致', async ({ page }) => {
    await setupStubApi(page, { authedInitially: true, accounts, folderStatsByAccount })
    await page.goto('/')

    const acc1Row = page.locator('.tree-account-block[data-drop-list="master"]').filter({ hasText: 'alpha@example.com' })
    const toggle1 = acc1Row.locator('.tree-disclosure')
    await expect(toggle1).toBeVisible({ timeout: 10000 })

    // 初始 aria-expanded = false
    await expect(toggle1).toHaveAttribute('aria-expanded', 'false')

    // 键盘聚焦并用 Space 展开
    await toggle1.focus()
    await page.keyboard.press('Space')
    await expect(toggle1).toHaveAttribute('aria-expanded', 'true')
    await expect(acc1Row.locator('.tree-folder-list')).toBeVisible()

    // 目录项可通过 Tab 聚焦并按 Enter 导航
    const firstFolder = acc1Row.locator('.tree-folder-row').filter({ hasText: '收件箱' })
    await firstFolder.focus()
    await page.keyboard.press('Enter')
    await expect(page.locator('.list-title').getByText('收件箱')).toBeVisible()

    // 键盘 Space 再次折叠
    await toggle1.focus()
    await page.keyboard.press('Enter')
    await expect(toggle1).toHaveAttribute('aria-expanded', 'false')
    await expect(acc1Row.locator('.tree-folder-list')).not.toBeVisible()
  })

  test('p043: 分组和总账号搜索独立工作，并在窄侧栏与移动抽屉内保持可用', async ({ page }) => {
    await setupStubApi(page, {
      authedInitially: true,
      groups: [
        { id: 'group-finance', name: 'Finance', sort_order: 0 },
        { id: 'group-archive', name: 'Archive', sort_order: 1 },
      ],
      accounts: [
        { id: 'acc-finance', email: 'alpha@finance.example', group_id: 'group-finance', provider: 'imap', sync_enabled: true },
        { id: 'acc-archive', email: 'beta@archive.example', group_id: 'group-archive', provider: 'imap', sync_enabled: true },
        { id: 'acc-master', email: 'records@master.example', provider: 'imap', sync_enabled: true },
      ],
      folderStatsByAccount,
    })
    await page.addInitScript(() => {
      localStorage.setItem('mail-ui-storage', JSON.stringify({ state: { sidebarWidth: 180 }, version: 0 }))
    })
    await page.setViewportSize({ width: 1200, height: 800 })
    await page.goto('/')

    const sidebar = page.locator('aside.sidebar')
    const financeSearchButton = page.getByRole('button', { name: '搜索分组 Finance' })
    await expect(financeSearchButton).toBeVisible({ timeout: 10000 })
    await financeSearchButton.click()
    const financeInput = page.getByRole('searchbox', { name: '搜索分组账号：Finance' })
    await expect(financeInput).toBeFocused()
    await financeInput.fill('alpha')
    await expect(page.locator('[data-group-id="group-finance"] .tree-account-block[data-account-id="acc-finance"]')).toBeVisible()
    const sidebarBox = await sidebar.boundingBox()
    const financeInputBox = await financeInput.boundingBox()
    expect(sidebarBox).not.toBeNull()
    expect(financeInputBox!.x + financeInputBox!.width).toBeLessThanOrEqual(sidebarBox!.x + sidebarBox!.width + 1)

    await financeInput.press('Escape')
    await expect(financeInput).toHaveCount(0)
    await page.getByRole('button', { name: '搜索账号列表' }).click()
    const masterInput = page.getByRole('searchbox', { name: '搜索账号列表' })
    await masterInput.fill('beta')
    await expect(page.locator('.tree-account-list .tree-account-block[data-account-id="acc-archive"]')).toBeVisible()
    await expect(page.locator('.tree-account-list .tree-account-block[data-account-id="acc-master"]')).toHaveCount(0)
    const globalSection = page.locator('.tree-section').filter({ has: page.locator('[data-ui="SB12"]') })
    await globalSection.getByRole('button', { name: '展开 所有收件箱' }).click()
    await expect(globalSection.locator('.tree-category-account')).toHaveCount(3)

    await page.reload()
    await expect(page.getByRole('button', { name: '搜索账号列表' })).toBeVisible()
    await expect(page.getByRole('searchbox', { name: '搜索账号列表' })).toHaveCount(0)

    await page.setViewportSize({ width: 375, height: 667 })
    await page.getByRole('button', { name: '打开导航' }).click()
    await expect(sidebar).toBeVisible()
    await page.getByRole('button', { name: '搜索分组 Archive' }).click()
    const drawerInput = page.getByRole('searchbox', { name: '搜索分组账号：Archive' })
    await expect(drawerInput).toBeFocused()
    const drawerBox = await sidebar.boundingBox()
    const drawerInputBox = await drawerInput.boundingBox()
    expect(drawerBox).not.toBeNull()
    expect(drawerInputBox!.x + drawerInputBox!.width).toBeLessThanOrEqual(drawerBox!.x + drawerBox!.width + 1)
  })

  test('t027: 固定 24px 层级、三区独立折叠、760px 断点与双主题保持布局', async ({ page }) => {
    await setupStubApi(page, {
      authedInitially: true,
      groups: [{ id: 'group-layout', name: '自定义组', color: null, sort_order: 0 }],
      accounts: accounts.map((account) => ({ ...account, group_id: account.id === 'acc-1' ? 'group-layout' : null })),
      folderStatsByAccount,
    })
    await page.setViewportSize({ width: 1200, height: 850 })
    await page.goto('/')
    const sidebar = page.locator('aside.sidebar')
    const group = page.locator('.tree-group-block[data-group-id="group-layout"]')
    const member = page.locator('.tree-account-block[data-drop-list="group:group-layout"][data-account-id="acc-1"]')
    const masterAccount = page.locator('.tree-account-block[data-drop-list="master"][data-account-id="acc-1"]')
    await expect(group).toBeVisible({ timeout: 10000 })
    await expect(masterAccount).toBeVisible()

    const sections = await sidebar.locator('.tree-section').evaluateAll((nodes) => nodes.map((node) => {
      const header = node.querySelector('.tree-section-heading, .tree-group-heading')
      return header?.textContent?.trim().replace(/\s+/g, ' ') || ''
    }))
    expect(sections[0]).toContain('所有账号')
    expect(sections[1]).toContain('自定义组')
    expect(sections[2]).toContain('账号列表')

    const globalSection = sidebar.locator('.tree-section').nth(0)
    const groupSection = sidebar.locator('.tree-section').nth(1)
    const accountSection = sidebar.locator('.tree-section').nth(2)
    await globalSection.getByRole('button', { name: '所有账号' }).click()
    await expect(globalSection.locator('.tree-category-row')).toHaveCount(0)
    await expect(group.locator('.tree-group-heading')).toBeVisible()
    await group.locator('.tree-disclosure').click()
    await expect(group.locator('.tree-group-children')).toBeVisible()
    await accountSection.getByRole('button', { name: '账号列表', exact: true }).click()
    await expect(accountSection.locator('.tree-account-list')).toHaveCount(0)
    await expect(group.locator('.tree-group-children')).toBeVisible()

    await globalSection.getByRole('button', { name: '所有账号' }).click()
    const globalCategoryIndent = await globalSection.locator('.tree-category-heading').first().evaluate((node) => getComputedStyle(node).paddingLeft)
    expect(globalCategoryIndent).toBe('24px')
    await globalSection.getByRole('button', { name: '展开 所有收件箱' }).click()
    const nestedCategoryAccountIndent = await globalSection.locator('.tree-category-account').first().evaluate((node) => getComputedStyle(node).paddingLeft)
    expect(nestedCategoryAccountIndent).toBe('48px')
    await accountSection.getByRole('button', { name: '账号列表', exact: true }).click()
    const accountIndent = await masterAccount.locator('.tree-account-row').evaluate((node) => getComputedStyle(node).paddingLeft)
    expect(accountIndent).toBe('24px')
    await masterAccount.locator('.tree-disclosure').click()
    const folderIndent = await masterAccount.locator('.tree-folder-row').first().evaluate((node) => getComputedStyle(node).paddingLeft)
    expect(folderIndent).toBe('48px')
    // t044 已修复：原 t027 断言未缩进的旧语义（accountTextBox.x 与 folderTextBox.x 相同）已由 t044 严格 24px 阶梯缩进测试替代，移除旧断言

    await page.getByRole('button', { name: '设置' }).click()
    await page.getByRole('button', { name: '通用' }).click()
    await page.getByRole('button', { name: '亮色', exact: true }).click()
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
    await page.getByRole('button', { name: '深色', exact: true }).click()
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
    // 设置已是工作区页面、没有"关闭"按钮（SettingsModal.test 断言
    // aria-label="关闭设置" 不存在）；退出设置走 Escape（closeSettings）。
    await page.keyboard.press('Escape')
    await expect(page.getByRole('button', { name: '通用' })).toHaveCount(0)

    await page.setViewportSize({ width: 761, height: 850 })
    await expect(sidebar).toBeVisible()
    await expect(page.getByRole('button', { name: '打开导航' })).toHaveCount(0)
    await page.setViewportSize({ width: 760, height: 850 })
    await expect(sidebar).toBeHidden()
    await page.getByRole('button', { name: '打开导航' }).click()
    await expect(sidebar).toBeVisible()
  })

  test('t032 AC-001/AC-002: 网页宽屏标题按钮常驻，完整隐藏侧栏后可原位恢复', async ({ page }) => {
    await setupStubApi(page, { authedInitially: true, accounts, folderStatsByAccount })
    await page.setViewportSize({ width: 1280, height: 800 })
    await page.goto('/')

    const sidebar = page.locator('aside.sidebar')
    const toggle = page.getByTestId('sidebar-toggle')
    await expect(toggle).toBeVisible()
    await expect(toggle).toHaveAttribute('aria-expanded', 'true')
    await expect(sidebar).toBeVisible()
    expect(await page.evaluate(() => 'kkmailDesktop' in window)).toBe(false)
    await expect(page.getByTestId('mac-titlebar-controls')).toHaveCount(0)

    const toggleBox = await toggle.boundingBox()
    const titleBox = await page.locator('.list-title').boundingBox()
    expect(toggleBox).not.toBeNull()
    expect(titleBox).not.toBeNull()
    expect(Math.abs(toggleBox!.y - titleBox!.y)).toBeLessThanOrEqual(4)

    await toggle.click()
    await expect(toggle).toHaveAttribute('aria-expanded', 'false')
    await expect(sidebar).toHaveCount(0)
    await expect(toggle).toBeFocused()
    const collapsedColumns = await page.locator('.workspace').evaluate((node) => getComputedStyle(node).gridTemplateColumns)
    expect(collapsedColumns.startsWith('48px')).toBe(false)

    await toggle.click()
    await expect(toggle).toHaveAttribute('aria-expanded', 'true')
    await expect(sidebar).toBeVisible()
    await expect(toggle).toBeFocused()

    await page.getByRole('button', { name: '设置' }).click()
    const settingsToggle = page.getByTestId('sidebar-toggle')
    await expect(settingsToggle).toHaveAttribute('aria-expanded', 'true')
    await settingsToggle.click()
    await expect(settingsToggle).toHaveAttribute('aria-expanded', 'false')
    await expect(page.locator('aside.sidebar')).toHaveCount(0)
    await settingsToggle.click()
    await expect(settingsToggle).toHaveAttribute('aria-expanded', 'true')
    await expect(page.locator('aside.sidebar')).toBeVisible()
  })

  test('t032 AC-006: 抽屉关闭恢复焦点，跨 760px 时移动与桌面状态分开', async ({ page }) => {
    await setupStubApi(page, { authedInitially: true, accounts, folderStatsByAccount })
    await page.setViewportSize({ width: 375, height: 720 })
    await page.goto('/')

    const sidebar = page.locator('aside.sidebar')
    const toggle = page.getByTestId('sidebar-toggle')
    const backdrop = page.getByTestId('drawer-backdrop')
    await expect(toggle).toHaveAttribute('aria-expanded', 'false')
    await toggle.click()
    await expect(toggle).toHaveAttribute('aria-expanded', 'true')
    await expect(sidebar).toBeVisible()
    await expect(backdrop).toBeVisible()

    await page.keyboard.press('Escape')
    await expect(backdrop).toHaveCount(0)
    await expect(toggle).toHaveAttribute('aria-expanded', 'false')
    await expect(toggle).toBeFocused()

    await toggle.click()
    await backdrop.click({ position: { x: 350, y: 200 } })
    await expect(backdrop).toHaveCount(0)
    await expect(toggle).toBeFocused()

    await toggle.click()
    await page.getByRole('button', { name: '所有收件箱', exact: true }).click()
    await expect(backdrop).toHaveCount(0)
    await expect(toggle).toBeFocused()

    await toggle.click()
    await page.setViewportSize({ width: 761, height: 720 })
    await expect(backdrop).toHaveCount(0)
    await expect(sidebar).toBeVisible()
    await expect(toggle).toHaveAttribute('aria-expanded', 'true')

    await toggle.click()
    await expect(toggle).toHaveAttribute('aria-expanded', 'false')
    await page.setViewportSize({ width: 760, height: 720 })
    await expect(sidebar).toBeHidden()
    await expect(toggle).toHaveAttribute('aria-expanded', 'false')
    await toggle.click()
    await expect(sidebar).toBeVisible()
    await expect(backdrop).toBeVisible()

    await page.setViewportSize({ width: 761, height: 720 })
    await expect(backdrop).toHaveCount(0)
    await expect(sidebar).toHaveCount(0)
    await expect(toggle).toHaveAttribute('aria-expanded', 'false')
    await expect(toggle).toBeFocused()
  })

  // t0242 replacement: the former macOS-desktop login drag-region test
  // asserted the removed Electron titlebar. The web-only contract is the
  // inverse: no drag region and no desktop bridge, even if a page tries
  // to inject one.
  test('t0242: 登录页不存在桌面拖动区或桌面外壳探测', async ({ page }) => {
    await page.addInitScript(() => {
      Object.defineProperty(window, 'kkmailDesktop', { value: { platform: 'darwin' }, configurable: true })
    })
    await setupStubApi(page, { authedInitially: false, accounts, folderStatsByAccount })
    await page.goto('/')

    await expect(page.getByText('登录密码')).toBeVisible()
    await expect(page.getByTestId('mac-login-drag-region')).toHaveCount(0)
    await expect(page.getByTestId('mac-titlebar-controls')).toHaveCount(0)
    await expect(page.getByTestId('sidebar-toggle')).toHaveCount(0)
  })

  test('t032 AC-007: 首次绘制前采用已保存主题，系统主题变化保持同步', async ({ page }) => {
    await setupStubApi(page, { authedInitially: true, accounts, folderStatsByAccount })
    await page.emulateMedia({ colorScheme: 'dark' })
    await page.route((url) => new URL(url).pathname === '/', async (route) => {
      const response = await route.fetch()
      const html = await response.text()
      await route.fulfill({
        response,
        body: html.replace('</head>', '<script>window.__themeBeforeApp = document.documentElement.dataset.theme</script></head>'),
      })
    })
    await page.addInitScript(() => {
      localStorage.setItem('mail-ui-storage', JSON.stringify({ state: { theme: 'light' }, version: 0 }))
    })
    await page.goto('/')
    expect(await page.evaluate(() => (window as Window & { __themeBeforeApp?: string }).__themeBeforeApp)).toBe('light')
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
    await expect(page.getByTestId('sidebar-toggle')).toHaveCSS('color', 'rgb(104, 106, 112)')

    await page.getByRole('button', { name: '设置' }).click()
    await page.getByRole('button', { name: '通用' }).click()
    await page.getByRole('button', { name: '深色', exact: true }).click()
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
    await expect(page.getByTestId('sidebar-toggle')).toHaveCSS('color', 'rgb(142, 142, 147)')

    await page.getByRole('button', { name: '跟随系统', exact: true }).click()
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  })

  test('t044 AC-001 ~ AC-004: 侧边栏顶层标题、子层级与状态提示像素级几何对齐与阶梯缩进', async ({ page }) => {
    await setupStubApi(page, {
      authedInitially: true,
      groups: [{ id: 'group-1', name: '工作分组', color: null, sort_order: 0 }],
      accounts: [
        { id: 'acc-1', email: 'user1@example.com', provider: 'imap', sync_state: 'idle', sync_enabled: true, group_id: 'group-1' },
        { id: 'acc-2', email: 'user2@example.com', provider: 'imap', sync_state: 'idle', sync_enabled: true, group_id: null },
      ],
      folderStatsByAccount: {
        'acc-1': [
          { folder_id: 'f-1', role: 'inbox', name: '收件箱', total_count: 5, unread_count: 1, remote_id: 'INBOX' },
        ],
        'acc-2': [
          { folder_id: 'f-2', role: 'inbox', name: '收件箱', total_count: 2, unread_count: 0, remote_id: 'INBOX' },
        ],
      },
    })
    await page.setViewportSize({ width: 1200, height: 800 })
    await page.goto('/')

    const sidebar = page.locator('aside.sidebar')
    await expect(sidebar).toBeVisible({ timeout: 10000 })

    // 1. AC-001: 顶层三类标题（所有账号、自定义分组、账号列表）的 chevron、icon、text 水平坐标严格对齐（<= 1px）
    const allAccountsSection = sidebar.locator('.tree-section').nth(0)
    const allAccountsChevron = await allAccountsSection.locator('.tree-disclosure, .tree-disclosure-slot').first().boundingBox()
    const allAccountsIcon = await allAccountsSection.locator('svg').nth(1).boundingBox()
    const allAccountsText = await allAccountsSection.locator('.tree-label').first().boundingBox()

    const groupHeading = sidebar.locator('.tree-group-heading').first()
    const groupChevron = await groupHeading.locator('.tree-disclosure').boundingBox()
    const groupIcon = await groupHeading.locator('.tree-group-select svg').first().boundingBox()
    const groupText = await groupHeading.locator('.tree-group-select .tree-label').boundingBox()

    const accountListSection = sidebar.locator('.tree-section').nth(2)
    const accountListHeading = accountListSection.locator('.tree-section-heading')
    const accountListChevron = await accountListHeading.locator('.tree-disclosure, .tree-disclosure-slot').first().boundingBox()
    const accountListIcon = await accountListHeading.locator('.tree-heading-main svg').first().boundingBox()
    const accountListText = await accountListHeading.locator('.tree-heading-main .tree-label').boundingBox()

    expect(allAccountsChevron).not.toBeNull()
    expect(groupChevron).not.toBeNull()
    expect(accountListChevron).not.toBeNull()
    expect(Math.abs(allAccountsChevron!.x - groupChevron!.x)).toBeLessThanOrEqual(1)
    expect(Math.abs(allAccountsChevron!.x - accountListChevron!.x)).toBeLessThanOrEqual(1)

    expect(allAccountsIcon).not.toBeNull()
    expect(groupIcon).not.toBeNull()
    expect(accountListIcon).not.toBeNull()
    expect(Math.abs(allAccountsIcon!.x - groupIcon!.x)).toBeLessThanOrEqual(1)
    expect(Math.abs(allAccountsIcon!.x - accountListIcon!.x)).toBeLessThanOrEqual(1)

    expect(allAccountsText).not.toBeNull()
    expect(groupText).not.toBeNull()
    expect(accountListText).not.toBeNull()
    expect(Math.abs(allAccountsText!.x - groupText!.x)).toBeLessThanOrEqual(1)
    expect(Math.abs(allAccountsText!.x - accountListText!.x)).toBeLessThanOrEqual(1)

    // 2. AC-002: 同一缩进层级兄弟节点对齐，子级文件夹与分类下账号形成 24px 阶梯缩进
    // 展开分组查看其子分类与子账号（均为 Level 1）
    await groupHeading.locator('.tree-disclosure').click()
    const groupChildren = sidebar.locator('.tree-group-children')
    await expect(groupChildren).toBeVisible()

    const groupCategory = groupChildren.locator('.tree-category-heading').first()
    const groupCategoryChevron = await groupCategory.locator('.tree-disclosure').boundingBox()
    const groupCategoryIcon = await groupCategory.locator('.tree-nav-row svg').first().boundingBox()
    const groupCategoryText = await groupCategory.locator('.tree-label').first().boundingBox()

    const groupAccount = groupChildren.locator('.tree-account-row').first()
    const groupAccountChevron = await groupAccount.locator('.tree-disclosure').boundingBox()
    const groupAccountIcon = await groupAccount.locator('.account-dot').boundingBox()
    const groupAccountText = await groupAccount.locator('.tree-label').boundingBox()

    expect(groupCategoryChevron).not.toBeNull()
    expect(groupAccountChevron).not.toBeNull()
    expect(Math.abs(groupCategoryChevron!.x - groupAccountChevron!.x)).toBeLessThanOrEqual(1)

    expect(groupCategoryIcon).not.toBeNull()
    expect(groupAccountIcon).not.toBeNull()
    expect(Math.abs(groupCategoryIcon!.x - groupAccountIcon!.x)).toBeLessThanOrEqual(1)

    expect(groupCategoryText).not.toBeNull()
    expect(groupAccountText).not.toBeNull()
    expect(Math.abs(groupCategoryText!.x - groupAccountText!.x)).toBeLessThanOrEqual(1)

    // 展开组内账号查看文件夹（Level 2）
    await groupAccount.locator('.tree-disclosure').click()
    const folderRow = groupChildren.locator('.tree-folder-row').first()
    await expect(folderRow).toBeVisible()
    const folderIcon = await folderRow.locator('svg').first().boundingBox()
    const folderText = await folderRow.locator('.tree-label').boundingBox()

    expect(folderIcon).not.toBeNull()
    expect(folderText).not.toBeNull()
    expect(folderIcon!.x).toBeGreaterThan(groupAccountIcon!.x)
    expect(Math.abs((folderIcon!.x - groupAccountIcon!.x) - 24)).toBeLessThanOrEqual(1)
    expect(Math.abs((folderText!.x - groupAccountText!.x) - 24)).toBeLessThanOrEqual(1)

    // 展开组内分类查看分类下账号（Level 2）
    await groupCategory.locator('.tree-disclosure').click()
    const categoryAccount = groupChildren.locator('.tree-category-account').first()
    await expect(categoryAccount).toBeVisible()
    const categoryAccountIcon = await categoryAccount.locator('.account-dot').boundingBox()
    const categoryAccountText = await categoryAccount.locator('.tree-label').boundingBox()

    expect(categoryAccountIcon).not.toBeNull()
    expect(categoryAccountText).not.toBeNull()
    expect(categoryAccountIcon!.x).toBeGreaterThan(groupCategoryIcon!.x)
    expect(Math.abs((categoryAccountIcon!.x - groupCategoryIcon!.x) - 24)).toBeLessThanOrEqual(1)
    expect(Math.abs((categoryAccountText!.x - groupCategoryText!.x) - 24)).toBeLessThanOrEqual(1)

    // Level 2 兄弟项水平对齐
    expect(Math.abs(folderIcon!.x - categoryAccountIcon!.x)).toBeLessThanOrEqual(1)
    expect(Math.abs(folderText!.x - categoryAccountText!.x)).toBeLessThanOrEqual(1)

    // 3. AC-003: 内联新建/重命名分组表单、加载状态与错误提示左内边距对齐所属层级
    await sidebar.locator('button[aria-label="新建分组"]').click()
    const newGroupForm = sidebar.locator('.tree-groups-section .tree-inline-form')
    await expect(newGroupForm).toBeVisible()
    const formPaddingLeft = await newGroupForm.evaluate((node) => getComputedStyle(node).paddingLeft)
    expect(formPaddingLeft).toBe('4px')

    // 黑盒验证：点击外部区域后新建分组表单自动收起消失
    await page.locator('.list-title').click()
    await expect(newGroupForm).not.toBeVisible()

    // 黑盒验证：点击 SB22 打开分组操作菜单，点击外部区域后菜单自动收起消失
    const groupMoreBtn = sidebar.locator('button[aria-label*="分组操作"]').first()
    if (await groupMoreBtn.isVisible()) {
      await groupMoreBtn.click()
      const groupMenu = sidebar.locator('.tree-group-menu')
      await expect(groupMenu).toBeVisible()
      await page.locator('.list-title').click()
      await expect(groupMenu).not.toBeVisible()
    }

    const loadingPaddingLeft = await page.evaluate(() => {
      const el = document.createElement('div')
      el.className = 'tree-loading'
      document.body.appendChild(el)
      const pl = getComputedStyle(el).paddingLeft
      el.remove()
      return pl
    })
    expect(loadingPaddingLeft).toBe('24px')

    const folderStatusPaddingLeft = await page.evaluate(() => {
      const el = document.createElement('div')
      el.className = 'tree-folder-status'
      document.body.appendChild(el)
      const pl = getComputedStyle(el).paddingLeft
      el.remove()
      return pl
    })
    expect(folderStatusPaddingLeft).toBe('48px')

    // 4. AC-004: aria-expanded 与键盘交互验证
    const allAccountsBtn = allAccountsSection.locator('.tree-disclosure, .tree-heading-main').first()
    expect(await allAccountsBtn.getAttribute('aria-expanded')).toBe('true')
    await allAccountsBtn.focus()
    await page.keyboard.press('Space')
    expect(await allAccountsBtn.getAttribute('aria-expanded')).toBe('false')
  })

  test('t092: Gmail [Gmail] 扁平化、不可选目录禁用且无未知角标、同角色活跃目录消歧', async ({ page }) => {
    const customAccounts = [
      { id: 'acc-1', email: 'gmail@gmail.com', provider: 'imap', account_type: 'imap', sync_enabled: true },
      { id: 'acc-2', email: 'dual@example.com', provider: 'imap', account_type: 'imap', sync_enabled: true },
    ]
    const customStats = {
      'acc-1': [
        { folder_id: 'g-inbox', remote_id: 'INBOX', name: 'INBOX', role: 'inbox', kind: 'container' as const, selectable: true, unread_count: 1, total_count: 3, parent_remote_id: null },
        { folder_id: 'g-root', remote_id: '[Gmail]', name: '[Gmail]', role: 'other', kind: 'container' as const, selectable: false, unread_count: null, total_count: null, parent_remote_id: null },
        { folder_id: 'g-imp', remote_id: '[Gmail]/Important', name: '[Gmail]/Important', role: 'important', kind: 'view' as const, selectable: true, unread_count: 1, total_count: 4, parent_remote_id: '[Gmail]' },
        { folder_id: 'g-all', remote_id: '[Gmail]/All Mail', name: '[Gmail]/All Mail', role: 'all', kind: 'view' as const, selectable: true, unread_count: 2, total_count: 10, parent_remote_id: '[Gmail]' },
        { folder_id: 'g-client', remote_id: '[Gmail]/重要客户', name: '[Gmail]/重要客户', role: 'other', kind: 'container' as const, selectable: true, unread_count: 0, total_count: 2, parent_remote_id: '[Gmail]' },
        { folder_id: 'arch-parent', remote_id: 'ArchiveParent', name: 'ArchiveParent', role: 'archive', kind: 'container' as const, selectable: false, unread_count: null, total_count: null, parent_remote_id: null },
      ],
      'acc-2': [
        { folder_id: 'i-1', remote_id: 'INBOX', name: 'INBOX', role: 'inbox', kind: 'container' as const, selectable: true, unread_count: 1, total_count: 3, parent_remote_id: null },
        { folder_id: 'i-2', remote_id: 'AltInbox', name: 'AltInbox', role: 'inbox', kind: 'container' as const, selectable: true, unread_count: 0, total_count: 2, parent_remote_id: null },
      ],
    }

    await setupStubApi(page, { authedInitially: true, accounts: customAccounts, folderStatsByAccount: customStats })
    await page.goto('/')

    const acc1Row = page.locator('.tree-account-block[data-drop-list="master"]').filter({ hasText: 'gmail@gmail.com' })
    const acc2Row = page.locator('.tree-account-block[data-drop-list="master"]').filter({ hasText: 'dual@example.com' })
    await expect(acc1Row).toBeVisible({ timeout: 10000 })

    await acc1Row.locator('.tree-disclosure').click()
    await acc2Row.locator('.tree-disclosure').click()

    await expect(acc1Row.locator('.tree-label', { hasText: /^重要邮件$/ })).toBeVisible()
    await expect(acc1Row.locator('.tree-label', { hasText: /^所有邮件$/ })).toBeVisible()
    await expect(acc1Row.locator('.tree-label', { hasText: /^重要客户$/ })).toBeVisible()
    await expect(acc1Row.locator('.tree-label', { hasText: '[Gmail]' })).toHaveCount(0)

    const nonSelectableArchive = acc1Row.locator('.tree-folder-row', { hasText: '归档' })
    await expect(nonSelectableArchive).toBeDisabled()
    await expect(nonSelectableArchive.locator('.unread-badge-unknown')).toHaveCount(0)

    await expect(acc2Row.locator('.tree-label', { hasText: /^收件箱 · INBOX$/ })).toBeVisible()
    await expect(acc2Row.locator('.tree-label', { hasText: /^收件箱 · AltInbox$/ })).toBeVisible()
  })

  test('t0282: 本地目录位于所有账号下，几何对齐、图标独立、随父折叠且独占选中', async ({ page }) => {
    await setupStubApi(page, { authedInitially: true, accounts, folderStatsByAccount })
    await page.goto('/')
    await page.setViewportSize({ width: 1200, height: 800 })
    const section = page.locator('.tree-section').filter({ has: page.locator('[data-ui="SB12"]') })
    await expect(section.locator('[data-ui="SB25"]')).toBeVisible({ timeout: 10000 })
    await expect(section.locator('[data-ui="SB25"]')).toHaveText('本地发件箱')
    await expect(section.locator('[data-ui="SB26"]')).toHaveText('验证码')
    await expect(page.locator('.settings-button')).toHaveCount(0)

    const measureRows = () => page.evaluate(() => {
      const sectionElement = document.querySelector('[data-ui="SB12"]')!.closest('.tree-section')!
      const selectors = [
        '[data-ui="SB13"][aria-label="所有收件箱"]',
        '[data-ui="SB13"][aria-label="所有未读"]',
        '[data-ui="SB25"]',
        '[data-ui="SB26"]',
      ]
      return selectors.map(selector => {
        const button = sectionElement.querySelector(selector) as HTMLElement
        const svg = button.querySelector('svg')!
        const label = button.querySelector('.tree-label')!
        const heading = button.closest('.tree-category-heading')!
        const box = button.getBoundingClientRect()
        const icon = svg.getBoundingClientRect()
        const text = label.getBoundingClientRect()
        return {
          selector,
          height: box.height,
          iconX: icon.x,
          iconWidth: icon.width,
          labelX: text.x,
          iconClass: svg.getAttribute('class') || '',
          disclosureButton: heading.querySelector('button.tree-disclosure') !== null,
          disclosureSlot: heading.querySelector('.tree-disclosure-slot') !== null,
          disclosureAriaExpanded: heading.querySelector('button.tree-disclosure')?.getAttribute('aria-expanded') ?? null,
        }
      })
    })

    const assertAligned = (rows: Awaited<ReturnType<typeof measureRows>>) => {
      const base = rows[0]
      for (const row of rows) {
        expect(Math.abs(row.height - base.height)).toBeLessThanOrEqual(1)
        expect(Math.abs(row.iconX - base.iconX)).toBeLessThanOrEqual(1)
        expect(Math.abs(row.labelX - base.labelX)).toBeLessThanOrEqual(1)
        expect(Math.abs(row.iconWidth - base.iconWidth)).toBeLessThanOrEqual(1)
      }
      expect(new Set(rows.map(row => row.iconClass)).size).toBe(4)
      expect(rows[3].iconClass).toContain('lucide-shield-check')
      for (const row of rows) {
        expect(row.disclosureButton).toBe(true)
        expect(row.disclosureSlot).toBe(false)
      }
    }

    assertAligned(await measureRows())

    await section.locator('[data-ui="SB25"]').click()
    await expect(section.locator('.tree-category-heading.active [data-ui="SB25"]')).toHaveCount(1)
    await expect(section.locator('.tree-category-heading.active')).toHaveCount(1)
    await section.locator('[data-ui="SB26"]').click()
    await expect(section.locator('.tree-category-heading.active [data-ui="SB26"]')).toHaveCount(1)
    await expect(section.locator('.tree-category-heading.active')).toHaveCount(1)
    await section.locator('[data-ui="SB13"][aria-label="所有收件箱"]').click()
    await expect(section.locator('.tree-category-heading.active [data-ui="SB13"]')).toHaveCount(1)
    await expect(section.locator('.tree-category-heading.active')).toHaveCount(1)

    await section.locator('[data-ui="SB12"]').click()
    await expect(section.locator('[data-ui="SB25"]')).toHaveCount(0)
    await expect(section.locator('[data-ui="SB26"]')).toHaveCount(0)
    await section.locator('[data-ui="SB12"]').click()
    await expect(section.locator('[data-ui="SB25"]')).toBeVisible()
    await section.locator('[data-ui="SB25"]').click()
    await expect(section.locator('.tree-category-heading.active [data-ui="SB25"]')).toHaveCount(1)
    await expect(section.locator('.tree-category-heading.active')).toHaveCount(1)
    await section.locator('[data-ui="SB26"]').click()
    await expect(section.locator('.tree-category-heading.active [data-ui="SB26"]')).toHaveCount(1)
    await expect(section.locator('.tree-category-heading.active')).toHaveCount(1)
    await section.locator('[data-ui="SB13"][aria-label="所有收件箱"]').click()
    await expect(section.locator('.tree-category-heading.active [data-ui="SB13"]')).toHaveCount(1)
    await expect(section.locator('.tree-category-heading.active')).toHaveCount(1)

    const outboxHeading = section.locator('[data-ui="SB25"]').locator('xpath=ancestor::div[contains(@class,"tree-category-heading")]')
    const codesHeading = section.locator('[data-ui="SB26"]').locator('xpath=ancestor::div[contains(@class,"tree-category-heading")]')
    await outboxHeading.locator('button.tree-disclosure').click()
    await expect(outboxHeading.locator('button.tree-disclosure')).toHaveAttribute('aria-expanded', 'true')
    await expect(codesHeading.locator('button.tree-disclosure')).toHaveAttribute('aria-expanded', 'false')
    await expect(section.locator('.tree-category-block').filter({ has: page.locator('[data-ui="SB25"]') }).locator('.tree-category-account')).toHaveCount(3)
    await expect(section.locator('.tree-category-block').filter({ has: page.locator('[data-ui="SB25"]') }).locator('.tree-category-account .account-dot')).toHaveCount(3)
    await codesHeading.locator('button.tree-disclosure').click()
    await expect(codesHeading.locator('button.tree-disclosure')).toHaveAttribute('aria-expanded', 'true')

    await page.setViewportSize({ width: 375, height: 667 })
    await page.locator('.sidebar-expand-btn').click()
    await expect(page.locator('aside.sidebar')).toBeVisible()
    assertAligned(await measureRows())
  })

  test('t0282: 验证码目录默认隐藏、揭示后首行大号等宽数字且窄屏不被长地址挤压', async ({ page }) => {
    await setupStubApi(page, { authedInitially: true, accounts, folderStatsByAccount })
    const record = {
      id: 'code-1', account_id: 'acc-1', account_email: 'alpha@example.com',
      from_address: 'very-long-sender-name-that-must-wrap-inside-the-card@example.com',
      subject: '验证码通知', sort_time: '2027-01-01T00:00:00Z', is_read: false,
      verification: { codes: ['001234', '002345'], recipient: 'alpha@example.com', expires_at: '2099-01-01T00:00:00Z' },
    }
    await page.route('**/verification-codes**', route => route.fulfill({ json: { items: [record], indexing: false } }))
    await page.route('**/messages/*/locate', route => route.fulfill({ json: record }))
    await page.setViewportSize({ width: 360, height: 740 })
    await page.goto('/')
    await page.locator('.sidebar-expand-btn').click()
    await page.getByRole('button', { name: '验证码', exact: true }).click()
    const pane = page.getByRole('region', { name: '验证码列表' })
    const article = pane.locator('article').first()
    await expect(article).toBeVisible()
    await expect(article.locator('.code-digits')).toHaveCount(0)
    await expect(article.locator('button.code-copy-btn')).toHaveCount(2)
    await expect(article.locator('button.code-copy-btn').first()).toHaveText('复制码1')
    await expect(article).not.toContainText('001234')

    await pane.getByRole('checkbox').uncheck()
    const digits = article.locator('.code-digits')
    await expect(digits).toHaveCount(2)
    await expect(digits.first()).toHaveText('001234')
    await expect(article.locator('.code-candidates')).toBeVisible()
    const measure = () => article.evaluate(node => {
      const candidates = node.querySelector('.code-candidates') as HTMLElement
      const origin = node.querySelector('.code-origin') as HTMLElement
      const originStrong = origin.querySelector('strong') as HTMLElement
      const digitsElement = node.querySelector('.code-digits') as HTMLElement
      const values = [...node.querySelectorAll('.code-digits')].map(item => item.getBoundingClientRect())
      const originBox = origin.getBoundingClientRect()
      const cardBox = node.getBoundingClientRect()
      const style = getComputedStyle(digitsElement)
      const rgb = (value: string) => (value.match(/[\d.]+/g) || []).map(Number)
      const luminance = (color: number[]) => {
        const channels = color.slice(0, 3).map(channel => {
          const scaled = channel / 255
          return scaled <= 0.03928 ? scaled / 12.92 : ((scaled + 0.055) / 1.055) ** 2.4
        })
        return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]
      }
      const backgroundOf = (element: HTMLElement) => {
        let current: HTMLElement | null = element
        while (current) {
          const parts = rgb(getComputedStyle(current).backgroundColor)
          if (parts.length >= 3 && (parts.length < 4 || parts[3] > 0.5)) return parts
          current = current.parentElement
        }
        return [255, 255, 255]
      }
      const foreground = rgb(style.color)
      const background = backgroundOf(digitsElement)
      const light = luminance(foreground)
      const dark = luminance(background)
      const contrast = (Math.max(light, dark) + 0.05) / (Math.min(light, dark) + 0.05)
      return {
        viewport: window.innerWidth,
        fontSize: parseFloat(style.fontSize),
        originFontSize: parseFloat(getComputedStyle(originStrong).fontSize),
        fontWeight: Number(style.fontWeight),
        fontFamily: style.fontFamily.toLowerCase(),
        contrast,
        selected: node.classList.contains('selected'),
        candidatesTop: candidates.getBoundingClientRect().top,
        originTop: originBox.top,
        values: values.map(box => ({ left: box.left, right: box.right, width: box.width, height: box.height })),
        originRight: originBox.right,
        cardRight: cardBox.right,
        cardLeft: cardBox.left,
      }
    })
    const assertReadable = (layout: Awaited<ReturnType<typeof measure>>) => {
      expect(layout.fontSize).toBeGreaterThan(layout.originFontSize)
      expect(layout.fontWeight).toBeGreaterThanOrEqual(700)
      expect(layout.fontFamily).toContain('mono')
      expect(layout.contrast).toBeGreaterThanOrEqual(4.5)
      for (const value of layout.values) {
        expect(value.width).toBeGreaterThan(0)
        expect(value.height).toBeGreaterThan(0)
        expect(value.left).toBeGreaterThanOrEqual(0)
        expect(value.right).toBeLessThanOrEqual(layout.viewport)
      }
      expect(layout.originRight).toBeLessThanOrEqual(layout.cardRight + 1)
      expect(layout.cardLeft).toBeGreaterThanOrEqual(0)
    }
    const lightLayout = await measure()
    expect(lightLayout.candidatesTop).toBeLessThanOrEqual(lightLayout.originTop)
    assertReadable(lightLayout)

    await page.evaluate(() => { document.documentElement.dataset.theme = 'dark' })
    assertReadable(await measure())
    await page.evaluate(() => { document.documentElement.dataset.theme = 'light' })

    await expect(article.getByText(/预计过期/)).toBeVisible()
    await expect(article.getByText('alpha@example.com')).toBeVisible()
    await page.setViewportSize({ width: 1200, height: 800 })
    await article.getByRole('button', { name: /打开原信/ }).click()
    const selected = pane.locator('article.selected').first()
    await expect(selected).toBeVisible()
    const selectedLayout = await measure()
    expect(selectedLayout.selected).toBe(true)
    assertReadable(selectedLayout)
  })

  test('t0291: 隐藏验证码控件位于写信左侧且只属于验证码界面，原信详情不重复显示验证码条', async ({ page }) => {
    await setupStubApi(page, { authedInitially: true, accounts, folderStatsByAccount })
    const record = {
      id: 'code-1', account_id: 'acc-1', account_email: 'alpha@example.com',
      from_address: 'noreply@example.com', subject: '验证码通知',
      sort_time: '2027-01-01T00:00:00Z', is_read: false,
      verification: { codes: ['001234'], recipient: 'alpha@example.com' },
    }
    const detail = {
      id: 'code-1', account_id: 'acc-1', subject: '验证码通知',
      from: 'No Reply <noreply@example.com>', from_address: 'noreply@example.com', from_name: 'No Reply',
      to: 'alpha@example.com', to_addresses: [{ name: null, address: 'alpha@example.com', text: null }],
      cc: '', cc_addresses: [], sort_time: '2027-01-01T00:00:00Z', date: '2027-01-01T00:00:00Z',
      is_read: false, is_flagged: false, has_attachments: false,
      body: 'Your verification code is 001234.', body_text: 'Your verification code is 001234.',
      body_html: 'Your verification code is 001234.', body_type: 'text', parse_error: null,
      verification: { codes: ['001234'] }, attachments: [],
      remote_images_allowed: false, remote_images_message_allowed: false,
      remote_images_sender_allowed: false, remote_images: [],
    }
    await page.route('**/verification-codes**', route => route.fulfill({ json: { items: [record], indexing: false } }))
    await page.route('**/messages/*/locate', route => route.fulfill({ json: record }))
    await page.route('**/api/mail/messages/code-1', route => route.fulfill({ json: detail }))
    await page.setViewportSize({ width: 360, height: 740 })
    await page.goto('/')
    await expect(page.getByText('欢迎体验 kkmail 邮件内核')).toBeVisible({ timeout: 10000 })
    await expect(page.getByText('隐藏验证码')).toHaveCount(0)
    await expect(page.locator('.list-primary-actions .code-hidden-toggle')).toHaveCount(0)

    await page.locator('.sidebar-expand-btn').click()
    await page.getByRole('button', { name: '验证码', exact: true }).click()
    const pane = page.getByRole('region', { name: '验证码列表' })
    await expect(pane.locator('article')).toHaveCount(1)
    const layout = await pane.evaluate(node => {
      const actions = node.querySelector('.list-primary-actions') as HTMLElement
      const row = node.querySelector('.list-title-row') as HTMLElement
      const label = [...actions.querySelectorAll('label')].find(item => item.textContent?.includes('隐藏验证码')) as HTMLElement
      const checkbox = label?.querySelector('input[type="checkbox"]') as HTMLInputElement | null
      const compose = actions.querySelector('button[aria-label="写信"]') as HTMLElement
      const box = (element: HTMLElement) => {
        const rect = element.getBoundingClientRect()
        return { left: rect.left, right: rect.right, top: rect.top, bottom: rect.bottom }
      }
      return {
        labelInActions: actions.contains(label), labelFollowedByCompose: label?.nextElementSibling === compose,
        checkboxPresent: Boolean(checkbox), labelBox: box(label), checkboxBox: box(checkbox!), composeBox: box(compose),
        actionsBox: box(actions), rowBox: box(row), paneScrollWidth: node.scrollWidth, paneClientWidth: node.clientWidth,
        checkboxCount: node.querySelectorAll('input[type="checkbox"]').length,
      }
    })
    expect(layout.checkboxPresent).toBe(true)
    expect(layout.labelInActions).toBe(true)
    expect(layout.labelFollowedByCompose).toBe(true)
    expect(layout.checkboxCount).toBe(1)
    expect(layout.labelBox.right).toBeLessThanOrEqual(layout.composeBox.left)
    expect(layout.checkboxBox.left).toBeGreaterThanOrEqual(layout.labelBox.left)
    expect(layout.composeBox.right).toBeLessThanOrEqual(layout.actionsBox.right + 1)
    expect(layout.paneScrollWidth).toBeLessThanOrEqual(layout.paneClientWidth + 1)
    expect(await pane.locator('article .code-digits').count()).toBe(0)
    await pane.locator('label.code-hidden-toggle input[type="checkbox"]').uncheck()
    await expect(pane.locator('article .code-digits')).toHaveText('001234')
    await pane.locator('label.code-hidden-toggle input[type="checkbox"]').check()
    await expect(pane.locator('article .code-digits')).toHaveCount(0)
    await expect(pane.getByRole('button', { name: '复制验证码 1' })).toBeVisible()

    await pane.locator('article').getByRole('button', { name: /打开原信/ }).click()
    const reader = page.locator('.reader-pane')
    await expect(reader.locator('.email-body-text')).toContainText('Your verification code is 001234.')
    await expect(reader.getByRole('button', { name: '复制验证码 1' })).toHaveCount(0)
  })

  test('t0295: 本地目录折叠展开按账号过滤、刷新保持与互斥选中', async ({ page }) => {
    const accounts = [
      { id: 'acc-1', email: 'alpha@example.com', provider: 'imap', sync_state: 'idle', sync_enabled: true },
      { id: 'acc-2', email: 'beta@example.com', provider: 'imap', sync_state: 'idle', sync_enabled: true },
      { id: 'acc-3', email: 'gamma@example.com', provider: 'imap', sync_state: 'idle', sync_enabled: false },
    ]
    await setupStubApi(page, { authedInitially: true, accounts, folderStatsByAccount })
    const outboundRows = [
      { id: 'out-a', state: 'draft', history: false, revision: 1, updated_at: '2027-01-02T01:00:00Z', sender_id: 'acc-1', sender: 'alpha@example.com', subject: 'Alpha draft' },
      { id: 'out-b', state: 'draft', history: false, revision: 1, updated_at: '2027-01-02T00:00:00Z', sender_id: 'acc-2', sender: 'beta@example.com', subject: 'Beta draft' },
    ]
    const codeRows = [
      { id: 'code-a', account_id: 'acc-1', account_email: 'alpha@example.com', from_address: 'sender-alpha@example.net', subject: 'A', sort_time: '2027-01-02T02:00:00Z', is_read: false, verification: { codes: ['111111'] } },
      { id: 'code-b', account_id: 'acc-2', account_email: 'beta@example.com', from_address: 'sender-beta@example.net', subject: 'B', sort_time: '2027-01-02T01:00:00Z', is_read: false, verification: { codes: ['222222'] } },
    ]
    const outgoingAccountIds: Array<string | null> = []
    const codesAccountIds: Array<string | null> = []
    await page.route('**/api/outgoing?**', route => {
      const url = new URL(route.request().url())
      const accountId = url.searchParams.get('account_id')
      outgoingAccountIds.push(accountId)
      return route.fulfill({ json: outboundRows.filter(row => !accountId || row.sender_id === accountId) })
    })
    await page.route('**/api/mail/verification-codes**', route => {
      const url = new URL(route.request().url())
      const accountId = url.searchParams.get('account_id')
      codesAccountIds.push(accountId)
      return route.fulfill({ json: { items: codeRows.filter(row => !accountId || row.account_id === accountId), indexing: false } })
    })
    await page.route('**/api/outgoing/*', route => {
      const id = new URL(route.request().url()).pathname.split('/').pop()
      const row = outboundRows.find(item => item.id === id)!
      return route.fulfill({ json: { ...row, draft: { sender_id: row.sender_id, to: '', cc: '', bcc: '', subject: row.subject, text: 'scoped body', files: [] } } })
    })
    await page.goto('/')
    await page.setViewportSize({ width: 1200, height: 800 })
    const section = page.locator('.tree-section').filter({ has: page.locator('[data-ui="SB12"]') })
    const outboxBlock = section.locator('.tree-category-block').filter({ has: page.locator('[data-ui="SB25"]') })
    const codesBlock = section.locator('.tree-category-block').filter({ has: page.locator('[data-ui="SB26"]') })
    await expect(section.locator('[data-ui="SB25"]')).toBeVisible({ timeout: 10000 })

    await outboxBlock.locator('button.tree-disclosure').click()
    await expect(outboxBlock.locator('.tree-category-account')).toHaveCount(2)
    await expect(outboxBlock.getByText('gamma@example.com')).toHaveCount(0)
    await codesBlock.locator('button.tree-disclosure').click()
    await expect(codesBlock.locator('.tree-category-account')).toHaveCount(2)
    await expect.poll(async () => {
      const prefs = await page.evaluate(async () => (await (await fetch('/api/preferences')).json()).preferences)
      return prefs.expanded_sidebar_categories
    }).toEqual(expect.arrayContaining(['local:outbox', 'local:codes']))

    await page.reload()
    await expect(section.locator('[data-ui="SB25"]')).toBeVisible({ timeout: 10000 })
    await expect(outboxBlock.locator('button.tree-disclosure')).toHaveAttribute('aria-expanded', 'true')
    await expect(codesBlock.locator('button.tree-disclosure')).toHaveAttribute('aria-expanded', 'true')

    await outboxBlock.locator('.tree-category-account').filter({ hasText: 'alpha@example.com' }).click()
    await expect(page.getByRole('region', { name: '本地发件箱列表' })).toContainText('Alpha draft')
    await expect(page.getByRole('region', { name: '本地发件箱列表' })).not.toContainText('Beta draft')
    await expect(outboxBlock.locator('.tree-category-account.active')).toHaveText('alpha@example.com')
    await expect(outboxBlock.locator('.tree-category-heading.active')).toHaveCount(0)
    expect(outgoingAccountIds.at(-1)).toBe('acc-1')
    await expect(page.getByRole('button', { name: 'alpha@example.com', exact: true }).last()).toBeVisible()

    await codesBlock.locator('.tree-category-account').filter({ hasText: 'beta@example.com' }).click()
    await expect(page.getByRole('region', { name: '验证码列表' })).toContainText('sender-beta@example.net')
    await expect(page.getByRole('region', { name: '验证码列表' })).not.toContainText('sender-alpha@example.net')
    await expect(codesBlock.locator('.tree-category-account.active')).toHaveText('beta@example.com')
    await expect(outboxBlock.locator('.tree-category-account.active')).toHaveCount(0)
    expect(codesAccountIds.at(-1)).toBe('acc-2')

    await section.locator('[data-ui="SB26"]').click()
    await expect(page.getByRole('region', { name: '验证码列表' })).toContainText('sender-alpha@example.net')
    await expect(page.getByRole('region', { name: '验证码列表' })).toContainText('sender-beta@example.net')
    await expect(codesBlock.locator('.tree-category-account.active')).toHaveCount(0)
    await expect(codesBlock.locator('.tree-category-heading.active')).toHaveCount(1)
    expect(codesAccountIds.at(-1)).toBeNull()

    await page.setViewportSize({ width: 375, height: 667 })
    await page.getByRole('button', { name: '打开导航' }).click()
    await expect(page.locator('aside.sidebar')).toBeVisible()
    await expect(outboxBlock.locator('button.tree-disclosure')).toHaveAttribute('aria-expanded', 'true')
    const geometry = await page.evaluate(() => {
      const heading = document.querySelector('[data-ui="SB26"]')!.closest('.tree-category-heading')!
      const title = heading.querySelector('[data-ui="SB26"] svg')!.getBoundingClientRect()
      const base = document.querySelector('[data-ui="SB13"][aria-label="所有收件箱"]')!
      const baseIcon = base.querySelector('svg')!.getBoundingClientRect()
      const block = document.querySelector('[data-ui="SB26"]')!.closest('.tree-category-block')!
      const row = block.querySelector('.tree-category-account')!
      return {
        iconDelta: Math.abs(title.width - baseIcon.width),
        disclosure: heading.querySelector('button.tree-disclosure')?.getAttribute('aria-expanded'),
        hasShield: heading.querySelector('svg.lucide-shield-check') !== null,
        accountPadding: getComputedStyle(row).paddingLeft,
      }
    })
    expect(geometry.iconDelta).toBeLessThanOrEqual(1)
    expect(geometry.disclosure).toBe('true')
    expect(geometry.hasShield).toBe(true)
    expect(geometry.accountPadding).toBe('48px')
  })

})
