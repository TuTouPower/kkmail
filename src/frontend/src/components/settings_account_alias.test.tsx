import { act } from 'react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import SettingsPage from './SettingsModal'
import Sidebar from './Sidebar'
import { cleanup, render, typeInto, click, waitFor } from '../test/render'
import { __resetCsrfForTests } from '../api/client'
import { queryClient } from '../api/queries'
import { useMailStore } from '../store/mailStore'

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })
}

beforeEach(() => {
  HTMLDialogElement.prototype.showModal = function () { this.setAttribute('open', '') }
  HTMLDialogElement.prototype.close = function () { this.removeAttribute('open') }
  useMailStore.setState({
    view: { type: 'allInbox' },
    sidebarSections: { allAccounts: true, accountList: true },
  })
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  __resetCsrfForTests()
  queryClient.clear()
})

it('t0244: edit dialog add/delete refreshes queryKeys.accounts so settings and sidebar search update live', async () => {
  const accounts = [
    {
      id: 'acc-alias-ui',
      email: 'person@custom.example',
      provider: 'imap',
      status: 'active',
      credential_state: 'valid',
      connectivity_state: 'connected',
      sync_activity: 'idle',
      last_connectivity_error: null,
      sync_enabled: true,
      account_type: 'imap',
      group_id: null,
      recipient_addresses: ['old@custom.example'],
      imap_config: { imap_host: 'imap.example.test', imap_port: 993, use_ssl: true },
    },
    {
      id: 'acc-alias-other',
      email: 'other@example.com',
      provider: 'imap',
      status: 'active',
      credential_state: 'valid',
      connectivity_state: 'connected',
      sync_activity: 'idle',
      last_connectivity_error: null,
      sync_enabled: true,
      account_type: 'imap',
      group_id: null,
      recipient_addresses: [],
      imap_config: { imap_host: 'imap.example.test', imap_port: 993, use_ssl: true },
    },
  ]
  let accountsGetCount = 0
  const calls: Array<{ url: string; method: string }> = []
  vi.stubGlobal('fetch', vi.fn(async (input: string, init: RequestInit = {}) => {
    const url = String(input)
    const method = init.method || 'GET'
    calls.push({ url, method })
    if (url.includes('/api/auth/me')) return json({ csrf_token: 'csrf' })
    if (url.startsWith('/api/accounts/oauth')) return json({ flow: null })
    if (url.includes('/aliases') && method === 'POST') {
      const body = JSON.parse(String(init.body)) as { alias: string }
      if (body.alias === 'bad') return json({ detail: '别名格式无效，请输入完整邮箱地址' }, 422)
      const cleaned = body.alias.trim().toLowerCase()
      if (!accounts[0].recipient_addresses.includes(cleaned)) {
        accounts[0].recipient_addresses = [...accounts[0].recipient_addresses, cleaned].sort()
      }
      return json(accounts[0])
    }
    if (url.includes('/aliases/') && method === 'DELETE') {
      const target = decodeURIComponent(url.split('/aliases/')[1])
      accounts[0].recipient_addresses = accounts[0].recipient_addresses.filter((a) => a !== target)
      return json(accounts[0])
    }
    if (url.startsWith('/api/accounts') && method === 'GET') {
      accountsGetCount += 1
      return json({ accounts, total: accounts.length, limit: 200, offset: 0, has_more: false })
    }
    if (url === '/api/groups') return json({ groups: [] })
    if (url === '/api/sidebar/layout') {
      return json({
        revision: '0'.repeat(64),
        group_ids: [],
        master_account_ids: accounts.map((a) => a.id),
        ungrouped_account_ids: accounts.map((a) => a.id),
        group_account_ids: {},
      })
    }
    if (url.startsWith('/api/mail/stats')) {
      return json({
        total_unread: 0,
        accounts: accounts.map((a) => ({ account_id: a.id, unread_count: 0, total_count: 0 })),
      })
    }
    if (url === '/api/settings') return json({ settings: { app_timezone: 'Asia/Shanghai', mail_fetch_timeout_seconds: '120' } })
    return json({})
  }))

  const { container } = await render(<><Sidebar /><SettingsPage /></>)
  await waitFor(() => expect(container.querySelectorAll('.settings-account-row')).toHaveLength(2))
  const initialAccountGets = accountsGetCount

  // Open edit dialog for person@custom.example.
  const editBtn = container.querySelector('button[aria-label="编辑账户 person@custom.example"]') as HTMLButtonElement
  await click(editBtn)
  await waitFor(() => expect(container.querySelector('#account-alias-input')).not.toBeNull())

  const listed = () => [...container.querySelectorAll('.settings-alias-list li span')].map((el) => el.textContent)
  expect(listed()).toEqual(['old@custom.example'])

  // Empty submit shows inline validation without network call.
  const addBtn = () => [...container.querySelectorAll('button')].find((b) => b.textContent === '新增别名') as HTMLButtonElement
  await click(addBtn())
  await waitFor(() => expect(container.querySelector('[role="alert"]')?.textContent).toContain('请输入别名邮箱地址'))

  // Invalid server validation surfaces error message.
  await typeInto(container.querySelector('#account-alias-input'), 'bad')
  await click(addBtn())
  await waitFor(() => expect(container.querySelector('[role="alert"]')?.textContent).toContain('别名格式无效'))
  expect(listed()).toEqual(['old@custom.example'])

  // Add via Enter key and delete old alias; both invalidate queryKeys.accounts.
  const input = container.querySelector('#account-alias-input') as HTMLInputElement
  await typeInto(input, 'New@Custom.Example')
  await act(async () => {
    input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
  })
  await waitFor(() => expect(listed()).toEqual(['new@custom.example', 'old@custom.example']))
  expect(calls.some((c) => c.method === 'POST' && c.url.includes('/api/accounts/acc-alias-ui/aliases'))).toBe(true)

  const deleteOld = container.querySelector('button[aria-label="删除别名 old@custom.example"]')
  await click(deleteOld)
  await waitFor(() => expect(listed()).toEqual(['new@custom.example']))
  expect(calls.some((c) => c.method === 'DELETE' && c.url.includes('/aliases/old%40custom.example'))).toBe(true)

  // Close the dialog and verify Settings search + Sidebar search reflect the refreshed accounts query.
  await click(container.querySelector('button[aria-label="关闭编辑账户"]'))
  await waitFor(() => expect(accountsGetCount).toBeGreaterThan(initialAccountGets))

  const settingsSearch = container.querySelector('input[aria-label="搜索账户"]') as HTMLInputElement
  await typeInto(settingsSearch, 'new@custom')
  await waitFor(() => expect(container.querySelectorAll('.settings-account-row')).toHaveLength(1))
  expect(container.querySelector('.settings-account-row')?.textContent).toContain('person@custom.example')

  await typeInto(settingsSearch, 'old@custom')
  await waitFor(() => expect(container.querySelectorAll('.settings-account-row')).toHaveLength(0))

  // Verify Sidebar master account list search hits the new alias and drops the deleted one.
  await click(container.querySelector('button[aria-label="搜索账号列表"]'))
  const sidebarSearch = container.querySelector('input[aria-label="搜索账号列表"]') as HTMLInputElement
  await typeInto(sidebarSearch, 'new@custom')
  await waitFor(() => {
    const rows = [...container.querySelectorAll('.tree-account-list .tree-account-block .tree-label')].map((el) => el.textContent)
    expect(rows).toEqual(['person@custom.example'])
  })

  await typeInto(sidebarSearch, 'old@custom')
  await waitFor(() => {
    const rows = [...container.querySelectorAll('.tree-account-list .tree-account-block .tree-label')].map((el) => el.textContent)
    expect(rows).toEqual([])
    expect(container.querySelector('.tree-account-list .tree-no-search-results')?.textContent).toContain('未找到匹配账号')
  })
})
