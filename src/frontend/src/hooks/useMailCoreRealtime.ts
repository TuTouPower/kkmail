import { useEffect } from 'react'
import { subscribeMailCoreStream } from '../api/sseStream'
import { invalidateMailListQueries, invalidateMailStatsQueries, patchCachedMailByIds, queryClient, queryKeys, removeCachedMailByIds, type MailItem, } from '../api/queries'
import { UNAUTHORIZED_EVENT } from '../api/client'
export const MAIL_CORE_INBOX_INVALIDATE_EVENTS = new Set([
  'account.updated',
  'message.upserted',
  'message.removed',
  'folder.stats_updated',
  'remote_operation.updated',
  'client.resync_hint',
  'sync.completed',
])
const ARCHIVE_DETAIL_INVALIDATE_EVENTS = new Set([ 'archive.progress', 'archive.completed', 'archive.paused_quota', ])
export function shouldInvalidateMailCoreInbox(eventType: string): boolean {
  return MAIL_CORE_INBOX_INVALIDATE_EVENTS.has(eventType)
}
export function extractMessageIds(data: unknown): string[] {
  if (!data) return []
  if (typeof data === 'string') return [data]
  if (typeof data === 'object') {
    const obj = data as Record<string, unknown>
    const ids = new Set<string>()
    let primaryId: string | null = null
    if (typeof obj.message_id === 'string' && obj.message_id) primaryId = obj.message_id
    else if (typeof obj.id === 'string' && obj.id) primaryId = obj.id
    if (primaryId) ids.add(primaryId)
    if (Array.isArray(obj.message_ids)) { for (const id of obj.message_ids) { if (typeof id === 'string' && id) ids.add(id) } }
    return [...ids]
  }
  return []
}
export const REALTIME_THROTTLE_MS = 150
type VerificationLocation = { folder_id?: unknown; role?: unknown }
type VerificationRecord = { id?: unknown; account_id?: unknown; locations?: VerificationLocation[] }
type VerificationPage = { items?: VerificationRecord[] }
type VerificationPages = { pages?: VerificationPage[] }
const ELIGIBLE_CODE_ROLES = new Set(['inbox', 'archive', 'other', 'junk'])
function eventObject(data: unknown): Record<string, unknown> {
  return data && typeof data === 'object' ? data as Record<string, unknown> : {}
}
function archiveAdvanced(data: unknown): boolean {
  const payload = eventObject(data)
  return payload.state === 'archive_complete' || Number(payload.completed) > 0
}
export function shouldInvalidateVerification(eventType: string, data: unknown): boolean {
  if (eventType === 'message.removed' || eventType === 'message.upserted' ||
    eventType === 'account.updated' || eventType === 'client.resync_hint') return true
  if (eventType === 'archive.progress' || eventType === 'archive.completed') {
    return archiveAdvanced(data)
  }
  if (eventType !== 'folder.stats_updated') return false
  const payload = eventObject(data)
  return payload.folder_removed === true || Number(payload.reconcile_deleted) > 0
}
function filterVerificationCache(qc: typeof queryClient, events: Array<{ type: string; data: unknown }>) {
  const setter = (qc as unknown as {
    setQueriesData?: (filters: { queryKey: readonly unknown[] }, updater: (old: unknown) => unknown) => unknown
  }).setQueriesData
  if (typeof setter !== 'function') return
  const removedIds = new Set<string>()
  const terminalAccounts = new Set<string>()
  const removedFolders = new Set<string>()
  for (const event of events) {
    const payload = eventObject(event.data)
    if (event.type === 'message.removed') {
      for (const id of extractMessageIds(event.data)) removedIds.add(id)
    } else if (event.type === 'archive.progress' || event.type === 'archive.completed') {
      if (payload.state !== 'archive_complete') continue
      for (const id of extractMessageIds(event.data)) removedIds.add(id)
    } else if (event.type === 'account.updated') {
      const accountId = typeof payload.account_id === 'string' ? payload.account_id : ''
      if (accountId && (payload.deleted === true || payload.sync_enabled === false)) {
        terminalAccounts.add(accountId)
      }
    } else if (event.type === 'folder.stats_updated') {
      const folderId = typeof payload.folder_id === 'string' ? payload.folder_id : ''
      if (folderId && payload.folder_removed === true) {
        removedFolders.add(folderId)
      }
    }
  }
  if (!removedIds.size && !terminalAccounts.size && !removedFolders.size) return
  setter.call(qc, { queryKey: queryKeys.verificationCodes }, (old: unknown) => {
    const data = old as VerificationPages | undefined
    if (!data || !Array.isArray(data.pages)) return old
    let changed = false
    const pages = data.pages.map(page => {
      if (!Array.isArray(page?.items)) return page
      let pageChanged = false
      const items: VerificationRecord[] = []
      for (const record of page.items) {
        if (!record || typeof record !== 'object') { items.push(record); continue }
        if (removedIds.has(String(record.id ?? ''))) { pageChanged = true; continue }
        if (terminalAccounts.has(String(record.account_id ?? ''))) { pageChanged = true; continue }
        if (removedFolders.size > 0 && Array.isArray(record.locations)) {
          const remaining = record.locations.filter(location => !removedFolders.has(String(location.folder_id ?? '')))
          if (remaining.length !== record.locations.length) {
            const stillEligible = remaining.some(location => location.role === undefined ||
              ELIGIBLE_CODE_ROLES.has(String(location.role)))
            if (!stillEligible) { pageChanged = true; continue }
            pageChanged = true
            items.push({ ...record, locations: remaining })
            continue
          }
        }
        items.push(record)
      }
      if (items.length !== page.items.length) pageChanged = true
      if (!pageChanged) return page
      changed = true
      return { ...page, items }
    })
    return changed ? { ...data, pages } : old
  })
}
export function createThrottledInvalidator(qc: typeof queryClient, delayMs = REALTIME_THROTTLE_MS) {
  let timer: ReturnType<typeof setTimeout> | null = null
  let invalidateMailLists = false
  let invalidateMailStats = false
  let invalidateAccounts = false
  let invalidateAllDetails = false
  let verificationEvents: Array<{ type: string; data: unknown }> = []
  const detailIdsToInvalidate = new Set<string>()
  function flush() {
    if (timer !== null) {
      clearTimeout(timer)
      timer = null
    }
    if (verificationEvents.length > 0) {
      const events = verificationEvents
      verificationEvents = []
      filterVerificationCache(qc, events)
      const key = queryKeys.verificationCodes
      const cancel = (qc as Partial<typeof queryClient>).cancelQueries
      if (typeof cancel === 'function') {
        void cancel.call(qc, { queryKey: key }).then(() => qc.invalidateQueries({ queryKey: key }))
      } else {
        void qc.invalidateQueries({ queryKey: key })
      }
    }
    if (invalidateAccounts) {
      invalidateAccounts = false
      invalidateMailLists = false
      invalidateMailStats = false
      void Promise.all([
        qc.invalidateQueries({ queryKey: queryKeys.accounts }),
        qc.invalidateQueries({ queryKey: queryKeys.groups }),
        qc.invalidateQueries({ queryKey: queryKeys.sidebarLayout }),
      ]).then(() => Promise.all([
        invalidateMailListQueries(qc),
        invalidateMailStatsQueries(qc),
      ]))
    } else {
      if (invalidateMailLists) {
        invalidateMailLists = false
        void invalidateMailListQueries(qc)
      }
      if (invalidateMailStats) {
        invalidateMailStats = false
        void invalidateMailStatsQueries(qc)
      }
    }
    if (invalidateAllDetails) {
      invalidateAllDetails = false
      detailIdsToInvalidate.clear()
      void qc.invalidateQueries({ queryKey: ['detail', 'mail-core'] })
    } else if (detailIdsToInvalidate.size > 0) {
      const ids = Array.from(detailIdsToInvalidate)
      detailIdsToInvalidate.clear()
      for (const id of ids) {
        void qc.invalidateQueries({ queryKey: ['detail', 'mail-core', id] })
      }
    }
  }
  function schedule() {
    if (timer === null) { timer = setTimeout(flush, delayMs) }
  }
  function handleEvent(type: string, data: unknown) {
    let scheduled = false
    if (shouldInvalidateVerification(type, data)) {
      verificationEvents.push({ type, data })
    }
    if (type === 'client.resync_hint') {
      invalidateAccounts = true
      invalidateMailLists = true
      invalidateMailStats = true
      invalidateAllDetails = true
      scheduled = true
    } else if (type === 'account.updated') {
      invalidateAccounts = true
      scheduled = true
    } else if (shouldInvalidateMailCoreInbox(type)) {
      invalidateMailLists = true
      if (type === 'folder.stats_updated' || type === 'sync.completed') {
        invalidateMailStats = true
      }
      scheduled = true
    }
    if (type === 'message.upserted' || type === 'message.removed') {
      const ids = extractMessageIds(data)
      if (ids.length) {
        if (qc === queryClient) {
          if (type === 'message.removed') {
            removeCachedMailByIds(ids)
          } else if (data && typeof data === 'object') {
            const obj = data as Record<string, unknown>
            const patch: Partial<MailItem> = {}
            if (typeof obj.is_read === 'boolean') patch.is_read = obj.is_read
            if (typeof obj.is_flagged === 'boolean') patch.is_flagged = obj.is_flagged
            if (Object.keys(patch).length > 0) patchCachedMailByIds(ids, patch)
          }
        }
        for (const id of ids) detailIdsToInvalidate.add(id)
      } else {
        invalidateAllDetails = true
      }
      scheduled = true
    }
    if (ARCHIVE_DETAIL_INVALIDATE_EVENTS.has(type)) {
      const ids = extractMessageIds(data)
      if (ids.length) { for (const id of ids) detailIdsToInvalidate.add(id) } else { invalidateAllDetails = true }
      scheduled = true
    }
    if (scheduled) { schedule() }
  }
  function cancel() {
    if (timer !== null) {
      clearTimeout(timer)
      timer = null
    }
    detailIdsToInvalidate.clear()
    invalidateMailLists = false
    invalidateMailStats = false
    invalidateAccounts = false
    invalidateAllDetails = false
    verificationEvents = []
  }
  function handleRecovery() {
    handleEvent('client.resync_hint', null)
  }
  return { handleEvent, handleRecovery, flush, cancel, }
}
export function useMailCoreRealtime(enabled: boolean): void {
  useEffect(() => {
    if (!enabled) return
    let hasConnectedOnce = false
    let isReconnecting = false
    const throttler = createThrottledInvalidator(queryClient)
    const onOnline = () => { throttler.handleRecovery() }
    const onVisibilityChange = () => { if (document.visibilityState === 'visible') { throttler.handleRecovery() } }
    window.addEventListener('online', onOnline)
    document.addEventListener('visibilitychange', onVisibilityChange)
    const unsubscribe = subscribeMailCoreStream(
      (type, data) => {
        if (isReconnecting) {
          isReconnecting = false
          throttler.handleRecovery()
        }
        throttler.handleEvent(type, data)
      },
      {
        onOpen: () => {
          if (hasConnectedOnce || isReconnecting) { throttler.handleRecovery() }
          hasConnectedOnce = true
          isReconnecting = false
        },
        onError: () => {
          isReconnecting = true
        },
        onUnauthorized: (status) => {
          console.warn(`[SSE] Unauthorized stream access (${status}), stopping reconnect.`)
          window.dispatchEvent(new Event(UNAUTHORIZED_EVENT))
        },
        onVisibilityRecovery: () => {
          throttler.handleRecovery()
        },
      },
    )
    return () => {
      window.removeEventListener('online', onOnline)
      document.removeEventListener('visibilitychange', onVisibilityChange)
      unsubscribe()
      throttler.cancel()
    }
  }, [enabled])
}
