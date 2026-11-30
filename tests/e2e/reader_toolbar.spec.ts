import { expect, test } from '@playwright/test'
import { createMockMessages, setupStubApi } from './stubApi'
import { assertNoHorizontalOverflow, assertNoOverlap, setNarrowViewport } from './layoutGeometry'

const LONG_EMAIL = 'a-very-long-account-name-for-narrow-layout-regression@a-very-long-subdomain.example.com'

test('阅读页工具栏在 360px 窄屏不遮挡账号邮箱', async ({ page }) => {
  const message = { ...createMockMessages()[0], accountEmail: LONG_EMAIL }
  await setupStubApi(page, {
    authedInitially: true,
    messages: [message],
    accounts: [{
      id: 'acc-00000000-0000-0000-0000-000000000001',
      email: LONG_EMAIL,
      provider: 'imap',
      group_id: 'grp-1',
      sync_state: 'idle',
      sync_enabled: true,
      credential_state: 'valid',
      connectivity_state: 'connected',
      sync_activity: 'idle',
      last_connectivity_error: null,
    }],
  })

  await setNarrowViewport(page)
  await page.goto('/')
  await expect(page.getByText(message.subject)).toBeVisible({ timeout: 10000 })
  await page.getByText(message.subject).first().click()
  await expect(page.locator('.detail-subject')).toContainText(message.subject, { timeout: 5000 })

  await assertNoOverlap(page, '.reader-location', '.reader-toolbar-actions')
  await expect(page.locator('.reader-location')).toContainText(LONG_EMAIL)
})

for (const theme of ['light', 'dark'] as const) {
  test(`t104 AC-005: 远程图片提示条与弹出菜单在 360px ${theme} 窄屏不重叠、不横向溢出`, async ({ page }) => {
    await setupStubApi(page, { authedInitially: true })
    if (theme === 'dark') {
      await page.addInitScript(() => {
        localStorage.setItem('mail-ui-storage', JSON.stringify({
          state: { theme: 'dark', mailBodyDarkMode: 'smart' },
          version: 0,
        }))
      })
    }
    await setNarrowViewport(page)

    await page.goto('/')
    await expect(page.getByText('远程图片与内联图片测试邮件')).toBeVisible({ timeout: 10000 })
    await page.getByText('远程图片与内联图片测试邮件').click()
    await expect(page.getByText('远程图片已拦截', { exact: true })).toBeVisible({ timeout: 5000 })

    await assertNoOverlap(page, '.remote-image-notice-label', '.remote-image-split')
    await assertNoHorizontalOverflow(page.locator('.remote-image-notice'))

    await page.getByRole('button', { name: '更多图片选项' }).click()
    const menuitem = page.getByRole('menuitem', { name: '始终加载此发件人的图片' })
    await expect(menuitem).toBeVisible()
    await assertNoHorizontalOverflow(page.locator('.message-paper'))
    const menuBox = await page.locator('.remote-image-menu').boundingBox()
    const viewport = page.viewportSize()!
    expect(menuBox, '菜单无矩形').not.toBeNull()
    expect(menuBox!.x, '菜单右侧溢出视口').toBeLessThanOrEqual(viewport.width)
    expect(menuBox!.x + menuBox!.width, '菜单右侧溢出视口').toBeLessThanOrEqual(viewport.width)
    await menuitem.hover()
    await expect(menuitem).toBeVisible()
  })
}
