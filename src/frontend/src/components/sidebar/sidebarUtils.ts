import { useEffect, type RefObject } from 'react'
import {
  Archive,
  Bookmark,
  FileText,
  Folder as FolderIcon,
  Inbox,
  MailOpen,
  Send,
  ShieldAlert,
  Star,
  Trash2,
} from 'lucide-react'
import { apiRequest, type AccountSummary } from '../../api/client'
import type { AccountFolderStatsOut } from '../../api/schemaTypes'
import type { FavoriteCategory } from '../../store/mailStore'

const ROLE_PRIORITY: Record<string, number> = {
  inbox: 1,
  flagged: 2,
  important: 3,
  sent: 4,
  drafts: 5,
  archive: 6,
  all: 7,
  junk: 8,
  trash: 9,
}

export function getRolePriority(role: string): number {
  return ROLE_PRIORITY[role] ?? 10
}

export function getStandardName(role: string, rawName: string): string {
  switch (role) {
    case 'inbox':
      return '收件箱'
    case 'sent':
      return '已发送'
    case 'drafts':
      return '草稿箱'
    case 'trash':
      return '废纸篓'
    case 'junk':
      return '垃圾邮件'
    case 'archive':
      return '归档'
    case 'all':
      return '所有邮件'
    case 'flagged':
      return '已加星标'
    case 'important':
      return '重要邮件'
    default:
      return rawName.startsWith('[Gmail]/') ? rawName.slice('[Gmail]/'.length) : rawName
  }
}

export function getFolderIcon(role: string) {
  switch (role) {
    case 'inbox':
      return Inbox
    case 'flagged':
      return Star
    case 'important':
      return Bookmark
    case 'sent':
      return Send
    case 'drafts':
      return FileText
    case 'trash':
      return Trash2
    case 'junk':
      return ShieldAlert
    case 'archive':
    case 'all':
      return Archive
    default:
      return FolderIcon
  }
}

export async function fetchAccountFolders(accountId: string, signal?: AbortSignal): Promise<number | null> {
  const res = await apiRequest<AccountFolderStatsOut>(
    `/api/mail/accounts/${encodeURIComponent(accountId)}/folder-stats`,
    { signal },
  )
  const folders = res.folders
  const inboxFolders = folders.filter((folder) => folder.role === 'inbox' && folder.selectable !== false)
  if (!inboxFolders.length || inboxFolders.some((folder) => folder.unread_count == null)) return null
  return inboxFolders.reduce((sum, folder) => sum + (folder.unread_count || 0), 0)
}

export const CATEGORY_ITEMS: Array<{ category: FavoriteCategory; label: string; icon: typeof Inbox }> = [
  { category: 'inbox', label: '所有收件箱', icon: Inbox },
  { category: 'unread', label: '所有未读', icon: MailOpen },
  { category: 'sent', label: '已发邮件', icon: Send },
  { category: 'drafts', label: '草稿箱', icon: FileText },
  { category: 'trash', label: '废纸篓', icon: Trash2 },
  { category: 'junk', label: '垃圾邮件', icon: ShieldAlert },
]

export type SidebarLayout = {
  groupIds: string[]
  masterIds: string[]
  ungroupedIds: string[]
  groupAccountIds: Record<string, string[]>
}

export type DragPayload =
  | { type: 'account'; accountId: string; sourceGroupId: string | null; sourceList: 'master' | 'group' }
  | { type: 'group'; groupId: string }

export function matchesAccountSearch(account: AccountSummary, value: string): boolean {
  const query = value.trim().toLowerCase()
  if (!query) return true
  const email = account.email.toLowerCase()
  const domain = email.slice(email.lastIndexOf('@') + 1)
  if (
    email.includes(query) ||
    domain.includes(query) ||
    (account.display_name || '').toLowerCase().includes(query)
  ) {
    return true
  }
  const recipients = account.recipient_addresses || []
  return recipients.some((recipient) => {
    const lower = recipient.toLowerCase()
    const rDomain = lower.slice(lower.lastIndexOf('@') + 1)
    return lower.includes(query) || rDomain.includes(query)
  })
}

export function moveBefore(ids: string[], movedId: string, targetId?: string): string[] {
  const next = ids.filter((id) => id !== movedId)
  const targetIndex = targetId ? next.indexOf(targetId) : -1
  next.splice(targetIndex < 0 ? next.length : targetIndex, 0, movedId)
  return next
}

export function sameMembership(a: SidebarLayout, b: SidebarLayout): boolean {
  const groups = new Set([...Object.keys(a.groupAccountIds), ...Object.keys(b.groupAccountIds)])
  const sameIds = (left: string[], right: string[]) => {
    if (left.length !== right.length) return false
    const leftIds = new Set(left)
    const rightIds = new Set(right)
    return leftIds.size === left.length && rightIds.size === right.length && [...leftIds].every((id) => rightIds.has(id))
  }
  if (!sameIds(a.ungroupedIds, b.ungroupedIds)) return false
  return [...groups].every((id) => sameIds(a.groupAccountIds[id] || [], b.groupAccountIds[id] || []))
}

export type AccountHealthNotice = { text: string; error: boolean }

export function accountHealthNotice(account: AccountSummary): AccountHealthNotice | null {
  if (account.credential_state === 'invalid') {
    return { text: '凭据已失效，请重新授权或检查账户设置', error: true }
  }
  if (account.connectivity_state === 'unreachable') {
    return { text: '网络连接不可用，系统正在重试', error: true }
  }
  if (account.connectivity_state === 'degraded') {
    return { text: '网络异常，正在重试', error: false }
  }
  return null
}

export function useScopedSearchDismiss({
  open,
  containerRef,
  triggerRef,
  onClose,
}: {
  open: boolean
  containerRef: RefObject<HTMLElement | null>
  triggerRef: RefObject<HTMLElement | null>
  onClose: (restoreFocus: boolean) => void
}) {
  useEffect(() => {
    if (!open) return
    function isInside(target: EventTarget | null): boolean {
      if (!(target instanceof Node)) return false
      if (containerRef.current?.contains(target)) return true
      if (triggerRef.current?.contains(target)) return true
      return false
    }
    function handleDeferredNavClick(event: MouseEvent) {
      document.removeEventListener('click', handleDeferredNavClick, true)
      const target = event.target as HTMLElement | null
      if (isInside(target)) return
      if (
        target?.closest?.('.tree-account-search') ||
        target?.closest?.('[data-search-toggle-group-id]') ||
        target?.closest?.('[aria-label="搜索账号列表"]')
      ) {
        return
      }
      requestAnimationFrame(() => onClose(false))
    }
    function handlePointerDown(event: PointerEvent) {
      const target = event.target as HTMLElement | null
      const path = event.composedPath ? event.composedPath() : []
      const inPath = path.some((el) => el === containerRef.current || el === triggerRef.current)
      if (inPath || isInside(target)) return
      if (
        target?.closest?.('.tree-account-search') ||
        target?.closest?.('[data-search-toggle-group-id]') ||
        target?.closest?.('[aria-label="搜索账号列表"]')
      ) {
        return
      }
      if (target?.closest?.('.tree-nav-row')) {
        document.addEventListener('click', handleDeferredNavClick, true)
        return
      }
      onClose(false)
    }
    function handleFocusOut(event: FocusEvent) {
      if (!isInside(event.target)) return
      const related = event.relatedTarget as HTMLElement | null
      if (related && isInside(related)) return
      if (
        related?.closest?.('.tree-account-search') ||
        related?.closest?.('[data-search-toggle-group-id]') ||
        related?.closest?.('[aria-label="搜索账号列表"]')
      ) {
        return
      }
      if (related?.closest?.('.tree-nav-row')) return
      if (related) {
        onClose(false)
        return
      }
      requestAnimationFrame(() => {
        if (!containerRef.current) return
        const active = document.activeElement as HTMLElement | null
        if (active && isInside(active)) return
        if (
          active?.closest?.('.tree-account-search') ||
          active?.closest?.('[data-search-toggle-group-id]') ||
          active?.closest?.('[aria-label="搜索账号列表"]')
        ) {
          return
        }
        onClose(false)
      })
    }
    document.addEventListener('pointerdown', handlePointerDown, true)
    document.addEventListener('focusout', handleFocusOut, true)
    return () => {
      document.removeEventListener('pointerdown', handlePointerDown, true)
      document.removeEventListener('focusout', handleFocusOut, true)
      document.removeEventListener('click', handleDeferredNavClick, true)
    }
  }, [open, containerRef, triggerRef, onClose])
}
