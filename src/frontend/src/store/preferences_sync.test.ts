import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '../api/client'
import type { UserPreferencesOut } from '../api/schemaTypes'
import { useMailStore } from './mailStore'
import {
  DEFAULT_PREFERENCES,
  configurePreferenceSync,
  flushPreferences,
  queuePreferencePatch,
  readLegacyPreferences,
  resetPreferenceSync,
  retryPreferences,
  toApiPreferencesPatch,
} from './preferences'
import { startPreferencesSync, stopPreferencesSync } from './preferencesSync'

function apiPreferences(overrides: Record<string, unknown> = {}): UserPreferencesOut {
  return {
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
    ...overrides,
  } as UserPreferencesOut
}

beforeEach(() => {
  resetPreferenceSync()
  stopPreferencesSync()
  localStorage.clear()
  useMailStore.setState({
    ...DEFAULT_PREFERENCES,
    sidebarSections: { ...DEFAULT_PREFERENCES.sidebarSections },
    expandedSidebarGroups: [],
    expandedSidebarCategories: [],
    expandedSidebarAccounts: [],
    preferencesError: null,
  })
  vi.restoreAllMocks()
})

afterEach(() => {
  stopPreferencesSync()
  vi.restoreAllMocks()
})

describe('preference migration parsing', () => {
  it('reads valid legacy preferences and ignores invalid fields', () => {
    localStorage.setItem('mail-ui-storage', JSON.stringify({
      version: 0,
      state: {
        hideCodes: false,
        theme: 'dark',
        mailBodyDarkMode: 'original',
        accountIconMode: 'bad',
        sidebarWidth: 999,
        listWidth: 480,
        sidebarCollapsed: true,
        sortNewest: false,
        sidebarSections: { allAccounts: false, accountList: 'yes' },
        expandedSidebarGroups: ['group-1', 7],
        expandedSidebarCategories: ['all:inbox'],
        expandedSidebarAccounts: [],
        uiReferenceEnabled: false,
        uiReferenceShortcut: { code: 'Period', ctrl: true, meta: false, shift: true, alt: false },
      },
    }))
    expect(readLegacyPreferences()).toEqual({
      hideCodes: false,
      theme: 'dark',
      mailBodyDarkMode: 'original',
      listWidth: 480,
      sidebarCollapsed: true,
      sortNewest: false,
      sidebarSections: { allAccounts: false },
      expandedSidebarCategories: ['all:inbox'],
      expandedSidebarAccounts: [],
      uiReferenceEnabled: false,
      uiReferenceShortcut: { code: 'Period', ctrl: true, meta: false, shift: true, alt: false },
    })
  })

  it('keeps explicit null shortcuts when building API patches', () => {
    expect(toApiPreferencesPatch({ uiReferenceShortcut: null })).toEqual({
      ui_reference_shortcut: null,
    })
    expect(toApiPreferencesPatch({ sidebarSections: { accountList: false } })).toEqual({
      sidebar_sections: { account_list: false },
    })
  })
})

describe('preference queue', () => {
  it('merges queued patches and sends them once', async () => {
    const transport = vi.fn().mockResolvedValue({ ...DEFAULT_PREFERENCES })
    configurePreferenceSync({ transport, onError: vi.fn(), onSuccess: vi.fn() })
    queuePreferencePatch({ theme: 'dark' })
    queuePreferencePatch({ sidebarSections: { allAccounts: false } })
    queuePreferencePatch({ sidebarSections: { accountList: false } })
    await flushPreferences()
    expect(transport).toHaveBeenCalledTimes(1)
    expect(transport).toHaveBeenCalledWith({
      theme: 'dark',
      sidebarSections: { allAccounts: false, accountList: false },
    })
  })

  it('keeps failed patches and reports the failure until a retry succeeds', async () => {
    const onError = vi.fn()
    const onSuccess = vi.fn()
    const transport = vi.fn()
      .mockRejectedValueOnce(new Error('网络请求失败'))
      .mockResolvedValueOnce({ ...DEFAULT_PREFERENCES })
    configurePreferenceSync({ transport, onError, onSuccess })
    queuePreferencePatch({ hideCodes: false })
    await flushPreferences()
    expect(onError).toHaveBeenCalledWith('网络请求失败')
    expect(transport).toHaveBeenCalledTimes(1)
    expect(onSuccess).not.toHaveBeenCalled()

    queuePreferencePatch({ theme: 'light' })
    retryPreferences()
    await vi.waitFor(() => expect(transport).toHaveBeenCalledTimes(2))
    await flushPreferences()
    expect(transport).toHaveBeenLastCalledWith({ hideCodes: false, theme: 'light' })
    expect(onSuccess).toHaveBeenCalled()
  })
})

describe('preferencesSync', () => {
  it('migrates legacy local preferences once and persists later changes', async () => {
    localStorage.setItem('mail-ui-storage', JSON.stringify({
      version: 0,
      state: { theme: 'dark', mailBodyDarkMode: 'original', sidebarWidth: 320, hideCodes: false },
    }))
    const get = vi.spyOn(api, 'getPreferences').mockResolvedValue({
      preferences: apiPreferences(),
      initialized: false,
    })
    const update = vi.spyOn(api, 'updatePreferences')
      .mockImplementation(async (patch) => ({
        preferences: apiPreferences({ ...(patch as Record<string, unknown>) }),
        initialized: true,
      }))

    await startPreferencesSync()

    expect(get).toHaveBeenCalledTimes(1)
    expect(update).toHaveBeenCalledTimes(1)
    expect(update).toHaveBeenNthCalledWith(1, {
      hide_codes: false,
      theme: 'dark',
      mail_body_dark_mode: 'original',
      sidebar_width: 320,
    }, { onlyIfUninitialized: true, signal: undefined })
    expect(useMailStore.getState()).toMatchObject({
      hideCodes: false,
      theme: 'dark',
      mailBodyDarkMode: 'original',
      sidebarWidth: 320,
      preferencesError: null,
    })

    useMailStore.getState().setTheme('light')
    await flushPreferences()
    expect(update).toHaveBeenLastCalledWith({ theme: 'light' }, { signal: undefined })
  })

  it('treats the server as authoritative once initialized', async () => {
    localStorage.setItem('mail-ui-storage', JSON.stringify({ version: 0, state: { theme: 'dark' } }))
    vi.spyOn(api, 'getPreferences').mockResolvedValue({
      preferences: apiPreferences({ theme: 'light', hide_codes: false }),
      initialized: true,
    })
    const update = vi.spyOn(api, 'updatePreferences')

    await startPreferencesSync()

    expect(update).not.toHaveBeenCalled()
    expect(useMailStore.getState()).toMatchObject({ theme: 'light', hideCodes: false })
    expect(JSON.parse(localStorage.getItem('mail-ui-storage')!).state.theme).toBe('light')
  })

  it('shows a write failure and retries the pending patch', async () => {
    vi.spyOn(api, 'getPreferences').mockResolvedValue({
      preferences: apiPreferences(),
      initialized: true,
    })
    const update = vi.spyOn(api, 'updatePreferences')
      .mockRejectedValueOnce(new Error('网络请求失败'))
      .mockResolvedValueOnce({
        preferences: apiPreferences({ theme: 'dark' }),
        initialized: true,
      })
    await startPreferencesSync()

    useMailStore.getState().setTheme('dark')
    await flushPreferences()
    expect(useMailStore.getState().preferencesError).toContain('偏好保存失败')
    expect(update).toHaveBeenCalledTimes(1)

    retryPreferences()
    await vi.waitFor(() => expect(update).toHaveBeenCalledTimes(2))
    await flushPreferences()
    expect(useMailStore.getState().preferencesError).toBeNull()
  })

  it('routes every persisted preference setter to the backend and keeps session state local', async () => {
    vi.spyOn(api, 'getPreferences').mockResolvedValue({
      preferences: apiPreferences(),
      initialized: true,
    })
    const update = vi.spyOn(api, 'updatePreferences').mockImplementation(async (patch) => ({
      preferences: apiPreferences(patch as Record<string, unknown>),
      initialized: true,
    }))
    await startPreferencesSync()
    const store = useMailStore.getState()
    store.setHideCodes(false)
    store.setTheme('dark')
    store.setMailBodyDarkMode('original')
    store.setAccountIconMode('initials')
    store.setUiReferenceEnabled(false)
    store.setUiReferenceShortcut({ code: 'KeyK', ctrl: true, meta: false, shift: false, alt: true })
    store.setSidebarWidth(320)
    store.setListWidth(420)
    store.toggleSidebar()
    store.toggleSidebarSection('allAccounts')
    store.toggleSidebarGroup('group-1')
    store.toggleSidebarCategory('all:inbox')
    store.toggleSidebarAccount('account-1')
    store.toggleSort()
    await flushPreferences()
    expect(update).toHaveBeenCalledTimes(1)
    expect(update).toHaveBeenLastCalledWith({
      hide_codes: false,
      theme: 'dark',
      mail_body_dark_mode: 'original',
      account_icon_mode: 'initials',
      ui_reference_enabled: false,
      ui_reference_shortcut: { code: 'KeyK', ctrl: true, meta: false, shift: false, alt: true },
      sidebar_width: 320,
      list_width: 420,
      sidebar_collapsed: true,
      sidebar_sections: { all_accounts: false },
      expanded_sidebar_groups: ['group-1'],
      expanded_sidebar_categories: ['all:inbox'],
      expanded_sidebar_accounts: ['account-1'],
      sort_newest: false,
    }, { signal: undefined })

    update.mockClear()
    useMailStore.setState({ threadEnabled: false, search: 'secret', selectedKey: 'message-1', selectedIds: ['message-1'] })
    useMailStore.getState().setViewModeOverride('message-1', 'original')
    useMailStore.getState().setMobileView('detail')
    const stored = JSON.parse(localStorage.getItem('mail-ui-storage')!).state
    expect(stored).not.toHaveProperty('threadEnabled')
    expect(stored).not.toHaveProperty('viewModeOverrides')
    expect(stored).not.toHaveProperty('search')
    expect(stored).not.toHaveProperty('selectedKey')
    expect(stored).not.toHaveProperty('selectedIds')
    expect(stored).not.toHaveProperty('mobileView')
    await flushPreferences()
    expect(update).not.toHaveBeenCalled()
  })

  it('keeps changes made during a read failure and flushes them after retry', async () => {
    const get = vi.spyOn(api, 'getPreferences')
      .mockRejectedValueOnce(new Error('网络请求失败'))
      .mockResolvedValueOnce({
        preferences: apiPreferences({ theme: 'light' }),
        initialized: true,
      })
    const update = vi.spyOn(api, 'updatePreferences').mockResolvedValue({
      preferences: apiPreferences({ theme: 'dark' }),
      initialized: true,
    })
    await startPreferencesSync()
    expect(useMailStore.getState().preferencesError).toContain('偏好读取失败')

    useMailStore.getState().setTheme('dark')
    await flushPreferences()
    expect(update).not.toHaveBeenCalled()

    retryPreferences()
    await vi.waitFor(() => expect(update).toHaveBeenCalledWith({ theme: 'dark' }, { signal: undefined }))
    await vi.waitFor(() => expect(useMailStore.getState().preferencesError).toBeNull())
    expect(get).toHaveBeenCalledTimes(2)
    expect(useMailStore.getState().theme).toBe('dark')
  })

  it('persists bulk account tree expansion and group cleanup through queued patches', async () => {
    const update = vi.spyOn(api, 'updatePreferences').mockImplementation(async (patch) => ({
      preferences: apiPreferences(patch as Record<string, unknown>),
      initialized: true,
    }))
    vi.spyOn(api, 'getPreferences').mockResolvedValue({
      preferences: apiPreferences(),
      initialized: true,
    })
    await startPreferencesSync()
    useMailStore.setState({
      expandedSidebarGroups: ['group-1', 'group-2'],
      expandedSidebarCategories: ['all:inbox', 'group:group-1:inbox', 'group:group-2:inbox'],
      expandedSidebarAccounts: [],
    })

    useMailStore.getState().toggleSidebarAccountTrees(['account-1', 'account-2'])
    await flushPreferences()
    expect(update).toHaveBeenLastCalledWith({ expanded_sidebar_accounts: ['account-1', 'account-2'] }, { signal: undefined })

    update.mockClear()
    useMailStore.getState().removeSidebarGroupState('group-1')
    await flushPreferences()
    expect(useMailStore.getState()).toMatchObject({
      expandedSidebarGroups: ['group-2'],
      expandedSidebarCategories: ['all:inbox', 'group:group-2:inbox'],
    })
    expect(update).toHaveBeenLastCalledWith({
      expanded_sidebar_groups: ['group-2'],
      expanded_sidebar_categories: ['all:inbox', 'group:group-2:inbox'],
    }, { signal: undefined })
  })

  it('shows a read failure and retries loading preferences', async () => {
    const get = vi.spyOn(api, 'getPreferences')
      .mockRejectedValueOnce(new Error('网络请求失败'))
      .mockResolvedValueOnce({
        preferences: apiPreferences({ theme: 'dark' }),
        initialized: true,
      })
    await startPreferencesSync()
    expect(useMailStore.getState().preferencesError).toContain('偏好读取失败')

    retryPreferences()
    await vi.waitFor(() => expect(get).toHaveBeenCalledTimes(2))
    await vi.waitFor(() => expect(useMailStore.getState().theme).toBe('dark'))
    expect(useMailStore.getState().preferencesError).toBeNull()
  })
})
