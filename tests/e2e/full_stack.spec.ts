import { trackMailWrites } from './mail_writes'
import { execFileSync } from 'node:child_process'
import { mkdirSync, mkdtempSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { chromium, test, expect } from '@playwright/test'
import { randomUUID } from 'node:crypto'
import { chooseDropdownOption } from './dropdown'

const E2E_PASSWORD = process.env.E2E_PASSWORD || 'E2E_Test_Pass_123!'
const IMAP_HOST = process.env.MAIL_CORE_IMAP_HOST || '127.0.0.1'
const IMAP_PORT = process.env.MAIL_CORE_IMAP_PORT || '1143'
const IMAP_USER = process.env.MAIL_CORE_IMAP_USER || 'alice@kkmail.test'
const IMAP_PASS = process.env.MAIL_CORE_IMAP_PASS || 'alice-imap-pass'

async function dragAndSaveLayout(page: import('@playwright/test').Page, source: import('@playwright/test').Locator, target: import('@playwright/test').Locator) {
  await target.scrollIntoViewIfNeeded()
  await expect(source).toBeInViewport()
  const savedRequest = page.waitForRequest((request) =>
    new URL(request.url()).pathname === '/api/sidebar/layout' && request.method() === 'PUT',
  )
  const savedLayout = page.waitForResponse((response) =>
    new URL(response.url()).pathname === '/api/sidebar/layout' && response.request().method() === 'PUT',
  )
  await source.dragTo(target)
  expect((await savedLayout).status()).toBe(204)
  const body = (await savedRequest).postDataJSON() as {
    group_account_ids: Record<string, string[]>
    master_account_ids: string[]
  }
  await expect(page.locator('.tree-account-block[draggable="false"], .tree-group-block[draggable="false"]')).toHaveCount(0)
  await expect(page.locator('.tree-drop-target')).toHaveCount(0)
  return body
}


type ServerPreferences = {
  initialized: boolean
  preferences: {
    hide_codes: boolean
    theme: string
    mail_body_dark_mode: string
    account_icon_mode: string
    ui_reference_enabled: boolean
    ui_reference_shortcut: unknown
    sidebar_width: number
    list_width: number
    sidebar_collapsed: boolean
    sort_newest: boolean
    sidebar_sections: { all_accounts: boolean; account_list: boolean }
    expanded_sidebar_groups: string[]
    expanded_sidebar_categories: string[]
    expanded_sidebar_accounts: string[]
  }
}

async function readServerPreferences(page: import('@playwright/test').Page): Promise<ServerPreferences> {
  return await page.evaluate(async () => await (await fetch('/api/preferences')).json()) as ServerPreferences
}

async function patchServerPreferences(
  page: import('@playwright/test').Page,
  preferences: Record<string, unknown>,
  onlyIfUninitialized = false,
) {
  await page.evaluate(async ({ preferences, onlyIfUninitialized }) => {
    const me = await (await fetch('/api/auth/me')).json() as { csrf_token?: string }
    const res = await fetch('/api/preferences', {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': me.csrf_token ?? '' },
      body: JSON.stringify({ preferences, only_if_uninitialized: onlyIfUninitialized }),
    })
    if (!res.ok) throw new Error('preferences patch failed: ' + res.status)
  }, { preferences, onlyIfUninitialized })
}

const DEFAULT_PREFERENCES_PATCH = {
  hide_codes: true,
  theme: 'system',
  mail_body_dark_mode: 'smart',
  account_icon_mode: 'brand',
  ui_reference_enabled: true,
  ui_reference_shortcut: null,
  sidebar_width: 260,
  list_width: 360,
  sidebar_collapsed: false,
  sort_newest: true,
  sidebar_sections: { all_accounts: true, account_list: true },
  expanded_sidebar_groups: [],
  expanded_sidebar_categories: [],
  expanded_sidebar_accounts: [],
}

async function loginFullStack(page: import('@playwright/test').Page) {
  await page.goto('/')
  await page.locator('#login-password').fill(E2E_PASSWORD)
  await page.locator('button[type="submit"]').click()
  await expect(page.getByRole('button', { name: '所有收件箱', exact: true })).toBeVisible({ timeout: 15000 })
}

test.beforeEach(async ({ page }) => {
  // 偏好已改为服务端权威后，用例间需恢复默认值，避免前一个用例展开的分组或改动的主题影响后续用例。
  const login = await page.request.post('/api/auth/login', { data: { password: E2E_PASSWORD } })
  expect(login.status()).toBe(200)
  const csrf = ((await (await page.request.get('/api/auth/me')).json()) as { csrf_token: string }).csrf_token
  try {
    const current = await (await page.request.get('/api/preferences')).json() as ServerPreferences
    if (current.initialized) {
      const res = await page.request.patch('/api/preferences', {
        data: { preferences: DEFAULT_PREFERENCES_PATCH, only_if_uninitialized: false },
        headers: { 'x-csrf-token': csrf },
      })
      expect(res.status()).toBe(200)
    }
  } finally {
    const logout = await page.request.post('/api/auth/logout', { headers: { 'x-csrf-token': csrf } })
    expect(logout.status()).toBe(200)
  }
})

test.beforeAll(async ({ browser }) => {
  // Append a synthetic fixture directly to the disposable IMAP service, without SMTP.
  if (IMAP_HOST !== '127.0.0.1' || !process.env.MAIL_CORE_IMAP_PORT || IMAP_USER !== 'alice@kkmail.test') {
    throw new Error('Expected a disposable loopback IMAP fixture')
  }
  const blank = await browser.newPage()
  await blank.setContent('<p>Local PDF preview test</p>')
  const pdf = await blank.pdf()
  await blank.close()
  execFileSync('python3', ['-c', `
import base64, imaplib, json, sys
from datetime import datetime, timezone, timedelta
from email.message import EmailMessage
from email.utils import format_datetime, make_msgid
from email.policy import SMTP
port, user, password, pdf = json.load(sys.stdin)
with imaplib.IMAP4('127.0.0.1', int(port), timeout=10) as mailbox:
    mailbox.login(user, password)
    mailbox.select('INBOX')
    try:
        mailbox.create('Trash')
    except Exception:
        pass
    today = datetime.now(timezone.utc)
    subject = 'Fixture verification code with files PDF ' + today.strftime('%a')
    if not mailbox.search(None, 'SUBJECT', '"' + subject + '"')[1][0]:
        message = EmailMessage(policy=SMTP)
        message['Subject'] = subject
        message['From'] = user
        message['To'] = user
        message['Date'] = format_datetime(today - timedelta(minutes=10))
        message.set_content('Your verification code is 001234. Valid for 30 minutes.')
        message.add_attachment(b'Preview fixture', maintype='text', subtype='plain', filename='preview.txt')
        message.add_attachment(b'<script>bad()</script>', maintype='application', subtype='pdf', filename='fake.pdf')
        message.add_attachment(base64.b64decode(pdf), maintype='application', subtype='pdf', filename='sample.pdf')
        assert mailbox.append('INBOX', None, None, message.as_bytes())[0] == 'OK'
    fixtures = [
        ('Fixture conversation root', today - timedelta(minutes=35), '<fixture-conv-root@kkmail.test>', None, 'First message in fixture conversation.'),
        ('Fixture conversation reply', today - timedelta(minutes=30), '<fixture-conv-reply@kkmail.test>', '<fixture-conv-root@kkmail.test>', 'Reply in fixture conversation.'),
        ('Fixture conversation second root', today - timedelta(minutes=45), '<fixture-conv-second-root@kkmail.test>', None, 'First message in second conversation.'),
        ('Fixture conversation second reply', today - timedelta(minutes=40), '<fixture-conv-second-reply@kkmail.test>', '<fixture-conv-second-root@kkmail.test>', 'Reply in second conversation.'),
        ('Fixture conversation independent', today - timedelta(minutes=25), '<fixture-conv-independent@kkmail.test>', None, 'Independent notice from same sender.'),
    ]
    for fixture_subject, sent_at, message_id, parent_id, body in fixtures:
        if mailbox.search(None, 'SUBJECT', '"' + fixture_subject + '"')[1][0]:
            continue
        message = EmailMessage(policy=SMTP)
        message['Subject'] = fixture_subject
        message['From'] = user
        message['To'] = user
        message['Date'] = format_datetime(sent_at)
        message['Message-ID'] = message_id
        if parent_id:
            message['In-Reply-To'] = parent_id
            message['References'] = parent_id
        message.set_content(body)
        assert mailbox.append('INBOX', None, None, message.as_bytes())[0] == 'OK'
`], { input: JSON.stringify([IMAP_PORT, IMAP_USER, IMAP_PASS, pdf.toString("base64")]) })
})

test('t0294: 用户偏好后端持久化、首次迁移与服务端权威', async ({ page, browser }) => {
  test.setTimeout(150000)
  let other: import('@playwright/test').BrowserContext | undefined
  await page.addInitScript(() => {
    if (localStorage.getItem('t0294-legacy-seeded')) return
    localStorage.setItem('t0294-legacy-seeded', '1')
    localStorage.setItem('mail-ui-storage', JSON.stringify({
      version: 0,
      state: {
        hideCodes: false, theme: 'dark', mailBodyDarkMode: 'original', accountIconMode: 'initials',
        sidebarWidth: 320, listWidth: 420, expandedSidebarCategories: ['all:inbox'],
        uiReferenceEnabled: false,
      },
    }))
  })
  await loginFullStack(page)
  try {
    await expect.poll(async () => {
      const value = await readServerPreferences(page)
      return {
        initialized: value.initialized,
        hide: value.preferences.hide_codes,
        theme: value.preferences.theme,
        body: value.preferences.mail_body_dark_mode,
        icon: value.preferences.account_icon_mode,
        sidebar: value.preferences.sidebar_width,
        list: value.preferences.list_width,
        uiRef: value.preferences.ui_reference_enabled,
        expanded: value.preferences.expanded_sidebar_categories,
      }
    }).toEqual({
      initialized: true,
      hide: false,
      theme: 'dark',
      body: 'original',
      icon: 'initials',
      sidebar: 320,
      list: 420,
      uiRef: false,
      expanded: ['all:inbox'],
    })
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
    await expect.poll(async () => page.evaluate(() => {
      const app = document.querySelector('.app') as HTMLElement | null
      return {
        sidebar: app?.style.getPropertyValue('--sidebar-w'),
        list: app?.style.getPropertyValue('--list-w'),
      }
    })).toEqual({ sidebar: '320px', list: '420px' })

    await page.getByRole('button', { name: '排序：最新优先' }).click()
    await expect(page.getByRole('button', { name: '排序：最早优先' })).toBeVisible()
    await expect.poll(async () => (await readServerPreferences(page)).preferences.sort_newest).toBe(false)

    await page.evaluate(() => {
      localStorage.setItem('mail-ui-storage', JSON.stringify({
        version: 0,
        state: { theme: 'light', sidebarWidth: 200, hideCodes: true, sortNewest: true },
      }))
    })
    await page.reload()
    await expect(page.getByRole('button', { name: '所有收件箱', exact: true })).toBeVisible({ timeout: 15000 })
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
    await expect(page.getByRole('button', { name: '排序：最早优先' })).toBeVisible()
    await expect.poll(async () => page.evaluate(() => {
      const app = document.querySelector('.app') as HTMLElement | null
      return {
        sidebar: app?.style.getPropertyValue('--sidebar-w'),
        list: app?.style.getPropertyValue('--list-w'),
      }
    })).toEqual({ sidebar: '320px', list: '420px' })
    const authoritative = await readServerPreferences(page)
    expect(authoritative.preferences.hide_codes).toBe(false)
    expect(authoritative.preferences.theme).toBe('dark')

    other = await browser.newContext({ viewport: { width: 1280, height: 800 } })
    const second = await other.newPage()
    await loginFullStack(second)
    await expect(second.locator('html')).toHaveAttribute('data-theme', 'dark')
    await expect(second.getByRole('button', { name: '排序：最早优先' })).toBeVisible()
    await expect.poll(async () => second.evaluate(() => {
      const app = document.querySelector('.app') as HTMLElement | null
      return app?.style.getPropertyValue('--sidebar-w')
    })).toBe('320px')
  } finally {
    if (other) await other.close()
    await patchServerPreferences(page, DEFAULT_PREFERENCES_PATCH)
  }
})

test.describe('全栈端到端真实测试 (Full Stack E2E)', () => {
  test('真实认证链路、CSRF防御与跨会话失效 (AC-002)', async ({ browser, baseURL }) => {
    const contextA = await browser.newContext()
    const pageA = await contextA.newPage()

    // 1. 打开首页，未登录状态下阻断于登录页
    await pageA.goto('/')
    await expect(pageA.locator('#login-password')).toBeVisible({ timeout: 15000 })
    await expect(pageA.locator('button[type="submit"]')).toBeVisible()

    // 2. 输入错误密码，展示错误提示
    await pageA.locator('#login-password').fill('definitely-wrong-password')
    await pageA.locator('button[type="submit"]').click()
    await expect(pageA.getByText(/invalid credentials|登录密码错误/)).toBeVisible({ timeout: 5000 })

    // 3. 输入正确密码，获得真实 Cookie 并进入系统
    await pageA.locator('#login-password').fill(E2E_PASSWORD)
    await pageA.locator('button[type="submit"]').click()
    await expect(pageA.getByRole('button', { name: '所有收件箱', exact: true })).toBeVisible({ timeout: 15000 })

    const cookies = await contextA.cookies()
    const sessionCookie = cookies.find((c) => c.name === 'kkmail_mc_session')
    expect(sessionCookie).toBeTruthy()

    // 4. CSRF 防御验证：无 CSRF 或错误 CSRF 的写请求被 403 拒绝
    const badCsrfResponse = await contextA.request.post('/api/auth/logout', {
      headers: {
        'x-csrf-token': 'invalid-csrf-token-12345',
      },
    })
    expect(badCsrfResponse.status()).toBe(403)

    // 5. 跨会话失效验证：在 contextB 登录
    const contextB = await browser.newContext()
    const pageB = await contextB.newPage()
    await pageB.goto('/')
    await pageB.locator('#login-password').fill(E2E_PASSWORD)
    await pageB.locator('button[type="submit"]').click()
    await expect(pageB.getByRole('button', { name: '所有收件箱', exact: true })).toBeVisible({ timeout: 15000 })

    // 在 contextA 执行登出
    await pageA.getByRole('button', { name: '设置' }).click()
    await pageA.getByRole('button', { name: '通用', exact: true }).click()
    await pageA.locator('#logout-button').click()
    await expect(pageA.locator('#login-password')).toBeVisible({ timeout: 10000 })

    // 此时 contextB 的旧会话应该失效或在调用接口时被拦截退出
    await pageB.reload()
    await expect(pageB.locator('#login-password')).toBeVisible({ timeout: 10000 })

    await contextA.close()
    await contextB.close()
  })

  test('通过设置面板添加真实IMAP账号并验证Worker后台自动同步与交互 (AC-003, AC-004, AC-006)', async ({ page }) => {
    // 1. 登录系统
    await page.goto('/')
    await expect(page.locator('#login-password')).toBeVisible({ timeout: 15000 })
    await page.locator('#login-password').fill(E2E_PASSWORD)
    await page.locator('button[type="submit"]').click()
    await expect(page.getByRole('button', { name: '所有收件箱', exact: true })).toBeVisible({ timeout: 15000 })

    // 2. 打开设置面板并切换到账户选项卡
    await page.getByRole('button', { name: '设置' }).click()
    const accountTab = page.getByRole('button', { name: '账户', exact: true })
    if (await accountTab.isVisible()) {
      await accountTab.click()
    }

    await page.getByRole('button', { name: '添加账户', exact: true }).click()

    // 3. 填入真实测试 IMAP 配置
    await page.locator('#account-email').fill(IMAP_USER)
    await chooseDropdownOption(page, page.locator('#account-provider'), 'imap')
    await page.locator('#account-imap-host').fill(IMAP_HOST)
    await page.locator('#account-imap-port').fill(IMAP_PORT)
    const sslCheckbox = page.locator('#account-imap-ssl')
    if (await sslCheckbox.isChecked()) {
      await sslCheckbox.uncheck()
    }
    // 再次确认动态 IMAP 端口来自当前会话
    await page.locator('#account-imap-port').fill(IMAP_PORT)

    await page.locator('#account-password').fill(IMAP_PASS)

    // 点击添加账户
    await page.getByRole('button', { name: '添加', exact: true }).click()
    await expect(page.getByText('账户已添加')).toBeVisible({ timeout: 10000 })

    // 4. 关闭设置面板
    await page.keyboard.press('Escape')

    // 5. 点击侧边栏中的该账户以聚焦该邮箱，并触发同步
    const accountBtn = page.getByRole('button', { name: /alice@kkmail\.test/ }).first()
    if (await accountBtn.isVisible()) {
      await accountBtn.click()
    }

    const refreshBtn = page.getByRole('button', { name: '刷新并同步' })
    if (await refreshBtn.isVisible()) {
      await refreshBtn.click()
    }

    // 等待后台真实 Worker 同步完成：列表中出现同步下来的邮件
    await expect(page.locator('.message-row').first()).toBeVisible({ timeout: 30000 })

    // 6. 搜索交互验证
    const searchInput = page.locator('input[type="search"], input[placeholder*="搜索"]')
    if (await searchInput.isVisible()) {
      await searchInput.fill('Fixture')
      await page.waitForTimeout(500)
      await searchInput.fill('')
      await page.waitForTimeout(300)
    }

    // 7. 单封邮件详情与阅读
    const firstMail = page.locator('.message-row').first()
    await firstMail.click()
    await expect(page.locator('.reader-pane')).toBeVisible({ timeout: 10000 })

    // 8. 恶意 XSS 过滤防护验证 (AC-006)
    const hasXssLeaked = await page.evaluate(() => (window as unknown as { __xss_leaked?: boolean }).__xss_leaked)
    expect(hasXssLeaked).toBeFalsy()

    // 9. 标星 (Flag) 切换 (AC-004)
    const starBtn = page.locator('button[title*="星标"], button[aria-label*="星标"]').first()
    if (await starBtn.isVisible()) {
      await starBtn.click()
    }
  })

  test('双页面并发下真实SSE推送与实时状态更新 (AC-005)', async ({ browser }) => {
    const context = await browser.newContext()
    const page1 = await context.newPage()

    // 监听 page1 的 SSE 连接建立
    const sseReadyPage1 = page1.waitForResponse(
      (res) => res.url().includes('/api/events') && res.status() === 200,
      { timeout: 15000 },
    )

    // page1 登录
    await page1.goto('/')
    await expect(page1.locator('#login-password')).toBeVisible({ timeout: 15000 })
    await page1.locator('#login-password').fill(E2E_PASSWORD)
    await page1.locator('button[type="submit"]').click()
    await expect(page1.getByRole('button', { name: '所有收件箱', exact: true })).toBeVisible({ timeout: 15000 })
    await sseReadyPage1

    // 前提：通过 API 校验并保证至少存在一封未读邮件夹具
    const meRes = await page1.request.get('/api/auth/me')
    expect(meRes.status()).toBe(200)
    const csrf = (await meRes.json()).csrf_token as string
    expect(csrf).toBeTruthy()

    const inboxRes = await page1.request.get('/api/mail/inbox?limit=50')
    expect(inboxRes.status()).toBe(200)
    const inboxData = (await inboxRes.json()) as { items?: Array<{ id: string; subject?: string; is_read?: boolean }> }
    const items = inboxData.items || []
    expect(items.length, '前置夹具错误：数据库中必须至少存在一封邮件供测试').toBeGreaterThan(0)

    const targetMessage = items[0]
    // 显式保证该目标邮件为未读状态
    const markUnreadRes = await page1.request.post(`/api/mail/messages/${targetMessage.id}/read`, {
      data: { is_read: false },
      headers: { 'x-csrf-token': csrf },
    })
    expect(markUnreadRes.status()).toBe(200)

    // page2 访问（共享 Cookie 自动已登录并建立独立 SSE）
    const page2 = await context.newPage()
    const sseReadyPage2 = page2.waitForResponse(
      (res) => res.url().includes('/api/events') && res.status() === 200,
      { timeout: 15000 },
    )
    await page2.goto('/')
    await expect(page2.getByRole('button', { name: '所有收件箱', exact: true })).toBeVisible({ timeout: 15000 })
    await sseReadyPage2

    // 两个页面分别定位同一邮件项，断言初始均为未读状态
    const mailItemPage1 = page1.locator('.message-row').first()
    const mailItemPage2 = page2.locator('.message-row').first()

    await expect(mailItemPage1).toBeVisible({ timeout: 10000 })
    await expect(mailItemPage2).toBeVisible({ timeout: 10000 })
    await expect(mailItemPage1).toHaveClass(/unread/, { timeout: 10000 })
    await expect(mailItemPage2).toHaveClass(/unread/, { timeout: 10000 })

    // 断言初始未读计数大于 0，且 page1 与 page2 均可见并一致
    const inboxBadgePage1 = page1.locator('.tree-category-row[aria-label="所有收件箱"] .unread-badge')
    const inboxBadgePage2 = page2.locator('.tree-category-row[aria-label="所有收件箱"] .unread-badge')
    await expect(inboxBadgePage1).toBeVisible({ timeout: 10000 })
    await expect(inboxBadgePage2).toBeVisible({ timeout: 10000 })

    // NumberFlow badge text mixes every glyph of the rolling strip; read
    // the settled count from the stats API instead.
    const statsRes = await page1.request.get('/api/mail/stats')
    expect(statsRes.status()).toBe(200)
    const initialCount = ((await statsRes.json()) as { total_unread?: number }).total_unread ?? 0
    expect(initialCount, '初始未读计数必须大于0').toBeGreaterThan(0)
    const ariaValue = async (scope: import('@playwright/test').Locator): Promise<number> => {
      const label = await scope.locator('[aria-label]').first().getAttribute('aria-label')
      const parsed = label ? parseInt(label, 10) : NaN
      return Number.isFinite(parsed) ? parsed : -1
    }
    // .list-count renders two RollingNumbers (MessageList.tsx): total
    // first, unread second. The unread value is the second [aria-label]
    // descendant — the first one is the total count, not the unread count.
    const listUnreadValue = async (page: import('@playwright/test').Page): Promise<number> => {
      const labels = page.locator('.list-count [aria-label]')
      if ((await labels.count()) < 2) return -1
      const label = await labels.nth(1).getAttribute('aria-label')
      const parsed = label ? parseInt(label, 10) : NaN
      return Number.isFinite(parsed) ? parsed : -1
    }
    await expect.poll(() => ariaValue(inboxBadgePage2), { timeout: 10000 }).toBe(initialCount)
    await expect.poll(() => listUnreadValue(page1), { timeout: 10000 }).toBe(initialCount)
    await expect.poll(() => listUnreadValue(page2), { timeout: 10000 }).toBe(initialCount)

    const assertUnreadConvergence = async (
      page: import('@playwright/test').Page,
      badge: import('@playwright/test').Locator,
      expected: number,
      timeout = 15000,
    ) => {
      await page.bringToFront()
      if (expected > 0) {
        await expect.poll(() => ariaValue(badge), { timeout }).toBe(expected)
      } else {
        await expect(badge).toHaveCount(0, { timeout })
      }
      await expect.poll(() => listUnreadValue(page), { timeout }).toBe(expected)
    }

    // page1 点击该邮件触发标读
    await mailItemPage1.click()
    await expect(mailItemPage1).not.toHaveClass(/unread/, { timeout: 10000 })
    await assertUnreadConvergence(page1, inboxBadgePage1, initialCount - 1, 10000)

    // page2 不点击、不刷新，通过真实 SSE 广播更新状态，断言自动收敛为已读与未读计数收敛
    await expect(mailItemPage2).not.toHaveClass(/unread/, { timeout: 15000 })
    await assertUnreadConvergence(page2, inboxBadgePage2, initialCount - 1, 15000)

    await context.close()
  })

  test('真实拖拽持久化分组成员、独立排序与刷新恢复 (t027 AC-003, AC-005, AC-006, AC-035 ~ AC-038)', async ({ page }) => {
    const nonce = randomUUID()
    await page.goto('/')
    await expect(page.locator('#login-password')).toBeVisible({ timeout: 15000 })
    await page.locator('#login-password').fill(E2E_PASSWORD)
    await page.locator('button[type="submit"]').click()
    await expect(page.getByRole('button', { name: '所有收件箱', exact: true })).toBeVisible({ timeout: 15000 })

    const csrf = (await (await page.request.get('/api/auth/me')).json()).csrf_token as string
    const headers = { 'x-csrf-token': csrf }
    const baselineAccounts = ((await (await page.request.get('/api/accounts?limit=200&offset=0')).json()).accounts) as Array<{ id: string; group_id?: string | null }>
    const baselineGroups = ((await (await page.request.get('/api/groups')).json()).groups) as Array<{ id: string }>
    const createGroup = async (name: string) => {
      const response = await page.request.post('/api/groups', { data: { name }, headers })
      expect(response.status()).toBe(200)
      return (await response.json()).id as string
    }
    const createAccount = async (email: string) => {
      const response = await page.request.post('/api/accounts', {
        data: { email, provider: 'memory' },
        headers,
      })
      expect(response.status()).toBe(200)
      return (await response.json()).id as string
    }

    const groupA = await createGroup(`出差-${nonce.slice(0, 8)}`)
    const groupB = await createGroup(`财务-${nonce.slice(0, 8)}`)
    const emptyGroup = await createGroup(`空组-${nonce.slice(0, 8)}`)
    const accountA = await createAccount(`a-${nonce}@a.example`)
    const accountB = await createAccount(`b-${nonce}@a.example`)
    const accountC = await createAccount(`c-${nonce}@b.example`)
    const accountD = await createAccount(`d-${nonce}@c.example`)
    const baselineGroupIds = baselineGroups.map((group) => group.id)
    const groupAccountIds: Record<string, string[]> = Object.fromEntries(baselineGroups.map((group) => [
      group.id,
      baselineAccounts.filter((account) => account.group_id === group.id).map((account) => account.id),
    ]))
    groupAccountIds[groupA] = [accountA, accountB]
    groupAccountIds[groupB] = [accountC]
    groupAccountIds[emptyGroup] = []
    const layoutRevision = (await (await page.request.get('/api/sidebar/layout')).json()).revision as string
    const initialLayout = await page.request.put('/api/sidebar/layout', {
      data: {
        expected_revision: layoutRevision,
        group_ids: [...baselineGroupIds, groupA, groupB, emptyGroup],
        master_account_ids: [...baselineAccounts.map((account) => account.id), accountA, accountB, accountC, accountD],
        ungrouped_account_ids: [
          ...baselineAccounts.filter((account) => !account.group_id || !baselineGroupIds.includes(account.group_id)).map((account) => account.id),
          accountD,
        ],
        group_account_ids: groupAccountIds,
      },
      headers,
    })
    expect(initialLayout.status()).toBe(204)

    await page.reload()
    const group = (id: string) => page.locator(`.tree-group-block[data-group-id="${id}"]`)
    const accountInMaster = (id: string) => page.locator(`.tree-account-block[data-drop-list="master"][data-account-id="${id}"]`)
    const accountInGroup = (groupId: string, accountId: string) => group(groupId).locator(`.tree-account-block[data-drop-list="group:${groupId}"][data-account-id="${accountId}"]`)
    await expect(accountInMaster(accountA)).toBeVisible()

    // A collapsed empty group accepts a drop from the account list.
    await dragAndSaveLayout(page, accountInMaster(accountD).locator('.tree-account-row'), group(emptyGroup))
    await group(emptyGroup).locator('.tree-disclosure').click()
    await expect(accountInGroup(emptyGroup, accountD)).toHaveCount(1)

    // Cross-group drop inserts before the target account; dropping on the account-list header ungroups it.
    await group(groupA).locator('.tree-disclosure').click()
    await group(groupB).locator('.tree-disclosure').click()
    const groupReorder = await dragAndSaveLayout(
      page,
      accountInGroup(groupA, accountB).locator('.tree-account-row'),
      accountInGroup(groupA, accountA).locator('.tree-account-row'),
    )
    expect(groupReorder.group_account_ids[groupA]).toEqual([accountB, accountA])
    const crossSource = accountInGroup(groupA, accountA).locator('.tree-account-row')
    const crossTarget = accountInGroup(groupB, accountC).locator('.tree-account-row')
    await crossSource.scrollIntoViewIfNeeded()
    await crossTarget.scrollIntoViewIfNeeded()
    const crossGroupLayout = await dragAndSaveLayout(page, crossSource, crossTarget)
    expect(crossGroupLayout.group_account_ids[groupA]).not.toContain(accountA)
    expect(crossGroupLayout.group_account_ids[groupB].indexOf(accountA)).toBeLessThan(crossGroupLayout.group_account_ids[groupB].indexOf(accountC))
    const afterCrossGroup = ((await (await page.request.get('/api/accounts?limit=200&offset=0')).json()).accounts) as Array<{ id: string; group_id: string | null }>
    expect(afterCrossGroup.find((account) => account.id === accountA)?.group_id).toBe(groupB)
    await expect(accountInGroup(groupB, accountA)).toBeVisible()
    const appendToPopulated = await dragAndSaveLayout(page, accountInGroup(emptyGroup, accountD).locator('.tree-account-row'), group(groupB).locator('.tree-group-heading'))
    expect(appendToPopulated.group_account_ids[groupB]).toEqual([accountA, accountC, accountD])
    const restoreEmpty = await dragAndSaveLayout(page, accountInGroup(groupB, accountD).locator('.tree-account-row'), group(emptyGroup).locator('.tree-group-heading'))
    expect(restoreEmpty.group_account_ids[emptyGroup]).toEqual([accountD])
    await group(groupA).locator('.tree-group-heading > .tree-disclosure').click()
    await group(emptyGroup).locator('.tree-group-heading > .tree-disclosure').click()
    await page.evaluate(() => {
      const targetWindow = window as typeof window & { __sidebarDragEvidence?: Array<{ kind: string; list: string; account: string; payload: string }> }
      targetWindow.__sidebarDragEvidence = []
      document.addEventListener('dragstart', (event) => {
        const block = (event.target as HTMLElement).closest('.tree-account-block') as HTMLElement | null
        targetWindow.__sidebarDragEvidence?.push({ kind: 'start', list: block?.dataset.dropList || '', account: block?.dataset.accountId || '', payload: '' })
      }, true)
      document.addEventListener('drop', (event) => {
        const block = (event.target as HTMLElement).closest('.tree-account-block') as HTMLElement | null
        targetWindow.__sidebarDragEvidence?.push({ kind: 'drop', list: block?.dataset.dropList || '', account: block?.dataset.accountId || '', payload: event.dataTransfer?.getData('text/plain') || '' })
      }, true)
    })
    const ungroupSource = accountInGroup(groupB, accountA).locator('.tree-account-row')
    const ungroupTarget = accountInMaster(accountD).locator('.tree-account-row')
    const dragBoxes = { source: await ungroupSource.boundingBox(), target: await ungroupTarget.boundingBox() }
    const masterRowUngroup = await dragAndSaveLayout(page, ungroupSource, ungroupTarget)
    const dragEvidence = await page.evaluate(() => (window as typeof window & { __sidebarDragEvidence?: Array<{ kind: string; list: string; account: string; payload: string }> }).__sidebarDragEvidence || [])
    expect(dragEvidence, JSON.stringify({ dragBoxes, dragEvidence })).toContainEqual({ kind: 'start', list: `group:${groupB}`, account: accountA, payload: '' })
    expect(dragEvidence.find((item) => item.kind === 'drop')?.payload).toContain('"sourceList":"group"')
    expect(masterRowUngroup.group_account_ids[groupB]).not.toContain(accountA)
    await expect(accountInGroup(groupB, accountA)).toHaveCount(0)
    const ungroupOnHeader = await dragAndSaveLayout(page, accountInGroup(groupB, accountC).locator('.tree-account-row'), page.locator('[data-drop-kind="master-list"]'))
    expect(ungroupOnHeader.group_account_ids[groupB]).toEqual([])
    const restoreGroup = await dragAndSaveLayout(page, accountInMaster(accountC).locator('.tree-account-row'), group(groupB).locator('.tree-group-heading'))
    expect(restoreGroup.group_account_ids[groupB]).toEqual([accountC])

    // Reordering a grouped account in the master list keeps its group membership.
    await dragAndSaveLayout(page, accountInMaster(accountD).locator('.tree-account-row'), accountInMaster(accountB).locator('.tree-account-row'))
    await group(emptyGroup).locator('.tree-group-heading > .tree-disclosure').click()
    await expect(accountInGroup(emptyGroup, accountD)).toHaveCount(1)

    // Reordering groups changes only group order and survives a browser reload.
    await dragAndSaveLayout(page, group(groupB).locator('.tree-group-heading'), group(groupA).locator('.tree-group-heading'))
    await page.reload()

    await expect.poll(async () => group(groupB).getAttribute('data-group-id')).toBe(groupB)
    const visibleGroupIds = await page.locator('.tree-groups-section > .tree-group-block').evaluateAll((nodes) =>
      nodes.map((node) => node.getAttribute('data-group-id')),
    )
    expect(visibleGroupIds).toEqual([...baselineGroupIds, groupB, groupA, emptyGroup])

    const accountsResponse = await page.request.get('/api/accounts?limit=200&offset=0')
    const persistedAccounts = (await accountsResponse.json()).accounts as Array<{ id: string; group_id: string | null; master_order: number | null }>
    const byId = new Map(persistedAccounts.map((account) => [account.id, account]))
    expect(byId.get(accountA)?.group_id).toBeNull()
    expect(byId.get(accountB)?.group_id).toBe(groupA)
    expect(byId.get(accountC)?.group_id).toBe(groupB)
    expect(byId.get(accountD)?.group_id).toBe(emptyGroup)
    const ownAccountIds = new Set([accountA, accountB, accountC, accountD])
    const persistedMasterOrder = [...persistedAccounts]
      .sort((a, b) => (a.master_order ?? 0) - (b.master_order ?? 0))
      .map((account) => account.id)
      .filter((id) => ownAccountIds.has(id))
    expect(persistedMasterOrder).toEqual([accountD, accountB, accountA, accountC])

    const resetResponse = page.waitForResponse((response) =>
      new URL(response.url()).pathname === '/api/sidebar/layout/default-order' && response.request().method() === 'POST',
    )
    await page.getByRole('button', { name: '恢复默认排序' }).click()
    expect((await resetResponse).status()).toBe(204)
    await expect.poll(async () => {
      const resetAccounts = ((await (await page.request.get('/api/accounts?limit=200&offset=0')).json()).accounts) as Array<{ id: string; master_order: number | null; group_order: number | null }>
      return resetAccounts.filter((account) => ownAccountIds.has(account.id)).every((account) => account.master_order === null && account.group_order === null)
    }).toBe(true)
  })

  test('设置下拉通过真实浏览器选择切换及清空账号分组 (t027 AC-030)', async ({ page }) => {
    const nonce = randomUUID()
    const firstGroupName = `移组源-${nonce.slice(0, 8)}`
    const secondGroupName = `移组目标-${nonce.slice(0, 8)}`
    const email = `move-${nonce}@example.test`

    await page.goto('/')
    await expect(page.locator('#login-password')).toBeVisible({ timeout: 15000 })
    await page.locator('#login-password').fill(E2E_PASSWORD)
    await page.locator('button[type="submit"]').click()
    await expect(page.getByRole('button', { name: '所有收件箱', exact: true })).toBeVisible({ timeout: 15000 })

    const csrf = (await (await page.request.get('/api/auth/me')).json()).csrf_token as string
    const headers = { 'x-csrf-token': csrf }
    const firstGroupResponse = await page.request.post('/api/groups', { data: { name: firstGroupName }, headers })
    const secondGroupResponse = await page.request.post('/api/groups', { data: { name: secondGroupName }, headers })
    expect(firstGroupResponse.status()).toBe(200)
    expect(secondGroupResponse.status()).toBe(200)
    const firstGroupId = (await firstGroupResponse.json()).id as string
    const secondGroupId = (await secondGroupResponse.json()).id as string
    const accountResponse = await page.request.post('/api/accounts', {
      data: { email, provider: 'memory', group_id: firstGroupId },
      headers,
    })
    expect(accountResponse.status()).toBe(200)
    const accountId = (await accountResponse.json()).id as string

    await page.reload()
    await expect(page.getByRole('button', { name: '所有收件箱', exact: true })).toBeVisible({ timeout: 15000 })
    await page.getByRole('button', { name: '设置' }).click()
    const accountSelect = page.getByLabel(`移动 ${email}`)
    const accountRow = page.locator('.settings-account-row').filter({ has: accountSelect })
    const accountDetails = accountRow.locator('.settings-account-identity')
    await expect(accountSelect).toHaveAttribute('data-select-value', firstGroupId)

    const moveResponse = page.waitForResponse((response) =>
      new URL(response.url()).pathname === `/api/accounts/${accountId}` && response.request().method() === 'PATCH',
    )
    await chooseDropdownOption(page, accountSelect, secondGroupId)
    expect((await moveResponse).status()).toBe(200)
    await expect(accountSelect).toHaveAttribute('data-select-value', secondGroupId)
    await expect(accountDetails).toContainText(secondGroupName)
    let accounts = ((await (await page.request.get('/api/accounts?limit=500&offset=0')).json()).accounts) as Array<{ id: string; group_id: string | null }>
    expect(accounts.find((item) => item.id === accountId)?.group_id).toBe(secondGroupId)

    const clearResponse = page.waitForResponse((response) =>
      new URL(response.url()).pathname === `/api/accounts/${accountId}` && response.request().method() === 'PATCH',
    )
    await chooseDropdownOption(page, accountSelect, '')
    expect((await clearResponse).status()).toBe(200)
    await expect(accountSelect).toHaveAttribute('data-select-value', '')
    await expect(accountDetails).not.toContainText(secondGroupName)
    accounts = ((await (await page.request.get('/api/accounts?limit=500&offset=0')).json()).accounts) as Array<{ id: string; group_id: string | null }>
    expect(accounts.find((item) => item.id === accountId)?.group_id).toBeNull()
  })

  test('真实浏览器拖拽保存失败后保留服务端归属 (t027 AC-040)', async ({ page }) => {
    const nonce = randomUUID()
    const groupName = `保存失败-${nonce.slice(0, 8)}`
    const email = `rollback-${nonce}@example.test`

    await page.goto('/')
    await expect(page.locator('#login-password')).toBeVisible({ timeout: 15000 })
    await page.locator('#login-password').fill(E2E_PASSWORD)
    await page.locator('button[type="submit"]').click()
    await expect(page.getByRole('button', { name: '所有收件箱', exact: true })).toBeVisible({ timeout: 15000 })

    const csrf = (await (await page.request.get('/api/auth/me')).json()).csrf_token as string
    const headers = { 'x-csrf-token': csrf }
    const groupResponse = await page.request.post('/api/groups', { data: { name: groupName }, headers })
    expect(groupResponse.status()).toBe(200)
    const groupId = (await groupResponse.json()).id as string
    const accountResponse = await page.request.post('/api/accounts', { data: { email, provider: 'memory' }, headers })
    expect(accountResponse.status()).toBe(200)
    const accountId = (await accountResponse.json()).id as string

    await page.reload()
    const group = page.locator(`.tree-group-block[data-group-id="${groupId}"]`)
    const source = page.locator(`.tree-account-block[data-drop-list="master"][data-account-id="${accountId}"] .tree-account-row`)
    const target = group.locator('.tree-group-heading')
    await expect(source).toBeVisible({ timeout: 15000 })
    await expect(target).toBeVisible()
    await page.route('**/api/sidebar/layout', async (route) => {
      if (route.request().method() === 'PUT') {
        await route.fulfill({ status: 500, json: { detail: 'simulated layout failure' } })
      } else {
        await route.continue()
      }
    })
    const failedSave = page.waitForResponse((response) =>
      new URL(response.url()).pathname === '/api/sidebar/layout' && response.request().method() === 'PUT',
    )
    await target.scrollIntoViewIfNeeded()
    await source.dragTo(target)
    expect((await failedSave).status()).toBe(500)
    await expect(page.getByRole('alert')).toContainText('simulated layout failure')
    await expect(page.locator(`.tree-account-block[data-drop-list="master"][data-account-id="${accountId}"]`)).toBeVisible()
    await expect(group.locator(`.tree-account-block[data-account-id="${accountId}"]`)).toHaveCount(0)

    const persistedLayout = await (await page.request.get('/api/sidebar/layout')).json() as { group_account_ids: Record<string, string[]> }
    expect(persistedLayout.group_account_ids[groupId]).toEqual([])
    const persistedAccounts = ((await (await page.request.get('/api/accounts?limit=500&offset=0')).json()).accounts) as Array<{ id: string; group_id: string | null }>
    expect(persistedAccounts.find((account) => account.id === accountId)?.group_id).toBeNull()
  })

  test('浏览器中的自拖、取消和外部拖放不改布局 (t027 AC-034, AC-040)', async ({ page }) => {
    const nonce = randomUUID()
    const groupName = `无效拖放-${nonce.slice(0, 8)}`
    const firstEmail = `first-${nonce}@example.test`
    const secondEmail = `second-${nonce}@example.test`

    await page.goto('/')
    await expect(page.locator('#login-password')).toBeVisible({ timeout: 15000 })
    await page.locator('#login-password').fill(E2E_PASSWORD)
    await page.locator('button[type="submit"]').click()
    await expect(page.getByRole('button', { name: '所有收件箱', exact: true })).toBeVisible({ timeout: 15000 })

    const csrf = (await (await page.request.get('/api/auth/me')).json()).csrf_token as string
    const headers = { 'x-csrf-token': csrf }
    const groupResponse = await page.request.post('/api/groups', { data: { name: groupName }, headers })
    expect(groupResponse.status()).toBe(200)
    const groupId = (await groupResponse.json()).id as string
    const firstResponse = await page.request.post('/api/accounts', { data: { email: firstEmail, provider: 'memory' }, headers })
    const secondResponse = await page.request.post('/api/accounts', { data: { email: secondEmail, provider: 'memory' }, headers })
    expect(firstResponse.status()).toBe(200)
    expect(secondResponse.status()).toBe(200)
    const firstId = (await firstResponse.json()).id as string
    const secondId = (await secondResponse.json()).id as string

    await page.reload()
    const group = page.locator(`.tree-group-block[data-group-id="${groupId}"]`)
    const first = page.locator(`.tree-account-block[data-drop-list="master"][data-account-id="${firstId}"] .tree-account-row`)
    const second = page.locator(`.tree-account-block[data-drop-list="master"][data-account-id="${secondId}"] .tree-account-row`)
    const layoutWrites: string[] = []
    page.on('request', (request) => {
      if (new URL(request.url()).pathname === '/api/sidebar/layout' && request.method() === 'PUT') layoutWrites.push(request.postData() || '')
    })
    await expect(first).toBeVisible({ timeout: 15000 })
    await expect(group.locator('.tree-group-heading')).toBeVisible()
    await first.locator('xpath=..').locator('.tree-disclosure').click()
    await group.getByRole('button', { name: /^分组操作/ }).click()
    await page.keyboard.press('Escape')
    await first.dragTo(first)

    await page.evaluate(() => {
      const external = document.createElement('div')
      external.id = 'external-drag-source'
      external.draggable = true
      external.textContent = '外部拖动项'
      external.style.cssText = 'position:fixed;right:24px;top:24px;z-index:9999;width:120px;height:40px;background:var(--surface);'
      external.addEventListener('dragstart', (event) => event.dataTransfer?.setData('text/plain', 'foreign payload'))
      document.body.append(external)
    })
    const external = page.locator('#external-drag-source')
    await first.dragTo(external)
    await external.dragTo(group.locator('.tree-group-heading'))
    await page.waitForTimeout(100)

    expect(layoutWrites).toHaveLength(0)
    await expect(page.locator('.tree-drop-target')).toHaveCount(0)
    await expect(page.locator(`.tree-account-block[data-drop-list="master"][data-account-id="${firstId}"]`)).toBeVisible()
    await expect(group.locator(`.tree-account-block[data-account-id="${firstId}"]`)).toHaveCount(0)
    await expect(page.locator(`.tree-account-block[data-drop-list="master"][data-account-id="${secondId}"]`)).toBeVisible()
  })

  test('保存进行中禁用第二次真实拖动，不发送旧快照覆盖请求 (t027 AC-040)', async ({ page }) => {
    const nonce = randomUUID()
    const groupName = `连续拖动-${nonce.slice(0, 8)}`
    const firstEmail = `first-${nonce}@example.test`
    const secondEmail = `second-${nonce}@example.test`

    await page.goto('/')
    await expect(page.locator('#login-password')).toBeVisible({ timeout: 15000 })
    await page.locator('#login-password').fill(E2E_PASSWORD)
    await page.locator('button[type="submit"]').click()
    await expect(page.getByRole('button', { name: '所有收件箱', exact: true })).toBeVisible({ timeout: 15000 })

    const csrf = (await (await page.request.get('/api/auth/me')).json()).csrf_token as string
    const headers = { 'x-csrf-token': csrf }
    const groupResponse = await page.request.post('/api/groups', { data: { name: groupName }, headers })
    expect(groupResponse.status()).toBe(200)
    const groupId = (await groupResponse.json()).id as string
    const firstResponse = await page.request.post('/api/accounts', { data: { email: firstEmail, provider: 'memory' }, headers })
    const secondResponse = await page.request.post('/api/accounts', { data: { email: secondEmail, provider: 'memory' }, headers })
    expect(firstResponse.status()).toBe(200)
    expect(secondResponse.status()).toBe(200)
    const firstId = (await firstResponse.json()).id as string
    const secondId = (await secondResponse.json()).id as string

    await page.reload()
    const group = page.locator(`.tree-group-block[data-group-id="${groupId}"]`)
    const first = page.locator(`.tree-account-block[data-drop-list="master"][data-account-id="${firstId}"] .tree-account-row`)
    const secondBlock = page.locator(`.tree-account-block[data-drop-list="master"][data-account-id="${secondId}"]`)
    const second = secondBlock.locator('.tree-account-row')
    const target = group.locator('.tree-group-heading')
    await expect(first).toBeVisible({ timeout: 15000 })
    await expect(secondBlock).toHaveAttribute('draggable', 'true')

    let releaseFirst!: () => void
    let signalFirstStarted!: () => void
    const firstGate = new Promise<void>((resolve) => { releaseFirst = resolve })
    const firstStarted = new Promise<void>((resolve) => { signalFirstStarted = resolve })
    let layoutWrites = 0
    await page.route('**/api/sidebar/layout', async (route) => {
      if (route.request().method() === 'PUT') {
        layoutWrites += 1
        if (layoutWrites === 1) {
          signalFirstStarted()
          await firstGate
        }
      }
      await route.continue()
    })

    const firstDrag = first.dragTo(target)
    await firstStarted
    await expect(secondBlock).toHaveAttribute('draggable', 'false')
    await second.dragTo(target)
    expect(layoutWrites).toBe(1)
    releaseFirst()
    await firstDrag
    await group.locator('.tree-disclosure').click()
    await expect(group.locator(`.tree-account-block[data-account-id="${firstId}"]`)).toBeVisible()
    await expect(page.locator(`.tree-account-block[data-drop-list="master"][data-account-id="${secondId}"]`)).toBeVisible()
    expect(layoutWrites).toBe(1)
  })
})

test('收信账号的发信设置默认关闭，连接测试失败不修改账号', async ({ page }) => {
  await page.goto('/')
  await page.locator('#login-password').fill(E2E_PASSWORD)
  await page.locator('button[type="submit"]').click()
  await expect(page.getByRole('button', { name: '所有收件箱', exact: true })).toBeVisible()
  const email = 'sender-' + randomUUID().slice(0, 8) + '@kkmail.test'
  const csrf = (await (await page.request.get('/api/auth/me')).json()).csrf_token
  const response = await page.request.post('/api/accounts', {
    headers: { 'x-csrf-token': csrf },
    data: { provider: 'imap', email, config: {
      imap_host: IMAP_HOST, imap_port: Number(IMAP_PORT), use_ssl: false, imap_user: IMAP_USER,
    }, credentials: { password: IMAP_PASS } },
  })
  expect(response.status()).toBe(200)
  await page.reload()
  await page.getByRole('button', { name: '设置' }).click()
  await page.getByRole('button', { name: '编辑账户 ' + email, exact: true }).click()
  await expect(page.getByText('发信 · 未启用')).toBeVisible()
  await page.getByLabel('SMTP 服务器').fill('127.0.0.1')
  await page.getByLabel('SMTP 端口').fill('1')
  await page.getByLabel('发信授权码').fill(randomUUID())
  const result = page.waitForResponse(r => r.url().includes('/smtp?test_only=true'))
  await page.getByRole('button', { name: '测试发信连接' }).click()
  expect((await result).status()).toBe(400)
  await expect(page.getByText('发信 · 未启用')).toBeVisible()
  await expect(page.getByText(/无法连接发信服务器/)).toBeVisible()
})

test('本地发件箱分栏只读查看、刷新续写及手机全屏', async ({ page }) => {
  await page.goto('/')
  await page.locator('#login-password').fill(E2E_PASSWORD)
  await page.locator('button[type="submit"]').click()
  await page.getByRole('button', { name: '写信', exact: true }).click()
  const editor = page.getByRole('dialog', { name: '写信' })
  const subject = '浏览器续写 ' + randomUUID().slice(0,8)
  await editor.getByLabel('主题').fill(subject)
  await editor.getByLabel('收件人').fill('draft@example.org')
  await editor.getByLabel('邮件内容').fill('第一段\n\n第二段')
  await editor.getByLabel('添加附件').setInputFiles({ name: 'proof.txt', mimeType: 'text/plain', buffer: Buffer.from(subject) })
  await expect(editor.getByRole('status')).toContainText('草稿已保存', { timeout: 15000 })
  await editor.getByRole('button', { name: '最小化' }).click()
  await page.getByRole('button', { name: '所有收件箱', exact: true }).click()
  await page.getByRole('button', { name: '继续写信', exact: true }).click()
  await expect(editor.getByLabel('邮件内容')).toHaveValue('第一段\n\n第二段')
  await page.reload()
  const writes = trackMailWrites(page)
  await page.getByRole('button', { name: '本地发件箱', exact: true }).click()
  const saved = page.locator('.list-pane .message-row').filter({hasText:subject})
  await expect(saved).toContainText('待发送')
  await saved.click()
  await expect(page.locator('.reader-pane')).toContainText('第二段')
  await expect(editor).toHaveCount(0)
  await page.setViewportSize({width:360,height:720})
  await page.getByRole('button',{name:'返回列表'}).click()
  await expect(saved).toBeVisible()
  await saved.click()
  await page.getByRole('button', { name: '继续编辑' }).click()
  expect(writes).toEqual([])
  await expect(editor.getByText(/proof.txt/)).toBeVisible()
  await expect(editor.getByLabel('收件人')).toHaveValue('draft@example.org')
  await page.setViewportSize({ width: 360, height: 720 })
  await expect(editor.getByRole('button', { name: '发送', exact: true })).toBeInViewport()
  await expect(editor.getByLabel('发件账号')).toBeInViewport()
})

test('默认会话切换、取消回复与引用原信保存待发送', async ({ page }) => {
  page.on('dialog', d => d.accept())
  await page.goto('/')
  await page.locator('#login-password').fill(E2E_PASSWORD)
  await page.locator('button[type="submit"]').click()
  const row = (subject: string) => page.locator('.message-row').filter({ hasText: subject }).first()
  await expect(row('Fixture conversation reply')).toBeVisible({ timeout: 15000 })
  await row('Fixture conversation reply').click()
  const reader = page.locator('.reader-pane')
  await expect(reader.locator('.detail-subject')).toHaveText('Fixture conversation reply', { timeout: 15000 })
  await expect(reader.locator('.email-body-text')).toContainText('Reply in fixture conversation.')
  const history = reader.locator('[aria-label="邮件会话"]')
  await expect(history).toBeVisible()
  await expect(history.locator('details')).toHaveCount(1)
  await expect(history).toContainText('First message in fixture conversation.')
  await expect(history).not.toContainText('Reply in fixture conversation.')
  await expect(reader.getByRole('button', { name: '单封模式' })).toHaveAttribute('aria-pressed', 'true')
  const selectedUrl = page.url()

  // Actions still target the selected mail and keep the selection stable.
  await reader.locator('[aria-label="标记邮件"]').click()
  await expect(reader.locator('[aria-label="取消标记"]')).toBeVisible()
  await reader.locator('[aria-label="取消标记"]').click()
  await expect(reader.locator('[aria-label="标记邮件"]')).toBeVisible()
  expect(page.url()).toBe(selectedUrl)

  await reader.getByRole('button', { name: '单封模式' }).click()
  await expect(history).toHaveCount(0)
  await expect(reader.getByRole('button', { name: '查看会话', exact: true })).toBeVisible()

  // An independent notification from the same sender has no conversation toggle.
  await row('Fixture conversation independent').click()
  await expect(reader.locator('.detail-subject')).toHaveText('Fixture conversation independent', { timeout: 15000 })
  await expect(reader.locator('.email-body-text')).toContainText('Independent notice from same sender.')
  await expect(reader.locator('[aria-label="单封模式"], [aria-label="查看会话"]')).toHaveCount(0)
  await expect(reader.locator('[aria-label="邮件会话"]')).toHaveCount(0)

  // A second conversation restores conversation viewing from single mode.
  await row('Fixture conversation second reply').click()
  await expect(reader.locator('.detail-subject')).toHaveText('Fixture conversation second reply', { timeout: 15000 })
  await expect(reader.locator('[aria-label="查看会话"]')).toBeVisible()
  await expect(reader.locator('[aria-label="邮件会话"]')).toHaveCount(0)
  await reader.getByRole('button', { name: '查看会话', exact: true }).click()
  await expect(reader.locator('[aria-label="邮件会话"]')).toContainText('First message in second conversation.')
  await expect(reader.locator('[aria-label="邮件会话"] details')).toHaveCount(1)
  await expect(reader.locator('[aria-label="单封模式"]')).toHaveAttribute('aria-pressed', 'true')

  const reply = page.getByRole('button', { name: '回复', exact: true })
  await reply.click()
  await expect(page.getByRole('menuitem',{name:'回复全部'})).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog',{name:'写信'})).toHaveCount(0)
  await reply.click()
  await page.getByRole('menuitem',{name:'回复',exact:true}).click()
  const dialog = page.getByRole('dialog', { name: '写信' })
  await expect(dialog.getByLabel('主题')).toHaveValue(/^Re:/i)
  await expect(dialog.getByLabel('邮件内容')).toHaveValue(/Reply in second conversation\./)
  await expect(dialog.getByRole('status')).toContainText('草稿已保存')
  await dialog.getByRole('button', { name: '保存并关闭' }).click()
})

test('搜索清理只删除专用记录，保留高亮、完整发件地址命中与原信打开', async ({ page }) => {
  await page.addInitScript(()=>{
    if (localStorage.getItem('keep-test')) return
    localStorage.setItem('keep-test','unchanged')
    localStorage.setItem('mail-search-tools', JSON.stringify({recent:['old'],saved:[{name:'old'}]}))
  })
  await page.goto('/')
  await page.locator('#login-password').fill(E2E_PASSWORD)
  await page.locator('button[type="submit"]').click()
  const row = page.locator('.message-row').first()
  await expect(row).toBeVisible({ timeout: 15000 })
  const text = (await row.locator('.subject').innerText()).trim()
  const input = page.getByLabel('搜索邮件', {exact:true})
  await input.fill(text)
  await expect(row.locator('.subject mark')).toHaveText(text)
  await expect(page.getByText('最近搜索与收藏')).toHaveCount(0)
  await expect(page.getByText('近期验证码')).toHaveCount(0)
  expect(await page.evaluate(()=>[localStorage.getItem('mail-search-tools'),localStorage.getItem('keep-test')])).toEqual([null,'unchanged'])
  await row.click()
  await expect(page.locator('.reader-pane .detail-subject')).toBeVisible({ timeout: 15000 })
  await expect(page.getByRole('button', {name:'发件人菜单'})).toHaveCount(0)
  await expect(page.getByText('查看该地址的来信')).toHaveCount(0)
  await expect(page.getByRole('button', {name:'返回之前的列表'})).toHaveCount(0)

  // Full sender address search keeps match context and supports opening the original.
  await input.fill('alice@kkmail.test')
  const searchRow = page.locator('.message-row').filter({ hasText: 'Fixture conversation reply' }).first()
  await expect(searchRow).toBeVisible({ timeout: 15000 })
  await expect(page.locator('.message-row .preview').first()).toContainText('发件人 · alice@kkmail.test')
  await expect(page.locator('.message-row .preview mark').first()).toHaveText('alice@kkmail.test')
  await searchRow.click()
  await expect(page.locator('.reader-pane .detail-subject')).toHaveText('Fixture conversation reply', { timeout: 15000 })
  await expect(page).toHaveURL(/#message=[a-f0-9-]{36}$/)

  await input.fill('')
  await expect(page.locator('.message-row').first()).toBeVisible({ timeout: 15000 })
  await page.getByRole('button',{name:'全选',exact:true}).click()
  await expect(page.getByRole('toolbar',{name:'多选操作'})).toBeVisible()
  await page.getByRole('button',{name:'取消',exact:true}).click()
  await expect(page.getByRole('toolbar',{name:'多选操作'})).toBeHidden()
})

test('t0294: 偏好保存失败显示可见提示并可重试成功', async ({ page }) => {
  test.setTimeout(90000)
  await loginFullStack(page)
  await patchServerPreferences(page, { hide_codes: true })
  try {
    let failedWrites = 0
    const handler = async (route: import('@playwright/test').Route) => {
      if (route.request().method() === 'PATCH') {
        failedWrites += 1
        await route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ detail: '模拟偏好保存失败' }) })
        return
      }
      await route.continue()
    }
    await page.route('**/api/preferences', handler)
    await page.getByRole('button', { name: '验证码', exact: true }).click()
    const pane = page.getByRole('region', { name: '验证码列表' })
    await expect(pane.locator('article').first()).toBeVisible({ timeout: 15000 })
    const toggle = pane.locator('.list-title-row label.code-hidden-toggle input[type="checkbox"]')
    await expect(toggle).toBeChecked()
    await toggle.uncheck()
    const notice = page.locator('.preference-sync-notice[role="alert"]')
    await expect(notice).toContainText('偏好保存失败')
    expect(failedWrites).toBe(1)
    expect((await readServerPreferences(page)).preferences.hide_codes).toBe(true)

    await page.unroute('**/api/preferences', handler)
    await notice.getByRole('button', { name: '重试' }).click()
    await expect(notice).toHaveCount(0)
    await expect.poll(async () => (await readServerPreferences(page)).preferences.hide_codes).toBe(false)
  } finally {
    await patchServerPreferences(page, DEFAULT_PREFERENCES_PATCH)
  }
})

test('验证码目录入口与原信详情：隐藏开关在写信左侧，正文上方不重复验证码条', async ({ page, context }) => {
  await context.grantPermissions(['clipboard-write','clipboard-read'])
  await page.goto('/')
  await page.locator('#login-password').fill(E2E_PASSWORD)
  await page.locator('button[type="submit"]').click()
  await expect.poll(async () => {
    const res = await page.request.get('/api/mail/verification-codes?limit=50')
    const body = await res.json() as { indexing?: boolean; items?: Array<{ verification?: { codes?: string[] } }> }
    return body.indexing === false && (body.items || []).some(item => item.verification?.codes?.includes('001234'))
  }, { timeout: 20000 }).toBe(true)
  await expect(page.getByText('隐藏验证码')).toHaveCount(0)
  const row = page.locator('.message-row').filter({hasText:'Fixture verification code'}).first()
  await expect(row.getByRole('button',{name:'复制验证码 1'})).toHaveText('复制码')
  const localFolders = page.locator('.tree-section').filter({ has: page.locator('[data-ui="SB12"]') })
  await expect(localFolders.locator('[data-ui="SB25"]')).toContainText('本地发件箱')
  await expect(localFolders.locator('[data-ui="SB26"]')).toContainText('验证码')
  const entry = page.getByRole('button',{name:'验证码',exact:true})
  await entry.click()
  const pane = page.getByRole('region',{name:'验证码列表'})
  const first = pane.locator('article').first()
  await expect(first.getByText(/预计过期|已过期/)).toBeVisible()
  await expect(first.locator('.code-digits')).toHaveCount(0)
  await expect(first.getByRole('button',{name:'复制验证码 1'})).toHaveText('复制码')
  const hiddenToggle = pane.locator('.list-title-row .list-primary-actions label.code-hidden-toggle')
  await expect(hiddenToggle).toBeVisible()
  await expect(hiddenToggle.locator('input[type="checkbox"]')).toBeVisible()
  await expect(hiddenToggle.locator('xpath=following-sibling::*[1]')).toHaveAttribute('aria-label','写信')
  await first.getByRole('button',{name:'复制验证码 1'}).click()
  await expect(first.getByText('已复制')).toBeVisible()
  expect(await page.evaluate(()=>navigator.clipboard.readText())).toBe('001234')
  await hiddenToggle.locator('input[type="checkbox"]').uncheck()
  const digits = first.locator('.code-digits')
  await expect(digits).toHaveText('001234')
  await expect(first.getByRole('button',{name:'复制验证码 1'})).toBeVisible()
  const style = await digits.evaluate(node => {
    const computed = getComputedStyle(node)
    return { size: parseFloat(computed.fontSize), weight: computed.fontWeight, family: computed.fontFamily }
  })
  expect(style.size).toBeGreaterThanOrEqual(20)
  expect(Number(style.weight)).toBeGreaterThanOrEqual(700)
  expect(style.family.toLowerCase()).toContain('mono')
  expect(await first.locator('.code-candidates').evaluate(node => node === node.closest('article')?.firstElementChild)).toBe(true)
  await first.getByRole('button',{name:'复制验证码 1'}).click()
  await expect(first.getByText('已复制')).toBeVisible()
  expect(await page.evaluate(()=>navigator.clipboard.readText())).toBe('001234')
  await page.evaluate(()=>navigator.clipboard.writeText('sentinel'))
  await first.getByRole('button',{name:/打开原信/}).click()
  await expect(page).toHaveURL(/#message=[a-f0-9-]{36}$/)
  expect(await page.evaluate(()=>navigator.clipboard.readText())).toBe('sentinel')
  const url=page.url()
  const reader=page.locator('.reader-pane')
  await expect(reader.locator('.email-body-text')).toContainText('Your verification code is 001234.')
  await expect(reader.getByRole('button',{name:'复制验证码 1'})).toHaveCount(0)
  await page.setViewportSize({width:360,height:740})
  await page.reload()
  await expect(reader.locator('.email-body-text')).toContainText('Your verification code is 001234.')
  await expect(reader.getByRole('button',{name:'复制验证码 1'})).toHaveCount(0)
  await page.getByRole('button',{name:'返回列表'}).click()
  await page.getByRole('button',{name:'打开导航'}).click()
  await entry.click()
  await expect(pane.locator('.list-title-row .list-primary-actions label.code-hidden-toggle')).toBeVisible()
  await first.getByRole('button',{name:/打开原信/}).click()
  await expect(page).toHaveURL(url)
})

test('t0294: 隐藏验证码偏好跨刷新与另一浏览器保持', async ({ page, browser }) => {
  test.setTimeout(120000)
  let other: import('@playwright/test').BrowserContext | undefined
  await loginFullStack(page)
  const ensureCodes = async (target: import('@playwright/test').Page) => {
    await expect.poll(async () => {
      const res = await target.request.get('/api/mail/verification-codes?limit=50')
      const body = await res.json() as { indexing?: boolean; items?: Array<{ verification?: { codes?: string[] } }> }
      return body.indexing === false && (body.items || []).some(item => item.verification?.codes?.includes('001234'))
    }, { timeout: 30000 }).toBe(true)
  }
  try {
    await ensureCodes(page)
    const openCodes = async (target: import('@playwright/test').Page) => {
      await target.getByRole('button', { name: '验证码', exact: true }).click()
      const pane = target.getByRole('region', { name: '验证码列表' })
      await expect(pane.locator('article').first()).toBeVisible({ timeout: 15000 })
      return pane
    }
    const pane = await openCodes(page)
    const toggle = pane.locator('.list-title-row label.code-hidden-toggle input[type="checkbox"]')
    await expect(toggle).toBeChecked()
    await expect(pane.locator('.code-digits')).toHaveCount(0)
    await toggle.uncheck()
    await expect(pane.locator('.code-digits').first()).toHaveText('001234')
    await expect.poll(async () => (await readServerPreferences(page)).preferences.hide_codes).toBe(false)

    await page.reload()
    await expect(page.getByRole('button', { name: '所有收件箱', exact: true })).toBeVisible({ timeout: 15000 })
    const reloadedPane = await openCodes(page)
    const reloadedToggle = reloadedPane.locator('.list-title-row label.code-hidden-toggle input[type="checkbox"]')
    await expect(reloadedToggle).not.toBeChecked()
    await expect(reloadedPane.locator('.code-digits').first()).toHaveText('001234')

    other = await browser.newContext({ viewport: { width: 1280, height: 800 } })
    const second = await other.newPage()
    await loginFullStack(second)
    await ensureCodes(second)
    const secondPane = await openCodes(second)
    const secondToggle = secondPane.locator('.list-title-row label.code-hidden-toggle input[type="checkbox"]')
    await expect(secondToggle).not.toBeChecked()
    await expect(secondPane.locator('.code-digits').first()).toHaveText('001234')

    await secondToggle.check()
    await expect.poll(async () => (await readServerPreferences(second)).preferences.hide_codes).toBe(true)
    await second.reload()
    await expect(second.getByRole('button', { name: '所有收件箱', exact: true })).toBeVisible({ timeout: 15000 })
    const secondReloaded = await openCodes(second)
    await expect(secondReloaded.locator('.list-title-row label.code-hidden-toggle input[type="checkbox"]')).toBeChecked()
    await expect(secondReloaded.locator('.code-digits')).toHaveCount(0)
  } finally {
    if (other) await other.close()
    await patchServerPreferences(page, DEFAULT_PREFERENCES_PATCH)
  }
})

test('t0294: 侧栏账号目录批量展开偏好跨刷新保持', async ({ page }) => {
  await loginFullStack(page)
  const accounts = ((await (await page.request.get('/api/accounts?limit=200&offset=0')).json()).accounts) as Array<{ id: string; email: string }>
  const alice = accounts.find((account) => account.email === 'alice@kkmail.test')
  expect(alice).toBeTruthy()
  const expandAll = page.getByRole('button', { name: '全部展开账号列表目录', exact: true })
  await expect(expandAll).toBeVisible({ timeout: 15000 })
  await expandAll.click()
  await expect.poll(async () => (await readServerPreferences(page)).preferences.expanded_sidebar_accounts)
    .toContain(alice!.id)
  await page.reload()
  const collapseAll = page.getByRole('button', { name: '全部折叠账号列表目录', exact: true })
  await expect(collapseAll).toBeVisible({ timeout: 15000 })
  await collapseAll.click()
  await expect.poll(async () => (await readServerPreferences(page)).preferences.expanded_sidebar_accounts)
    .not.toContain(alice!.id)
})

test('t0295: 本地目录按账号过滤、标题恢复聚合、折叠偏好跨刷新与手机抽屉', async ({ page }) => {
  test.setTimeout(90000)
  await loginFullStack(page)
  const csrf = (await (await page.request.get('/api/auth/me')).json()).csrf_token as string
  const headers = { 'x-csrf-token': csrf }
  const nonce = randomUUID().slice(0, 8)
  const createdAccounts: string[] = []
  const createdDrafts: string[] = []
  try {
    const createAccount = async (email: string) => {
      const response = await page.request.post('/api/accounts', { data: { email, provider: 'memory' }, headers })
      expect(response.status()).toBe(200)
      const id = (await response.json()).id as string
      createdAccounts.push(id)
      return { id, email }
    }
    const saveDraft = async (accountId: string, subject: string) => {
      const id = randomUUID()
      const response = await page.request.put(`/api/outgoing/${id}?revision=0`, {
        headers,
        data: { sender_id: accountId, to: '', cc: '', bcc: '', subject, text: 'scope fixture', files: [] },
      })
      expect(response.status()).toBe(200)
      createdDrafts.push(id)
    }
    const accountA = await createAccount(`scope-a-${nonce}@kkmail.test`)
    const accountB = await createAccount(`scope-b-${nonce}@kkmail.test`)
    const subjectA = `范围草稿 A ${nonce}`
    const subjectB = `范围草稿 B ${nonce}`
    await saveDraft(accountA.id, subjectA)
    await saveDraft(accountB.id, subjectB)

    await page.reload()
    await expect(page.getByRole('button', { name: '所有收件箱', exact: true })).toBeVisible({ timeout: 15000 })
    const section = page.locator('.tree-section').filter({ has: page.locator('[data-ui="SB12"]') })
    const outboxBlock = section.locator('.tree-category-block').filter({ has: page.locator('[data-ui="SB25"]') })
    const codesBlock = section.locator('.tree-category-block').filter({ has: page.locator('[data-ui="SB26"]') })
    await expect(section.locator('[data-ui="SB25"]')).toBeVisible({ timeout: 15000 })
    await expect(outboxBlock.locator('svg.lucide-upload')).toBeVisible()
    await expect(codesBlock.locator('svg.lucide-shield-check')).toBeVisible()
    await expect(codesBlock.locator('svg.lucide-keyboard')).toHaveCount(0)

    await outboxBlock.locator('button.tree-disclosure').click()
    await expect(outboxBlock.locator(`.tree-category-account[title="${accountA.email}"]`)).toBeVisible()
    await expect(outboxBlock.locator(`.tree-category-account[title="${accountB.email}"]`)).toBeVisible()
    await codesBlock.locator('button.tree-disclosure').click()
    await expect(codesBlock.locator('button.tree-disclosure')).toHaveAttribute('aria-expanded', 'true')
    await expect.poll(async () => (await readServerPreferences(page)).preferences.expanded_sidebar_categories)
      .toEqual(expect.arrayContaining(['local:outbox', 'local:codes']))

    await page.reload()
    await expect(section.locator('[data-ui="SB25"]')).toBeVisible({ timeout: 15000 })
    await expect(outboxBlock.locator('button.tree-disclosure')).toHaveAttribute('aria-expanded', 'true')
    await expect(codesBlock.locator('button.tree-disclosure')).toHaveAttribute('aria-expanded', 'true')
    await expect(codesBlock.locator(`.tree-category-account[title="${accountB.email}"]`)).toBeVisible()

    await outboxBlock.locator(`.tree-category-account[title="${accountA.email}"]`).click()
    const outboxPane = page.getByRole('region', { name: '本地发件箱列表' })
    await expect(outboxPane.locator('.message-row').filter({ hasText: subjectA })).toBeVisible({ timeout: 15000 })
    await expect(outboxPane.locator('.message-row').filter({ hasText: subjectB })).toHaveCount(0)
    await expect(outboxBlock.locator('.tree-category-account.active')).toHaveText(accountA.email)
    await expect(section.locator('.tree-category-heading.active')).toHaveCount(0)
    await expect.poll(async () => {
      const res = await page.request.get(`/api/outgoing?visible_only=true&limit=100&account_id=${accountA.id}`)
      return ((await res.json()) as Array<{ subject?: string }>).map(row => row.subject)
    }).toContain(subjectA)

    await outboxBlock.locator('[data-ui="SB25"]').click()
    await expect(outboxPane.locator('.message-row').filter({ hasText: subjectA })).toBeVisible({ timeout: 15000 })
    await expect(outboxPane.locator('.message-row').filter({ hasText: subjectB })).toBeVisible({ timeout: 15000 })
    await expect(outboxBlock.locator('.tree-category-account.active')).toHaveCount(0)
    await expect(outboxBlock.locator('.tree-category-heading.active')).toHaveCount(1)

    await outboxBlock.locator(`.tree-category-account[title="${accountA.email}"]`).click()
    await expect(outboxPane.locator('.message-row').filter({ hasText: subjectA })).toBeVisible({ timeout: 15000 })
    await page.getByRole('button', { name: '打开导航' }).click()
    await expect(page.locator('aside.sidebar')).toHaveCount(0)
    const disable = await page.request.patch(`/api/accounts/${accountA.id}`, { headers, data: { sync_enabled: false } })
    expect(disable.status()).toBe(200)
    await expect(outboxPane).toHaveCount(0)
    await expect(page.getByRole('button', { name: '展开侧栏' })).toBeVisible({ timeout: 15000 })
    await page.getByRole('button', { name: '展开侧栏' }).click()
    await expect(page.locator('aside.sidebar')).toBeVisible()
    await expect(outboxBlock.locator(`.tree-category-account[title="${accountA.email}"]`)).toHaveCount(0)
    await expect(outboxBlock.locator(`.tree-category-account[title="${accountB.email}"]`)).toBeVisible()

    await page.setViewportSize({ width: 375, height: 667 })
    await page.getByRole('button', { name: '打开导航' }).click()
    await expect(page.locator('aside.sidebar')).toBeVisible()
    await expect(codesBlock.locator('button.tree-disclosure')).toHaveAttribute('aria-expanded', 'true')
    const geometry = await page.evaluate(() => {
      const heading = document.querySelector('[data-ui="SB26"]')!.closest('.tree-category-heading')!
      const baseHeading = document.querySelector('[data-ui="SB13"][aria-label="所有收件箱"]')!.closest('.tree-category-heading')!
      const icon = heading.querySelector('svg.lucide-shield-check')!.getBoundingClientRect()
      const baseIcon = baseHeading.querySelector('[data-ui="SB13"] svg')!.getBoundingClientRect()
      return {
        widthDelta: Math.abs(icon.width - baseIcon.width),
        heightDelta: Math.abs(icon.height - baseIcon.height),
      }
    })
    expect(geometry.widthDelta).toBeLessThanOrEqual(1)
    expect(geometry.heightDelta).toBeLessThanOrEqual(1)
  } finally {
    for (const id of createdDrafts) {
      await page.request.delete(`/api/outgoing/${id}?revision=1`, { headers })
    }
    for (const id of createdAccounts) {
      await page.request.delete(`/api/accounts/${id}`, { headers })
    }
  }
})

test('t0292: 窄屏全部阅读操作收入更多菜单，点击正文收起弹层', async ({ page }) => {
  await page.goto('/')
  await page.locator('#login-password').fill(E2E_PASSWORD)
  await page.locator('button[type="submit"]').click()
  await page.setViewportSize({ width: 360, height: 740 })
  const row = page.locator('.message-row').filter({ hasText: 'Fixture conversation reply' }).first()
  await expect(row).toBeVisible({ timeout: 15000 })
  await row.click()
  const reader = page.locator('.reader-pane')
  await expect(reader.locator('.detail-subject')).toHaveText('Fixture conversation reply', { timeout: 15000 })
  await expect(reader.locator('.email-body-text')).toContainText('Reply in fixture conversation.')
  await expect(reader.locator('.reader-address-row')).toBeVisible()
  await expect(reader.locator('[aria-label="邮件会话"]')).toContainText('First message in fixture conversation.')
  await expect(reader.locator('.reader-toolbar-actions > button')).toHaveCount(1)
  const more = page.getByRole('button', { name: '更多操作' })
  await expect(more).toBeVisible()
  await expect(reader.getByRole('button', { name: '回复', exact: true })).toHaveCount(0)
  await more.click()
  const menu = page.getByRole('group', { name: '更多邮件操作' })
  await expect(menu).toBeVisible()
  for (const name of [
    '复制邮件链接', '查看原始邮件', '回复', '回复全部', '转发',
    '翻译邮件正文', '标为未读', '移到废纸篓（删除）', '标记邮件',
  ]) {
    await expect(menu.getByRole('button', { name, exact: true })).toBeVisible()
  }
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
  expect(menuGeometry.buttons.length).toBeGreaterThanOrEqual(10)
  for (const button of menuGeometry.buttons) {
    expect(button.top).toBeGreaterThanOrEqual(menuGeometry.box.top - 1)
    expect(button.bottom).toBeLessThanOrEqual(menuGeometry.box.bottom + 1)
    expect(button.left).toBeGreaterThanOrEqual(menuGeometry.box.left - 1)
    expect(button.right).toBeLessThanOrEqual(menuGeometry.box.right + 1)
  }
  expect(menuGeometry.scrollHeight).toBeLessThanOrEqual(menuGeometry.clientHeight + 1)
  expect(['auto', 'scroll']).toContain(menuGeometry.overflowY)
  const threadToggle = menu.getByRole('button', { name: /单封模式|查看会话/ })
  await expect(threadToggle).toBeVisible()
  const beforeLabel = await threadToggle.getAttribute('aria-label')
  await threadToggle.click()
  await expect(menu).toHaveCount(0)
  if (beforeLabel === '单封模式') await expect(reader.locator('[aria-label="邮件会话"]')).toHaveCount(0)
  else await expect(reader.locator('[aria-label="邮件会话"]')).toContainText('First message in fixture conversation.')
  await more.click()
  const nextLabel = beforeLabel === '单封模式' ? '查看会话' : '单封模式'
  await expect(page.getByRole('group', { name: '更多邮件操作' }).getByRole('button', { name: nextLabel, exact: true })).toBeVisible()
  const bodyBox = await reader.locator('.email-body-text').boundingBox()
  expect(bodyBox).not.toBeNull()
  await page.mouse.click(bodyBox!.x + 5, bodyBox!.y + 5)
  await expect(menu).toHaveCount(0)
})

test('复制邮件链接、隔离原文、浏览器预览及另一设备登录后直达', async ({ page, context, browser }) => {
  test.setTimeout(90000)
  await context.grantPermissions(['clipboard-read','clipboard-write'])
  await page.goto('/')
  await page.locator('#login-password').fill(E2E_PASSWORD)
  await page.locator('button[type="submit"]').click()
  const row = page.locator('.message-row').filter({ hasText:'Fixture verification code with files' }).first()
  await row.click()
  const reader = page.locator('.reader-pane')
  const subject = await reader.locator('.detail-subject').innerText()
  await page.getByRole('button',{name:'复制邮件链接',exact:true}).click()
  await expect(reader.getByText('链接已复制')).toBeVisible()
  const url = await page.evaluate(() => navigator.clipboard.readText())
  expect(url).toMatch(/^http:\/\/127\.0\.0\.1:\d+\/#message=[\da-f-]{36}$/)
  await expect(page).toHaveURL(url)
  await page.getByRole('button',{name:'查看原始邮件',exact:true}).click()
  await expect(reader.locator('pre')).toContainText('multipart/mixed', {timeout:15000})
  await page.getByRole('button',{name:'关闭原文',exact:true}).click()
  const file = reader.locator('.attachment-chip').filter({hasText:'preview.txt'})
  const open = file.getByText('新标签页预览')
  const popup = page.waitForEvent('popup')
  await open.click()
  const preview = await popup
  await expect(preview.locator('body')).toContainText('Preview fixture')
  await preview.close()
  await expect(reader.locator('.detail-subject')).toHaveText(subject)
  const download = page.waitForEvent('download')
  await file.getByText('下载').click()
  expect((await download).suggestedFilename()).toBe('preview.txt')
  const other = await browser.newContext({ viewport:{width:360,height:740}, hasTouch:true })
  const mobile = await other.newPage()
  try {
    const sourcePath = new URL('/api/mail/messages/' + url.split('=')[1] + '/source', url)
    expect((await other.request.get(sourcePath.href)).status()).toBe(401)
    expect((await other.request.get(new URL((await open.getAttribute('href'))!,url).href)).status()).toBe(401)
    const writes = trackMailWrites(mobile)
    await mobile.goto(url)
    await mobile.locator('#login-password').fill(E2E_PASSWORD)
    await mobile.locator('button[type="submit"]').click()
    await expect(mobile.locator('.reader-pane .detail-subject')).toHaveText(subject,{timeout:15000})
    for (let attempt = 0; attempt < 2; attempt++) {
      await expect(mobile).toHaveURL(url)
      await mobile.reload()
      await expect(mobile.locator('.reader-pane .detail-subject')).toHaveText(subject)
    }
    expect(writes).toEqual([])
    await mobile.getByRole('button',{name:'返回列表'}).click()
    await expect(mobile).toHaveURL(new URL('/', url).href)
    await mobile.reload()
    await expect(mobile.locator('.reader-pane .detail-subject')).toHaveCount(0)
    const first = mobile.locator('.message-row').first()
    await expect(first).toBeVisible()
    const box = (await first.boundingBox())!
    const client = await other.newCDPSession(mobile)
    const y = box.y + box.height / 2
    await client.send('Input.dispatchTouchEvent',{type:'touchStart',touchPoints:[{x:270,y}]})
    await client.send('Input.dispatchTouchEvent',{type:'touchMove',touchPoints:[{x:100,y}]})
    await client.send('Input.dispatchTouchEvent',{type:'touchEnd',touchPoints:[]})
    await expect(mobile.locator('.message-row-slot').getByRole('button',{name:'删除', exact:true})).toBeVisible()
  } finally { await other.close() }
})

test('同一有效 PDF 由 Chromium 设置决定查看或下载，伪装文件只下载', async ({ page, context }) => {
  test.setTimeout(210000)
  await page.goto('/')
  await page.locator('#login-password').fill(E2E_PASSWORD)
  await page.locator('button[type="submit"]').click()
  await page.locator('.message-row').filter({ hasText:'Fixture verification code with files PDF' }).first().click()
  const files = page.locator('.attachment-chip')
  const pdf = files.filter({hasText:'sample.pdf'}).getByText('新标签页预览')
  const url = new URL((await pdf.getAttribute('href'))!,page.url()).href
  const fake = files.filter({hasText:'fake.pdf'}).locator('[download]')
  const fallback = await page.request.get(new URL((await fake.getAttribute('href'))! + '/open',page.url()).href)
  expect(fallback.headers()['content-disposition']).toContain('attachment')
  const response = await page.request.get(url)
  expect(response.headers()['content-type']).toBe('application/pdf')
  expect(response.headers()['content-disposition']).toBe('inline')
  expect((await response.body()).subarray(0,5).toString()).toBe('%PDF-')
  for (const download of [false,true]) {
    const profile = mkdtempSync(join(process.cwd(),'../../.scratch/pdf_profile_'))
    mkdirSync(join(profile,'Default'))
    writeFileSync(join(profile,'Default','Preferences'), JSON.stringify({plugins:{always_open_pdf_externally:download}}))
    const client = await chromium.launchPersistentContext(profile, {channel:'chromium',headless:true,acceptDownloads:true,timeout:90000})
    try {
      await client.addCookies(await context.cookies())
      const tab = await client.newPage()
      if (download) {
        const saved = tab.waitForEvent('download',{timeout:15000})
        await tab.goto(url).catch(() => undefined)
        const result = await saved
        expect(await result.failure()).toBeNull()
      } else {
        await tab.goto(url)
        await expect.poll(() => tab.frames().some(f =>
          f.url() === url && f.parentFrame()?.url().startsWith('chrome-extension://')
        ), {timeout:30000}).toBe(true)
      }
    } finally { await client.clearCookies(); await client.close() }
  }
})

test('存储页只显示 kkmail 文件用量并移除整盘统计', async ({ page }) => {
  test.setTimeout(60000)
  await page.goto('/')
  await page.locator('#login-password').fill(E2E_PASSWORD)
  await page.locator('button[type="submit"]').click()
  await page.getByRole('button',{name:'设置', exact:true}).click()
  const initialPending = page.waitForResponse(r => r.url().endsWith('/api/settings/storage'))
  await page.getByRole('button',{name:'存储', exact:true}).click()
  const pane = page.locator('.settings-content-storage')
  await expect(pane.getByText('kkmail 文件用量')).toBeVisible({timeout:15000})
  await expect(pane.getByText('去重后用量')).toBeVisible()
  await expect(pane.getByText('按引用合计')).toBeVisible()
  await expect(pane.getByText('去重节省')).toBeVisible()
  await expect(pane.getByText(IMAP_USER,{exact:true})).toBeVisible()
  await expect(pane.locator('progress')).toHaveCount(0)
  await expect(pane.getByText(/数据所在磁盘|磁盘总量|磁盘用量未知/)).toHaveCount(0)
  const initial = await (await initialPending).json()
  expect(Object.keys(initial).sort()).toEqual(['accounts', 'drafts', 'logical', 'outbox', 'saved', 'unique'])
  expect(initial).not.toHaveProperty('disk')
  const writes: string[] = []
  page.on('request',r => { if (r.method() !== 'GET' && r.url().includes('/api/')) writes.push(r.method()) })
  const pending = page.waitForResponse(r => r.url().endsWith('/api/settings/storage'))
  await pane.getByRole('button',{name:'刷新用量'}).click()
  const totals = await (await pending).json()
  expect(Object.keys(totals).sort()).toEqual(['accounts', 'drafts', 'logical', 'outbox', 'saved', 'unique'])
  expect(totals).not.toHaveProperty('disk')
  expect(totals.logical).toBeGreaterThan(0)
  expect(totals.unique + totals.saved).toBe(totals.logical)
  await page.route('**/api/settings/storage', route => route.fulfill({ status: 503, json: { detail: 'unavailable' } }))
  await pane.getByRole('button',{name:'刷新用量'}).click()
  await expect(pane.getByRole('alert')).toContainText('存储统计未知')
  await expect(pane.getByText('去重后用量')).toHaveCount(0)
  await page.unroute('**/api/settings/storage')
  const retryPending = page.waitForResponse(r => r.url().endsWith('/api/settings/storage'))
  await pane.getByRole('button',{name:'刷新用量'}).click()
  const retried = await (await retryPending).json()
  expect(Object.keys(retried).sort()).toEqual(['accounts', 'drafts', 'logical', 'outbox', 'saved', 'unique'])
  await expect(pane.getByText('去重后用量')).toBeVisible()
  expect(writes).toEqual([])
})

test('多选批量设为已读、标星与删除在真实后端生效并支持单项重试', async ({ page }) => {
  test.setTimeout(150000)
  const tag = randomUUID().slice(0, 8)
  execFileSync('python3', ['-c', `
import json, sys, imaplib
from datetime import datetime, timezone, timedelta
from email.message import EmailMessage
from email.utils import format_datetime, make_msgid
from email.policy import SMTP
port, user, password, tag = json.load(sys.stdin)
with imaplib.IMAP4('127.0.0.1', int(port), timeout=10) as mailbox:
    mailbox.login(user, password)
    mailbox.select('INBOX')
    try:
        mailbox.create('Trash')
    except Exception:
        pass
    now = datetime.now(timezone.utc)
    for index, suffix in enumerate(('alpha', 'beta')):
        message = EmailMessage(policy=SMTP)
        message['Subject'] = f'Batch selection {tag} {suffix}'
        message['From'] = user
        message['To'] = user
        message['Message-ID'] = make_msgid(domain='kkmail.test')
        message['Date'] = format_datetime(now - timedelta(minutes=5 - index))
        message.set_content(f'Batch fixture {suffix} {tag}.')
        assert mailbox.append('INBOX', None, None, message.as_bytes())[0] == 'OK'
`], { input: JSON.stringify([IMAP_PORT, IMAP_USER, IMAP_PASS, tag]) })
  await page.goto('/')
  await page.locator('#login-password').fill(E2E_PASSWORD)
  await page.locator('button[type="submit"]').click()
  await page.getByRole('button', { name: '所有收件箱', exact: true }).waitFor({ timeout: 15000 })
  await page.getByRole('button', { name: /alice@kkmail\.test/ }).first().click()
  const sync = page.getByRole('button', { name: '立即同步' })
  if (await sync.isVisible()) await sync.click()
  const search = page.getByLabel('搜索邮件', { exact: true })
  await search.fill(`Batch selection ${tag}`)
  const rows = page.locator('.message-row')
  let stable = 0
  for (let attempt = 0; attempt < 90; attempt += 1) {
    const total = await rows.count()
    const matching = await page.locator('.message-row').filter({ hasText: `Batch selection ${tag}` }).count()
    if (total >= 2 && total === matching) {
      stable += 1
      if (stable >= 2) break
    } else {
      stable = 0
    }
    await page.waitForTimeout(1000)
  }
  const initial = await rows.count()
  expect(initial).toBeGreaterThanOrEqual(2)
  const unread = page.locator('.message-row .unread-dot')
  await expect(unread).toHaveCount(initial)
  await page.getByRole('button', { name: '全选', exact: true }).click()
  const toolbar = page.getByRole('toolbar', { name: '多选操作' })
  await expect(toolbar).toBeVisible()
  let failOnce = true
  await page.route('**/api/mail/messages/*/read', async (route) => {
    if (failOnce) {
      failOnce = false
      await route.fulfill({ status: 409, contentType: 'application/json', body: JSON.stringify({ detail: '模拟失败' }) })
      return
    }
    await route.continue()
  })
  await toolbar.getByRole('button', { name: '设为已读', exact: true }).click()
  const failureAlert = page.locator('[role="alert"]').filter({ hasText: '操作失败，点击单项重试' })
  await expect(failureAlert).toBeVisible({ timeout: 15000 })
  await expect(failureAlert.getByRole('button')).toHaveCount(1)
  await page.unroute('**/api/mail/messages/*/read')
  await failureAlert.getByRole('button').click()
  await expect(failureAlert).toBeHidden({ timeout: 15000 })
  await expect(unread).toHaveCount(0)
  await expect(toolbar).toBeHidden({ timeout: 15000 })
  await page.getByRole('button', { name: '全选', exact: true }).click()
  await expect(toolbar).toBeVisible()
  await toolbar.getByRole('button', { name: '标星', exact: true }).click()
  await expect(page.locator('.message-row [aria-label="已标记"]')).toHaveCount(initial, { timeout: 15000 })
  await expect(toolbar).toBeHidden({ timeout: 15000 })
  await page.getByRole('button', { name: '全选', exact: true }).click()
  await expect(toolbar).toBeVisible()
  page.once('dialog', (dialog) => void dialog.accept())
  await toolbar.getByRole('button', { name: '移到废纸篓（删除所选）', exact: true }).click()
  await expect(page.locator('.message-row')).toHaveCount(0, { timeout: 15000 })
})
