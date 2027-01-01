import { expect, test } from '@playwright/test'
import { createMockMessages, setupStubApi } from './stubApi'
import { assertNoHorizontalOverflow, assertNoOverlap, setNarrowViewport } from './layoutGeometry'

for (const width of [360,1440]) {
  test('标题和操作在 ' + width + 'px 下不重叠，更多操作可点击',async ({page})=>{
    const subject = '很长的邮件标题'.repeat(12)
    await setupStubApi(page,{authedInitially:true,messages:[{...createMockMessages()[0],subject}]})
    await page.setViewportSize({width,height:780})
    await page.goto('/')
    await page.locator('.message-row').first().click()
    await expect(page.getByRole('button',{name:'回复',exact:true})).toBeVisible()
    await assertNoOverlap(page,'.detail-subject','.reader-toolbar-actions')
    await assertNoHorizontalOverflow(page.locator('.reader-toolbar'))
    await expect(page.locator('.reader-toolbar .reader-location')).toHaveCount(0)
    if(width===360) await page.getByRole('button',{name:'更多操作'}).click()
    await expect(page.getByRole('button',{name:'移到废纸篓（删除）'})).toBeVisible()
    await page.getByRole('button',{name:'复制邮件链接'}).click()
    if(width===360) await page.getByRole('button',{name:'返回列表'}).click()
  })
}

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
