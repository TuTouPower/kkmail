import { useMemo, type ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { MailOpen } from 'lucide-react'
import { motion } from 'motion/react'
import { apiRequest, type AccountSummary } from '../../api/client'
import type { AccountFolderStatsItemOut, AccountFolderStatsOut } from '../../api/schemaTypes'
import { RollingNumber } from '../../design-system/motion'
import { EASE_OUT_QUINT, IS_TEST_ENV } from '../../design-system/motionTokens'
import { useMailStore } from '../../store/mailStore'
import { accountHealthNotice, getFolderIcon, getRolePriority, getStandardName } from './sidebarUtils'

export interface AccountFolderTreeProps {
  accountId: string
  accountEmail: string
  unreadCount: number | null | undefined
  account: AccountSummary
}

export function AccountFolders({ accountId, accountEmail, unreadCount, account }: AccountFolderTreeProps) {
  const view = useMailStore((s) => s.view)
  const setView = useMailStore((s) => s.setView)
  const setListFilter = useMailStore((s) => s.setListFilter)

  const foldersQuery = useQuery({
    queryKey: ['mail-core', 'account-folders', accountId],
    queryFn: async ({ signal }) => {
      const response = await apiRequest<AccountFolderStatsOut>(
        `/api/mail/accounts/${encodeURIComponent(accountId)}/folder-stats`,
        { signal },
      )
      return response.folders || []
    },
  })

  const folders = useMemo(() => foldersQuery.data || [], [foldersQuery.data])

  const folderDisplayNames = useMemo(() => {
    const groups = new Map<string, AccountFolderStatsItemOut[]>()
    for (const folder of folders) {
      const role = folder.role || 'other'
      const rawName = folder.name || folder.remote_id || folder.folder_id || ''
      const displayBase = getStandardName(role, rawName)
      const groupKey = JSON.stringify([role, displayBase])
      const group = groups.get(groupKey) || []
      group.push(folder)
      groups.set(groupKey, group)
    }
    const names = new Map<string, string>()
    for (const group of groups.values()) {
      const first = group[0]
      const role = first.role || 'other'
      const displayBase = getStandardName(role, first.name || first.remote_id || first.folder_id || '')
      const sameNameGroups = new Map<string, AccountFolderStatsItemOut[]>()
      for (const folder of group) {
        const rawName = folder.name || folder.remote_id || folder.folder_id || ''
        const sameName = sameNameGroups.get(rawName) || []
        sameName.push(folder)
        sameNameGroups.set(rawName, sameName)
      }
      for (const [rawName, sameNameFolders] of sameNameGroups) {
        const suffixes = new Map<string, string>()
        if (sameNameFolders.length > 1) {
          const ordered = [...sameNameFolders].sort((a, b) => (a.folder_id || '').localeCompare(b.folder_id || ''))
          ordered.forEach((folder, index) => suffixes.set(folder.folder_id, ` #${index + 1}`))
        }
        for (const folder of sameNameFolders) {
          const displayName =
            group.length > 1 ? `${displayBase} · ${rawName}${suffixes.get(folder.folder_id) || ''}` : displayBase
          names.set(folder.folder_id, displayName)
        }
      }
    }
    return names
  }, [folders])

  if (foldersQuery.isLoading) {
    return (
      <div className="tree-folder-status" style={{ paddingLeft: '90px' }}>
        正在加载文件夹…
      </div>
    )
  }

  if (foldersQuery.isError || !foldersQuery.data) {
    return (
      <div className="tree-folder-status tree-error" style={{ paddingLeft: '90px' }}>
        文件夹加载失败{' '}
        <button className="tree-retry" type="button" onClick={() => void foldersQuery.refetch()}>
          重试
        </button>
      </div>
    )
  }

  const notice = accountHealthNotice(account)
  if (folders.length === 0) {
    if (notice) {
      return (
        <div
          className={`tree-folder-status${notice.error ? ' tree-error' : ''}`}
          role="status"
          style={{ paddingLeft: '90px' }}
        >
          {notice.text}
        </div>
      )
    }
    return (
      <div className="tree-folder-status" style={{ paddingLeft: '90px' }}>
        暂无文件夹
      </div>
    )
  }

  const folderMap = new Map(folders.filter((folder) => folder.remote_id).map((folder) => [folder.remote_id!, folder]))
  const childrenMap = new Map<string, AccountFolderStatsItemOut[]>()
  const roots: AccountFolderStatsItemOut[] = []

  for (const folder of foldersQuery.data) {
    const remoteIdLower = (folder.remote_id || '').toLowerCase()
    if (remoteIdLower === '[gmail]' && (folder.selectable === false || folder.role === 'other')) {
      continue
    }
    const parentRemoteId = folder.parent_remote_id
    const isDirectGmailChild = (parentRemoteId || '').toLowerCase() === '[gmail]'
    if (parentRemoteId && folderMap.has(parentRemoteId) && !isDirectGmailChild) {
      const children = childrenMap.get(parentRemoteId) || []
      children.push(folder)
      childrenMap.set(parentRemoteId, children)
    } else {
      roots.push(folder)
    }
  }

  function hasInbox(folder: AccountFolderStatsItemOut): boolean {
    if (folder.role === 'inbox') return true
    const children = folder.remote_id ? childrenMap.get(folder.remote_id) || [] : []
    return children.some(hasInbox)
  }

  const inboxRoots = roots.filter(hasInbox)
  const otherRoots = roots.filter((folder) => !hasInbox(folder))

  const renderTree = (items: AccountFolderStatsItemOut[], level = 0): ReactNode =>
    [...items]
      .sort((a, b) => {
        const roleA = a.role || 'other'
        const roleB = b.role || 'other'
        const priority = getRolePriority(roleA) - getRolePriority(roleB)
        return priority || (a.name || '').localeCompare(b.name || '', 'zh-CN')
      })
      .map((folder) => {
        const role = folder.role || 'other'
        const notSelectable = folder.selectable === false
        const rawName = folder.name || folder.remote_id || folder.folder_id || ''
        const displayBase = getStandardName(role, rawName)
        const displayName = folderDisplayNames.get(folder.folder_id) || displayBase
        const folderId = String(folder.folder_id || '')
        const active = view.type === 'folder' && view.accountId === accountId && view.folderId === folderId
        const children = folder.remote_id ? childrenMap.get(folder.remote_id) || [] : []
        const Icon = getFolderIcon(role)
        const depth = 2 + level
        return (
          <div key={folderId || folder.remote_id || folder.name} className="tree-folder-node">
            <button
              type="button"
              disabled={notSelectable}
              className={`tree-nav-row tree-folder-row ${active ? 'active' : ''}`}
              style={{ paddingLeft: `${depth * 24}px` }}
              onClick={() => {
                setView({
                  type: 'folder',
                  accountId,
                  email: accountEmail,
                  folderId,
                  folderName: displayName,
                  folderRole: role,
                })
                setListFilter('all')
              }}
              title={notSelectable ? `${displayName}（目录容器）` : displayName}
            >
              <span className="tree-disclosure-slot" aria-hidden="true" />
              <Icon size={16} aria-hidden="true" />
              <span className="tree-label">{displayName}</span>
              {!notSelectable &&
                (folder.unread_count === null ? (
                  <span className="side-count unread-badge unread-badge-unknown">-</span>
                ) : folder.unread_count ? (
                  <span className="side-count unread-badge">
                    <RollingNumber value={folder.unread_count} />
                  </span>
                ) : null)}
            </button>
            {children.length > 0 && renderTree(children, level + 1)}
          </div>
        )
      })

  const listContent = (
    <>
      {renderTree(inboxRoots)}
      <button
        type="button"
        className="tree-nav-row tree-folder-row"
        style={{ paddingLeft: '48px' }}
        onClick={() => {
          setView({ type: 'favorite', category: 'unread', accountId, email: accountEmail })
          setListFilter('unread')
        }}
      >
        <span className="tree-disclosure-slot" aria-hidden="true" />
        <MailOpen size={16} aria-hidden="true" />
        <span className="tree-label">未读邮件</span>
        {unreadCount === null ? (
          <span className="side-count unread-badge unread-badge-unknown">-</span>
        ) : unreadCount && unreadCount > 0 ? (
          <span className="side-count unread-badge">
            <RollingNumber value={unreadCount} />
          </span>
        ) : null}
      </button>
      {renderTree(otherRoots)}
    </>
  )

  return (
    <>
      {notice && (
        <div
          className={`tree-folder-status${notice.error ? ' tree-error' : ''}`}
          role="status"
          style={{ paddingLeft: '90px' }}
        >
          {notice.text}
        </div>
      )}
      {IS_TEST_ENV ? (
        <div className="tree-folder-list">{listContent}</div>
      ) : (
        <motion.div
          className="tree-folder-list"
          initial={{ opacity: 0, y: -3 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.14, ease: EASE_OUT_QUINT }}
        >
          {listContent}
        </motion.div>
      )}
    </>
  )
}
