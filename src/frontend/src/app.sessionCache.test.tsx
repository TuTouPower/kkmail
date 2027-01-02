// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act } from 'react'
import App from './App'
import { api, UNAUTHORIZED_EVENT } from './api/client'
import { queryClient, queryKeys } from './api/queries'
import { cleanup, click, render, waitFor } from './test/render'
import { useMailStore } from './store/mailStore'

vi.mock('./components/Sidebar', () => ({ default: () => <div>sidebar</div> }))
vi.mock('./components/MessageList', () => ({ default: () => <div>list</div> }))
vi.mock('./components/local_outbox', () => ({ OutboxList: () => <div>outbox list</div>, OutboxReader: () => <div>outbox reader</div> }))
vi.mock('./components/verification_codes', () => ({ CodeFolder: () => <div>codes</div> }))
vi.mock('./components/MessageReader', () => ({ default: () => <div>reader</div> }))
vi.mock('./components/SettingsModal', () => ({ default: () => <div>settings</div> }))
vi.mock('./components/UiReferenceOverlay', () => ({ default: () => null }))
vi.mock('./hooks/useMailCoreRealtime', () => ({ useMailCoreRealtime: () => {} }))
vi.mock('./components/LoginPage', () => ({
  default: ({ onSuccess }: { onSuccess: () => void }) => (
    <button type="button" onClick={onSuccess}>signin</button>
  ),
}))

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

function accountsPage(accounts: Array<{ id: string; sync_enabled?: boolean }>) {
  return {
    accounts,
    total: accounts.length,
    limit: 200,
    offset: 0,
    has_more: false,
  } as never
}

describe('verification session cache', () => {
  it('clears cached verification pages on unauthorized and login transitions', async () => {
    vi.spyOn(api, 'checkSession').mockResolvedValue(true)
    vi.spyOn(api, 'getAccounts').mockResolvedValue(accountsPage([]))
    const cached = { pages: [{ items: [{ id: 'a' }], indexing: false }], pageParams: [''] }
    queryClient.setQueryData(queryKeys.verificationCodes, cached)
    const { container } = await render(<App />)
    await waitFor(() => expect(container.textContent).toContain('sidebar'))
    expect(queryClient.getQueryData(queryKeys.verificationCodes)).toBeDefined()

    window.dispatchEvent(new Event(UNAUTHORIZED_EVENT))
    await waitFor(() => expect(container.textContent).toContain('signin'))
    expect(queryClient.getQueryData(queryKeys.verificationCodes)).toBeUndefined()

    queryClient.setQueryData(queryKeys.verificationCodes, cached)
    await click(container.querySelector('button'))
    await waitFor(() => expect(container.textContent).toContain('sidebar'))
    expect(queryClient.getQueryData(queryKeys.verificationCodes)).toBeUndefined()
  })

  it('clears local folder filters and account-scoped caches on session reset', async () => {
    vi.spyOn(api, 'checkSession').mockResolvedValue(true)
    vi.spyOn(api, 'getAccounts').mockResolvedValue(accountsPage([{ id: 'acc-a' }, { id: 'acc-b' }]))
    const outboxCache = { pages: [{ rows: [{ id: 'out-1' }] }], pageParams: [null] }
    const codesCache = { pages: [{ items: [{ id: 'code-1' }], indexing: false }], pageParams: [''] }
    useMailStore.setState({ outboxOpen: true, outboxAccountId: 'acc-a', outgoingId: 'out-1' })
    queryClient.setQueryData(queryKeys.outgoing, outboxCache)
    queryClient.setQueryData(queryKeys.outgoingAccount('acc-a'), outboxCache)
    queryClient.setQueryData(queryKeys.verificationCodesAccount('acc-b'), codesCache)
    const { container } = await render(<App />)
    await waitFor(() => expect(container.textContent).toContain('sidebar'))

    window.dispatchEvent(new Event(UNAUTHORIZED_EVENT))
    await waitFor(() => expect(container.textContent).toContain('signin'))
    expect(useMailStore.getState()).toMatchObject({
      outboxOpen: false,
      outboxAccountId: undefined,
      outgoingId: undefined,
      codesOpen: false,
      codesAccountId: undefined,
      view: { type: 'allInbox' },
    })
    expect(queryClient.getQueryData(queryKeys.outgoing)).toBeUndefined()
    expect(queryClient.getQueryData(queryKeys.outgoingAccount('acc-a'))).toBeUndefined()
    expect(queryClient.getQueryData(queryKeys.verificationCodesAccount('acc-b'))).toBeUndefined()

    useMailStore.setState({ codesOpen: true, codesAccountId: 'acc-b' })
    queryClient.setQueryData(queryKeys.outgoingAccount('acc-b'), outboxCache)
    queryClient.setQueryData(queryKeys.verificationCodesAccount('acc-b'), codesCache)
    await click(container.querySelector('button'))
    await waitFor(() => expect(container.textContent).toContain('sidebar'))
    expect(useMailStore.getState()).toMatchObject({
      codesOpen: false,
      codesAccountId: undefined,
      view: { type: 'allInbox' },
    })
    expect(queryClient.getQueryData(queryKeys.outgoingAccount('acc-b'))).toBeUndefined()
    expect(queryClient.getQueryData(queryKeys.verificationCodesAccount('acc-b'))).toBeUndefined()
  })

  it('clears local account filters and account caches when the filtered account is disabled or deleted', async () => {
    vi.spyOn(api, 'checkSession').mockResolvedValue(true)
    let accounts = [{ id: 'acc-a', sync_enabled: true }, { id: 'acc-b', sync_enabled: true }]
    const getAccounts = vi.spyOn(api, 'getAccounts').mockImplementation(async () => accountsPage(accounts))
    const { container } = await render(<App />)
    await waitFor(() => expect(container.textContent).toContain('sidebar'))
    await waitFor(() => expect(getAccounts).toHaveBeenCalled())
    await waitFor(() => expect(queryClient.getQueryData(queryKeys.accounts)).toBeDefined())

    await act(async () => { useMailStore.getState().openOutboxAccount('acc-a') })
    queryClient.setQueryData(queryKeys.outgoingAccount('acc-a'), { pages: [{ rows: [{ id: 'out-a' }] }], pageParams: [null] })
    expect(useMailStore.getState().outboxOpen).toBe(true)
    accounts = [{ id: 'acc-a', sync_enabled: false }, { id: 'acc-b', sync_enabled: true }]
    await act(async () => { await queryClient.invalidateQueries({ queryKey: queryKeys.accounts }) })
    await waitFor(() => {
      expect(useMailStore.getState().outboxOpen).toBe(false)
      expect(useMailStore.getState().outboxAccountId).toBeUndefined()
      expect(useMailStore.getState().view).toEqual({ type: 'allInbox' })
    })
    expect(queryClient.getQueryData(queryKeys.outgoingAccount('acc-a'))).toBeUndefined()

    await act(async () => { useMailStore.getState().openCodesAccount('acc-b') })
    queryClient.setQueryData(queryKeys.verificationCodesAccount('acc-b'), {
      pages: [{ items: [{ id: 'code-b' }], indexing: false }],
      pageParams: [''],
    })
    accounts = [{ id: 'acc-a', sync_enabled: false }]
    await act(async () => { await queryClient.invalidateQueries({ queryKey: queryKeys.accounts }) })
    await waitFor(() => {
      expect(useMailStore.getState().codesOpen).toBe(false)
      expect(useMailStore.getState().codesAccountId).toBeUndefined()
      expect(useMailStore.getState().view).toEqual({ type: 'allInbox' })
    })
    expect(queryClient.getQueryData(queryKeys.verificationCodesAccount('acc-b'))).toBeUndefined()
  })

})
