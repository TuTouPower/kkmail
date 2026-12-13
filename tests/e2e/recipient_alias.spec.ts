import { expect, test } from '@playwright/test'
import { setupStubApi } from './stubApi'

test('recipient alias: edit dialog add/delete updates settings search and sidebar search in real time', async ({ page }) => {
  const accounts: Array<Record<string, unknown>> = [
    {
      id: 'acc-alias-1', email: 'main@custom.example', provider: 'imap', account_type: 'imap',
      group_id: null, sync_enabled: true, credential_state: 'valid', connectivity_state: 'connected',
      sync_activity: 'idle', last_connectivity_error: null,
      recipient_addresses: ['shop-alias@custom.example'],
      imap_config: { imap_host: 'imap.example.test', imap_port: 993, use_ssl: true },
    },
    {
      id: 'acc-alias-2', email: 'other@example.com', provider: 'imap', account_type: 'imap',
      group_id: null, sync_enabled: true, credential_state: 'valid', connectivity_state: 'connected',
      sync_activity: 'idle', last_connectivity_error: null, recipient_addresses: [],
      imap_config: { imap_host: 'imap.example.test', imap_port: 993, use_ssl: true },
    },
  ]
  await setupStubApi(page, { authedInitially: true, accounts: accounts as never, groups: [] })
  await page.route('**/api/accounts**', async route => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    const account = accounts.find(item => path.startsWith(`/api/accounts/${item.id}`))
    if (path === '/api/accounts' && request.method() === 'GET') {
      return route.fulfill({ json: { accounts, total: accounts.length, limit: 200, offset: 0, has_more: false } })
    }
    if (account && path === `/api/accounts/${account.id}/aliases` && request.method() === 'POST') {
      const { alias } = request.postDataJSON() as { alias: string }
      const list = account.recipient_addresses as string[]
      const cleaned = alias.trim().toLowerCase()
      if (!cleaned.includes('@')) return route.fulfill({ status: 422, json: { detail: '别名格式无效，请输入完整邮箱地址' } })
      if (!list.includes(cleaned)) list.push(cleaned)
      return route.fulfill({ json: account })
    }
    if (account && path.startsWith(`/api/accounts/${account.id}/aliases/`) && request.method() === 'DELETE') {
      const alias = decodeURIComponent(path.slice(`/api/accounts/${account.id}/aliases/`.length))
      account.recipient_addresses = (account.recipient_addresses as string[]).filter(a => a !== alias)
      return route.fulfill({ json: account })
    }
    if (account && request.method() === 'PATCH') {
      Object.assign(account, request.postDataJSON())
      return route.fulfill({ json: account })
    }
    return route.fallback()
  })
  await page.route('**/api/settings', route => route.fulfill({ json: { settings: { app_timezone: 'Asia/Shanghai', mail_fetch_timeout_seconds: '120' } } }))
  await page.goto('/')
  await page.getByRole('button', { name: '设置', exact: true }).click()
  const settings = page.getByRole('region', { name: '应用设置' })
  await expect(settings.getByRole('heading', { name: '账户管理' })).toBeVisible()

  // Initial alias hits the target account in Settings search.
  await settings.getByRole('searchbox', { name: '搜索账户' }).fill('shop-alias@')
  await expect(settings.locator('.settings-account-row')).toHaveCount(1)
  await expect(settings.locator('.settings-account-row')).toContainText('main@custom.example')
  await settings.getByRole('searchbox', { name: '搜索账户' }).fill('')
  await expect(settings.locator('.settings-account-row')).toHaveCount(2)

  // Add new alias & delete old alias inside edit dialog, then close dialog.
  await settings.getByRole('button', { name: '编辑账户 main@custom.example' }).click()
  const dialog = page.getByRole('dialog', { name: '编辑账户' })
  await expect(dialog.getByText('shop-alias@custom.example')).toBeVisible()

  await dialog.getByLabel('新增别名').fill('plus-tag@custom.example')
  await dialog.getByRole('button', { name: '新增别名', exact: true }).click()
  await expect(dialog.getByText('plus-tag@custom.example')).toBeVisible()

  await dialog.getByRole('button', { name: '删除别名 shop-alias@custom.example' }).click()
  await expect(dialog.getByText('shop-alias@custom.example')).toHaveCount(0)
  await expect(dialog.getByText('plus-tag@custom.example')).toBeVisible()
  await dialog.getByRole('button', { name: '关闭编辑账户' }).click()
  await expect(dialog).toHaveCount(0)

  // Settings account search immediately reflects the updated alias set.
  await settings.getByRole('searchbox', { name: '搜索账户' }).fill('plus-tag@')
  await expect(settings.locator('.settings-account-row')).toHaveCount(1)
  await expect(settings.locator('.settings-account-row')).toContainText('main@custom.example')
  await settings.getByRole('searchbox', { name: '搜索账户' }).fill('shop-alias@')
  await expect(settings.locator('.settings-account-row')).toHaveCount(0)
  await settings.getByRole('searchbox', { name: '搜索账户' }).fill('')

  // Close settings and verify Sidebar local account search updates in real time too.
  await page.keyboard.press('Escape')
  await expect(settings).toHaveCount(0)
  const sidebar = page.getByRole('complementary')
  await sidebar.getByRole('button', { name: '搜索账号列表' }).click()
  const sidebarSearch = sidebar.getByRole('searchbox', { name: '搜索账号列表' })
  await sidebarSearch.fill('plus-tag@')
  await expect(sidebar.locator('.tree-account-list .tree-account-block .tree-label')).toHaveText(['main@custom.example'])

  await sidebarSearch.fill('shop-alias@')
  await expect(sidebar.locator('.tree-account-list .tree-account-block .tree-label')).toHaveCount(0)
  await expect(sidebar.locator('.tree-account-list .tree-no-search-results')).toContainText('未找到匹配账号')
})
