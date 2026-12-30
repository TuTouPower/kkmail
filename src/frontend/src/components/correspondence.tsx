import type { schemas } from '../api/schemaTypes'
import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { apiRequest } from '../api/client'
import { errorMessage } from '../lib/actions'
import type { Draft } from '../lib/composer'
import { newUuid } from '../lib/account_providers'
import { useMailStore } from '../store/mailStore'

type Action = 'reply' | 'all' | 'forward'
type Original = Omit<schemas['OriginalDraft'], 'draft'> & { draft: Draft }
type Entry = schemas['ConversationEntry']

export default function Correspondence({ id }: { id: string }) {
  const [thread, setThread] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const path = '/api/outgoing/original/' + id + '?action='
  const messages = useQuery({
    queryKey: ['mail-core', 'conversation', id],
    queryFn: () => apiRequest<Entry[]>(path + 'conversation'),
    enabled: thread, staleTime: 0,
  })
  async function compose(action: Action) {
    if (busy) return
    const selected = useMailStore.getState().selectedKey
    if (useMailStore.getState().composePanel) { setError('请先关闭当前写信或发件箱窗口'); return }
    setError('')
    setBusy(true)
    try {
      const result = await apiRequest<Original>(path + action)
      const state = useMailStore.getState()
      if (state.selectedKey !== selected || state.composePanel) return
      if (result.missing.length && !window.confirm('附件缺失、不可读或超限：' + result.missing.join('、') + '。确定移除这些文件后转发？取消可返回原信补取。')) return
      const notes: string[] = []
      if (result.unreadable) notes.push('原信报头不可用，无法核实指定回复地址。请核对收件人 ' + result.draft.to)
      if (result.changed_target) notes.push('回复地址与发件人不同，将回复至 ' + result.draft.to)
      if (result.warn_identity) notes.push('原信可能通过别名或密送投递。对方将看到主地址 ' + result.sender)
      if (notes.length && !window.confirm(notes.join('\n') + '\n确认继续？')) return
      useMailStore.setState({
        composePanel: 'edit',
        composeSeed: { id: newUuid(), revision: 0, draft: result.draft },
      })
    } catch (e) { setError(errorMessage(e, '读取原信失败')) }
    finally { setBusy(false) }
  }
  return <div style={{ marginBlock: 8 }}>
    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4 }}>
      {([['reply', '回复'], ['all', '回复全部'], ['forward', '转发']] as const).map(([key, label]) =>
        <button className="settings-button" key={key} disabled={busy} onClick={() => void compose(key)}>{label}</button>)}
      <button className="settings-button" aria-pressed={thread} onClick={() => setThread(!thread)}>{thread ? '单封模式' : '查看会话'}</button>
    </div>
    {error && <p role="alert">{error}</p>}
    {thread && <div aria-label="邮件会话" style={{ maxHeight: '35dvh', overflow: 'auto', overflowWrap: 'anywhere' }}>
      {messages.isPending ? '读取会话中' : messages.isError ? '会话读取失败' :
        messages.data.map(m => <details key={m.id} open={m.id === id}>
          <summary>{m.sender} · {m.date && new Date(m.date).toLocaleString()} · {m.subject}</summary>
          <div style={{ whiteSpace: 'pre-wrap' }}>{m.text || '正文尚未同步'}</div>
        </details>)}
    </div>}
  </div>
}
