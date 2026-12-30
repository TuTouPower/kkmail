import { useLayoutEffect, useRef, useState } from 'react'
import { flagOptimistic, invalidateMailListQueries, invalidateMailStatsQueries, removeCachedMail, setReadOptimistic, type MailItem } from '../api/queries'
import { postMailCoreMessageTrash } from '../api/mailCore'
import { confirmAction } from '../lib/actions'
import { useMailStore } from '../store/mailStore'

type Action = '设为已读' | '设为未读' | '标星' | '取消标星' | '删除'

async function change(m: MailItem, action: Action) {
  if (action === '删除') {
    const result = await postMailCoreMessageTrash(m.id)
    if (result.success === false) throw new Error('删除失败')
    removeCachedMail([m.id])
  } else if (action === '标星' || action === '取消标星') {
    await flagOptimistic(m, action === '标星', true)
  } else await setReadOptimistic([m], action === '设为已读', true)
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
      // Register every intent immediately in the existing per-message queues.
      const results = await Promise.allSettled(chosen.map(m => change(m, action)))
      const rejected = chosen.filter((_, index) => results[index].status === 'rejected')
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
