import { canRemember } from '../lib/search_history'
import { useEffect, useRef, useState } from 'react'
import { useMailStore, type ViewState } from '../store/mailStore'
import { fetchAccounts, fetchGroups } from '../api/queries'
import { apiRequest } from '../api/client'
import type { AccountFolderStatsOut } from '../api/schemaTypes'

export function Highlight({ text, term, context }: { text: string; term: string; context?: boolean }) {
  if (!term) return text
  const start = context ? text.indexOf(' · ') + 3 : 0
  const at = text.toLowerCase().indexOf(term.toLowerCase(), start)
  if (at < 0) return text
  return <>{text.slice(0, at)}<mark>{text.slice(at, at + term.length)}</mark>{text.slice(at + term.length)}</>
}

type Saved = { name: string; query: string; view: ViewState; filter: 'all' | 'unread' | 'flagged'; exact: boolean }
type History = { disabled: boolean; recent: string[]; saved: Saved[] }
const storage = 'mail-search-tools'

function load(): History {
  try {
    const data = JSON.parse(localStorage.getItem(storage) || 'null')
    if (Array.isArray(data?.recent) && Array.isArray(data.saved)) return data
  } catch { /* browser storage unavailable */ }
  return { disabled: false, recent: [], saved: [] }
}

async function valid(view: ViewState) {
  if (view.type === 'allInbox') return true
  if (view.type === 'group') return (await fetchGroups()).some(g => g.id === view.groupId)
  if (view.type === 'favorite' && !view.accountId) return true
  if (!view.accountId || !(await fetchAccounts()).some(a => a.id === view.accountId && a.sync_enabled !== false)) return false
  if (view.type !== 'folder') return true
  const result = await apiRequest<AccountFolderStatsOut>('/api/mail/accounts/' + view.accountId + '/folder-stats')
  return result.account_id === view.accountId && result.folders.some(f => f.folder_id === view.folderId && f.selectable)
}

export function SearchTools({ term }: { term: string }) {
  const pending = useRef<number | undefined>(undefined)
  const [history, setHistory] = useState(load)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const exact = useMailStore(s => s.quickSender)
  const { recent, saved, disabled } = history
  function update(change: (h: History) => History) {
    const next = change(load())
    try { localStorage.setItem(storage, JSON.stringify(next)) }
    catch { setError('浏览器拒绝保存搜索记录') }
    setHistory(next)
  }
  useEffect(() => {
    const sync = (e: StorageEvent) => {
      if (e.key !== storage && e.key) return
      const next = load()
      if (next.disabled || !next.recent.length || !next.recent.includes(term) && recent.includes(term)) clearTimeout(pending.current)
      setHistory(next)
    }
    window.addEventListener('storage', sync)
    return () => window.removeEventListener('storage', sync)
  }, [term, recent])

  useEffect(() => {
    if (disabled || exact || !canRemember(term)) return
    pending.current = window.setTimeout(() => update(h => h.disabled ? h : ({
      ...h, recent: [term, ...h.recent.filter(q => q !== term)].slice(0, 10),
    })), 1200)
    return () => clearTimeout(pending.current)
  }, [disabled, term, exact])
  function save() {
    const name = window.prompt('收藏名称', term)?.trim()
    if (!name) return
    const { view, listFilter } = useMailStore.getState()
    const item = { name, view, filter: listFilter, query: term, exact: !!exact }
    update(h => ({ ...h, saved: [item, ...h.saved.filter(v => v.name !== name)] }))
  }
  async function restore(item: Saved) {
    setBusy(true)
    setError('')
    const before = useMailStore.getState()
    try {
      if (!await valid(item.view)) { setError('收藏范围已失效'); return }
      const current = useMailStore.getState()
      if (current.view !== before.view || current.search !== before.search) return
      current.setView(item.view)
      useMailStore.setState({ listFilter: item.filter, search: item.query,
        quickSender: item.exact ? { query: '', scroll: 0, filter: item.filter, newest: current.sortNewest } : undefined })
    } catch { setError('无法核实收藏范围') }
    finally { setBusy(false) }
  }
  return <details className="search-tools" style={{ maxHeight: '30dvh', overflow: 'auto', fontSize: 12 }}>
    <summary style={{ cursor: 'pointer' }}>最近搜索与收藏</summary>
    {term && <button className="sort-btn" onClick={save}>收藏当前搜索</button>}
    {saved.map(item => <div key={item.name}>
      <button className="sort-btn" disabled={busy} onClick={() => void restore(item)}>{item.name}</button>
      <button className="sort-btn" aria-label={'删除收藏 ' + item.name} onClick={() => update(h => ({ ...h, saved: h.saved.filter(i => i.name !== item.name) }))}>删除</button>
    </div>)}
    {error && <p role="alert">{error}</p>}
    <label><input type="checkbox" checked={!disabled} onChange={() => update(h => ({ ...h, disabled: !disabled }))} />记录最近搜索</label>
    <button className="sort-btn" onClick={() => { clearTimeout(pending.current); update(h => ({ ...h, recent: [] })) }}>清空记录</button>
    {recent.map(q => <div key={q}>
      <button className="sort-btn" onClick={() => useMailStore.getState().setSearch(q)}>{q}</button>
      <button className="sort-btn" aria-label={'删除记录 ' + q} onClick={() => { if (q === term) clearTimeout(pending.current); update(h => ({ ...h, recent: h.recent.filter(v => v !== q) })) }}>删除</button>
    </div>)}
  </details>
}
