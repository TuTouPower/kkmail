import type { UserPreferencesOut, UserPreferencesPatchIn } from '../api/schemaTypes'
import type { Shortcut } from '../lib/ui_shortcut'

export type PreferenceTheme = 'system' | 'light' | 'dark'
export type MailBodyDarkMode = 'smart' | 'original'
export type AccountIconMode = 'none' | 'brand' | 'initials'

export interface UiPreferences {
  hideCodes: boolean
  theme: PreferenceTheme
  mailBodyDarkMode: MailBodyDarkMode
  accountIconMode: AccountIconMode
  uiReferenceEnabled: boolean
  uiReferenceShortcut: Shortcut | null
  sidebarWidth: number
  listWidth: number
  sidebarCollapsed: boolean
  sortNewest: boolean
  sidebarSections: { allAccounts: boolean; accountList: boolean }
  expandedSidebarGroups: string[]
  expandedSidebarCategories: string[]
  expandedSidebarAccounts: string[]
}

export type UiPreferencesPatch = Partial<Omit<UiPreferences, 'sidebarSections'>> & {
  sidebarSections?: Partial<UiPreferences['sidebarSections']>
}

export const DEFAULT_PREFERENCES: UiPreferences = {
  hideCodes: true,
  theme: 'system',
  mailBodyDarkMode: 'smart',
  accountIconMode: 'brand',
  uiReferenceEnabled: true,
  uiReferenceShortcut: null,
  sidebarWidth: 260,
  listWidth: 360,
  sidebarCollapsed: false,
  sortNewest: true,
  sidebarSections: { allAccounts: true, accountList: true },
  expandedSidebarGroups: [],
  expandedSidebarCategories: [],
  expandedSidebarAccounts: [],
}

export function fromApiPreferences(value: UserPreferencesOut): UiPreferences {
  const sections = value.sidebar_sections
  return {
    hideCodes: value.hide_codes ?? DEFAULT_PREFERENCES.hideCodes,
    theme: value.theme ?? DEFAULT_PREFERENCES.theme,
    mailBodyDarkMode: value.mail_body_dark_mode ?? DEFAULT_PREFERENCES.mailBodyDarkMode,
    accountIconMode: value.account_icon_mode ?? DEFAULT_PREFERENCES.accountIconMode,
    uiReferenceEnabled: value.ui_reference_enabled ?? DEFAULT_PREFERENCES.uiReferenceEnabled,
    uiReferenceShortcut: value.ui_reference_shortcut
      ? {
          code: value.ui_reference_shortcut.code,
          ctrl: Boolean(value.ui_reference_shortcut.ctrl),
          meta: Boolean(value.ui_reference_shortcut.meta),
          shift: Boolean(value.ui_reference_shortcut.shift),
          alt: Boolean(value.ui_reference_shortcut.alt),
        }
      : null,
    sidebarWidth: value.sidebar_width ?? DEFAULT_PREFERENCES.sidebarWidth,
    listWidth: value.list_width ?? DEFAULT_PREFERENCES.listWidth,
    sidebarCollapsed: value.sidebar_collapsed ?? DEFAULT_PREFERENCES.sidebarCollapsed,
    sortNewest: value.sort_newest ?? DEFAULT_PREFERENCES.sortNewest,
    sidebarSections: {
      allAccounts: sections?.all_accounts ?? DEFAULT_PREFERENCES.sidebarSections.allAccounts,
      accountList: sections?.account_list ?? DEFAULT_PREFERENCES.sidebarSections.accountList,
    },
    expandedSidebarGroups: [...(value.expanded_sidebar_groups ?? [])],
    expandedSidebarCategories: [...(value.expanded_sidebar_categories ?? [])],
    expandedSidebarAccounts: [...(value.expanded_sidebar_accounts ?? [])],
  }
}

export function toApiPreferencesPatch(patch: UiPreferencesPatch): UserPreferencesPatchIn {
  const out: UserPreferencesPatchIn = {}
  if (Object.prototype.hasOwnProperty.call(patch, 'hideCodes')) out.hide_codes = patch.hideCodes
  if (Object.prototype.hasOwnProperty.call(patch, 'theme')) out.theme = patch.theme
  if (Object.prototype.hasOwnProperty.call(patch, 'mailBodyDarkMode')) out.mail_body_dark_mode = patch.mailBodyDarkMode
  if (Object.prototype.hasOwnProperty.call(patch, 'accountIconMode')) out.account_icon_mode = patch.accountIconMode
  if (Object.prototype.hasOwnProperty.call(patch, 'uiReferenceEnabled')) out.ui_reference_enabled = patch.uiReferenceEnabled
  if (Object.prototype.hasOwnProperty.call(patch, 'uiReferenceShortcut')) {
    const shortcut = patch.uiReferenceShortcut
    out.ui_reference_shortcut = shortcut
      ? { code: shortcut.code, ctrl: shortcut.ctrl, meta: shortcut.meta, shift: shortcut.shift, alt: shortcut.alt }
      : null
  }
  if (Object.prototype.hasOwnProperty.call(patch, 'sidebarWidth')) out.sidebar_width = patch.sidebarWidth
  if (Object.prototype.hasOwnProperty.call(patch, 'listWidth')) out.list_width = patch.listWidth
  if (Object.prototype.hasOwnProperty.call(patch, 'sidebarCollapsed')) out.sidebar_collapsed = patch.sidebarCollapsed
  if (Object.prototype.hasOwnProperty.call(patch, 'sortNewest')) out.sort_newest = patch.sortNewest
  if (patch.sidebarSections) {
    const sections: NonNullable<UserPreferencesPatchIn['sidebar_sections']> = {}
    if (Object.prototype.hasOwnProperty.call(patch.sidebarSections, 'allAccounts')) {
      sections.all_accounts = patch.sidebarSections.allAccounts
    }
    if (Object.prototype.hasOwnProperty.call(patch.sidebarSections, 'accountList')) {
      sections.account_list = patch.sidebarSections.accountList
    }
    out.sidebar_sections = sections
  }
  if (Object.prototype.hasOwnProperty.call(patch, 'expandedSidebarGroups')) {
    out.expanded_sidebar_groups = [...(patch.expandedSidebarGroups ?? [])]
  }
  if (Object.prototype.hasOwnProperty.call(patch, 'expandedSidebarCategories')) {
    out.expanded_sidebar_categories = [...(patch.expandedSidebarCategories ?? [])]
  }
  if (Object.prototype.hasOwnProperty.call(patch, 'expandedSidebarAccounts')) {
    out.expanded_sidebar_accounts = [...(patch.expandedSidebarAccounts ?? [])]
  }
  return out
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value && typeof value === 'object' && !Array.isArray(value))
}

function validTheme(value: unknown): value is PreferenceTheme {
  return value === 'system' || value === 'light' || value === 'dark'
}

function validBodyDarkMode(value: unknown): value is MailBodyDarkMode {
  return value === 'smart' || value === 'original'
}

function validAccountIconMode(value: unknown): value is AccountIconMode {
  return value === 'none' || value === 'brand' || value === 'initials'
}

function validWidth(value: unknown, min: number, max: number): value is number {
  return typeof value === 'number' && Number.isFinite(value) && value >= min && value <= max
}

function validIdentifierList(value: unknown): value is string[] {
  return Array.isArray(value) && value.length <= 1000 && value.every(item =>
    typeof item === 'string' && item.length >= 1 && item.length <= 128,
  )
}

function validShortcut(value: unknown): value is Shortcut {
  return isRecord(value) && typeof value.code === 'string' && value.code.length >= 1 && value.code.length <= 64 &&
    typeof value.ctrl === 'boolean' && typeof value.meta === 'boolean' &&
    typeof value.shift === 'boolean' && typeof value.alt === 'boolean'
}

export function readLegacyPreferences(): UiPreferencesPatch {
  if (typeof localStorage === 'undefined') return {}
  let parsed: unknown
  try {
    parsed = JSON.parse(localStorage.getItem('mail-ui-storage') || 'null')
  } catch {
    return {}
  }
  if (!isRecord(parsed) || !isRecord(parsed.state)) return {}
  const state = parsed.state
  const patch: UiPreferencesPatch = {}
  if (typeof state.hideCodes === 'boolean') patch.hideCodes = state.hideCodes
  if (validTheme(state.theme)) patch.theme = state.theme
  if (validBodyDarkMode(state.mailBodyDarkMode)) patch.mailBodyDarkMode = state.mailBodyDarkMode
  if (validAccountIconMode(state.accountIconMode)) patch.accountIconMode = state.accountIconMode
  if (typeof state.uiReferenceEnabled === 'boolean') patch.uiReferenceEnabled = state.uiReferenceEnabled
  if (Object.prototype.hasOwnProperty.call(state, 'uiReferenceShortcut')) {
    if (state.uiReferenceShortcut === null || validShortcut(state.uiReferenceShortcut)) {
      patch.uiReferenceShortcut = state.uiReferenceShortcut
    }
  }
  if (validWidth(state.sidebarWidth, 180, 420)) patch.sidebarWidth = Math.round(state.sidebarWidth)
  if (validWidth(state.listWidth, 260, 560)) patch.listWidth = Math.round(state.listWidth)
  if (typeof state.sidebarCollapsed === 'boolean') patch.sidebarCollapsed = state.sidebarCollapsed
  if (typeof state.sortNewest === 'boolean') patch.sortNewest = state.sortNewest
  if (isRecord(state.sidebarSections)) {
    const sections: Partial<UiPreferences['sidebarSections']> = {}
    if (typeof state.sidebarSections.allAccounts === 'boolean') sections.allAccounts = state.sidebarSections.allAccounts
    if (typeof state.sidebarSections.accountList === 'boolean') sections.accountList = state.sidebarSections.accountList
    if (Object.keys(sections).length) patch.sidebarSections = sections
  }
  if (validIdentifierList(state.expandedSidebarGroups)) patch.expandedSidebarGroups = [...state.expandedSidebarGroups]
  if (validIdentifierList(state.expandedSidebarCategories)) patch.expandedSidebarCategories = [...state.expandedSidebarCategories]
  if (validIdentifierList(state.expandedSidebarAccounts)) patch.expandedSidebarAccounts = [...state.expandedSidebarAccounts]
  return patch
}

type PreferenceTransport = (patch: UiPreferencesPatch) => Promise<UiPreferences>

let transport: PreferenceTransport | null = null
let onError: ((message: string) => void) | null = null
let onSuccess: (() => void) | null = null
let reloadPreferences: (() => Promise<void>) | null = null
let pendingPatch: UiPreferencesPatch = {}
let flushPromise: Promise<void> | null = null
let scheduled = false
let generation = 0

function mergePatches(base: UiPreferencesPatch, next: UiPreferencesPatch): UiPreferencesPatch {
  const merged: UiPreferencesPatch = { ...base, ...next }
  if (base.sidebarSections || next.sidebarSections) {
    merged.sidebarSections = { ...base.sidebarSections, ...next.sidebarSections }
  }
  return merged
}

export function configurePreferenceSync(options: {
  transport: PreferenceTransport
  onError: (message: string) => void
  onSuccess: () => void
}): void {
  transport = options.transport
  onError = options.onError
  onSuccess = options.onSuccess
  if (Object.keys(pendingPatch).length > 0) scheduleFlush()
}

export function configurePreferenceRetry(reload: (() => Promise<void>) | null): void {
  reloadPreferences = reload
}

export function resetPreferenceSync(): void {
  generation += 1
  transport = null
  onError = null
  onSuccess = null
  reloadPreferences = null
  pendingPatch = {}
  flushPromise = null
  scheduled = false
}

export function queuePreferencePatch(patch: UiPreferencesPatch): void {
  pendingPatch = mergePatches(pendingPatch, patch)
  if (transport) scheduleFlush()
}

function scheduleFlush(): void {
  if (scheduled || flushPromise || !transport) return
  scheduled = true
  queueMicrotask(() => {
    scheduled = false
    if (!flushPromise && transport) void flushPreferences()
  })
}

export function flushPreferences(): Promise<void> {
  if (flushPromise) return flushPromise
  const currentGeneration = generation
  flushPromise = (async () => {
    while (transport && generation === currentGeneration && Object.keys(pendingPatch).length > 0) {
      const batch = pendingPatch
      pendingPatch = {}
      try {
        await transport(batch)
        if (generation !== currentGeneration) return
        onSuccess?.()
      } catch (err) {
        if (generation !== currentGeneration) return
        pendingPatch = mergePatches(batch, pendingPatch)
        const message = err instanceof Error ? err.message : String(err)
        onError?.(message || '偏好保存失败')
        break
      }
    }
  })().finally(() => {
    if (generation === currentGeneration) flushPromise = null
  })
  return flushPromise
}

export function applyPendingPreferences(preferences: UiPreferences): UiPreferences {
  if (Object.keys(pendingPatch).length === 0) return preferences
  return mergePreferenceState(preferences, pendingPatch)
}

function mergePreferenceState(preferences: UiPreferences, patch: UiPreferencesPatch): UiPreferences {
  const { sidebarSections, ...rest } = patch
  return {
    ...preferences,
    ...rest,
    sidebarSections: sidebarSections
      ? { ...preferences.sidebarSections, ...sidebarSections }
      : preferences.sidebarSections,
  }
}

export function retryPreferences(): void {
  if (!transport) {
    if (reloadPreferences) void reloadPreferences()
    return
  }
  if (Object.keys(pendingPatch).length > 0) {
    scheduleFlush()
    return
  }
  if (reloadPreferences) void reloadPreferences()
}
