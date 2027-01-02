import type { MailItem } from '../api/queries'
import type { Editor } from '../lib/composer'
import { create } from 'zustand'
import { persist } from 'zustand/middleware'
import type { AccountIconMode } from './accountIcon'
import type { Shortcut } from '../lib/ui_shortcut'
import { queuePreferencePatch, type MailBodyDarkMode, type PreferenceTheme } from './preferences'

export type FavoriteCategory = 'inbox' | 'unread' | 'sent' | 'drafts' | 'trash' | 'junk'

export type ViewState =
  | { type: 'allInbox' }
  | { type: 'favorite'; category: FavoriteCategory; accountId?: string; email?: string }
  | { type: 'group'; groupId: string; groupName: string; category: FavoriteCategory }
  | { type: 'account'; accountId: string; email: string }
  | { type: 'folder'; accountId: string; email: string; folderId: string; folderName: string; folderRole?: string }

interface MailUiState {
  hideCodes: boolean
  linkedMail?: MailItem
  composeSeed?: Editor
  composePanel?: 'edit' | 'mini' | null
  codesOpen: boolean
  codesAccountId?: string
  openCodes: () => void
  openCodesAccount: (accountId: string) => void
  outboxOpen: boolean
  outboxAccountId?: string
  outgoingId?: string
  openOutbox: () => void
  openOutboxAccount: (accountId: string) => void
  threadEnabled: boolean
  senderId?: string
  theme: PreferenceTheme
  setTheme: (theme: PreferenceTheme) => void
  mailBodyDarkMode: MailBodyDarkMode
  setMailBodyDarkMode: (mode: MailBodyDarkMode) => void
  setHideCodes: (hidden: boolean) => void
  preferencesError: string | null
  accountIconMode: AccountIconMode
  setAccountIconMode: (mode: AccountIconMode) => void
  sidebarCollapsed: boolean
  toggleSidebar: () => void
  mobileSidebarOpen: boolean
  toggleMobileSidebar: () => void
  closeMobileSidebar: () => void
  settingsOpen: boolean
  openSettings: () => void
  closeSettings: () => void
  sidebarWidth: number
  listWidth: number
  setSidebarWidth: (w: number) => void
  setListWidth: (w: number) => void
  mobileView: 'list' | 'detail'
  setMobileView: (view: 'list' | 'detail') => void
  view: ViewState
  /** Switch view; also resets selection and closes the mobile drawer. */
  setView: (view: ViewState) => void
  /** 所有收件箱 / 未读邮件 / 已标记 entries in the sidebar. */
  openSmartView: (filter: 'all' | 'unread' | 'flagged') => void
  selectedKey: string | null
  setSelectedKey: (key: string | null) => void
  search: string
  setSearch: (q: string) => void
  listFilter: 'all' | 'unread' | 'flagged'
  setListFilter: (f: 'all' | 'unread' | 'flagged') => void
  sortNewest: boolean
  toggleSort: () => void
  sidebarSections: { allAccounts: boolean; accountList: boolean }
  toggleSidebarSection: (section: 'allAccounts' | 'accountList') => void
  expandedSidebarGroups: string[]
  toggleSidebarGroup: (groupId: string) => void
  expandedSidebarCategories: string[]
  toggleSidebarCategory: (key: string) => void
  expandedSidebarAccounts: string[]
  toggleSidebarAccount: (accountId: string) => void
  toggleSidebarAccountTrees: (accountIds: string[]) => void
  removeSidebarGroupState: (groupId: string) => void
  selectedIds: string[]
  toggleSelected: (key: string) => void
  clearSelected: () => void
  selectAll: (keys: string[]) => void
  uiReferenceEnabled: boolean
  setUiReferenceEnabled: (enabled: boolean) => void
  uiReferenceShortcut: Shortcut | null
  setUiReferenceShortcut: (shortcut: Shortcut | null) => void
  viewModeOverrides: Record<string, 'smart' | 'original'>
  setViewModeOverride: (messageId: string, mode: 'smart' | 'original') => void
}

// State every view switch must reset, shared by setView/openSmartView so the
// two cannot drift: selection is dropped, the reader returns to the list, and the mobile drawer closes.
const navigationReset = () => ({
  outboxOpen: false,
  outboxAccountId: undefined,
  codesOpen: false,
  codesAccountId: undefined,
  outgoingId: undefined,
  selectedKey: null,
  selectedIds: [] as string[],
  linkedMail: undefined,
  mobileView: 'list' as const,
  mobileSidebarOpen: false,
  settingsOpen: false,
  search: '',
  listFilter: 'all' as const,
})

export function clearLocalAccountFilter(accountId: string): boolean {
  const state = useMailStore.getState()
  const affected = (state.outboxOpen && state.outboxAccountId === accountId)
    || (state.codesOpen && state.codesAccountId === accountId)
  if (!affected) return false
  useMailStore.setState({
    view: { type: 'allInbox' },
    outboxOpen: false,
    outboxAccountId: undefined,
    codesOpen: false,
    codesAccountId: undefined,
    outgoingId: undefined,
    selectedKey: null,
    selectedIds: [],
    linkedMail: undefined,
    mobileView: 'list',
    mobileSidebarOpen: false,
    search: '',
    listFilter: 'all',
  })
  return true
}

export const useMailStore = create<MailUiState>()(
  persist(
    (set, get) => ({
      // Default must stay 'system': public/theme_bootstrap.js paints the
      // first frame with the same default before React mounts (A94). If the
      // two drift apart, the UI flashes from one theme to the other.
      theme: 'system',
      setTheme: (theme) => { set({ theme }); queuePreferencePatch({ theme }) },
      mailBodyDarkMode: 'smart',
      setMailBodyDarkMode: (mode) => { set({ mailBodyDarkMode: mode }); queuePreferencePatch({ mailBodyDarkMode: mode }) },
      accountIconMode: 'brand',
      setAccountIconMode: (mode) => { set({ accountIconMode: mode }); queuePreferencePatch({ accountIconMode: mode }) },
      sidebarCollapsed: false,
      toggleSidebar: () => {
        const sidebarCollapsed = !get().sidebarCollapsed
        set({ sidebarCollapsed })
        queuePreferencePatch({ sidebarCollapsed })
      },
      mobileSidebarOpen: false,
      toggleMobileSidebar: () => set((s) => ({ mobileSidebarOpen: !s.mobileSidebarOpen })),
      closeMobileSidebar: () => set({ mobileSidebarOpen: false }),
      settingsOpen: false,
      openSettings: () => set({ settingsOpen: true, mobileSidebarOpen: false, mobileView: 'list' }),
      closeSettings: () => set({ settingsOpen: false }),
      sidebarWidth: 260,
      listWidth: 360,
      setSidebarWidth: (w) => {
        const sidebarWidth = Math.min(420, Math.max(180, Math.round(w)))
        if (sidebarWidth === get().sidebarWidth) return
        set({ sidebarWidth })
        queuePreferencePatch({ sidebarWidth })
      },
      setListWidth: (w) => {
        const listWidth = Math.min(560, Math.max(260, Math.round(w)))
        if (listWidth === get().listWidth) return
        set({ listWidth })
        queuePreferencePatch({ listWidth })
      },
      mobileView: 'list',
      setMobileView: (view) => set({ mobileView: view }),
      view: { type: 'allInbox' },
      setView: (view) => set({ view, ...navigationReset() }),
      openSmartView: (filter) => set({ ...navigationReset(), view: { type: 'allInbox' }, listFilter: filter }),
      selectedKey: null,
      hideCodes: true,
      setHideCodes: (hidden) => { set({ hideCodes: hidden }); queuePreferencePatch({ hideCodes: hidden }) },
      preferencesError: null,
      threadEnabled: true,
      outboxOpen: false,
      outboxAccountId: undefined,
      codesOpen: false,
      codesAccountId: undefined,
      openCodes: () => set({ ...navigationReset(), view: { type: 'allInbox' }, codesOpen: true }),
      openCodesAccount: (accountId) => set({
        ...navigationReset(),
        view: { type: 'allInbox' },
        codesOpen: true,
        codesAccountId: accountId,
      }),
      openOutbox: () => set({ ...navigationReset(), outboxOpen: true }),
      openOutboxAccount: (accountId) => set({
        ...navigationReset(),
        outboxOpen: true,
        outboxAccountId: accountId,
      }),
      setSelectedKey: (key) => set(key === null
        ? { selectedKey: null, linkedMail: undefined, mobileView: 'list' }
        : { selectedKey: key, linkedMail: undefined }),
      search: '',
      setSearch: (q) => set({ search: q, selectedIds: [] }),
      listFilter: 'all',
      setListFilter: (f) => set({ listFilter: f, selectedIds: [] }),
      sortNewest: true,
      toggleSort: () => {
        const sortNewest = !get().sortNewest
        set({ sortNewest })
        queuePreferencePatch({ sortNewest })
      },
      sidebarSections: { allAccounts: true, accountList: true },
      toggleSidebarSection: (section) => {
        const value = !get().sidebarSections[section]
        set((s) => ({ sidebarSections: { ...s.sidebarSections, [section]: value } }))
        queuePreferencePatch({ sidebarSections: { [section]: value } })
      },
      expandedSidebarGroups: [],
      toggleSidebarGroup: (groupId) => {
        const current = get().expandedSidebarGroups
        const expandedSidebarGroups = current.includes(groupId)
          ? current.filter((id) => id !== groupId)
          : [...current, groupId]
        set({ expandedSidebarGroups })
        queuePreferencePatch({ expandedSidebarGroups })
      },
      expandedSidebarCategories: [],
      toggleSidebarCategory: (key) => {
        const current = get().expandedSidebarCategories
        const expandedSidebarCategories = current.includes(key)
          ? current.filter((item) => item !== key)
          : [...current, key]
        set({ expandedSidebarCategories })
        queuePreferencePatch({ expandedSidebarCategories })
      },
      expandedSidebarAccounts: [],
      toggleSidebarAccount: (accountId) => {
        const current = get().expandedSidebarAccounts
        const expandedSidebarAccounts = current.includes(accountId)
          ? current.filter((id) => id !== accountId)
          : [...current, accountId]
        set({ expandedSidebarAccounts })
        queuePreferencePatch({ expandedSidebarAccounts })
      },
      toggleSidebarAccountTrees: (accountIds) => {
        if (accountIds.length === 0) return
        const current = get().expandedSidebarAccounts
        const targetSet = new Set(accountIds)
        const allExpanded = accountIds.every((id) => current.includes(id))
        const expandedSidebarAccounts = allExpanded
          ? current.filter((id) => !targetSet.has(id))
          : Array.from(new Set([...current, ...accountIds]))
        set({ expandedSidebarAccounts })
        queuePreferencePatch({ expandedSidebarAccounts })
      },
      removeSidebarGroupState: (groupId) => {
        const state = get()
        const expandedSidebarGroups = state.expandedSidebarGroups.filter((id) => id !== groupId)
        const expandedSidebarCategories = state.expandedSidebarCategories.filter(
          (key) => !key.startsWith(`group:${groupId}:`),
        )
        if (
          expandedSidebarGroups.length === state.expandedSidebarGroups.length &&
          expandedSidebarCategories.length === state.expandedSidebarCategories.length
        ) return
        set({ expandedSidebarGroups, expandedSidebarCategories })
        queuePreferencePatch({ expandedSidebarGroups, expandedSidebarCategories })
      },
      selectedIds: [],
      toggleSelected: (key) =>
        set((s) => ({
          selectedIds: s.selectedIds.includes(key) ? s.selectedIds.filter((id) => id !== key) : [...s.selectedIds, key],
        })),
      clearSelected: () => set({ selectedIds: [] }),
      selectAll: (keys: string[]) => set({ selectedIds: keys }),
      uiReferenceEnabled: true,
      setUiReferenceEnabled: (enabled) => { set({ uiReferenceEnabled: enabled }); queuePreferencePatch({ uiReferenceEnabled: enabled }) },
      uiReferenceShortcut: null,
      setUiReferenceShortcut: (shortcut) => { set({ uiReferenceShortcut: shortcut }); queuePreferencePatch({ uiReferenceShortcut: shortcut }) },
      viewModeOverrides: {},
      setViewModeOverride: (messageId, mode) =>
        set((s) => ({
          viewModeOverrides: { ...s.viewModeOverrides, [messageId]: mode },
        })),
    }),
    { name: 'mail-ui-storage',
      merge: (saved, current) => ({ ...current, ...(saved as Partial<MailUiState>), preferencesError: null }),
      partialize: (s) => ({
      hideCodes: s.hideCodes,
      theme: s.theme,
      mailBodyDarkMode: s.mailBodyDarkMode,
      sidebarWidth: s.sidebarWidth,
      listWidth: s.listWidth,
      accountIconMode: s.accountIconMode,
      sidebarCollapsed: s.sidebarCollapsed,
      sortNewest: s.sortNewest,
      sidebarSections: s.sidebarSections,
      expandedSidebarGroups: s.expandedSidebarGroups,
      expandedSidebarCategories: s.expandedSidebarCategories,
      expandedSidebarAccounts: s.expandedSidebarAccounts,
      uiReferenceEnabled: s.uiReferenceEnabled,
      uiReferenceShortcut: s.uiReferenceShortcut,
    }) },
  ),
)

export function providerColor(provider?: string, accountType?: string) {
  const p = (provider || accountType || '').toLowerCase()
  if (p.includes('163') || p.includes('netease')) return '#d94b47'
  if (p.includes('outlook') || p.includes('hotmail')) return '#0879d9'
  if (p.includes('google')) return '#4285f4'
  if (p.includes('qq')) return '#12b7f5'
  return '#6d8fd1'
}
