import { expect, test } from '@playwright/test'
import { createMockMessages, setupStubApi } from './stubApi'
import { assertNoHorizontalOverflow, assertNoOverlap, setNarrowViewport } from './layoutGeometry'

for (const width of [360, 1440]) {
  test('标题和操作在 ' + width + 'px 下不重叠，更多操作可点击', async ({ page }) => {
    const subject = '很长的邮件标题'.repeat(12)
    await setupStubApi(page, { authedInitially: true, messages: [{ ...createMockMessages()[0], subject }] })
    await page.setViewportSize({ width, height: 780 })
    await page.goto('/')
    await page.locator('.message-row').first().click()
    await expect(page.locator('[data-ui="MR07"]')).toBeVisible()
    if (width === 360) {
      await expect(page.getByRole('button', { name: '更多操作' })).toBeVisible()
      await assertNoOverlap(page, '.detail-subject', '.reader-toolbar-actions')
      await assertNoHorizontalOverflow(page.locator('.reader-toolbar'))
      await expect(page.locator('.reader-toolbar .reader-location')).toHaveCount(0)
      await expect(page.locator('.reader-toolbar-actions > button')).toHaveCount(1)
      await expect(page.getByRole('button', { name: '回复', exact: true })).toHaveCount(0)
      await page.getByRole('button', { name: '更多操作' }).click()
      await expect(page.getByRole('button', { name: '回复', exact: true })).toBeVisible()
      await expect(page.getByRole('button', { name: '移到废纸篓（删除）' })).toBeVisible()
      await expect(page.getByRole('button', { name: '复制邮件链接' })).toBeVisible()
      await page.getByRole('button', { name: '复制邮件链接' }).click()
      await page.getByRole('button', { name: '返回列表' }).click()
    } else {
      await expect(page.getByRole('button', { name: '回复', exact: true })).toBeVisible()
      await assertNoOverlap(page, '.detail-subject', '.reader-toolbar-actions')
      await assertNoHorizontalOverflow(page.locator('.reader-toolbar'))
      await expect(page.locator('.reader-toolbar .reader-location')).toHaveCount(0)
      await page.getByRole('button', { name: '复制邮件链接' }).click()
    }
  })
}

for (const width of [360, 1440]) {
  for (const theme of ['light', 'dark'] as const) {
    const title = width === 1440
      ? `t0284 AC-0001/AC-0003: 远程图片图标与菜单在 ${width}px ${theme} 下原位可用且不溢出`
      : `t0292 AC-0002: 紧凑更多菜单中的远程图片操作在 ${width}px ${theme} 下可用且键盘收起`
    test(title, async ({ page }) => {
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
      if (width === 360) {
        await expect(page.locator('.reader-toolbar-actions > button')).toHaveCount(1)
        await expect(imageButton).toHaveCount(0)
        await assertNoOverlap(page, '.detail-subject', '.reader-toolbar-actions')
        await assertNoHorizontalOverflow(page.locator('.reader-toolbar'))
        await assertNoHorizontalOverflow(page.locator('.message-paper'))
        const iframe = page.locator('iframe.email-body-frame')
        const blockedSrcdoc = await iframe.getAttribute('srcdoc')
        expect(blockedSrcdoc).not.toContain('/remote-images?url=')
        const requests: string[] = []
        page.on('request', (request) => {
          if (request.url().includes('/remote-images') || request.url().includes('tracker.test')) requests.push(request.url())
        })
        const more = page.getByRole('button', { name: '更多操作' })
        await more.focus()
        await page.keyboard.press('Enter')
        const menu = page.getByRole('group', { name: '更多邮件操作' })
        await expect(menu).toBeVisible()
        await page.keyboard.press('Escape')
        await expect(menu).toHaveCount(0)
        await expect(more).toBeFocused()
        await more.click()
        await expect(menu).toBeVisible()
        await expect(menu.getByRole('button', { name: '仅加载本封图片' })).toBeVisible()
        await expect(menu.getByRole('button', { name: '始终允许此发件人' })).toBeVisible()
        expect(await iframe.getAttribute('srcdoc')).toBe(blockedSrcdoc)
        expect(requests).toEqual([])
        const menuBox = await menu.boundingBox()
        const viewport = page.viewportSize()!
        expect(menuBox, '菜单无矩形').not.toBeNull()
        expect(menuBox!.x, '菜单左侧溢出视口').toBeGreaterThanOrEqual(0)
        expect(menuBox!.x + menuBox!.width, '菜单右侧溢出视口').toBeLessThanOrEqual(viewport.width)
        const menuOverflow = await menu.evaluate((element) => ({ scrollWidth: element.scrollWidth, clientWidth: element.clientWidth }))
        expect(menuOverflow.scrollWidth).toBeLessThanOrEqual(menuOverflow.clientWidth + 1)
        await expect(page.getByText('查看该地址的来信')).toHaveCount(0)
        await expect(page.getByRole('button', { name: '发件人菜单' })).toHaveCount(0)
        return
      }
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
      await expect(page.getByText('查看该地址的来信')).toHaveCount(0)
      await expect(page.getByRole('button', { name: '发件人菜单' })).toHaveCount(0)
    })
  }
}

test('t0292 AC-0001: 发件人与收件人宽屏同排、窄屏才换行，地址末字符不被挤到下一行', async ({ page }) => {
  const account = 'jeffreywhitaker492646@outlook.com'
  const message = {
    ...createMockMessages()[0],
    id: 'msg-t0292-address',
    subject: 'Address layout check',
    from: 'noreply@tm.openai.com',
    to: account,
    accountEmail: account,
    body_html: '<p>Address layout body</p>',
  }
  await setupStubApi(page, {
    authedInitially: true,
    accounts: [{ id: 'acc-t0292', email: account, provider: 'imap', sync_state: 'idle', sync_enabled: true }],
    folderStatsByAccount: { 'acc-t0292': [{ folder_id: 'f-inbox', role: 'inbox', name: '收件箱', total_count: 1, unread_count: 0, remote_id: 'INBOX' }] },
    messages: [{ ...message, accountId: 'acc-t0292' }],
  })
  await page.setViewportSize({ width: 1280, height: 800 })
  await page.goto('/')
  await page.getByText(message.subject).click()
  const metrics = () => page.evaluate(() => {
    const row = document.querySelector('.reader-address-row') as HTMLElement
    const sender = row.querySelector('.reader-sender-address') as HTMLElement
    const recipient = row.querySelector('[data-ui="MR07"]') as HTMLElement
    const box = (element: HTMLElement) => {
      const rect = element.getBoundingClientRect()
      return { top: rect.top, bottom: rect.bottom, left: rect.left, right: rect.right }
    }
    const buttons = [...row.querySelectorAll('.copy-address-text')].map(button => {
      const range = document.createRange()
      range.selectNodeContents(button)
      return { text: button.textContent, rects: range.getClientRects().length, height: button.getBoundingClientRect().height }
    })
    return { sender: box(sender), recipient: box(recipient), buttons, row: box(row), scrollWidth: row.scrollWidth, clientWidth: row.clientWidth }
  })
  await expect(page.locator('.reader-address-row')).toBeVisible()
  await expect(page.locator('.reader-address-row [data-ui="MR07"]')).toBeVisible()
  await expect.poll(async () => (await metrics()).buttons.length).toBeGreaterThanOrEqual(2)
  const wide = await metrics()
  expect(Math.abs(wide.sender.top - wide.recipient.top)).toBeLessThanOrEqual(2)
  expect(wide.buttons.every(button => button.rects === 1)).toBe(true)

  await setNarrowViewport(page, 360, 740)
  await expect(page.locator('.message-row').first()).toBeVisible()
  await page.locator('.message-row').first().click()
  await expect(page.locator('.reader-address-row')).toBeVisible()
  await expect.poll(async () => {
    const current = await metrics()
    return current.recipient.top > current.sender.bottom - 1
  }).toBe(true)
  const narrow = await metrics()
  expect(narrow.recipient.top).toBeGreaterThanOrEqual(narrow.sender.bottom - 1)
  expect(narrow.buttons.every(button => button.rects === 1)).toBe(true)
  expect(narrow.scrollWidth).toBeLessThanOrEqual(narrow.clientWidth + 1)
  await assertNoHorizontalOverflow(page.locator('.message-paper'))
})

test('t0292 AC-0002/AC-0003: 窄屏全部动作进入更多菜单，点击正文 iframe 自动收起弹层', async ({ page }) => {
  const message = {
    ...createMockMessages()[0],
    id: 'msg-t0292-compact',
    subject: 'Compact toolbar action check',
    from: 'notices@example.test',
    to: 'user@example.com',
    body_html: '<div style="background-color:#ffffff;color:#111111"><p>Compact body</p><img src="https://tracker.test/pixel.png" alt="remote"></div>',
  }
  await setupStubApi(page, { authedInitially: true, messages: [message] })
  await page.addInitScript(() => {
    localStorage.setItem('mail-ui-storage', JSON.stringify({ state: { theme: 'dark', mailBodyDarkMode: 'smart' }, version: 0 }))
  })
  await page.route('**/api/outgoing/original/**', route => {
    const url = new URL(route.request().url())
    if (url.searchParams.get('action') === 'conversation') {
      return route.fulfill({
        json: [{ id: 'other-message', sender: 'Earlier <earlier@example.test>', date: '2027-01-01T00:00:00Z', subject: 'Earlier', text: 'Earlier body', codes: [] }],
      })
    }
    return route.fulfill({ status: 500, json: { detail: 'reply unavailable' } })
  })
  await page.setViewportSize({ width: 360, height: 740 })
  await page.goto('/')
  await expect(page.getByText(message.subject)).toBeVisible({ timeout: 10000 })
  await page.getByText(message.subject).click()

  await expect(page.locator('.reader-toolbar-actions > button')).toHaveCount(1)
  await expect(page.getByRole('button', { name: '更多操作' })).toBeVisible()
  await expect(page.getByRole('button', { name: '回复', exact: true })).toHaveCount(0)
  await expect(page.locator('[data-ui="MR16"]')).toHaveCount(0)
  await expect(page.locator('[aria-label="邮件会话"]')).toContainText('Earlier body')
  const more = page.getByRole('button', { name: '更多操作' })
  await more.click()
  const menu = page.getByRole('group', { name: '更多邮件操作' })
  await expect(menu).toBeVisible()
  for (const name of [
    '复制邮件链接', '查看原始邮件', '回复', '回复全部', '转发',
    '仅加载本封图片', '始终允许此发件人', '翻译邮件正文',
    '切换原样/深色视图', '标为未读', '移到废纸篓（删除）', '标记邮件',
  ]) {
    await expect(menu.getByRole('button', { name, exact: true })).toBeVisible()
  }
  await expect(menu.getByRole('button', { name: /单封模式|查看会话/ })).toBeVisible()
  const menuGeometry = await menu.evaluate((surface) => {
    const box = surface.getBoundingClientRect()
    const buttons = [...surface.querySelectorAll('button')].map(button => {
      const rect = button.getBoundingClientRect()
      return { top: rect.top, bottom: rect.bottom, left: rect.left, right: rect.right }
    })
    return {
      box: { top: box.top, bottom: box.bottom, left: box.left, right: box.right },
      buttons,
      clientHeight: surface.clientHeight,
      scrollHeight: surface.scrollHeight,
      overflowY: getComputedStyle(surface).overflowY,
    }
  })
  expect(menuGeometry.buttons).toHaveLength(13)
  for (const button of menuGeometry.buttons) {
    expect(button.top, '菜单项超出弹层背板上边缘').toBeGreaterThanOrEqual(menuGeometry.box.top - 1)
    expect(button.bottom, '菜单项超出弹层背板下边缘').toBeLessThanOrEqual(menuGeometry.box.bottom + 1)
    expect(button.left, '菜单项超出弹层背板左边缘').toBeGreaterThanOrEqual(menuGeometry.box.left - 1)
    expect(button.right, '菜单项超出弹层背板右边缘').toBeLessThanOrEqual(menuGeometry.box.right + 1)
  }
  expect(menuGeometry.scrollHeight).toBeLessThanOrEqual(menuGeometry.clientHeight + 1)
  expect(['auto', 'scroll']).toContain(menuGeometry.overflowY)

  await menu.getByRole('button', { name: '单封模式', exact: true }).click()
  await expect(menu).toHaveCount(0)
  await expect(page.locator('[aria-label="邮件会话"]')).toHaveCount(0)
  await more.click()
  await expect(page.getByRole('group', { name: '更多邮件操作' }).getByRole('button', { name: '查看会话', exact: true })).toBeVisible()
  await page.getByRole('group', { name: '更多邮件操作' }).getByRole('button', { name: '查看会话', exact: true }).click()
  await expect(page.locator('[aria-label="邮件会话"]')).toContainText('Earlier body')

  await more.click()
  const readRequest = page.waitForResponse(response =>
    response.url().endsWith('/read') && response.request().method() === 'POST')
  await page.getByRole('group', { name: '更多邮件操作' }).getByRole('button', { name: '标为未读', exact: true }).click()
  expect((await readRequest).ok()).toBe(true)
  await expect(menu).toHaveCount(0)
  await more.click()
  await expect(page.getByRole('group', { name: '更多邮件操作' }).getByRole('button', { name: '标为已读', exact: true })).toBeVisible()
  await page.getByRole('group', { name: '更多邮件操作' }).getByRole('button', { name: '回复', exact: true }).click()
  await expect(menu).toHaveCount(0)
  await expect(page.getByRole('alert')).toContainText('reply unavailable')

  await more.click()
  const frameBox = await page.locator('iframe.email-body-frame').boundingBox()
  expect(frameBox).not.toBeNull()
  await page.mouse.click(frameBox!.x + 20, frameBox!.y + frameBox!.height - 30)
  await expect(page.getByRole('group', { name: '更多邮件操作' })).toHaveCount(0)
})
