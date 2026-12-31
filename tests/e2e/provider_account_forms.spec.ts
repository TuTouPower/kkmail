import { expect, test, type Page, type Request } from '@playwright/test'
import { setupStubApi } from './stubApi'
import { chooseDropdownOption } from './dropdown'

function accountWrites(page: Page) {
  const writes: Request[] = []
  page.on('request', request => {
    if (['POST', 'PATCH'].includes(request.method()) && new URL(request.url()).pathname.startsWith('/api/accounts')) {
      writes.push(request)
    }
  })
  return writes
}

test('provider forms: Google IMAP help, Microsoft OAuth and nested dialog focus on narrow screens', async ({ page }) => {
  await setupStubApi(page, { authedInitially: true })
  await page.goto('/')
  await page.getByRole('button', { name: '设置', exact: true }).click()
  await page.getByRole('button', { name: '添加账户', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '添加账户', exact: true })
  await chooseDropdownOption(page, dialog.getByLabel('邮箱供应商'), 'google')
  await chooseDropdownOption(page, dialog.getByLabel('连接方式'), 'imap')
  await expect(dialog.getByLabel('IMAP 服务器')).toHaveValue('imap.gmail.com')
  const helpButton = dialog.getByRole('button', { name: '如何获取账户凭据' })
  await helpButton.click()
  await expect(page.getByRole('dialog', { name: /IMAP 凭据获取/ })).toContainText('两步验证')
  await page.keyboard.press('Escape')
  await expect(helpButton).toBeFocused()
  await expect(dialog).toBeVisible()
  await chooseDropdownOption(page, dialog.getByLabel('邮箱供应商'), 'microsoft')
  await expect(dialog.getByRole('button', { name: '微软授权登录' })).toBeVisible()
  await expect(dialog.getByLabel('IMAP 服务器')).toHaveCount(0)
  await expect(dialog.getByLabel('Refresh Token', { exact: true })).toHaveCount(0)
  await helpButton.click()
  const instructions = page.getByRole('dialog', { name: /Microsoft.*OAuth 登录配置/ })
  await expect(instructions).toContainText('微软授权登录')
  await expect(instructions).toContainText('换取 Token 并添加')
  await page.keyboard.press('Escape')
  await expect(helpButton).toBeFocused()
  await expect(dialog.getByLabel('自定义 Client ID')).toBeHidden()
  await dialog.getByText('高级选项', { exact: true }).click()
  await dialog.getByLabel('自定义 Client ID').fill('own-ms-app')
  await dialog.getByRole('button', { name: '取消', exact: true }).click()
  await expect(dialog).not.toBeVisible()
})

for (const mode of ['default', 'custom', 'cancel']) {
  test(`Microsoft redirect login: ${mode} at 320px`, async ({ page }) => {
    const email = `${mode}@outlook.com`
    const writes = accountWrites(page)
    await setupStubApi(page, { authedInitially: true, microsoftExchangeEmail: mode === 'cancel' ? undefined : email })
    await page.addInitScript(() => {
      window.open = url => {
        document.documentElement.dataset.authorize = String(url)
        return null
      }
    })
    await page.goto('/')
    await page.getByRole('button', { name: '设置', exact: true }).click()
    await page.getByRole('button', { name: '添加账户', exact: true }).click()
    const add = page.getByRole('dialog', { name: '添加账户', exact: true })
    await chooseDropdownOption(page, add.getByLabel('邮箱供应商'), 'microsoft')
    const clientId = mode === 'custom' ? 'own-ms-app' : '9e5f94bc-e8a4-4e73-b8be-63364c29d753'
    if (mode === 'custom') {
      await add.getByText('高级选项', { exact: true }).click()
      await add.getByLabel('自定义 Client ID').fill(clientId)
    }
    await add.getByRole('button', { name: '微软授权登录' }).click()
    const target = new URL(await page.locator('html').getAttribute('data-authorize') ?? '')
    expect(target.origin + target.pathname).toBe('https://login.microsoftonline.com/common/oauth2/v2.0/authorize')
    expect(target.searchParams.get('client_id')).toBe(clientId)
    expect(target.searchParams.get('redirect_uri')).toBe('http://localhost:8080')
    const redirect = `http://localhost:8080/?code=${'a'.repeat(1024)}&state=${target.searchParams.get('state')}`
    await page.setViewportSize({ width: 320, height: 568 })
    await add.getByLabel('重定向链接').fill(redirect)
    expect(await add.evaluate(node => node.scrollWidth <= node.clientWidth)).toBe(true)
    await add.getByRole('button', { name: mode === 'cancel' ? '取消' : '换取 Token 并添加', exact: true }).click()
    await expect(add).not.toBeVisible()
    const account = page.getByRole('button', { name: `编辑账户 ${email}`, exact: true })
    if (mode === 'cancel') {
      expect(writes).toHaveLength(0)
      await expect(account).toHaveCount(0)
    } else {
      await expect(account).toHaveCount(1)
      expect(writes).toHaveLength(1)
      expect(writes[0].method()).toBe('POST')
      expect(new URL(writes[0].url()).pathname).toBe('/api/accounts/oauth/exchange-redirect-url')
      expect(writes[0].postDataJSON()).toMatchObject({ redirected_url: redirect, client_id: clientId, redirect_uri: 'http://localhost:8080' })
    }
  })
}

test('Microsoft device login reauthorizes only the edited account at 320px', async ({ page, context }) => {
  const writes = accountWrites(page)
  await setupStubApi(page, { authedInitially: true, accounts: [{ id: 'existing-ms', email: 'existing@outlook.com',
    provider: 'graph', account_type: 'graph', sync_enabled: false, group_id: 'grp-1' }] })
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  await page.addInitScript(() => { window.open = () => ({ opener: null } as unknown as Window) })
  await page.goto('/')
  await page.getByRole('button', { name: '设置', exact: true }).click()
  await page.getByRole('button', { name: '编辑账户 existing@outlook.com', exact: true }).click()
  const edit = page.getByRole('dialog', { name: '编辑账户', exact: true })
  await edit.getByRole('button', { name: '如何获取账户凭据' }).click()
  const help = page.getByRole('dialog', { name: /Microsoft.*OAuth 登录配置/ })
  await expect(help.getByRole('link', { name: '查看供应商官方帮助' })).toHaveAttribute('href', 'https://learn.microsoft.com/en-us/entra/identity-platform/quickstart-register-app')
  await page.keyboard.press('Escape')
  await chooseDropdownOption(page, edit.getByLabel('Microsoft 登录方式'), 'device_code')
  await expect(edit.getByLabel('OAuth 回调地址（Redirect URI）')).toHaveCount(0)
  await expect(edit.getByLabel('Client Secret', { exact: true })).toHaveCount(0)
  await page.setViewportSize({ width: 320, height: 568 })
  expect(await edit.evaluate(node => node.scrollWidth <= node.clientWidth)).toBe(true)
  await edit.getByRole('button', { name: '重新授权', exact: true }).click()
  await expect(edit).toContainText('ABCD-EFGH')
  expect(await edit.evaluate(node => node.scrollWidth <= node.clientWidth)).toBe(true)
  await expect(edit.getByRole('link', { name: '打开微软登录页' })).toHaveAttribute('href', 'https://microsoft.com/devicelogin')
  await edit.getByRole('button', { name: '复制验证码', exact: true }).click()
  await expect(edit).toContainText('已复制验证码')
  await expect.poll(() => page.evaluate(() => navigator.clipboard.readText())).toBe('ABCD-EFGH')
  await expect(edit).toContainText('已完成 Microsoft 授权：existing@outlook.com')
  const request = page.waitForRequest(req => req.method() === 'PATCH' && req.url().endsWith('/api/accounts/existing-ms'))
  await edit.getByRole('button', { name: '保存修改', exact: true }).click()
  expect((await request).postDataJSON()).toMatchObject({ oauth_flow_id: 'stub-oauth-flow-1' })
  await expect(edit).not.toBeVisible()
  expect(writes.filter(req => !req.url().endsWith('/api/accounts/oauth/flows/stub-oauth-flow-1/poll')).map(req => [req.method(), new URL(req.url()).pathname])).toEqual([
    ['POST', '/api/accounts/oauth/start'], ['PATCH', '/api/accounts/existing-ms'],
  ])
  expect(writes[0].postDataJSON()).toMatchObject({ account_id: 'existing-ms', intent: 'reauthorize', method: 'device_code' })
})

test('Microsoft device login code copy failure displays fallback notice when clipboard write fails', async ({ page }) => {
  await setupStubApi(page, { authedInitially: true, accounts: [{ id: 'existing-ms', email: 'existing@outlook.com',
    provider: 'graph', account_type: 'graph', sync_enabled: false, group_id: 'grp-1' }] })
  await page.goto('/')
  await page.getByRole('button', { name: '设置', exact: true }).click()
  await page.getByRole('button', { name: '编辑账户 existing@outlook.com', exact: true }).click()
  const edit = page.getByRole('dialog', { name: '编辑账户', exact: true })
  await chooseDropdownOption(page, edit.getByLabel('Microsoft 登录方式'), 'device_code')
  await edit.getByRole('button', { name: '重新授权', exact: true }).click()
  await expect(edit).toContainText('ABCD-EFGH')
  await page.evaluate(() => {
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: {
        writeText: () => Promise.reject(new Error('clipboard write rejected')),
      },
    })
    document.execCommand = () => false
  })
  await edit.getByRole('button', { name: '复制验证码', exact: true }).click()
  await expect(edit).toContainText('复制失败')
})
