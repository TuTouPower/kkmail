import { test, expect } from '@playwright/test'
import { setupStubApi } from './stubApi'

test.describe('t113 sent view sync scope', () => {
  test('立即同步 in the sent view submits the sent-role scope and refreshes the list', async ({ page }) => {
    await setupStubApi(page, { authedInitially: true })
    const intents: Array<Record<string, unknown>> = []
    const listRequests: string[] = []
    page.on('request', (request) => {
      if (request.method() === 'POST' && request.url().includes('/api/mail/sync/intents')) {
        intents.push(JSON.parse(request.postData() || '{}'))
      }
      if (request.method() === 'GET' && request.url().includes('/api/mail/inbox')) {
        listRequests.push(request.url())
      }
    })

    await page.goto('/')
    await expect(page.getByRole('button', { name: '所有收件箱', exact: true })).toBeVisible({ timeout: 10000 })

    const sentView = page.getByRole('button', { name: '已发邮件', exact: true }).first()
    await sentView.click()
    await expect(page.locator('button[aria-label="立即同步"]')).toBeVisible()

    const listBefore = listRequests.length
    await page.locator('button[aria-label="立即同步"]').click()
    await expect.poll(() => intents.length).toBe(1)
    expect(intents[0].scope).toEqual({ kind: 'all', folder_role: 'sent' })
    expect(intents[0].trigger).toBe('manual')

    await expect(page.locator('button[aria-label="立即同步"]')).toBeEnabled()
    await expect.poll(() => listRequests.length).toBeGreaterThan(listBefore)
  })
})
