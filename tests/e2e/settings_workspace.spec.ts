import { expect, test, type Page } from '@playwright/test'
import { assertNoHorizontalOverflow, assertNoOverlap, rectsOverlap } from './layoutGeometry'
import { FAKE_CSRF_TOKEN, setupStubApi } from './stubApi'

async function settingsFixture(page: Page) {
  const groups = [{ id: 'work', name: '工作邮箱', color: null, sort_order: 0 }]
  const accounts = Array.from({ length: 18 }, (_, index) => ({
    id: `settings-${index}`, email: index === 0 ? 'long-address-for-settings@gmail.com' : `account-${index}@example.com`,
    provider: 'imap', account_type: 'imap', group_id: index % 2 ? undefined : 'work',
    sync_enabled: index !== 1,
    credential_state: index === 0 ? 'invalid' : 'valid',
    connectivity_state: 'connected', sync_activity: 'idle', last_connectivity_error: null,
  }))
  await setupStubApi(page, { authedInitially: true, accounts, groups })
  await page.route('**/api/accounts**', async route => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    if (path === '/api/accounts' && request.method() === 'GET') return route.fulfill({ json: {
      accounts: accounts.map(account => ({ ...account, group_name: groups.find(group => group.id === account.group_id)?.name || null })),
      total: accounts.length, limit: 200, offset: 0, has_more: false,
    } })
    if (request.method() === 'PATCH') {
      expect(request.headers()['x-csrf-token']).toBe(FAKE_CSRF_TOKEN)
      const account = accounts.find(item => path === `/api/accounts/${item.id}`)!
      Object.assign(account, request.postDataJSON())
      return route.fulfill({ json: account })
    }
    return route.fallback()
  })
  await page.route('**/api/settings', route => route.fulfill({ json: { settings: { app_timezone: 'Asia/Shanghai', mail_fetch_timeout_seconds: '120' } } }))
  await page.goto('/')
  await page.getByRole('button', { name: '设置', exact: true }).click()
  await expect(page.getByRole('heading', { name: '账户管理' })).toBeVisible()
}

test('settings workspace: filters, sync preference, native modal keyboard and separate sections', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 960 })
  await settingsFixture(page)
  const settings = page.getByRole('region', { name: '应用设置' })
  // credential_state=invalid renders the 认证失败 health state; the old
  // blanket 同步失败 single-value label must be absent.
  await expect(settings.locator('.settings-sync-status').getByText('认证失败', { exact: true })).toBeVisible()
  await expect(settings.getByText('同步失败', { exact: true })).toHaveCount(0)
  await settings.getByRole('searchbox', { name: '搜索账户' }).fill('gmail.com')
  await expect(settings.locator('.settings-account-row')).toHaveCount(1)
  await settings.getByRole('switch', { name: '暂停同步 long-address-for-settings@gmail.com' }).click()
  await expect(settings.getByRole('switch', { name: '启用同步 long-address-for-settings@gmail.com' })).toHaveAttribute('aria-checked', 'false')
  await settings.getByRole('searchbox', { name: '搜索账户' }).fill('')

  const add = settings.getByRole('button', { name: '添加账户', exact: true })
  await add.click()
  const dialog = page.getByRole('dialog', { name: '添加账户' })
  await expect(dialog).toBeVisible()
  await expect(dialog.getByLabel('邮箱地址')).toBeFocused()
  await page.keyboard.press('Shift+Tab')
  expect(await dialog.evaluate(node => node.contains(document.activeElement))).toBe(true)
  await dialog.locator('#account-vendor').click()
  const vendorPopover = page.locator('[data-select-open="true"]').last()
  await expect(vendorPopover).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(vendorPopover).not.toBeVisible()
  await expect(dialog).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(dialog).not.toBeVisible()
  await expect(add).toBeFocused()
  await expect(settings).toBeVisible()

  await settings.getByRole('button', { name: '分组管理', exact: true }).click()
  await settings.getByRole('button', { name: '查看 工作邮箱 的账户' }).click()
  await expect(settings.getByRole('combobox', { name: '按分组筛选' })).toHaveAttribute('data-select-value', 'work')
  await expect(settings.locator('.settings-account-row')).toHaveCount(9)
  await settings.getByRole('button', { name: '通用', exact: true }).click()
  await settings.getByRole('button', { name: '深色', exact: true }).click()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
})

test('settings workspace: narrow layouts preserve account controls and avoid overflow', async ({ page }) => {
  await settingsFixture(page)
  const settings = page.getByRole('region', { name: '应用设置' })
  for (const width of [1100, 900, 761, 760, 390, 360, 320]) {
    await page.setViewportSize({ width, height: 700 })
    await expect(settings.getByRole('button', { name: '添加账户', exact: true })).toBeVisible()
    await expect(settings.getByRole('combobox', { name: '移动 long-address-for-settings@gmail.com' })).toBeVisible()
    expect(await settings.evaluate(node => node.scrollWidth <= node.clientWidth)).toBe(true)
    expect(await settings.locator('.settings-content').evaluate(node => node.scrollWidth <= node.clientWidth)).toBe(true)
    if (width === 360) {
      const layout = await settings.locator('.settings-account-row').first().evaluate(row => {
        const select = row.querySelector('.ds-select')
        const status = row.querySelector('.settings-sync-status')
        const actions = row.querySelector('.settings-row-actions')
        const toolbarSelect = document.querySelector('.settings-toolbar .ds-select')
        const box = (element: Element) => {
          const rect = element.getBoundingClientRect()
          return { x: rect.x, y: rect.y, width: rect.width, height: rect.height }
        }
        return {
          gridArea: select ? getComputedStyle(select).gridArea : '',
          status: status ? box(status) : null,
          actions: actions ? box(actions) : null,
          select: select ? box(select) : null,
          toolbarMaxWidth: toolbarSelect ? getComputedStyle(toolbarSelect).maxWidth : '',
        }
      })
      expect(layout.gridArea.split(' ')[0]).toBe('group')
      expect(layout.select).not.toBeNull()
      expect(layout.status).not.toBeNull()
      expect(layout.actions).not.toBeNull()
      expect(rectsOverlap(layout.select!, layout.status!)).toBe(false)
      expect(rectsOverlap(layout.select!, layout.actions!)).toBe(false)
      expect(layout.toolbarMaxWidth).toBe('none')
      await assertNoHorizontalOverflow(settings.locator('.settings-content'))
    }
    await settings.getByRole('button', { name: '通用', exact: true }).click()
    await expect(settings.getByRole('button', { name: '跟随系统', exact: true })).toBeVisible()
    expect(await settings.locator('.settings-content').evaluate(node => node.scrollWidth <= node.clientWidth)).toBe(true)
    await settings.getByRole('button', { name: '账户管理', exact: true }).click()
  }
  await settings.getByRole('button', { name: '添加账户', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '添加账户' })
  expect(await dialog.evaluate(node => node.scrollWidth <= node.clientWidth)).toBe(true)
  await dialog.getByRole('button', { name: '取消', exact: true }).click()
  await settings.getByRole('checkbox', { name: '选择当前筛选的全部账户' }).check()
  await expect(settings.getByRole('button', { name: '移动分组', exact: true })).toBeVisible()
  await page.setViewportSize({ width: 320, height: 568 })
  expect(await settings.locator('.settings-content').evaluate(node =>
    node.scrollHeight <= node.clientHeight || ['auto', 'scroll'].includes(getComputedStyle(node).overflowY),
  )).toBe(true)
  // Two buttons are named 立即同步 at this point (ST15 sync-all and the
  // bulk-bar one, visible because every account is selected): target
  // ST15 by its data-ui id and check the bulk-bar button separately.
  await settings.locator('button[data-ui="ST15"]').scrollIntoViewIfNeeded()
  await expect(settings.locator('button[data-ui="ST15"]')).toBeVisible()
  await expect(settings.getByLabel('批量账户操作').getByRole('button', { name: '立即同步', exact: true })).toBeVisible()
})


async function openGroupPopover(page: Page, triggerName: RegExp | string) {
  const settings = page.getByRole('region', { name: '应用设置' })
  const trigger = settings.getByRole('combobox', { name: triggerName })
  await trigger.scrollIntoViewIfNeeded()
  await trigger.click()
  const popover = page.locator('[data-select-open="true"]').last()
  await expect(popover).toBeVisible()
  return { settings, trigger, popover }
}

test('settings account group popover escapes clipping and follows list scroll (t111 AC-002)', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 960 })
  await settingsFixture(page)
  const settings = page.getByRole('region', { name: '应用设置' })
  const rows = settings.locator('.settings-account-rows')
  const row = rows.locator('.settings-account-row').nth(8)
  await row.scrollIntoViewIfNeeded()
  const trigger = row.getByRole('combobox', { name: /^移动 / })
  await trigger.click()
  const popover = page.locator('[data-select-open="true"]').last()
  await expect(popover).toBeVisible()
  const anchor = await trigger.boundingBox()
  const surface = await popover.boundingBox()
  expect(anchor, '底行触发器无矩形').not.toBeNull()
  expect(surface, '弹层无矩形').not.toBeNull()
  expect(surface!.y + surface!.height <= anchor!.y || surface!.y >= anchor!.y + anchor!.height, '弹层未贴在触发器上或下').toBe(true)
  expect(surface!.y).toBeGreaterThanOrEqual(0)
  expect(surface!.y + surface!.height).toBeLessThanOrEqual(960)
  const before = surface!.y
  const anchorBefore = anchor!.y
  await rows.evaluate((element) => { element.scrollTop += 40 })
  await expect.poll(async () => (await trigger.boundingBox())?.y ?? anchorBefore).not.toBe(anchorBefore)
  await expect.poll(async () => (await popover.boundingBox())?.y ?? before).not.toBe(before)
  await expect(popover).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(popover).not.toBeVisible()

  await trigger.click()
  await expect(popover).toBeVisible()
  await page.mouse.click(8, 8)
  await expect(popover).not.toBeVisible()
})

test('settings bottom-row popover is fully hittable in the wide scroll container and at 360px (t111 AC-002)', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 720 })
  await settingsFixture(page)
  const settings = page.getByRole('region', { name: '应用设置' })
  const lastRow = settings.locator('.settings-account-row').last()
  await lastRow.scrollIntoViewIfNeeded()
  const { trigger, popover } = await openGroupPopover(page, '移动 account-17@example.com')
  const anchor = await trigger.boundingBox()
  const surface = await popover.boundingBox()
  expect(anchor, '底行触发器无矩形').not.toBeNull()
  expect(surface, '弹层无矩形').not.toBeNull()
  expect(surface!.x).toBeGreaterThanOrEqual(0)
  expect(surface!.x + surface!.width).toBeLessThanOrEqual(1280)
  expect(surface!.y).toBeGreaterThanOrEqual(0)
  expect(surface!.y + surface!.height).toBeLessThanOrEqual(720)
  expect(surface!.y + surface!.height, '底行弹层未向上翻转').toBeLessThanOrEqual(anchor!.y)
  const workOption = popover.getByRole('option', { name: '工作邮箱' })
  const hittable = await workOption.evaluate(element => {
    const rect = element.getBoundingClientRect()
    return document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2)?.closest('[role=option]') === element
  })
  expect(hittable, '底部行弹层选项被裁剪或遮挡').toBe(true)
  await workOption.click()
  await expect(popover).not.toBeVisible()

  await page.setViewportSize({ width: 360, height: 640 })
  await lastRow.scrollIntoViewIfNeeded()
  const mobileTrigger = await openGroupPopover(page, '移动 account-17@example.com')
  const mobileAnchor = await mobileTrigger.trigger.boundingBox()
  const mobilePopover = page.locator('[data-select-open="true"]').last()
  const mobileSurface = await mobilePopover.boundingBox()
  expect(mobileSurface, '360px 弹层无矩形').not.toBeNull()
  expect(mobileSurface!.x).toBeGreaterThanOrEqual(0)
  expect(mobileSurface!.x + mobileSurface!.width).toBeLessThanOrEqual(360)
  expect(mobileSurface!.y).toBeGreaterThanOrEqual(0)
  expect(mobileSurface!.y + mobileSurface!.height).toBeLessThanOrEqual(640)
  expect(mobileAnchor, '360px 触发器无矩形').not.toBeNull()
  expect(mobileSurface!.y + mobileSurface!.height, '360px 底行弹层未向上翻转').toBeLessThanOrEqual(mobileAnchor!.y)
  const mobileOption = mobilePopover.getByRole('option', { name: '工作邮箱' })
  const mobileHittable = await mobileOption.evaluate(element => {
    const rect = element.getBoundingClientRect()
    return document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2)?.closest('[role=option]') === element
  })
  expect(mobileHittable, '360px 底部行弹层选项被裁剪或遮挡').toBe(true)
  await mobileOption.click()
  await expect(mobilePopover).not.toBeVisible()
  await assertNoOverlap(page, '.settings-account-row .settings-account-identity', '.settings-account-row .settings-sync-status')
  await assertNoHorizontalOverflow(settings.locator('.settings-content'))
})
