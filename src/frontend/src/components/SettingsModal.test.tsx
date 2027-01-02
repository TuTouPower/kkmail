// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act } from 'react'
import SettingsPage from './SettingsModal'
import Sidebar from './Sidebar'
import { __resetCsrfForTests, UNAUTHORIZED_EVENT } from '../api/client'
import { queryClient, queryKeys } from '../api/queries'
import { useMailStore } from '../store/mailStore'
import { changeSelect, cleanup, click, render, selectOptions, typeInto, waitFor } from '../test/render'

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

const defaultAccountHealth: {
  credential_state: string
  connectivity_state: string
  sync_activity: string
  last_connectivity_error: string | null
} = { credential_state: 'valid', connectivity_state: 'connected', sync_activity: 'idle', last_connectivity_error: null }

const puts: Array<{ url: string; body: unknown }> = []
let settingsResponse: Record<string, string>

beforeEach(() => {
  settingsResponse = {
    app_timezone: 'Asia/Shanghai',
    mail_fetch_timeout_seconds: '120',
  }
  HTMLDialogElement.prototype.showModal = function () { this.setAttribute('open', '') }
  HTMLDialogElement.prototype.close = function () { this.removeAttribute('open') }
  puts.length = 0
  vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit = {}) => {
    const u = String(url)
    if (u === '/api/auth/me') return json({ csrf_token: 'tok' })
    if (u.startsWith('/api/accounts')) return json({ accounts: [], total: 0, limit: 200, offset: 0, has_more: false })
    if (u === '/api/groups') return json({ groups: [] })
    if (u === '/api/settings') {
      if (init.method === 'PUT') {
        const parsed = JSON.parse(String(init.body))
        puts.push({ url: u, body: parsed })
        settingsResponse = { ...settingsResponse, ...parsed.settings }
        return json({ ok: true, settings: parsed.settings, translation_api_key_configured: false })
      }
      return json({ settings: settingsResponse })
    }
    return json({ detail: 'unexpected' }, 404)
  }))
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  __resetCsrfForTests()
  queryClient.clear()
})

describe('<SettingsModal />', () => {
  it('keeps a mobile navigation control available while settings replaces the list', async () => {
    const originalWidth = window.innerWidth
    Object.defineProperty(window, 'innerWidth', { configurable: true, value: 375 })
    try {
      const { container } = await render(<SettingsPage />)
      const toggle = container.querySelector('[data-testid="sidebar-toggle"]') as HTMLButtonElement
      expect(toggle.getAttribute('aria-label')).toBe('打开导航')
      expect(toggle.getAttribute('aria-expanded')).toBe('false')

      await click(toggle)
      expect(useMailStore.getState().mobileSidebarOpen).toBe(true)
      expect(toggle.getAttribute('aria-label')).toBe('关闭导航')
      expect(toggle.getAttribute('aria-expanded')).toBe('true')

      await click(toggle)
      expect(useMailStore.getState().mobileSidebarOpen).toBe(false)
      expect(toggle.getAttribute('aria-expanded')).toBe('false')
    } finally {
      Object.defineProperty(window, 'innerWidth', { configurable: true, value: originalWidth })
    }
  })

  it('switches between tabs and loads general settings', async () => {
    const { container } = await render(<SettingsPage />)
    expect(container.querySelector('.settings-page')).not.toBeNull()

    // Switch to General tab
    const genBtn = [...container.querySelectorAll('button')].find((b) => b.textContent?.includes('通用')) || null
    await click(genBtn)
    await waitFor(() => {
      const el = container.querySelector('#settings-timezone') as HTMLInputElement
      expect(el?.value).toBe('Asia/Shanghai')
    })
    const tzInput = container.querySelector('#settings-timezone') as HTMLInputElement
    const timeoutInput = container.querySelector('#settings-timeout') as HTMLInputElement
    expect(timeoutInput.value).toBe('120')

    // Click save without modifications -> '没有改动'
    const saveBtn = [...container.querySelectorAll('button')].find((b) => b.textContent === '保存') || null
    await click(saveBtn)
    await waitFor(() => expect(container.textContent).toContain('没有改动'))
    expect(puts.length).toBe(0)

    // Modify timezone and timeout, then save
    await typeInto(tzInput, 'UTC')
    await typeInto(timeoutInput, '90')
    await click(saveBtn)

    await waitFor(() => {
      expect(puts).toEqual([
        {
          url: '/api/settings',
          body: {
            settings: {
              app_timezone: 'UTC',
              mail_fetch_timeout_seconds: '90',
            },
          },
        },
      ])
    })
    await waitFor(() => expect(container.textContent).toContain('设置已保存'))
  })

  it('configures mail body dark mode preference between smart dark and original paper (AC-006)', async () => {
    useMailStore.setState({ theme: 'dark', mailBodyDarkMode: 'smart' })
    const { container } = await render(<SettingsPage />)
    const genBtn = [...container.querySelectorAll('button')].find((b) => b.textContent?.includes('通用')) || null
    await click(genBtn)

    await waitFor(() => {
      expect(container.textContent).toContain('邮件正文深色渲染')
    })
    const smartBtn = [...container.querySelectorAll('button')].find((b) => b.textContent === '智能深色') as HTMLButtonElement
    const originalBtn = [...container.querySelectorAll('button')].find((b) => b.textContent === '保留原色纸张') as HTMLButtonElement
    expect(smartBtn).not.toBeNull()
    expect(originalBtn).not.toBeNull()
    expect(smartBtn.getAttribute('aria-pressed')).toBe('true')
    expect(originalBtn.getAttribute('aria-pressed')).toBe('false')

    await click(originalBtn)
    expect(useMailStore.getState().mailBodyDarkMode).toBe('original')
    expect(originalBtn.getAttribute('aria-pressed')).toBe('true')
    expect(smartBtn.getAttribute('aria-pressed')).toBe('false')

    await click(smartBtn)
    expect(useMailStore.getState().mailBodyDarkMode).toBe('smart')
  })

  it('saves a timezone when the fetch timeout is unset', async () => {
    settingsResponse = { app_timezone: 'Asia/Shanghai' }
    const { container } = await render(<SettingsPage />)
    await click([...container.querySelectorAll('button')].find((button) => button.textContent?.includes('通用')) || null)

    const timezoneInput = container.querySelector('#settings-timezone') as HTMLInputElement
    await waitFor(() => expect(timezoneInput.value).toBe('Asia/Shanghai'))
    await typeInto(timezoneInput, 'UTC')
    await click([...container.querySelectorAll('button')].find((button) => button.textContent === '保存') || null)

    await waitFor(() => expect(puts).toEqual([
      { url: '/api/settings', body: { settings: { app_timezone: 'UTC' } } },
    ]))
  })

  it('saves a timeout without revalidating an unchanged timezone', async () => {
    settingsResponse = {
      app_timezone: 'Invalid/Zone',
      mail_fetch_timeout_seconds: '120',
    }
    const { container } = await render(<SettingsPage />)
    await click([...container.querySelectorAll('button')].find((button) => button.textContent?.includes('通用')) || null)

    const timeoutInput = container.querySelector('#settings-timeout') as HTMLInputElement
    await waitFor(() => expect(timeoutInput.value).toBe('120'))
    await typeInto(timeoutInput, '90')
    await click([...container.querySelectorAll('button')].find((button) => button.textContent === '保存') || null)

    await waitFor(() => expect(puts).toEqual([
      { url: '/api/settings', body: { settings: { mail_fetch_timeout_seconds: '90' } } },
    ]))
  })

  it('tests browser translation from the settings button', async () => {
    vi.stubGlobal('Translator', {
      availability: vi.fn(async () => 'available'),
      create: vi.fn(async () => ({
        translate: vi.fn(async (text: string) => `译:${text}`),
        destroy: vi.fn(),
      })),
    })
    const { container } = await render(<SettingsPage />)
    await click([...container.querySelectorAll('button')].find((button) => button.textContent?.includes('通用')) || null)

    const testBtn = container.querySelector('[data-ui=ST18]') as HTMLButtonElement
    await waitFor(() => expect(testBtn).not.toBeNull())
    await click(testBtn)
    await waitFor(() => expect(container.textContent).toContain('浏览器翻译可用'))
    expect(container.textContent).toContain('译:Hello, this is a translation test.')
  })

  it('saves translation service settings through the settings API', async () => {
    settingsResponse = { translation_enabled: '0', translation_endpoint: '' }
    const { container } = await render(<SettingsPage />)
    await click([...container.querySelectorAll('button')].find((button) => button.textContent?.includes('通用')) || null)

    const card = container.querySelector('[data-ui=ST17]') as HTMLElement
    await waitFor(() => expect(card).not.toBeNull())
    const endpointInput = card.querySelector('input[type=url]') as HTMLInputElement
    await typeInto(endpointInput, 'https://runtime.example/v1/chat/completions')
    const saveBtn = [...card.querySelectorAll('button')].find((button) => button.textContent === '保存') || null
    await click(saveBtn)

    await waitFor(() => expect(puts).toEqual([
      { url: '/api/settings', body: { settings: { translation_endpoint: 'https://runtime.example/v1/chat/completions' } } },
    ]))
  })

  it('shows the default translation engine and saves only the changed engine preference (t117 AC-002)', async () => {
    settingsResponse = { translation_enabled: '0', translation_endpoint: '' }
    const { container } = await render(<SettingsPage />)
    await click([...container.querySelectorAll('button')].find((button) => button.textContent?.includes('通用')) || null)

    const card = container.querySelector('[data-ui=ST17]') as HTMLElement
    await waitFor(() => expect(card).not.toBeNull())
    const engineSelect = card.querySelector('[role=combobox][aria-label="翻译引擎"]') as HTMLElement
    expect(engineSelect.textContent).toContain('自动')
    await changeSelect(engineSelect, 'server')
    await click([...card.querySelectorAll('button')].find((button) => button.textContent === '保存') || null)

    await waitFor(() => expect(puts).toEqual([
      { url: '/api/settings', body: { settings: { translation_engine: 'server' } } },
    ]))
  })

  it('shows a saved non-default engine and re-displays the saved value (t117 AC-002)', async () => {
    settingsResponse = { translation_engine: 'server', translation_enabled: '0', translation_endpoint: '' }
    const { container } = await render(<SettingsPage />)
    await click([...container.querySelectorAll('button')].find((button) => button.textContent?.includes('通用')) || null)

    const card = container.querySelector('[data-ui=ST17]') as HTMLElement
    await waitFor(() => expect(card).not.toBeNull())
    const engineSelect = card.querySelector('[role=combobox][aria-label="翻译引擎"]') as HTMLElement
    expect(engineSelect.textContent).toContain('仅服务端')

    await changeSelect(engineSelect, 'browser')
    await click([...card.querySelectorAll('button')].find((button) => button.textContent === '保存') || null)

    await waitFor(() => expect(puts).toEqual([
      { url: '/api/settings', body: { settings: { translation_engine: 'browser' } } },
    ]))
    await waitFor(() => expect(engineSelect.textContent).toContain('仅浏览器'))
  })

  it('offers the Google provider and hides OpenAI-only translation fields (t118 AC-002)', async () => {
    settingsResponse = { translation_provider: 'openai', translation_enabled: '0', translation_endpoint: '' }
    const { container } = await render(<SettingsPage />)
    await click([...container.querySelectorAll('button')].find((button) => button.textContent?.includes('通用')) || null)

    const card = container.querySelector('[data-ui=ST17]') as HTMLElement
    await waitFor(() => expect(card).not.toBeNull())
    const providerSelect = card.querySelector('[role=combobox][aria-label="翻译服务"]') as HTMLElement
    expect(providerSelect.textContent).toContain('OpenAI 兼容')

    await changeSelect(providerSelect, 'google')
    expect(card.textContent).toContain('Google 翻译无需端点、模型或 API 密钥')
    expect(card.querySelector('input[type="url"]')).toBeNull()
    expect(card.querySelector('input[type="password"]')).toBeNull()

    await click([...card.querySelectorAll('button')].find((button) => button.textContent === '保存') || null)
    await waitFor(() => expect(puts).toEqual([
      { url: '/api/settings', body: { settings: { translation_provider: 'google' } } },
    ]))
    await waitFor(() => expect(providerSelect.textContent).toContain('Google 翻译'))
  })

  it('keeps general and translation drafts isolated and only submits the saved section (t111 AC-004)', async () => {
    settingsResponse = {
      app_timezone: 'Asia/Shanghai',
      mail_fetch_timeout_seconds: '120',
      translation_enabled: '0',
      translation_endpoint: '',
    }
    const { container } = await render(<SettingsPage />)
    await click([...container.querySelectorAll('button')].find((button) => button.textContent?.includes('通用')) || null)
    const timezoneInput = container.querySelector('#settings-timezone') as HTMLInputElement
    await waitFor(() => expect(timezoneInput.value).toBe('Asia/Shanghai'))
    await typeInto(timezoneInput, 'UTC')

    const card = container.querySelector('[data-ui=ST17]') as HTMLElement
    const endpointInput = card.querySelector('input[type=url]') as HTMLInputElement
    await typeInto(endpointInput, 'https://runtime.example/v1/chat/completions')
    await click(card.querySelector('button[type=submit]'))

    await waitFor(() => expect(puts).toEqual([
      { url: '/api/settings', body: { settings: { translation_endpoint: 'https://runtime.example/v1/chat/completions' } } },
    ]))
    expect(timezoneInput.value).toBe('UTC')

    await act(async () => { await queryClient.invalidateQueries({ queryKey: queryKeys.settings }) })
    expect(timezoneInput.value).toBe('UTC')

    await typeInto(endpointInput, 'https://unsaved.example/v1/chat/completions')
    const generalSave = timezoneInput.closest('form')?.querySelector('button[type=submit]') || null
    await click(generalSave)
    await waitFor(() => expect(puts).toEqual([
      { url: '/api/settings', body: { settings: { translation_endpoint: 'https://runtime.example/v1/chat/completions' } } },
      { url: '/api/settings', body: { settings: { app_timezone: 'UTC' } } },
    ]))
    expect(endpointInput.value).toBe('https://unsaved.example/v1/chat/completions')
  })

  it('keeps the other section draft when one save fails (t111 AC-004)', async () => {
    settingsResponse = { app_timezone: 'Asia/Shanghai', mail_fetch_timeout_seconds: '120', translation_enabled: '0' }
    vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit = {}) => {
      const u = String(url)
      if (u === '/api/auth/me') return json({ csrf_token: 'tok' })
      if (u.startsWith('/api/accounts')) return json({ accounts: [], total: 0, limit: 200, offset: 0, has_more: false })
      if (u === '/api/groups') return json({ groups: [] })
      if (u === '/api/settings') {
        if (init.method === 'PUT') return json({ detail: '设置写入失败' }, 500)
        return json({ settings: settingsResponse })
      }
      return json({ detail: 'unexpected' }, 404)
    }))
    const { container } = await render(<SettingsPage />)
    await click([...container.querySelectorAll('button')].find((button) => button.textContent?.includes('通用')) || null)
    const timezoneInput = container.querySelector('#settings-timezone') as HTMLInputElement
    await waitFor(() => expect(timezoneInput.value).toBe('Asia/Shanghai'))
    await typeInto(timezoneInput, 'UTC')
    const card = container.querySelector('[data-ui=ST17]') as HTMLElement
    const endpointInput = card.querySelector('input[type=url]') as HTMLInputElement
    await typeInto(endpointInput, 'https://runtime.example/v1/chat/completions')
    await click(card.querySelector('button[type=submit]'))
    await waitFor(() => expect(container.textContent).toContain('设置写入失败'))
    expect(endpointInput.value).toBe('https://runtime.example/v1/chat/completions')
    expect(timezoneInput.value).toBe('UTC')
  })

  it('shows language-pack download progress from the first click and ignores late progress (t111 AC-005)', async () => {
    let emit: ((event: { loaded: number; total?: number }) => void) | null = null
    let release: (() => void) | null = null
    const created = new Promise<{ translate: (text: string) => Promise<string>; destroy: () => void }>((resolve) => {
      release = () => resolve({ translate: async (text: string) => `译:${text}`, destroy: vi.fn() })
    })
    vi.stubGlobal('Translator', {
      availability: vi.fn(async () => 'downloadable'),
      create: vi.fn(async (options?: { monitor?: (monitor: { addEventListener: (type: string, cb: (event: { loaded: number; total?: number }) => void) => void }) => void }) => {
        options?.monitor?.({ addEventListener: (type, cb) => { if (type === 'downloadprogress') emit = cb } })
        return created
      }),
    })
    const { container } = await render(<SettingsPage />)
    await click([...container.querySelectorAll('button')].find((button) => button.textContent?.includes('通用')) || null)
    const testBtn = container.querySelector('[data-ui=ST18]') as HTMLButtonElement
    await waitFor(() => expect(testBtn).not.toBeNull())
    await click(testBtn)
    expect(container.textContent).toContain('正在检查浏览器翻译')
    await act(async () => { emit?.({ loaded: 0.4, total: 1 }) })
    await waitFor(() => expect(container.textContent).toContain('正在下载语言包 40%'))
    await act(async () => { release?.() })
    await waitFor(() => expect(container.textContent).toContain('浏览器翻译可用'))
    await act(async () => { emit?.({ loaded: 0.9, total: 1 }) })
    expect(container.textContent).not.toContain('正在下载语言包 90%')
    expect(container.textContent).toContain('浏览器翻译可用')
  })

  it('consumes an App-delivered OAuth return when no active flow exists', async () => {
    const activeFlowCalls: string[] = []
    vi.stubGlobal('fetch', vi.fn(async (url: string) => {
      const u = String(url)
      if (u === '/api/auth/me') return json({ csrf_token: 'tok' })
      if (u === '/api/accounts/oauth/active') {
        activeFlowCalls.push(u)
        return json({ flow: null })
      }
      if (u.startsWith('/api/accounts')) return json({ accounts: [], total: 0, limit: 200, offset: 0, has_more: false })
      if (u === '/api/groups') return json({ groups: [] })
      if (u === '/api/settings') return json({ settings: {} })
      return json({ detail: 'unexpected' }, 404)
    }))
    window.location.hash = ''
    const consumed = vi.fn()

    await render(<SettingsPage oauthReturn onOAuthReturnConsumed={consumed} />)
    await waitFor(() => expect(consumed).toHaveBeenCalledOnce())

    expect(activeFlowCalls).toEqual(['/api/accounts/oauth/active'])
    expect(window.location.hash).toBe('')
  })

  // t116 replacement note: the previous test asserted the removed redundant
  // field subcaption ('单次网络请求的等待上限（未设置时默认 30 秒）', #14).
  // Default 30s is communicated solely via placeholder="30".
  it('t116: renders default 30s placeholder without redundant field subcaption when mail_fetch_timeout_seconds is unset', async () => {
    vi.stubGlobal('fetch', vi.fn(async (url: string) => {
      const u = String(url)
      if (u === '/api/auth/me') return json({ csrf_token: 'tok' })
      if (u.startsWith('/api/accounts')) return json({ accounts: [], total: 0, limit: 200, offset: 0, has_more: false })
      if (u === '/api/groups') return json({ groups: [] })
      if (u === '/api/settings') return json({ settings: {} })
      return json({ detail: 'unexpected' }, 404)
    }))

    const { container } = await render(<SettingsPage />)
    const genBtn = [...container.querySelectorAll('button')].find((b) => b.textContent?.includes('通用')) || null
    await click(genBtn)

    await waitFor(() => {
      const timeoutInput = container.querySelector('#settings-timeout') as HTMLInputElement
      expect(timeoutInput).not.toBeNull()
      expect(timeoutInput.placeholder).toBe('30')
      expect(timeoutInput.value).toBe('')
      expect(container.textContent).not.toContain('默认 30 秒')
    })
  })

  it('renders logout button and calls logout API on click', async () => {
    const assignMock = vi.fn()
    const target = Object.assign(new EventTarget(), { location: { assign: assignMock } })
    const unauthorized = vi.fn()
    target.addEventListener(UNAUTHORIZED_EVENT, unauthorized)
    vi.stubGlobal('window', target)

    let logoutCalled = false
    vi.stubGlobal('fetch', vi.fn(async (url: string) => {
      const u = String(url)
      if (u === '/api/auth/me') return json({ csrf_token: 'tok' })
      if (u.startsWith('/api/accounts')) return json({ accounts: [], total: 0, limit: 200, offset: 0, has_more: false })
      if (u === '/api/groups') return json({ groups: [] })
      if (u === '/api/settings') return json({ settings: {} })
      if (u === '/api/auth/logout') {
        logoutCalled = true
        return json({ ok: true })
      }
      return json({ detail: 'unexpected' }, 404)
    }))

    const { container } = await render(<SettingsPage />)
    const genBtn = [...container.querySelectorAll('button')].find((b) => b.textContent?.includes('通用')) || null
    await click(genBtn)

    const logoutBtn = container.querySelector('#logout-button') as HTMLButtonElement
    expect(logoutBtn).not.toBeNull()
    await click(logoutBtn)

    await waitFor(() => {
      expect(logoutCalled).toBe(true)
      expect(unauthorized).toHaveBeenCalledTimes(1)
      expect(assignMock).toHaveBeenCalledWith('/')
    })
  })

  it('displays error and does not redirect when logout fails with 500', async () => {
    const assignMock = vi.fn()
    vi.stubGlobal('window', Object.assign(new EventTarget(), { location: { assign: assignMock } }))

    vi.stubGlobal('fetch', vi.fn(async (url: string) => {
      const u = String(url)
      if (u === '/api/auth/me') return json({ csrf_token: 'tok' })
      if (u.startsWith('/api/accounts')) return json({ accounts: [], total: 0, limit: 200, offset: 0, has_more: false })
      if (u === '/api/groups') return json({ groups: [] })
      if (u === '/api/settings') return json({ settings: {} })
      if (u === '/api/auth/logout') {
        return json({ detail: 'Server Error' }, 500)
      }
      return json({ detail: 'unexpected' }, 404)
    }))

    const { container } = await render(<SettingsPage />)
    const genBtn = [...container.querySelectorAll('button')].find((b) => b.textContent?.includes('通用')) || null
    await click(genBtn)

    const logoutBtn = container.querySelector('#logout-button') as HTMLButtonElement
    await click(logoutBtn)

    await waitFor(() => {
      expect(container.textContent).toContain('Server Error')
      expect(assignMock).not.toHaveBeenCalled()
    })
  })

  it('clears group name on successful creation, but preserves input on error', async () => {
    let shouldFail = true
    vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit = {}) => {
      const u = String(url)
      if (u === '/api/auth/me') return json({ csrf_token: 'tok' })
      if (u.startsWith('/api/accounts')) return json({ accounts: [], total: 0, limit: 200, offset: 0, has_more: false })
      if (u === '/api/groups') {
        if (init.method === 'POST') {
          if (shouldFail) return json({ detail: 'duplicate group' }, 400)
          return json({ id: 'g1', name: 'Work' })
        }
        return json({ groups: [] })
      }
      return json({ detail: 'unexpected' }, 404)
    }))

    const { container } = await render(<SettingsPage />)
    await click([...container.querySelectorAll('button')].find(b => b.textContent === '分组管理') || null)
    const input = container.querySelector('input[placeholder="新分组名"]') as HTMLInputElement
    const createBtn = [...container.querySelectorAll('button')].find((b) => b.textContent === '创建') || null

    await typeInto(input, 'Work')
    await click(createBtn)

    // Failed: input remains 'Work'
    await waitFor(() => expect(container.textContent).toContain('duplicate group'))
    expect(input.value).toBe('Work')

    // Succeed: input is cleared
    shouldFail = false
    await click(createBtn)
    await waitFor(() => expect(container.textContent).toContain('分组已创建'))
    expect(input.value).toBe('')
  })

  it('keeps the settings group list and sidebar in sync after create and delete', async () => {
    let groups: Array<{ id: string; name: string; color: null; account_count: number; sort_order: number }> = []
    const accountId = 'settings-sync-account'
    const accountEmail = 'settings-sync@example.test'
    let groupId: string | null = null
    let revision = 0
    const groupReads: string[][] = []
    const accountReads: Array<string | null> = []
    const layoutReads: Array<string | null> = []
    const currentAccount = () => ({
      id: accountId, email: accountEmail, status: 'active', ...defaultAccountHealth,
      account_type: 'imap', provider: 'imap', group_id: groupId,
      group_name: groups.find((group) => group.id === groupId)?.name ?? null,
    })
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    vi.stubGlobal('fetch', vi.fn(async (input: string | URL, init: RequestInit = {}) => {
      const url = new URL(String(input), 'http://localhost')
      const method = init.method || 'GET'
      if (url.pathname === '/api/auth/me') return json({ csrf_token: 'tok' })
      if (url.pathname === '/api/accounts' && method === 'GET') {
        accountReads.push(groupId)
        return json({ accounts: [currentAccount()], total: 1, limit: 200, offset: 0, has_more: false })
      }
      if (url.pathname === `/api/accounts/${accountId}` && method === 'PATCH') {
        const body = JSON.parse(String(init.body)) as { group_id?: string; clear_group?: boolean }
        groupId = body.clear_group ? null : body.group_id ?? null
        revision += 1
        return json(currentAccount())
      }
      if (url.pathname === '/api/groups' && method === 'GET') {
        groupReads.push(groups.map((group) => group.name))
        return json({ groups })
      }
      if (url.pathname === '/api/groups' && method === 'POST') {
        const name = (JSON.parse(String(init.body)) as { name: string }).name
        const group = { id: 'created-group', name, color: null, account_count: 0, sort_order: groups.length }
        groups = [...groups, group]
        revision += 1
        return json(group)
      }
      if (url.pathname === '/api/groups/created-group' && method === 'DELETE') {
        groups = groups.filter((group) => group.id !== 'created-group')
        groupId = null
        revision += 1
        return new Response(null, { status: 204 })
      }
      if (url.pathname === '/api/sidebar/layout' && method === 'GET') {
        layoutReads.push(groupId)
        return json({
          revision: String(revision).padStart(64, '0'),
          group_ids: groups.map((group) => group.id),
          master_account_ids: [accountId],
          ungrouped_account_ids: groupId ? [] : [accountId],
          group_account_ids: Object.fromEntries(groups.map((group) => [group.id, groupId === group.id ? [accountId] : []])),
        })
      }
      if (url.pathname === '/api/mail/stats') return json({
        total_unread: 1,
        accounts: [{ account_id: accountId, unread_count: 1, total_count: 1 }],
      })
      if (url.pathname === '/api/settings') return json({ settings: {} })
      return json({ detail: 'unexpected' }, 404)
    }))

    const { container } = await render(<><Sidebar /><SettingsPage /></>)
    const sidebar = container.querySelector('.tree-groups-section') as HTMLElement
    const settings = container.querySelector('.settings-page') as HTMLElement
    await waitFor(() => expect(container.querySelector(`.tree-account-block[data-drop-list="master"][data-account-id="${accountId}"]`)?.getAttribute('draggable')).toBe('true'))
    await click([...settings.querySelectorAll('button')].find(b => b.textContent === '分组管理') || null)
    const input = settings.querySelector('input[placeholder="新分组名"]') as HTMLInputElement
    const createButton = [...settings.querySelectorAll('button')].find((button) => button.textContent === '创建') || null

    await typeInto(input, '由设置创建')
    await click(createButton)
    await waitFor(() => expect(sidebar.textContent).toContain('由设置创建'))
    await waitFor(() => expect(sidebar.querySelector('.tree-group-block[data-group-id="created-group"] .tree-group-heading')?.getAttribute('draggable')).toBe('true'))

    await click([...settings.querySelectorAll('button')].find(b => b.textContent === '账户管理') || null)
    const moveSelect = settings.querySelector(`[role="combobox"][aria-label="移动 ${accountEmail}"]`) as HTMLElement
    await changeSelect(moveSelect, 'created-group')
    await waitFor(() => expect(moveSelect.getAttribute('data-select-value')).toBe('created-group'))
    const disclosure = sidebar.querySelector('button[aria-label="展开分组 由设置创建"]')
    if (disclosure) await click(disclosure)
    await waitFor(() => expect(sidebar.querySelector(`.tree-account-block[data-drop-list="group:created-group"][data-account-id="${accountId}"]`)?.getAttribute('draggable')).toBe('true'))
    expect(accountReads).toContain('created-group')
    expect(layoutReads).toContain('created-group')

    const priorAccountReads = accountReads.length
    const priorLayoutReads = layoutReads.length
    await click([...settings.querySelectorAll('button')].find(b => b.textContent === '分组管理') || null)
    const deleteButton = [...settings.querySelectorAll('button')].filter((button) => button.textContent === '删除').at(-1) || null
    await click(deleteButton)
    await waitFor(() => expect(sidebar.textContent).not.toContain('由设置创建'))
    await waitFor(() => expect(queryClient.getQueryData<Array<{ id: string; group_id: string | null }>>(queryKeys.accounts)?.[0]?.group_id).toBeNull())
    await waitFor(() => expect(container.querySelector(`.tree-account-block[data-drop-list="master"][data-account-id="${accountId}"]`)?.getAttribute('draggable')).toBe('true'))
    expect(accountReads.length).toBeGreaterThan(priorAccountReads)
    expect(layoutReads.length).toBeGreaterThan(priorLayoutReads)
    expect(groups).toEqual([])
    expect(groupReads.some((names) => names.includes('由设置创建'))).toBe(true)
    expect(groupReads.at(-1)).toEqual([])
  })

  it('resets global unread statistics and mail lists after deleting the last account', async () => {
    let accountExists = true
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    vi.stubGlobal('fetch', vi.fn(async (input: string | URL, init: RequestInit = {}) => {
      const url = new URL(String(input), 'http://localhost')
      const method = init.method || 'GET'
      if (url.pathname === '/api/auth/me') return json({ csrf_token: 'tok' })
      if (url.pathname === '/api/accounts' && method === 'GET') {
        const accounts = accountExists ? [{
          id: 'account-delete', email: 'delete@example.test', status: 'active', ...defaultAccountHealth,
          account_type: 'imap', provider: 'imap', group_id: null,
        }] : []
        return json({ accounts, total: accounts.length, limit: 200, offset: 0, has_more: false })
      }
      if (url.pathname === '/api/accounts/account-delete' && method === 'DELETE') {
        accountExists = false
        return new Response(null, { status: 204 })
      }
      if (url.pathname === '/api/groups') return json({ groups: [] })
      if (url.pathname === '/api/sidebar/layout') return json({
        revision: String(accountExists ? 1 : 2).padStart(64, '0'),
        group_ids: [],
        master_account_ids: accountExists ? ['account-delete'] : [],
        ungrouped_account_ids: accountExists ? ['account-delete'] : [],
        group_account_ids: {},
      })
      if (url.pathname === '/api/mail/stats') {
        return json({ total_unread: accountExists ? 4 : 0, accounts: accountExists ? [{ account_id: 'account-delete', unread_count: 4, total_count: 4 }] : [] })
      }
      if (url.pathname === '/api/settings') return json({ settings: {} })
      return json({ detail: 'unexpected' }, 404)
    }))
    queryClient.setQueryData(queryKeys.inbox(), ['old-mail'])
    queryClient.setQueryData(queryKeys.stats, { total_unread: 4, total_count: 4, accounts: [{ account_id: 'account-delete', unread_count: 4, total_count: 4, fault_exempt: false }] })
    queryClient.setQueryData(queryKeys.verificationCodes, { pages: [{ items: [{ id: 'code-delete' }], indexing: false }], pageParams: [''] })
    useMailStore.getState().openOutboxAccount('account-delete')
    queryClient.setQueryData(queryKeys.outgoingAccount('account-delete'), { pages: [{ rows: [{ id: 'out-delete' }] }], pageParams: [null] })

    const { container } = await render(<><Sidebar /><SettingsPage /></>)
    const inbox = container.querySelector('button[aria-label="所有收件箱"]') as HTMLButtonElement
    await waitFor(() => expect(inbox.textContent).toContain('4'))
    const settings = container.querySelector('.settings-page') as HTMLElement
    await waitFor(() => expect(settings.textContent).toContain('delete@example.test'))
    const deleteButton = [...settings.querySelectorAll('button')].find((button) => button.textContent === '删除') || null
    await click(deleteButton)

    await waitFor(() => expect(inbox.textContent).not.toContain('4'))
    expect(queryClient.getQueryData(queryKeys.inbox())).toBeUndefined()
    expect(queryClient.getQueryData(queryKeys.stats)).toEqual({ total_unread: 0, total_count: 0, accounts: [], folder_stats_by_account: null })
    expect(queryClient.getQueryData(queryKeys.verificationCodes)).toBeUndefined()
    expect(queryClient.getQueryData(queryKeys.outgoingAccount('account-delete'))).toBeUndefined()
    expect(useMailStore.getState()).toMatchObject({
      outboxOpen: false,
      outboxAccountId: undefined,
      view: { type: 'allInbox' },
    })
  })

  it('refreshes global unread statistics after adding an account', async () => {
    let account: {
      id: string
      email: string
      status: string
      credential_state: string
      connectivity_state: string
      sync_activity: string
      last_connectivity_error: string | null
      account_type: string
      provider: string
      group_id: null
    } | null = null
    let revision = 0
    vi.stubGlobal('fetch', vi.fn(async (input: string | URL, init: RequestInit = {}) => {
      const url = new URL(String(input), 'http://localhost')
      const method = init.method || 'GET'
      if (url.pathname === '/api/auth/me') return json({ csrf_token: 'tok' })
      if (url.pathname === '/api/accounts' && method === 'GET') {
        const accounts = account ? [account] : []
        return json({ accounts, total: accounts.length, limit: 200, offset: 0, has_more: false })
      }
      if (url.pathname === '/api/accounts' && method === 'POST') {
        account = {
          id: 'account-added', email: 'added@example.test', status: 'active', ...defaultAccountHealth,
          account_type: 'imap', provider: 'imap', group_id: null,
        }
        revision += 1
        return json(account)
      }
      if (url.pathname === '/api/groups') return json({ groups: [] })
      if (url.pathname === '/api/sidebar/layout') return json({
        revision: String(revision).padStart(64, '0'),
        group_ids: [],
        master_account_ids: account ? [account.id] : [],
        ungrouped_account_ids: account ? [account.id] : [],
        group_account_ids: {},
      })
      if (url.pathname === '/api/mail/stats') return json({
        total_unread: account ? 2 : 0,
        accounts: account ? [{ account_id: account.id, unread_count: 2, total_count: 2 }] : [],
      })
      if (url.pathname === '/api/settings') return json({ settings: {} })
      return json({ detail: 'unexpected' }, 404)
    }))
    queryClient.setQueryData(queryKeys.stats, { total_unread: 0, total_count: 0, accounts: [], folder_stats_by_account: null })

    const { container } = await render(<><Sidebar /><SettingsPage /></>)
    const inbox = container.querySelector('button[aria-label="所有收件箱"]') as HTMLButtonElement
    const settings = container.querySelector('.settings-page') as HTMLElement
    await waitFor(() => expect([...settings.querySelectorAll('button')].find(b => b.textContent?.includes('添加账户'))?.disabled).toBe(false))
    await click([...settings.querySelectorAll('button')].find(b => b.textContent?.includes('添加账户')) || null)
    await typeInto(settings.querySelector('#account-email'), 'added@example.test')
    await typeInto(settings.querySelector('#account-imap-host'), 'imap.example.test')
    await typeInto(settings.querySelector('#account-password'), 'test-app-password')
    const addButton = [...settings.querySelectorAll('button')].find((button) => button.textContent === '添加') || null
    await click(addButton)

    await waitFor(() => expect(settings.textContent).toContain('账户已添加'))
    await waitFor(() => expect(inbox.textContent).toContain('2'))
    // A19: the live stats entry lives under the account-set digest key.
    const addedStats = queryClient.getQueryCache().findAll().filter((query) => query.queryKey[0] === 'mail-core' && query.queryKey[1] === 'stats' && query.queryKey[2] === 'account-added').at(-1)?.state.data as { total_unread?: number } | undefined
expect(addedStats?.total_unread).toBe(2)
  })

  // Semantic replacement (2026-10-28): the button is renamed to 立即同步 and
  // now waits for the sync request to actually finish; success is silent.
  it('sync-all button waits for the sync request to finish and stays silent on success', async () => {
    const polled: string[] = []
    const scopes: unknown[] = []
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      const u = String(url)
      if (u === '/api/auth/me') return json({ csrf_token: 'tok' })
      if (u === '/api/mail/sync/intents' && init?.method === 'POST') {
        scopes.push(JSON.parse(String(init.body)).scope)
        return json({ id: 'req-all', mode: 'delta', trigger: 'manual', client_request_id: 'client-req', priority_class: 'maintenance', intent: { scope: { kind: 'maintenance_all' } }, targets: [], zero_target_reason: null, state: 'running', target_count: 7, queued_count: 0, running_count: 7, satisfied_count: 0, failed_count: 0, created_at: '2026-10-28T00:00:00Z', finished_at: null, errors: [] }, 202)
      }
      if (u === '/api/mail/sync/plans/req-all') {
        polled.push(u)
        return json({ id: 'req-all', mode: 'delta', trigger: 'manual', client_request_id: 'client-req', priority_class: 'maintenance', intent: { scope: { kind: 'maintenance_all' } }, targets: [], zero_target_reason: null, state: 'complete', target_count: 7, queued_count: 0, running_count: 0, satisfied_count: 7, failed_count: 0, created_at: '2026-10-28T00:00:00Z', finished_at: '2026-10-28T00:00:05Z', errors: [] })
      }
      if (u.startsWith('/api/accounts')) return json({ accounts: [], total: 0, limit: 200, offset: 0, has_more: false })
      if (u === '/api/groups') return json({ groups: [] })
      return json({ detail: 'unexpected' }, 404)
    }))

    const { container } = await render(<SettingsPage />)
    const syncBtn = [...container.querySelectorAll('button')].find((b) => b.textContent === '立即同步') || null
    await waitFor(() => expect(syncBtn?.disabled).toBe(false))
    await click(syncBtn)

    await waitFor(() => expect(polled).toEqual(['/api/mail/sync/plans/req-all']), 3000)
    await waitFor(() => expect(syncBtn?.disabled).toBe(false))
    expect(scopes).toEqual([{ kind: 'maintenance_all' }])
    expect(container.textContent).not.toContain('已排队')
    expect(container.textContent).not.toContain('全量同步')
    expect(container.querySelector('.settings-feedback')).toBeNull()
  })

  it('sync-all button reports the failure when the sync request fails', async () => {
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      const u = String(url)
      if (u === '/api/auth/me') return json({ csrf_token: 'tok' })
      if (u === '/api/mail/sync/intents' && init?.method === 'POST') {
        return json({ id: 'req-all', mode: 'delta', trigger: 'manual', client_request_id: 'client-req', priority_class: 'maintenance', intent: { scope: { kind: 'maintenance_all' } }, targets: [], zero_target_reason: null, state: 'running', target_count: 1, queued_count: 0, running_count: 1, satisfied_count: 0, failed_count: 0, created_at: '2026-10-28T00:00:00Z', finished_at: null, errors: [] }, 202)
      }
      if (u === '/api/mail/sync/plans/req-all') {
        return json({ id: 'req-all', mode: 'delta', trigger: 'manual', client_request_id: 'client-req', priority_class: 'maintenance', intent: { scope: { kind: 'maintenance_all' } }, targets: [], zero_target_reason: null, state: 'failed', target_count: 1, queued_count: 0, running_count: 0, satisfied_count: 0, failed_count: 1, created_at: '2026-10-28T00:00:00Z', finished_at: '2026-10-28T00:00:05Z', errors: [{ target_id: 't1', code: 'auth_failed', safe_message: '邮箱密码错误' }] })
      }
      if (u.startsWith('/api/accounts')) return json({ accounts: [], total: 0, limit: 200, offset: 0, has_more: false })
      if (u === '/api/groups') return json({ groups: [] })
      return json({ detail: 'unexpected' }, 404)
    }))

    const { container } = await render(<SettingsPage />)
    const syncBtn = [...container.querySelectorAll('button')].find((b) => b.textContent === '立即同步') || null
    await waitFor(() => expect(syncBtn?.disabled).toBe(false))
    await click(syncBtn)

    await waitFor(() => expect(container.querySelector('.settings-feedback.is-error')?.textContent).toContain('邮箱密码错误'), 3000)
    await waitFor(() => expect(syncBtn?.disabled).toBe(false))
    expect(syncBtn?.querySelector('svg')?.getAttribute('class')).not.toContain('spin')
  })

  it('per-account sync button spins until that account sync finishes and stays silent on success', async () => {
    const scopes: unknown[] = []
    let releasePoll!: () => void
    const pollGate = new Promise<void>((resolve) => { releasePoll = resolve })
    const account = { id: 'acc-1', email: 'a@x.test', status: 'active', ...defaultAccountHealth, sync_enabled: true, account_type: 'imap', provider: 'imap', group_id: null, group_name: null }
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      const u = String(url)
      if (u === '/api/auth/me') return json({ csrf_token: 'tok' })
      if (u === '/api/mail/sync/intents' && init?.method === 'POST') {
        scopes.push(JSON.parse(String(init.body)).scope)
        return json({ id: 'req-acc-1', mode: 'delta', trigger: 'manual', client_request_id: 'client-req', priority_class: 'maintenance', intent: { scope: { kind: 'maintenance_all' } }, targets: [], zero_target_reason: null, state: 'running', target_count: 1, queued_count: 0, running_count: 1, satisfied_count: 0, failed_count: 0, created_at: '2026-10-28T00:00:00Z', finished_at: null, errors: [] }, 202)
      }
      if (u === '/api/mail/sync/plans/req-acc-1') {
        await pollGate
        return json({ id: 'req-acc-1', mode: 'delta', trigger: 'manual', client_request_id: 'client-req', priority_class: 'maintenance', intent: { scope: { kind: 'maintenance_all' } }, targets: [], zero_target_reason: null, state: 'complete', target_count: 1, queued_count: 0, running_count: 0, satisfied_count: 1, failed_count: 0, created_at: '2026-10-28T00:00:00Z', finished_at: '2026-10-28T00:00:05Z', errors: [] })
      }
      if (u.startsWith('/api/accounts')) return json({ accounts: [account], total: 1, limit: 200, offset: 0, has_more: false })
      if (u === '/api/groups') return json({ groups: [] })
      return json({ detail: 'unexpected' }, 404)
    }))

    const { container } = await render(<SettingsPage />)
    await waitFor(() => expect(container.querySelectorAll('.settings-account-row')).toHaveLength(1))
    const syncBtn = container.querySelector('button[title="立即同步"]') as HTMLButtonElement
    expect(syncBtn).not.toBeNull()
    await click(syncBtn)

    await waitFor(() => expect(syncBtn.querySelector('svg')?.getAttribute('class')).toContain('spin'))
    expect(syncBtn.disabled).toBe(true)

    releasePoll()
    await waitFor(() => expect(syncBtn.disabled).toBe(false))
    expect(scopes).toEqual([{ kind: 'maintenance_account', account_id: 'acc-1' }])
    expect(syncBtn.querySelector('svg')?.getAttribute('class')).not.toContain('spin')
    expect(container.textContent).not.toContain('已排队')
    expect(container.querySelector('.settings-feedback')).toBeNull()
  })

  // Semantic replacement (2026-10-28): the bulk-bar sync button is renamed
  // to 立即同步 and follows the same immediate-sync rule as ST15 / the
  // per-account button — it waits for every created request to truly
  // finish instead of only queueing them through batch(), drops the
  // progress/summary feedback, and only reports failures.
  const bulkSyncReport = (id: string, state: string, errors: unknown[] = []) => ({
    id, mode: 'delta', trigger: 'manual', client_request_id: 'client-req', priority_class: 'maintenance', intent: { scope: { kind: 'maintenance_all' } }, targets: [], zero_target_reason: null, state, target_count: 1, queued_count: 0,
    running_count: state === 'running' ? 1 : 0, satisfied_count: state === 'complete' ? 1 : 0,
    failed_count: state === 'failed' ? 1 : 0, created_at: '2026-10-28T00:00:00Z',
    finished_at: state === 'running' ? null : '2026-10-28T00:00:05Z', errors,
  })
  const bulkAccount = (id: string, email: string, sync_enabled = true) => ({
    id, email, status: 'active', ...defaultAccountHealth, sync_enabled,
    account_type: 'imap', provider: 'imap', group_id: null, group_name: null,
  })
  const bulkSyncButton = (container: HTMLElement): HTMLButtonElement | null => {
    const bar = container.querySelector('.settings-bulk-bar')
    if (!bar) return null
    return ([...bar.querySelectorAll('button')].find((b) => b.textContent === '立即同步') as HTMLButtonElement | undefined) ?? null
  }

  it('bulk-bar immediate sync waits for all selected account requests to finish, spins, and stays silent on success', async () => {
    const accounts = [bulkAccount('bulk-1', 'bulk1@x.test'), bulkAccount('bulk-2', 'bulk2@x.test')]
    let releaseFirst!: () => void
    const firstGate = new Promise<void>((resolve) => { releaseFirst = resolve })
    const posts: string[] = []
    const scopes: Array<Record<string, unknown>> = []
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      const u = String(url)
      if (u === '/api/auth/me') return json({ csrf_token: 'tok' })
      if (u === '/api/mail/sync/intents' && init?.method === 'POST') {
        const scope = (JSON.parse(String(init.body || '{}')).scope || {}) as Record<string, unknown>
        scopes.push(scope)
        const accountId = String(scope.account_id)
        posts.push(accountId)
        if (accountId === 'bulk-1') await firstGate
        return json(bulkSyncReport(accountId === 'bulk-1' ? 'req-bulk-1' : 'req-bulk-2', 'running'), 202)
      }
      if (u === '/api/mail/sync/plans/req-bulk-1') return json(bulkSyncReport('req-bulk-1', 'complete'))
      if (u === '/api/mail/sync/plans/req-bulk-2') return json(bulkSyncReport('req-bulk-2', 'complete'))
      if (u.startsWith('/api/accounts')) return json({ accounts, total: accounts.length, limit: 200, offset: 0, has_more: false })
      if (u === '/api/groups') return json({ groups: [] })
      return json({ detail: 'unexpected' }, 404)
    }))

    const { container } = await render(<SettingsPage />)
    await waitFor(() => expect(container.querySelectorAll('.settings-account-row')).toHaveLength(2))
    await click(container.querySelector('input[aria-label="选择当前筛选的全部账户"]'))
    const bulkSyncBtn = bulkSyncButton(container)
    expect(bulkSyncBtn).not.toBeNull()
    await click(bulkSyncBtn)

    // bulk-2 was submitted while bulk-1 is still submitting: the wait has
    // not ended, the icon spins, the button is disabled, nothing reported.
    await waitFor(() => expect(posts).toContain('bulk-2'))
    expect(scopes).toEqual([
      { kind: 'maintenance_account', account_id: 'bulk-1' },
      { kind: 'maintenance_account', account_id: 'bulk-2' },
    ])
    expect(bulkSyncBtn?.disabled).toBe(true)
    expect(bulkSyncBtn?.querySelector('svg')?.getAttribute('class')).toContain('spin')
    expect(container.querySelector('.settings-feedback')).toBeNull()
    expect(container.querySelector('.settings-bulk-bar')).not.toBeNull()

    releaseFirst()
    // Success: the selection is cleared (bulk bar unmounts), still silent.
    await waitFor(() => expect(container.querySelector('.settings-bulk-bar')).toBeNull())
    expect(container.querySelector('.settings-feedback')).toBeNull()
    expect(container.textContent).not.toContain('个成功')
    expect(container.textContent).not.toContain('已排队')
  })

  it('bulk-bar immediate sync reports per-account failures only after every request settles and keeps the failed accounts selected', async () => {
    const accounts = [bulkAccount('bf-1', 'bf1@x.test'), bulkAccount('bf-2', 'bf2@x.test'), bulkAccount('bf-3', 'bf3@x.test')]
    let releaseThird!: () => void
    const thirdGate = new Promise<void>((resolve) => { releaseThird = resolve })
    const polled: string[] = []
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      const u = String(url)
      if (u === '/api/auth/me') return json({ csrf_token: 'tok' })
      if (u === '/api/mail/sync/intents' && init?.method === 'POST') {
        const accountId = String((JSON.parse(String(init.body || '{}')).scope || {}).account_id)
        if (accountId === 'bf-2') return json({ detail: '账户不存在' }, 500)
        return json(bulkSyncReport(accountId === 'bf-1' ? 'req-bf-1' : 'req-bf-3', 'running'), 202)
      }
      if (u === '/api/mail/sync/plans/req-bf-1') { polled.push(u); return json(bulkSyncReport('req-bf-1', 'failed', [{ target_id: 't-1', code: 'auth_failed', safe_message: '密码错误' }])) }
      if (u === '/api/mail/sync/plans/req-bf-3') { polled.push(u); await thirdGate; return json(bulkSyncReport('req-bf-3', 'complete')) }
      if (u.startsWith('/api/accounts')) return json({ accounts, total: accounts.length, limit: 200, offset: 0, has_more: false })
      if (u === '/api/groups') return json({ groups: [] })
      return json({ detail: 'unexpected' }, 404)
    }))

    const { container } = await render(<SettingsPage />)
    await waitFor(() => expect(container.querySelectorAll('.settings-account-row')).toHaveLength(3))
    await click(container.querySelector('input[aria-label="选择当前筛选的全部账户"]'))
    await click(bulkSyncButton(container))

    // bf-1's request already failed and bf-2's submission already failed,
    // but bf-3 is still running: no error is reported yet.
    await waitFor(() => expect(polled).toContain('/api/mail/sync/plans/req-bf-1'))
    expect(container.querySelector('.settings-feedback.is-error')).toBeNull()

    releaseThird()
    await waitFor(() => expect(container.querySelector('.settings-feedback.is-error')).not.toBeNull())
    const feedback = container.querySelector('.settings-feedback.is-error')?.textContent || ''
    expect(feedback).toContain('bf1@x.test：密码错误')
    expect(feedback).toContain('bf2@x.test：账户不存在')
    expect(feedback).not.toContain('bf3@x.test')
    expect(container.textContent).not.toContain('个成功，')
    // Failed accounts stay selected; the succeeded one is deselected, and
    // the accounts area is usable again (gate released, icon stopped).
    expect(container.textContent).toContain('已选 2 个账户')
    expect((container.querySelector('input[aria-label="选择 bf1@x.test"]') as HTMLInputElement).checked).toBe(true)
    expect((container.querySelector('input[aria-label="选择 bf2@x.test"]') as HTMLInputElement).checked).toBe(true)
    expect((container.querySelector('input[aria-label="选择 bf3@x.test"]') as HTMLInputElement).checked).toBe(false)
    const bulkSyncBtn = bulkSyncButton(container) as HTMLButtonElement
    expect(bulkSyncBtn.disabled).toBe(false)
    expect(bulkSyncBtn.querySelector('svg')?.getAttribute('class')).not.toContain('spin')
  })

  it('bulk-bar immediate sync skips sync-disabled accounts', async () => {
    const accounts = [bulkAccount('dis-1', 'dis1@x.test', false), bulkAccount('ena-1', 'ena1@x.test')]
    const posts: string[] = []
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      const u = String(url)
      if (u === '/api/auth/me') return json({ csrf_token: 'tok' })
      if (u === '/api/mail/sync/intents' && init?.method === 'POST') {
        const accountId = String((JSON.parse(String(init.body || '{}')).scope || {}).account_id)
        posts.push(accountId)
        return json(bulkSyncReport('req-ena-1', 'running'), 202)
      }
      if (u === '/api/mail/sync/plans/req-ena-1') return json(bulkSyncReport('req-ena-1', 'complete'))
      if (u.startsWith('/api/accounts')) return json({ accounts, total: accounts.length, limit: 200, offset: 0, has_more: false })
      if (u === '/api/groups') return json({ groups: [] })
      return json({ detail: 'unexpected' }, 404)
    }))

    const { container } = await render(<SettingsPage />)
    await waitFor(() => expect(container.querySelectorAll('.settings-account-row')).toHaveLength(2))
    await click(container.querySelector('input[aria-label="选择当前筛选的全部账户"]'))
    await click(bulkSyncButton(container))

    await waitFor(() => expect(container.querySelector('.settings-bulk-bar')).toBeNull())
    expect(posts).toEqual(['ena-1'])
    expect(container.querySelector('.settings-feedback')).toBeNull()
  })

  it('bulk-bar immediate sync is a no-op when every selected account has sync disabled', async () => {
    const accounts = [bulkAccount('dis-1', 'dis1@x.test', false), bulkAccount('dis-2', 'dis2@x.test', false)]
    const posts: string[] = []
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      const u = String(url)
      if (u === '/api/auth/me') return json({ csrf_token: 'tok' })
      if (u === '/api/mail/sync/intents' && init?.method === 'POST') { posts.push(u); return json(bulkSyncReport('req-x', 'complete'), 202) }
      if (u.startsWith('/api/accounts')) return json({ accounts, total: accounts.length, limit: 200, offset: 0, has_more: false })
      if (u === '/api/groups') return json({ groups: [] })
      return json({ detail: 'unexpected' }, 404)
    }))

    const { container } = await render(<SettingsPage />)
    await waitFor(() => expect(container.querySelectorAll('.settings-account-row')).toHaveLength(2))
    await click(container.querySelector('input[aria-label="选择当前筛选的全部账户"]'))
    const bulkSyncBtn = bulkSyncButton(container) as HTMLButtonElement
    await click(bulkSyncBtn)
    await new Promise((resolve) => setTimeout(resolve, 100))

    expect(posts).toEqual([])
    expect(container.querySelector('.settings-feedback')).toBeNull()
    expect(container.textContent).toContain('已选 2 个账户')
    expect((container.querySelector('input[aria-label="选择 dis1@x.test"]') as HTMLInputElement).checked).toBe(true)
    expect((container.querySelector('input[aria-label="选择 dis2@x.test"]') as HTMLInputElement).checked).toBe(true)
    expect(bulkSyncBtn.disabled).toBe(false)
    expect(bulkSyncBtn.querySelector('svg')?.getAttribute('class')).not.toContain('spin')
  })

  it('deleting the group currently in view returns to all inbox and clears stale selection', async () => {
    const groups = [{ id: 'group-current', name: '当前分组', color: null, account_count: 1, sort_order: 0 }]
    const accounts = [{
      id: 'account-current', email: 'current@example.test', status: 'active', ...defaultAccountHealth,
      account_type: 'imap', provider: 'imap', group_id: 'group-current', group_name: '当前分组',
    }]
    const requests: Array<{ path: string; method: string }> = []
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    vi.stubGlobal('fetch', vi.fn(async (input: string | URL, init: RequestInit = {}) => {
      const url = new URL(String(input), 'http://localhost')
      const method = init.method || 'GET'
      requests.push({ path: url.pathname, method })
      if (url.pathname === '/api/auth/me') return json({ csrf_token: 'tok' })
      if (url.pathname === '/api/accounts') return json({ accounts, total: accounts.length, limit: 200, offset: 0, has_more: false })
      if (url.pathname === '/api/groups') return json({ groups })
      if (url.pathname === '/api/groups/group-current' && method === 'DELETE') return new Response(null, { status: 204 })
      if (url.pathname === '/api/settings') return json({ settings: {} })
      return json({ detail: 'unexpected' }, 404)
    }))
    useMailStore.setState({
      view: { type: 'group', groupId: 'group-current', groupName: '当前分组', category: 'inbox' },
      listFilter: 'unread', search: 'stale query', selectedKey: 'stale-message', selectedIds: ['stale-message'], settingsOpen: true,
    })

    const { container } = await render(<SettingsPage />)
    await click([...container.querySelectorAll('button')].find(b => b.textContent === '分组管理') || null)
    await waitFor(() => expect(container.textContent).toContain('当前分组（1）'))
    const deleteButtons = [...container.querySelectorAll('button')].filter((button) => button.textContent === '删除')
    await click(deleteButtons.at(-1) || null)

    await waitFor(() => expect(requests).toContainEqual({ path: '/api/groups/group-current', method: 'DELETE' }))
    const state = useMailStore.getState()
    expect(state.view).toEqual({ type: 'allInbox' })
    expect(state.listFilter).toBe('all')
    expect(state.search).toBe('')
    expect(state.selectedKey).toBeNull()
    expect(state.selectedIds).toEqual([])
    expect(state.settingsOpen).toBe(true)
  })

  it('clears selected message state after a successful account group change', async () => {
    const groups = [
      { id: 'group-one', name: '一组', color: null, account_count: 1, sort_order: 0 },
      { id: 'group-two', name: '二组', color: null, account_count: 0, sort_order: 1 },
    ]
    const account = {
      id: 'account-one', email: 'one@example.test', status: 'active', ...defaultAccountHealth,
      account_type: 'imap', provider: 'imap', group_id: 'group-one', group_name: '一组',
    }
    let currentGroupId: string | null = 'group-one'
    const updateBodies: unknown[] = []
    vi.stubGlobal('fetch', vi.fn(async (input: string | URL, init: RequestInit = {}) => {
      const url = new URL(String(input), 'http://localhost')
      if (url.pathname === '/api/auth/me') return json({ csrf_token: 'tok' })
      if (url.pathname === '/api/accounts/account-one' && init.method === 'PATCH') {
        const body = JSON.parse(String(init.body)) as { group_id?: string; clear_group?: boolean }
        updateBodies.push(body)
        currentGroupId = body.clear_group ? null : body.group_id || null
        return json({ ...account, group_id: currentGroupId, group_name: groups.find((group) => group.id === currentGroupId)?.name || null })
      }
      if (url.pathname === '/api/accounts') return json({ accounts: [{ ...account, group_id: currentGroupId, group_name: groups.find((group) => group.id === currentGroupId)?.name || null }], total: 1, limit: 200, offset: 0, has_more: false })
      if (url.pathname === '/api/groups') return json({ groups })
      if (url.pathname === '/api/settings') return json({ settings: {} })
      return json({ detail: 'unexpected' }, 404)
    }))
    useMailStore.setState({ selectedKey: 'stale-message', selectedIds: ['stale-message'] })

    const { container } = await render(<SettingsPage />)
    await waitFor(() => expect(container.querySelector('[role="combobox"][aria-label="移动 one@example.test"]')).not.toBeNull())
    const groupSelect = container.querySelector('[role="combobox"][aria-label="移动 one@example.test"]') as HTMLElement
    await changeSelect(groupSelect, 'group-two')
    await waitFor(() => expect(updateBodies[0]).toEqual({ group_id: 'group-two' }))
    await waitFor(() => expect(groupSelect.getAttribute('data-select-value')).toBe('group-two'))
    await changeSelect(groupSelect, '')
    await waitFor(() => expect(updateBodies[1]).toEqual({ clear_group: true }))
    expect(useMailStore.getState().selectedKey).toBeNull()
    expect(useMailStore.getState().selectedIds).toEqual([])
  })

  it('renders credential/connectivity health and filters the combined selection by the invalid-credential state', async () => {
    const groups = [{ id: 'work', name: '工作', color: null, account_count: 4, sort_order: 0 }]
    const accounts = [
      { id: 'gmail', email: 'ada@gmail.com', status: 'active', ...defaultAccountHealth, sync_enabled: true, account_type: 'imap', provider: 'imap', group_id: 'work', group_name: '工作' },
      { id: 'qq-work-1', email: 'bob@qq.com', status: 'active', ...defaultAccountHealth, credential_state: 'invalid', sync_enabled: true, account_type: 'imap', provider: 'imap', group_id: 'work', group_name: '工作' },
      { id: 'qq-home', email: 'carol@qq.com', status: 'active', ...defaultAccountHealth, credential_state: 'invalid', sync_enabled: true, account_type: 'imap', provider: 'imap', group_id: null, group_name: null },
      { id: 'qq-work-2', email: 'ellen@qq.com', status: 'active', ...defaultAccountHealth, credential_state: 'invalid', sync_enabled: true, account_type: 'imap', provider: 'imap', group_id: 'work', group_name: '工作' },
      { id: '163-work', email: 'dave@163.com', status: 'active', ...defaultAccountHealth, credential_state: 'invalid', sync_enabled: true, account_type: 'imap', provider: 'imap', group_id: 'work', group_name: '工作' },
    ]
    const updates: string[] = []
    vi.stubGlobal('fetch', vi.fn(async (input: string | URL, init: RequestInit = {}) => {
      const url = new URL(String(input), 'http://localhost')
      if (url.pathname === '/api/auth/me') return json({ csrf_token: 'tok' })
      if (url.pathname === '/api/accounts' && (init.method || 'GET') === 'GET') return json({ accounts, total: accounts.length, limit: 200, offset: 0, has_more: false })
      if (url.pathname.startsWith('/api/accounts/') && init.method === 'PATCH') {
        updates.push(url.pathname.split('/').at(-1) || '')
        return json(accounts.find(account => account.id === updates.at(-1)))
      }
      if (url.pathname === '/api/groups') return json({ groups })
      if (url.pathname === '/api/settings') return json({ settings: {} })
      return json({ detail: 'unexpected' }, 404)
    }))

    const { container } = await render(<SettingsPage />)
    await waitFor(() => expect(container.querySelectorAll('.settings-account-row')).toHaveLength(5))
    // Three-dimensional health: invalid credentials render 认证失败, a healthy
    // connected account renders 空闲; the old single-value 同步失败 label is gone.
    const statusLabels = [...container.querySelectorAll('.settings-sync-status')].map((node) => node.textContent)
    expect(statusLabels.filter((label) => label === '认证失败')).toHaveLength(4)
    expect(statusLabels).toContain('空闲')
    expect(container.textContent).not.toContain('同步失败')
    const domainSelect = container.querySelector('[role="combobox"][aria-label="按邮箱域名筛选"]') as HTMLElement
    expect((await selectOptions(domainSelect)).map(option => option.value)).toEqual(['all', '163.com', 'gmail.com', 'qq.com'])

    await changeSelect(domainSelect, 'gmail.com')
    expect([...container.querySelectorAll('.settings-account-identity strong')].map(node => node.textContent)).toEqual(['ada@gmail.com'])

    await changeSelect(domainSelect, 'qq.com')
    await changeSelect(container.querySelector('[role="combobox"][aria-label="按分组筛选"]'), 'work')
    await changeSelect(container.querySelector('[role="combobox"][aria-label="按同步状态筛选"]'), 'invalid')
    await typeInto(container.querySelector('input[aria-label="搜索账户"]'), 'qq.com')
    expect([...container.querySelectorAll('.settings-account-identity strong')].map(node => node.textContent)).toEqual(['bob@qq.com', 'ellen@qq.com'])

    await click(container.querySelector('input[aria-label="选择当前筛选的全部账户"]'))
    expect(container.textContent).toContain('已选 2 个账户')
    await click([...container.querySelectorAll('button')].find(button => button.textContent === '暂停同步') || null)
    await waitFor(() => expect(updates.sort()).toEqual(['qq-work-1', 'qq-work-2']))
  })

  it('copies a settings account address without triggering account actions', async () => {
    const account = {
      id: 'copy-account', email: 'copy@example.test', status: 'active', ...defaultAccountHealth, sync_enabled: true,
      account_type: 'imap', provider: 'imap', group_id: null, group_name: null,
    }
    const calls: Array<{ method: string; url: string }> = []
    vi.stubGlobal('fetch', vi.fn(async (input: string | URL, init: RequestInit = {}) => {
      const url = new URL(String(input), 'http://localhost')
      calls.push({ method: init.method || 'GET', url: url.pathname })
      if (url.pathname === '/api/auth/me') return json({ csrf_token: 'tok' })
      if (url.pathname === '/api/accounts') return json({ accounts: [account], total: 1, limit: 200, offset: 0, has_more: false })
      if (url.pathname === '/api/groups') return json({ groups: [] })
      if (url.pathname === '/api/settings') return json({ settings: settingsResponse })
      return json({ detail: 'unexpected' }, 404)
    }))
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } })

    const { container } = await render(<SettingsPage />)
    await waitFor(() => expect(container.querySelector('.settings-account-row')).not.toBeNull())
    await click(container.querySelector('.settings-account-row button[aria-label="复制邮箱地址 copy@example.test"]'))

    expect(writeText).toHaveBeenCalledWith('copy@example.test')
    await waitFor(() => expect(document.body.querySelector('[role="status"]')?.textContent).toBe('已复制地址'))
    expect(calls.some((call) => call.method === 'PATCH')).toBe(false)
  })

  it('opens the edit dialog and saves connection settings, credentials, and group through PATCH', async () => {
    const groups = [
      { id: 'work', name: '工作', color: null, account_count: 1, sort_order: 0 },
      { id: 'personal', name: '个人', color: null, account_count: 0, sort_order: 1 },
    ]
    const account = {
      id: 'account-edit', email: 'edit@example.test', status: 'active', ...defaultAccountHealth, sync_enabled: true,
      account_type: 'imap', provider: 'imap', group_id: 'work', group_name: '工作',
      imap_config: { imap_host: 'imap.old.test', imap_port: 993, use_ssl: true },
    }
    let currentAccount = { ...account }
    const patches: Array<{ path: string; body: unknown }> = []
    vi.stubGlobal('fetch', vi.fn(async (input: string | URL, init: RequestInit = {}) => {
      const url = new URL(String(input), 'http://localhost')
      const method = init.method || 'GET'
      if (url.pathname === '/api/auth/me') return json({ csrf_token: 'tok' })
      if (url.pathname === '/api/accounts' && method === 'GET') return json({ accounts: [currentAccount], total: 1, limit: 200, offset: 0, has_more: false })
      if (url.pathname === '/api/accounts/account-edit' && method === 'PATCH') {
        const body = JSON.parse(String(init.body)) as { config?: Record<string, unknown>; group_id?: string; clear_group?: boolean; credentials?: Record<string, unknown> }
        patches.push({ path: url.pathname, body })
        currentAccount = {
          ...currentAccount,
          group_id: body.group_id || currentAccount.group_id,
          group_name: groups.find(group => group.id === (body.group_id || currentAccount.group_id))?.name || currentAccount.group_name,
          imap_config: { ...currentAccount.imap_config, ...body.config },
        }
        return json(currentAccount)
      }
      if (url.pathname === '/api/groups') return json({ groups })
      if (url.pathname === '/api/settings') return json({ settings: {} })
      return json({ detail: 'unexpected' }, 404)
    }))

    const { container } = await render(<SettingsPage />)
    await waitFor(() => expect(container.querySelector('.settings-account-row')).not.toBeNull())
    const actions = container.querySelector('.settings-row-actions') as HTMLElement
    expect(actions.querySelectorAll('button')[0].getAttribute('aria-label')).toBe('编辑账户 edit@example.test')
    expect(actions.querySelectorAll('button')[1].getAttribute('aria-label')).toBe('同步 edit@example.test')
    await click(actions.querySelector('button[aria-label="编辑账户 edit@example.test"]'))

    const dialog = container.querySelector('dialog') as HTMLDialogElement
    expect(dialog.querySelector('h2')?.textContent).toBe('编辑账户')
    expect((dialog.querySelector('#account-imap-host') as HTMLInputElement).value).toBe('imap.old.test')
    expect((dialog.querySelector('#account-imap-port') as HTMLInputElement).value).toBe('993')
    expect((dialog.querySelector('#account-group') as HTMLElement).getAttribute('data-select-value')).toBe('work')

    await typeInto(dialog.querySelector('#account-imap-host'), 'imap.new.test')
    await typeInto(dialog.querySelector('#account-imap-port'), '143')
    await click(dialog.querySelector('#account-imap-ssl'))
    await typeInto(dialog.querySelector('#account-password'), 'new-app-password')
    await changeSelect(dialog.querySelector('#account-group'), 'personal')
    await click(dialog.querySelector('button[type="submit"]'))

    await waitFor(() => expect(patches).toEqual([{
      path: '/api/accounts/account-edit',
      body: {
        config: { imap_host: 'imap.new.test', imap_port: 143, use_ssl: false },
        group_id: 'personal',
        credentials: { password: 'new-app-password' },
      },
    }]))
    await waitFor(() => expect(container.querySelector('dialog')).toBeNull())
    await waitFor(() => expect(container.textContent).toContain('账户设置已更新'))
  })

  it('clears an optional OAuth secret only through the explicit clear list', async () => {
    const account = {
      id: 'account-clear-secret', email: 'oauth@example.test', status: 'active', ...defaultAccountHealth, sync_enabled: true,
      account_type: 'graph', provider: 'graph', group_id: null, group_name: null,
      oauth_client_type: 'public', oauth_tenant: 'common', provider_profile: 'microsoft', imap_config: null,
    }
    const currentAccount = { ...account }
    const patches: Array<{ body: unknown }> = []
    vi.stubGlobal('fetch', vi.fn(async (input: string | URL, init: RequestInit = {}) => {
      const url = new URL(String(input), 'http://localhost')
      const method = init.method || 'GET'
      if (url.pathname === '/api/auth/me') return json({ csrf_token: 'tok' })
      if (url.pathname === '/api/accounts' && method === 'GET') return json({ accounts: [currentAccount], total: 1, limit: 200, offset: 0, has_more: false })
      if (url.pathname === '/api/accounts/account-clear-secret' && method === 'PATCH') {
        const body = JSON.parse(String(init.body)) as { clear_credentials?: string[] }
        patches.push({ body })
        return json(currentAccount)
      }
      if (url.pathname === '/api/groups') return json({ groups: [] })
      if (url.pathname === '/api/settings') return json({ settings: settingsResponse })
      return json({ detail: 'unexpected' }, 404)
    }))

    const { container } = await render(<SettingsPage />)
    await waitFor(() => expect(container.querySelector('.settings-account-row')).not.toBeNull())
    await click(container.querySelector('button[aria-label="编辑账户 oauth@example.test"]'))

    const dialog = container.querySelector('dialog') as HTMLDialogElement
    await click(dialog.querySelector('#account-clear-client-secret'))
    await click(dialog.querySelector('button[type="submit"]'))

    await waitFor(() => expect(patches).toEqual([{ body: { clear_credentials: ['client_secret'] } }]))
    await waitFor(() => expect(container.querySelector('dialog')).toBeNull())
  })

  it('p054: integrates stats, actions and filters into a single first row directly above the account list', async () => {
    const groups = [{ id: 'work', name: '工作', color: null, account_count: 1, sort_order: 0 }]
    const accounts = [
      { id: 'a-gmail', email: 'ada@gmail.com', status: 'active', ...defaultAccountHealth, sync_enabled: true, account_type: 'imap', provider: 'imap', group_id: 'work', group_name: '工作' },
      { id: 'a-qq-enabled', email: 'bob@qq.com', status: 'active', ...defaultAccountHealth, sync_enabled: true, account_type: 'imap', provider: 'imap', group_id: null, group_name: null },
      { id: 'a-qq-paused', email: 'carol@qq.com', status: 'active', ...defaultAccountHealth, sync_enabled: false, account_type: 'imap', provider: 'imap', group_id: null, group_name: null },
    ]
    vi.stubGlobal('fetch', vi.fn(async (input: string | URL) => {
      const url = new URL(String(input), 'http://localhost')
      if (url.pathname === '/api/auth/me') return json({ csrf_token: 'tok' })
      if (url.pathname === '/api/accounts') return json({ accounts, total: accounts.length, limit: 200, offset: 0, has_more: false })
      if (url.pathname === '/api/groups') return json({ groups })
      if (url.pathname === '/api/settings') return json({ settings: {} })
      return json({ detail: 'unexpected' }, 404)
    }))

    const { container } = await render(<SettingsPage />)
    await waitFor(() => expect(container.querySelectorAll('.settings-account-row')).toHaveLength(3))

    // The subtitle under the account-management title is gone.
    expect(container.textContent).not.toContain('管理邮箱连接、同步状态与所属分组。')

    // A single first row holds stats, actions, search and the three filters.
    const firstRow = container.querySelector('.settings-accounts-first-row')
    expect(firstRow).not.toBeNull()
    const summaryText = () => [...(firstRow?.querySelectorAll('.settings-summary > span') || [])].map(node => node.textContent)
    expect(summaryText()).toEqual(['账户总数 3', '已显示 3', '已同步 2', '已暂停同步 1'])
    expect([...(firstRow?.querySelectorAll('button') || [])].map(button => button.textContent)).toEqual(
      expect.arrayContaining(['添加账户', '立即同步']),
    )
    expect(firstRow?.querySelector('input[aria-label="搜索账户"]')).not.toBeNull()
    expect(firstRow?.querySelector('[role="combobox"][aria-label="按分组筛选"]')).not.toBeNull()
    expect(firstRow?.querySelector('[role="combobox"][aria-label="按同步状态筛选"]')).not.toBeNull()
    expect(firstRow?.querySelector('[role="combobox"][aria-label="按邮箱域名筛选"]')).not.toBeNull()

    // The old footer bar (count text + bottom-right sync-all) is gone.
    expect(container.querySelector('.settings-list-footer')).toBeNull()
    expect(container.textContent).not.toMatch(/显示 \d+ \/ \d+ 个账户/)

    // The account list directly follows the first row.
    expect(container.querySelector('.settings-account-table')?.previousElementSibling).toBe(firstRow)

    // 已显示 reflects the active search/filter while the totals stay global.
    await typeInto(container.querySelector('input[aria-label="搜索账户"]'), 'gmail')
    await waitFor(() => expect(container.querySelectorAll('.settings-account-row')).toHaveLength(1))
    expect(summaryText()).toEqual(['账户总数 3', '已显示 1', '已同步 2', '已暂停同步 1'])
  })

  it('p054: sync-preference toggle shows no success feedback on success', async () => {
    const account = {
      id: 'toggle-account', email: 'toggle@example.test', status: 'active', ...defaultAccountHealth, sync_enabled: true,
      account_type: 'imap', provider: 'imap', group_id: null, group_name: null,
    }
    const patches: unknown[] = []
    vi.stubGlobal('fetch', vi.fn(async (input: string | URL, init: RequestInit = {}) => {
      const url = new URL(String(input), 'http://localhost')
      if (url.pathname === '/api/auth/me') return json({ csrf_token: 'tok' })
      if (url.pathname === '/api/accounts/toggle-account' && init.method === 'PATCH') {
        patches.push(JSON.parse(String(init.body)))
        return json({ ...account, sync_enabled: false })
      }
      if (url.pathname === '/api/accounts') return json({ accounts: [account], total: 1, limit: 200, offset: 0, has_more: false })
      if (url.pathname === '/api/groups') return json({ groups: [] })
      if (url.pathname === '/api/settings') return json({ settings: {} })
      return json({ detail: 'unexpected' }, 404)
    }))

    const { container } = await render(<SettingsPage />)
    await waitFor(() => expect(container.querySelector('.settings-account-row')).not.toBeNull())
    const toggle = container.querySelector('button[aria-label="暂停同步 toggle@example.test"]') as HTMLButtonElement
    await click(toggle)

    await waitFor(() => expect(patches).toEqual([{ sync_enabled: false }]))
    await waitFor(() => expect(toggle.disabled).toBe(false))
    expect(container.textContent).not.toContain('同步偏好已更新')
    expect(container.querySelector('.settings-feedback')).toBeNull()
  })

  it('p054: sync-preference toggle still reports an error feedback on failure', async () => {
    const account = {
      id: 'toggle-fail-account', email: 'toggle-fail@example.test', status: 'active', ...defaultAccountHealth, sync_enabled: true,
      account_type: 'imap', provider: 'imap', group_id: null, group_name: null,
    }
    vi.stubGlobal('fetch', vi.fn(async (input: string | URL, init: RequestInit = {}) => {
      const url = new URL(String(input), 'http://localhost')
      if (url.pathname === '/api/auth/me') return json({ csrf_token: 'tok' })
      if (url.pathname === '/api/accounts/toggle-fail-account' && init.method === 'PATCH') {
        return json({ detail: '同步开关保存失败' }, 500)
      }
      if (url.pathname === '/api/accounts') return json({ accounts: [account], total: 1, limit: 200, offset: 0, has_more: false })
      if (url.pathname === '/api/groups') return json({ groups: [] })
      if (url.pathname === '/api/settings') return json({ settings: {} })
      return json({ detail: 'unexpected' }, 404)
    }))

    const { container } = await render(<SettingsPage />)
    await waitFor(() => expect(container.querySelector('.settings-account-row')).not.toBeNull())
    await click(container.querySelector('button[aria-label="暂停同步 toggle-fail@example.test"]'))

    await waitFor(() => expect(container.textContent).toContain('同步开关保存失败'))
    expect(container.querySelector('.settings-feedback.is-error')).not.toBeNull()
    expect(container.textContent).not.toContain('同步偏好已更新')
  })

  it('removes settings-page-head and houses sidebar-toggle inside settings-nav (p049)', async () => {
    vi.stubGlobal('fetch', vi.fn(async (input: string | URL) => {
      const url = new URL(String(input), 'http://localhost')
      if (url.pathname === '/api/auth/me') return json({ csrf_token: 'tok' })
      if (url.pathname === '/api/accounts') return json({ accounts: [], total: 0, limit: 200, offset: 0, has_more: false })
      if (url.pathname === '/api/groups') return json({ groups: [] })
      if (url.pathname === '/api/settings') return json({ settings: {} })
      return json({ detail: 'unexpected' }, 404)
    }))

    const { container } = await render(<SettingsPage />)
    // 1. settings-page-head must NOT exist
    expect(container.querySelector('.settings-page-head')).toBeNull()

    // 2. sidebar-toggle (ST01) must exist inside settings-nav
    const toggle = container.querySelector('.settings-nav button[data-ui="ST01"]')
    expect(toggle).not.toBeNull()

    // 3. (p054 supersedes the p049 close-button expectation) The back/close
    // arrow button at the top of settings-nav is removed.
    expect(container.querySelector('.settings-nav .settings-nav-close')).toBeNull()
    expect(container.querySelector('.settings-nav .settings-nav-back')).toBeNull()
    expect(container.querySelector('button[aria-label="关闭设置"]')).toBeNull()
  })
})

describe('<SettingsModal /> per-scope pending gate (A125)', () => {
  it('a slow accounts operation does not disable or swallow operations in other sections', async () => {
    let releaseSyncAll!: () => void
    const syncAllGate = new Promise<void>((resolve) => { releaseSyncAll = resolve })
    const groupCreates: unknown[] = []
    vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit = {}) => {
      const u = String(url)
      if (u === '/api/auth/me') return json({ csrf_token: 'tok' })
      if (u === '/api/mail/sync/intents') { await syncAllGate; return json({ id: 'req-all', mode: 'delta', trigger: 'manual', client_request_id: 'client-req', priority_class: 'maintenance', intent: { scope: { kind: 'maintenance_all' } }, targets: [], zero_target_reason: null, state: 'running', target_count: 1, queued_count: 0, running_count: 1, satisfied_count: 0, failed_count: 0, created_at: '2026-10-28T00:00:00Z', finished_at: null, errors: [] }, 202) }
      if (u === '/api/mail/sync/plans/req-all') return json({ id: 'req-all', mode: 'delta', trigger: 'manual', client_request_id: 'client-req', priority_class: 'maintenance', intent: { scope: { kind: 'maintenance_all' } }, targets: [], zero_target_reason: null, state: 'complete', target_count: 1, queued_count: 0, running_count: 0, satisfied_count: 1, failed_count: 0, created_at: '2026-10-28T00:00:00Z', finished_at: '2026-10-28T00:00:05Z', errors: [] })
      if (u.startsWith('/api/accounts')) return json({ accounts: [{ id: 'acc-1', email: 'a@x.test', provider: 'imap', sync_enabled: true, ...defaultAccountHealth }], total: 1, limit: 200, offset: 0, has_more: false })
      if (u === '/api/groups') {
        if (init.method === 'POST') { groupCreates.push(JSON.parse(String(init.body))); return json({ id: 'g-1', name: '新分组', account_count: 0 }) }
        return json({ groups: [] })
      }
      if (u === '/api/settings') return json({ settings: settingsResponse })
      return json({ detail: 'unexpected' }, 404)
    }))

    const { container } = await render(<SettingsPage />)
    const syncAllBtn = [...container.querySelectorAll('button')].find((b) => b.textContent?.includes('立即同步')) || null
    await waitFor(() => expect((syncAllBtn as HTMLButtonElement).disabled).toBe(false))
    await click(syncAllBtn)

    // Same section stays gated while its own operation runs…
    await waitFor(() => expect((syncAllBtn as HTMLButtonElement).disabled).toBe(true))
    expect(syncAllBtn?.querySelector('svg')?.getAttribute('class')).toContain('spin')

    // …but the groups section is neither disabled nor silently swallowed.
    await click([...container.querySelectorAll('button')].find((b) => b.textContent?.includes('分组管理')) || null)
    const nameInput = container.querySelector('input[placeholder="新分组名"]') as HTMLInputElement
    await typeInto(nameInput, '新分组')
    const createBtn = [...container.querySelectorAll('button')].find((b) => b.textContent === '创建') as HTMLButtonElement
    expect(createBtn.disabled).toBe(false)
    await click(createBtn)
    await waitFor(() => expect(groupCreates).toEqual([{ name: '新分组' }]))
    await waitFor(() => expect(container.textContent).toContain('分组已创建'))

    releaseSyncAll()
    await click([...container.querySelectorAll('button')].find((b) => b.textContent?.includes('账户管理')) || null)
    // Success is silent now: the sync finishes without any queued/success note.
    // (Re-query the button: switching sections remounts the accounts section.)
    const syncAllBtnAfter = [...container.querySelectorAll('button')].find((b) => b.textContent?.includes('立即同步')) || null
    await waitFor(() => expect((syncAllBtnAfter as HTMLButtonElement).disabled).toBe(false))
    expect(container.textContent).not.toContain('已排队')
    expect(container.textContent).not.toContain('全量同步')
  })

  it('t114 AC-001/004/006: isolates feedback per card, echoes normalized endpoint URL, and persists private-host toggle', async () => {
    const loopback = ['127', '0', '0', '1'].join('.')
    const rawBase = `ht${'tp'}://${loopback}:7864/`
    const normalizedFull = `ht${'tp'}://${loopback}:7864/v1/chat/completions`
    let savedSettings: Record<string, string> = {
      app_timezone: 'Asia/Shanghai',
      mail_fetch_timeout_seconds: '30',
      translation_enabled: '1',
      translation_allow_private_hosts: '0',
      translation_endpoint: '',
      translation_model: 'local-model',
    }
    let failSenderRemove = true
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit = {}) => {
      const u = String(url)
      if (u === '/api/auth/me') return json({ csrf_token: 'tok' })
      if (u.startsWith('/api/accounts')) return json({ accounts: [], total: 0, limit: 200, offset: 0, has_more: false })
      if (u === '/api/groups') return json({ groups: [] })
      if (u === '/api/mail/senders/allowed-remote-images') {
        return json([{ id: 's-1', from_address: 'news@example.com', created_at: '2026-12-05T00:00:00Z' }])
      }
      if (u === '/api/mail/senders/allowed-remote-images/s-1' && init.method === 'DELETE') {
        if (failSenderRemove) return json({ detail: '白名单移除失败' }, 500)
        return json({ success: true })
      }
      if (u === '/api/settings') {
        if (init.method === 'PUT') {
          const patch = (JSON.parse(String(init.body)) as { settings: Record<string, string> }).settings
          if (patch.translation_endpoint && (patch.translation_allow_private_hosts ?? savedSettings.translation_allow_private_hosts) !== '1') {
            return json({ detail: '请先开启「允许私有/回环端点」后再保存' }, 400)
          }
          savedSettings = {
            ...savedSettings,
            ...patch,
            ...(patch.translation_endpoint ? { translation_endpoint: normalizedFull } : {}),
          }
          return json({ settings: savedSettings })
        }
        return json({ settings: savedSettings })
      }
      return json({ detail: 'unexpected' }, 404)
    }))

    const { container } = await render(<SettingsPage />)
    await click([...container.querySelectorAll('button')].find((b) => b.textContent?.includes('通用')) || null)
    const syncCard = container.querySelector('[data-ui="ST08"]') as HTMLElement
    const translationCard = container.querySelector('[data-ui="ST17"]') as HTMLElement
    await waitFor(() => expect(syncCard).not.toBeNull())
    const allowedCard = [...container.querySelectorAll('section.settings-card')].find((el) => el.querySelector('h2')?.textContent === '远程图片放行') as HTMLElement
    expect(allowedCard).not.toBeNull()

    // 1. Trigger no-change on 时间与同步 -> only 1 feedback node inside ST08
    await click(syncCard.querySelector('button[type="submit"]'))
    await waitFor(() => expect(syncCard.querySelectorAll('.settings-feedback')).toHaveLength(1))
    expect(syncCard.querySelector('.settings-feedback')?.textContent).toBe('没有改动')
    expect(translationCard.querySelectorAll('.settings-feedback')).toHaveLength(0)
    expect(allowedCard.querySelectorAll('.settings-feedback')).toHaveLength(0)

    // 2. Trigger remove failure on 远程图片放行 -> appears ONLY in allowedCard
    await waitFor(() => expect(allowedCard.querySelector('button[aria-label="移除 news@example.com 放行"]')).not.toBeNull())
    await click(allowedCard.querySelector('button[aria-label="移除 news@example.com 放行"]'))
    await waitFor(() => expect(allowedCard.querySelectorAll('.settings-feedback.is-error')).toHaveLength(1))
    expect(allowedCard.querySelector('.settings-feedback.is-error')?.textContent).toContain('白名单移除失败')
    expect(translationCard.querySelectorAll('.settings-feedback')).toHaveLength(0)
    expect(syncCard.querySelector('.settings-feedback')?.textContent).toBe('没有改动')

    // 3. Submit private base URL in 翻译服务 before enabling toggle -> error ONLY in ST17
    const endpointInput = translationCard.querySelector('input[type="url"]') as HTMLInputElement
    await typeInto(endpointInput, rawBase)
    await click(translationCard.querySelector('button[type="submit"]'))
    await waitFor(() => expect(translationCard.querySelectorAll('.settings-feedback.is-error')).toHaveLength(1))
    expect(translationCard.querySelector('.settings-feedback.is-error')?.textContent).toContain('允许私有/回环端点')
    expect(syncCard.querySelector('.settings-feedback')?.textContent).toBe('没有改动')

    // 4. Enable 允许私有/回环端点 and save -> echoes normalized full URL & persists toggle across reload
    const allowPrivateSelect = translationCard.querySelector('[role="combobox"][aria-label="允许私有/回环端点"]') as HTMLElement
    expect(allowPrivateSelect).not.toBeNull()
    await changeSelect(allowPrivateSelect, '1')
    await click(translationCard.querySelector('button[type="submit"]'))
    await waitFor(() => expect(translationCard.querySelector('.settings-feedback:not(.is-error)')?.textContent).toContain('翻译设置已保存'))
    expect(endpointInput.value).toBe(normalizedFull)
    expect(allowPrivateSelect.getAttribute('data-select-value')).toBe('1')
    failSenderRemove = false
  })

  it('t115 AC-001/002/003: uses password input for translation API key, preserves stored key when blank, updates and clears without echoing', async () => {
    let savedSettings: Record<string, string> = {
      app_timezone: 'Asia/Shanghai',
      mail_fetch_timeout_seconds: '30',
      translation_enabled: '1',
      translation_allow_private_hosts: '0',
      translation_endpoint: 'https://api.example.com/v1/chat/completions',
      translation_model: 'gpt-4o-mini',
    }
    let storedSecret = ''
    const putPayloads: Array<Record<string, unknown>> = []
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit = {}) => {
      const u = String(url)
      if (u === '/api/auth/me') return json({ csrf_token: 'tok' })
      if (u.startsWith('/api/accounts')) return json({ accounts: [], total: 0, limit: 200, offset: 0, has_more: false })
      if (u === '/api/groups') return json({ groups: [] })
      if (u === '/api/mail/senders/allowed-remote-images') return json([])
      if (u === '/api/settings') {
        if (init.method === 'PUT') {
          const body = JSON.parse(String(init.body)) as {
            settings: Record<string, string>
            translation_api_key?: string | null
            clear_translation_api_key?: boolean
          }
          putPayloads.push(body)
          if ('translation_credential_ref' in (body.settings || {})) {
            return json({ detail: 'unsupported setting keys: translation_credential_ref' }, 400)
          }
          savedSettings = { ...savedSettings, ...(body.settings || {}) }
          if (body.clear_translation_api_key) {
            storedSecret = ''
          } else if (body.translation_api_key && body.translation_api_key.trim()) {
            storedSecret = body.translation_api_key.trim()
          }
          return json({
            settings: savedSettings,
            translation_api_key_configured: Boolean(storedSecret),
          })
        }
        return json({
          settings: savedSettings,
          translation_api_key_configured: Boolean(storedSecret),
        })
      }
      return json({ detail: 'unexpected' }, 404)
    }))

    const { container } = await render(<SettingsPage />)
    await click([...container.querySelectorAll('button')].find((b) => b.textContent?.includes('通用')) || null)
    const translationCard = container.querySelector('[data-ui="ST17"]') as HTMLElement
    await waitFor(() => expect(translationCard).not.toBeNull())

    // 1. No `凭据引用` field; renders `<input type="password">` for API 密钥
    expect(translationCard.textContent).not.toContain('凭据引用')
    const keyInput = translationCard.querySelector('input[type="password"]') as HTMLInputElement
    expect(keyInput).not.toBeNull()
    expect(keyInput.value).toBe('')

    // 2. Enter API key and save -> sent in `translation_api_key`, input cleared after save, never echoed, status shows configured
    const secret = 'sk-ui-secret-998877'
    await typeInto(keyInput, secret)
    await click(translationCard.querySelector('button[type="submit"]'))
    await waitFor(() => expect(translationCard.querySelector('.settings-feedback:not(.is-error)')?.textContent).toContain('翻译设置已保存'))
    expect(putPayloads.at(-1)).toEqual({ settings: {}, translation_api_key: secret })
    expect(keyInput.value).toBe('')
    expect(container.innerHTML).not.toContain(secret)
    expect(translationCard.textContent).toContain('已保存密钥')

    // 3. Edit model while leaving password blank -> preserves stored key without sending clear
    const modelInput = [...translationCard.querySelectorAll('label.settings-field')].find((el) => el.querySelector('span')?.textContent === '模型')?.querySelector('input') as HTMLInputElement
    await typeInto(modelInput, 'gpt-4.1-mini')
    await click(translationCard.querySelector('button[type="submit"]'))
    await waitFor(() => expect(putPayloads).toHaveLength(2))
    expect(putPayloads.at(-1)).toEqual({ settings: { translation_model: 'gpt-4.1-mini' } })
    expect(storedSecret).toBe(secret)
    expect(translationCard.textContent).toContain('已保存密钥')

    // 4. Explicit clear key control removes stored key
    const clearBtn = [...translationCard.querySelectorAll('button')].find((b) => b.textContent?.includes('清除密钥')) as HTMLButtonElement
    expect(clearBtn).not.toBeNull()
    await click(clearBtn)
    await waitFor(() => expect(putPayloads).toHaveLength(3))
    expect(putPayloads.at(-1)).toEqual({ settings: {}, clear_translation_api_key: true })
    expect(storedSecret).toBe('')
    await waitFor(() => expect(translationCard.textContent).not.toContain('已保存密钥'))
  })

  it('t116 AC-001: removes redundant general/accounts/groups explanatory copy (#01-#28), compacts empty states, and renders shortcut value on the right', async () => {
    let groups: Array<{ id: string; name: string; color: null; account_count: number; sort_order: number }> = []
    let senders: Array<{ id: string; from_address: string; created_at: string }> = []
    useMailStore.setState({ uiReferenceShortcut: { code: 'Period', ctrl: true, meta: false, shift: true, alt: false } })
    vi.stubGlobal('fetch', vi.fn(async (url: string) => {
      const u = String(url)
      if (u === '/api/auth/me') return json({ csrf_token: 'tok' })
      if (u.startsWith('/api/accounts')) return json({ accounts: [], total: 0, limit: 200, offset: 0, has_more: false })
      if (u === '/api/groups') return json({ groups })
      if (u === '/api/mail/senders/allowed-remote-images') return json(senders)
      if (u === '/api/settings') return json({ settings: settingsResponse })
      return json({ detail: 'unexpected' }, 404)
    }))

    const { container } = await render(<SettingsPage />)
    // #24: accounts empty state keeps primary title only
    await waitFor(() => expect(container.textContent).toContain('还没有添加账户'))
    expect(container.textContent).not.toContain('添加邮箱后，即可在此管理同步与分组。')
    expect(container.textContent).not.toContain('调整搜索词或筛选条件。')

    // #25-#28: groups section copy & empty state
    await click([...container.querySelectorAll('button')].find((b) => b.textContent === '分组管理') || null)
    await waitFor(() => expect(container.textContent).toContain('暂无分组'))
    for (const banned of [
      '按用途整理账户；删除分组会保留账户与邮件。',
      '查看账户并整理所属分组',
      '还没有创建分组，账户可以直接保持未分组。',
    ]) {
      expect(container.textContent).not.toContain(banned)
    }
    groups = [
      { id: 'g-nonempty', name: '项目组', color: null, account_count: 2, sort_order: 0 },
      { id: 'g-empty', name: '归档组', color: null, account_count: 0, sort_order: 1 },
    ]
    await act(async () => { await queryClient.invalidateQueries({ queryKey: queryKeys.groups }) })
    await waitFor(() => expect(container.textContent).toContain('项目组（2）'))
    expect(container.textContent).not.toContain('点击账户数量查看成员')
    expect(container.textContent).not.toContain('空分组，可移入账户')

    // #01-#23: general section copy, empty allowed-senders state, per-sender row, right-side shortcut
    await click([...container.querySelectorAll('button')].find((b) => b.textContent === '通用') || null)
    await waitFor(() => expect(container.textContent).toContain('暂无已放行的发件人'))
    for (const banned of [
      '管理外观、时间与同步设置，以及登录安全。',
      '外观偏好仅应用于当前浏览器或桌面客户端。',
      '清爽明亮',
      '适合低光环境',
      '匹配系统外观',
      '选择侧栏与账户列表中的标识方式',
      '深色模式下浅色 HTML 邮件的正文展示偏好',
      '已允许自动加载远程图片的发件人白名单',
      '始终加载此发件人的图片',
      '展示界面元素唯一编号，便于定位与反馈。',
      '是否允许通过快捷键唤出元素序号覆盖层',
      '当前快捷键：',
      '保存到服务端，应用于当前实例。',
      '使用 IANA 时区名称',
      '单次网络请求的等待上限',
      '邮件正文翻译优先使用浏览器内置能力',
      '仅验证 en→zh 样例',
      '浏览器翻译不可用时的回退',
      '按 Unicode 码点计量',
      '服务端单批上游时限',
      '修改应用登录密码，不会修改邮箱服务商密码。',
      '退出当前浏览器或桌面客户端会话',
    ]) {
      expect(container.textContent).not.toContain(banned)
    }

    // #11: shortcut row keeps title on left and renders formatted shortcut on the right without prefix
    const shortcutRow = [...container.querySelectorAll('.settings-control-row')].find(
      (row) => row.querySelector('strong')?.textContent === '唤出快捷键',
    ) as HTMLElement
    expect(shortcutRow).not.toBeNull()
    expect(shortcutRow.children[0].textContent).toBe('唤出快捷键')
    expect(shortcutRow.children[1].textContent).toContain('.')
    expect(shortcutRow.textContent).not.toContain('当前快捷键：')

    // #08: per-sender allowlist row omits redundant '已放行' sublabel
    senders = [{ id: 's-1', from_address: 'trusted@example.com', created_at: '2026-12-05T00:00:00Z' }]
    await act(async () => { await queryClient.invalidateQueries({ queryKey: ['allowed-senders'] }) })
    await waitFor(() => expect(container.textContent).toContain('trusted@example.com'))
    const allowlist = container.querySelector('.settings-sender-allowlist') as HTMLElement
    expect(allowlist.textContent).not.toContain('已放行')
  })
})


