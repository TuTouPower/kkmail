import { fetchGlobalStats } from './mailCore'
import { queryClient, queryKeys } from './queries'
import type { GlobalStatsOut } from './schemaTypes'

export interface SidebarStatsEntry {
  unread: number | null
  exempt: boolean
}

export interface SidebarStats {
  totalUnread: number | null
  byAccount: Map<string, SidebarStatsEntry>
}

export function globalFolderStatsQueryKey(accountIds: readonly string[], folderRole: string) {
  return [...queryKeys.statsForAccounts(accountIds), 'folders', folderRole] as const
}

/**
 * Single authoritative global statistics read. Both the sidebar and the
 * all-account message list consume this same query so a page load performs
 * exactly one `include_folders=true` aggregation.
 */
export function globalFolderStatsQueryOptions(accountIds: readonly string[], folderRole: string) {
  return {
    queryKey: globalFolderStatsQueryKey(accountIds, folderRole),
    queryFn: async ({ signal }: { signal: AbortSignal }): Promise<GlobalStatsOut> => {
      const response = await fetchGlobalStats(signal, undefined, folderRole, true)
      if (response.folder_stats_by_account) {
        for (const [accId, folders] of Object.entries(response.folder_stats_by_account)) {
          queryClient.setQueryData(['mail-core', 'account-folders', accId], folders)
        }
      }
      return response
    },
    enabled: accountIds.length > 0,
    retry: false,
  }
}

export function selectSidebarStats(
  response: GlobalStatsOut,
  accountIds: readonly string[],
): SidebarStats {
  const enabled = new Set(accountIds)
  const byAccount = new Map<string, SidebarStatsEntry>()
  let complete = true
  for (const entry of response.accounts) {
    if (!enabled.has(entry.account_id)) continue
    byAccount.set(entry.account_id, { unread: entry.unread_count, exempt: entry.fault_exempt })
  }
  for (const accountId of enabled) {
    if (!byAccount.has(accountId)) {
      byAccount.set(accountId, { unread: null, exempt: false })
      complete = false
    }
  }
  return { totalUnread: complete ? response.total_unread : null, byAccount }
}
