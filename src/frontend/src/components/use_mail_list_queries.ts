import { useMemo } from 'react'
import { useInfiniteQuery } from '@tanstack/react-query'
import { fetchMailCoreInbox, fetchMailCoreSearch, mailCoreToMailItem } from '../api/mailCore'
import { queryKeys, type MailItem } from '../api/queries'
import { hasMailId } from '../lib/mailKey'

export interface InboxPageData {
  items: MailItem[]
  next_cursor: string | null
}

export interface SearchPageData {
  items: MailItem[]
  next_cursor: string | null
  next_offset: number | null
  total: number
  unread_total: number | null
}

type SearchPageCursor = { cursor?: string; offset?: number }

const LIST_LIMIT = 100

export function useMailListQueries({
  searching,
  term,
  quickSender,
  listScope,
  accountId,
  groupId,
  folderId,
  folderRole,
  effectiveFilter,
  is_unread,
  is_flagged,
  sortOrder,
}: {
  searching: boolean
  term: string
  quickSender: boolean
  listScope: string
  accountId?: string
  groupId?: string
  folderId?: string
  folderRole: string
  effectiveFilter: string
  is_unread: boolean | undefined
  is_flagged: boolean | undefined
  sortOrder: 'asc' | 'desc'
}) {
  const inboxInfiniteQuery = useInfiniteQuery<InboxPageData, Error, { pages: InboxPageData[]; pageParams: (string | null)[] }, readonly unknown[], string | null>({
    queryKey: queryKeys.inbox(listScope, effectiveFilter, folderRole, sortOrder, folderId, groupId),
    queryFn: async ({ pageParam, signal }) => {
      const page = await fetchMailCoreInbox({
        limit: LIST_LIMIT,
        accountId,
        groupId,
        folder_id: folderId,
        is_read: is_unread,
        is_flagged: is_flagged,
        folder_role: folderId ? undefined : folderRole,
        sort_order: sortOrder,
        cursor: pageParam || undefined,
        signal,
      })
      return { items: page.items.filter(hasMailId).map(mailCoreToMailItem), next_cursor: page.next_cursor ?? null }
    },
    initialPageParam: null,
    getNextPageParam: (lastPage) => lastPage.next_cursor ?? null,
    enabled: !searching,
    retry: false,
  })
  const searchInfiniteQuery = useInfiniteQuery<SearchPageData, Error, { pages: SearchPageData[]; pageParams: SearchPageCursor[] }, readonly unknown[], SearchPageCursor>({
    queryKey: [...queryKeys.search(term, listScope, groupId, folderId, folderRole, effectiveFilter), ...(quickSender ? ['exact-sender'] : [])],
    queryFn: async ({ pageParam, signal }) => {
      const page = await fetchMailCoreSearch(term, {
        exactSender: quickSender,
        accountId,
        groupId,
        folderId,
        folderRole: folderId ? undefined : (folderRole !== 'inbox' ? folderRole : undefined),
        is_read: is_unread,
        is_flagged: is_flagged,
        cursor: pageParam.cursor,
        limit: LIST_LIMIT,
        offset: pageParam.offset ?? 0,
        signal,
      })
      return {
        items: page.items.filter(hasMailId).map(m => ({ ...mailCoreToMailItem(m), matchContext: page.contexts?.[m.id] })),
        next_cursor: page.next_cursor ?? null,
        next_offset: page.next_offset ?? null,
        total: page.total,
        unread_total: typeof page.unread_total === 'number' ? page.unread_total : null,
      }
    },
    initialPageParam: { offset: 0 },
    getNextPageParam: (lastPage) => {
      if (lastPage.next_cursor) return { cursor: lastPage.next_cursor, offset: lastPage.next_offset ?? 0 }
      if (lastPage.next_offset !== null && lastPage.next_offset !== undefined) return { offset: lastPage.next_offset }
      return null
    },
    enabled: searching,
    retry: false,
  })
  const active = searching ? searchInfiniteQuery : inboxInfiniteQuery
  const pages = active.data?.pages
  const raw: MailItem[] = useMemo(() => {
    const all = (pages ?? []).flatMap((p) => p.items)
    const seen = new Set<string>()
    const deduped: MailItem[] = []
    for (const item of all) {
      if (!seen.has(item.id)) {
        seen.add(item.id)
        deduped.push(item)
      }
    }
    return deduped
  }, [pages])
  return { inboxInfiniteQuery, searchInfiniteQuery, active, raw }
}
