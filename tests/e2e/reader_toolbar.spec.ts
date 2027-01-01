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

for (const width of [360, 1440]) {
  for (const theme of ['light', 'dark'] as const) {
    test(`t0284 AC-0001/AC-0003: 远程图片图标与菜单在 ${width}px ${theme} 下原位可用且不溢出`, async ({ page }) => {
      await setupStubApi(page, { authedInitially: true })
      if (theme === 'dark') {
        await page.addInitScript(() => {
          localStorage.setItem('mail-ui-storage', JSON.stringify({
            state: { theme: 'dark', mailBodyDarkMode: 'smart' },
            version: 0,
          }))
        })
      }
      await page.setViewportSize({ width, height: width === 360 ? 640 : 820 })

      await page.goto('/')
      await expect(page.getByText('远程图片与内联图片测试邮件')).toBeVisible({ timeout: 10000 })
      await page.getByText('远程图片与内联图片测试邮件').click()

      const imageButton = page.locator('[data-ui="MR16"]')
      await expect(imageButton).toBeVisible({ timeout: 5000 })
      await expect(imageButton).toHaveAttribute('data-image-state', 'blocked')
      await expect(page.locator('.remote-image-notice')).toHaveCount(0)
      await expect(page.locator('.remote-image-arrow')).toHaveCount(0)
      await expect(page.getByRole('button', { name: '更多图片选项' })).toHaveCount(0)
      await expect(page.getByText('远程图片已拦截', { exact: true })).toHaveCount(0)

      await assertNoOverlap(page, '.detail-subject', '.reader-toolbar-actions')
      await assertNoHorizontalOverflow(page.locator('.reader-toolbar'))
      await assertNoHorizontalOverflow(page.locator('.message-paper'))

      const geometry = await page.evaluate(() => {
        const box = (selector: string) => {
          const rect = document.querySelector(selector)?.getBoundingClientRect()
          return rect ? { width: rect.width, height: rect.height } : null
        }
        const color = (selector: string) => {
          const svg = document.querySelector(selector)?.querySelector('svg')
          return svg ? getComputedStyle(svg).stroke : null
        }
        return {
          image: box('[data-ui="MR16"]'),
          reply: box('.reader-toolbar-actions button[aria-label="回复"]'),
          forward: box('.reader-toolbar-actions button[aria-label="转发"]'),
          imageStroke: color('[data-ui="MR16"]'),
          replyStroke: color('.reader-toolbar-actions button[aria-label="回复"]'),
          forwardStroke: color('.reader-toolbar-actions button[aria-label="转发"]'),
        }
      })
      expect(geometry.image).toEqual(geometry.reply)
      expect(geometry.image).toEqual(geometry.forward)
      expect(geometry.imageStroke).not.toBeNull()
      expect(geometry.replyStroke).not.toBeNull()
      expect(geometry.forwardStroke).not.toBeNull()
      expect(geometry.imageStroke).toBe(geometry.replyStroke)
      expect(geometry.imageStroke).toBe(geometry.forwardStroke)

      const iframe = page.locator('iframe.email-body-frame')
      const blockedSrcdoc = await iframe.getAttribute('srcdoc')
      expect(blockedSrcdoc).not.toContain('/remote-images?url=')
      const requests: string[] = []
      page.on('request', (request) => {
        if (request.url().includes('/remote-images') || request.url().includes('tracker.test')) requests.push(request.url())
      })
      await imageButton.focus()
      await page.keyboard.press('Enter')
      await expect(page.getByRole('menu')).toBeVisible()
      const menuitem = page.getByRole('menuitem', { name: '始终允许此发件人' })
      await expect(menuitem).toBeVisible()
      const messageItem = page.getByRole('menuitem', { name: '仅加载本封图片' })
      await expect(messageItem).toBeVisible()
      await expect(messageItem).toBeFocused()
      expect(await iframe.getAttribute('srcdoc')).toBe(blockedSrcdoc)
      expect(requests).toEqual([])

      await assertNoHorizontalOverflow(page.locator('.message-paper'))
      const menuBox = await page.locator('.remote-image-menu').boundingBox()
      const viewport = page.viewportSize()!
      expect(menuBox, '菜单无矩形').not.toBeNull()
      expect(menuBox!.x, '菜单左侧溢出视口').toBeGreaterThanOrEqual(0)
      expect(menuBox!.x + menuBox!.width, '菜单右侧溢出视口').toBeLessThanOrEqual(viewport.width)
      const menuOverflow = await page.locator('.remote-image-menu').evaluate((element) => ({
        scrollWidth: element.scrollWidth,
        clientWidth: element.clientWidth,
      }))
      expect(menuOverflow.scrollWidth).toBeLessThanOrEqual(menuOverflow.clientWidth + 1)

      await page.keyboard.press('ArrowDown')
      await expect(menuitem).toBeFocused()
      await page.keyboard.press('Escape')
      await expect(page.getByRole('menu')).toHaveCount(0)
      await expect(imageButton).toBeFocused()
      await expect(imageButton).toHaveAttribute('aria-expanded', 'false')
      expect(await iframe.getAttribute('srcdoc')).toBe(blockedSrcdoc)
      expect(requests).toEqual([])
      // No sender shortcut entry exists in either the wide toolbar or compact overflow menu.
      await expect(page.getByText('查看该地址的来信')).toHaveCount(0)
      await expect(page.getByRole('button', { name: '发件人菜单' })).toHaveCount(0)
      if (width === 360) {
        await page.getByRole('button', { name: '更多操作' }).click()
        await expect(page.getByText('查看该地址的来信')).toHaveCount(0)
      }
    })
  }
}
