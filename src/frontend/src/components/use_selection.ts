import { useLayoutEffect, useRef, useState } from 'react'
import { flagOptimisticMany, invalidateMailListQueries, invalidateMailStatsQueries, removeCachedMailByIds, setReadOptimistic, type MailItem } from '../api/queries'
import { postMailCoreMessageTrash } from '../api/mailCore'
import { mutationLimiter } from '../lib/batch'
import { confirmAction } from '../lib/actions'
import { useMailStore } from '../store/mailStore'

type Action = '设为已读' | '设为未读' | '标星' | '取消标星' | '删除'

async function applyAction(items: MailItem[], action: Action): Promise<MailItem[]> {
  if (action === '删除') {
    const results = await Promise.allSettled(items.map((m) => mutationLimiter.run(async () => {
      const result = await postMailCoreMessageTrash(m.id)
      if (result.success === false) throw new Error('删除失败')
      return m.id
    })))
    const succeeded = items.filter((_, index) => results[index].status === 'fulfilled').map((m) => m.id)
    removeCachedMailByIds(succeeded)
    const { selectedKey, setSelectedKey } = useMailStore.getState()
    if (selectedKey && succeeded.includes(selectedKey)) setSelectedKey(null)
    return items.filter((_, index) => results[index].status === 'rejected')
  }
  if (action === '标星' || action === '取消标星') {
    return flagOptimisticMany(items, action === '标星', true)
  }
  const failed: MailItem[] = []
  await setReadOptimistic(items, action === '设为已读', true, failed)
  return failed
}

export function useSelection(visible: MailItem[], selectedIds: string[], scope: string) {
  const snapshots = useRef(new Map<string, MailItem>())
  const [updating, setUpdating] = useState(false)
  const [failed, setFailed] = useState<{ scope: string; action: Action; items: MailItem[] }>()
  const failures = failed?.scope === scope ? failed.items : []
  useLayoutEffect(() => {
    const rows = new Map(visible.map(m => [m.id, m]))
    const previous = snapshots.current
    const next = new Map<string, MailItem>()
    for (const id of selectedIds) {
      const m = rows.get(id) ?? previous.get(id)
      if (m) next.set(id, m)
    }
    snapshots.current = next
  }, [visible, selectedIds])

  async function applySelection(action: Action, retry?: MailItem) {
    const chosen = retry ? [retry] : [...snapshots.current.values()]
    if (!chosen.length || updating) return
    if (action === '删除' && !confirmAction(`将所选 ${chosen.length} 封邮件移到废纸篓？`)) return
    setUpdating(true)
    try {
      const rejected = await applyAction(chosen, action)
      await Promise.all([invalidateMailListQueries(), invalidateMailStatsQueries()])
      const state = useMailStore.getState()
      const remaining = retry ? failures.filter(m => m.id !== retry.id) : []
      setFailed({ scope, action, items: [...remaining, ...rejected] })
      if (state.selectedIds === selectedIds) {
        if (!retry) state.selectAll(rejected.map(m => m.id))
        else if (!rejected.length) state.selectAll(selectedIds.filter(id => id !== retry.id))
      }
    } finally { setUpdating(false) }
  }
  return { updating, failures, applySelection, clearFailures: () => setFailed(undefined),
    retryFailure: (m: MailItem) => failed && applySelection(failed.action, m) }
}
