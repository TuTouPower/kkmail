import { createPortal } from 'react-dom'
import { Reply, ReplyAll, Forward, MessagesSquare } from 'lucide-react'
import { usePopover } from '../design-system/usePopover'
import { PopoverSurface } from '../design-system/PopoverSurface'
import { maskCodes } from '../lib/mask_codes'
import type { schemas } from '../api/schemaTypes'
import { createContext, useContext, useState, type ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { apiRequest } from '../api/client'
import { errorMessage } from '../lib/actions'
import type { Draft } from '../lib/composer'
import { newUuid } from '../lib/account_providers'
import { useMailStore } from '../store/mailStore'

type Action = 'reply' | 'all' | 'forward'
type Original = Omit<schemas['OriginalDraft'], 'draft'> & { draft: Draft }
type Entry = schemas['ConversationEntry']

interface CorrespondenceController {
  busy: boolean
  label: string
  thread: boolean
  hasHistory: boolean
  compose: (action: Action) => Promise<void>
  toggleThread: () => void
}

const CorrespondenceContext = createContext<CorrespondenceController | null>(null)

export function CorrespondenceProvider({ id, target, active = true, children }: {
  id: string
  target?: HTMLElement | null
  active?: boolean
  children?: ReactNode
}) {
  const thread = useMailStore(s => s.threadEnabled)
  const hidden = useMailStore(s => s.hideCodes)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const path = '/api/outgoing/original/' + id + '?action='
  const messages = useQuery({
    queryKey: ['mail-core', 'conversation', id],
    queryFn: ({ signal }) => apiRequest<Entry[]>(path + 'conversation', { signal }),
    enabled: active && Boolean(id), retry: false, staleTime: 0,
  })
  async function compose(action: Action) {
    if (busy) return
    const selected = useMailStore.getState().selectedKey
    if (useMailStore.getState().composePanel) { setError('请先关闭当前写信窗口'); return }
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
  const history = Array.isArray(messages.data)
    ? messages.data.filter(m => String(m.id) !== String(id))
    : []
  const hasHistory = messages.isSuccess && history.length > 0
  const label = thread ? '单封模式' : '查看会话'
  const content = !active ? null : <>
    {error && <p role="alert">{error}</p>}
    {messages.isError && <p role="alert">会话读取失败</p>}
    {thread && hasHistory && <div aria-label="邮件会话" style={{maxHeight:'35dvh',overflow:'auto',overflowWrap:'anywhere'}}>
      {history.map(m => <details key={m.id}>
        <summary>{m.sender} · {m.date && new Date(m.date).toLocaleString()} · {maskCodes(m.subject ?? '',m.codes,hidden)}</summary>
        <div style={{whiteSpace:'pre-wrap'}}>{m.text || '正文尚未同步'}</div>
      </details>)}
    </div>}
  </>
  const controller: CorrespondenceController = {
    busy, label, thread, hasHistory, compose,
    toggleThread: () => useMailStore.setState({ threadEnabled: !thread }),
  }
  return <CorrespondenceContext.Provider value={controller}>
    {children}
    {target ? createPortal(content, target) : content}
  </CorrespondenceContext.Provider>
}

export function CorrespondenceControls({ compact = false }: { compact?: boolean }) {
  const controller = useContext(CorrespondenceContext)
  const { open: menuOpen, anchorRef: menuAnchorRef, popoverRef: menuPopoverRef, placement: menuPlacement, transformOrigin: menuTransformOrigin, portalTarget: menuPortalTarget, toggle: menuToggle, hide: menuHide } = usePopover<HTMLButtonElement>({initialFocus:'first-menuitem'})
  if (!controller) return null
  const { busy, label, thread, hasHistory, compose, toggleThread } = controller
  if (compact) return <>
    <button className="reader-action" aria-label="回复" title="回复" disabled={busy} onClick={()=>void compose('reply')}><Reply size={17}/></button>
    <button className="reader-action" aria-label="回复全部" title="回复全部" disabled={busy} onClick={()=>void compose('all')}><ReplyAll size={17}/></button>
    <button className="reader-action" aria-label="转发" title="转发" disabled={busy} onClick={()=>void compose('forward')}><Forward size={17}/></button>
    {hasHistory && <button className="reader-action" title={label} aria-label={label} aria-pressed={thread}
      onClick={toggleThread}><MessagesSquare size={17}/></button>}
  </>
  return <>
    <button ref={menuAnchorRef} className="reader-action" aria-label="回复" title="回复" aria-haspopup="menu"
      aria-expanded={menuOpen} disabled={busy} onClick={menuToggle}><Reply size={17}/></button>
    <PopoverSurface controller={{ open: menuOpen, popoverRef: menuPopoverRef, placement: menuPlacement, transformOrigin: menuTransformOrigin, portalTarget: menuPortalTarget }} role="menu" className="remote-image-menu">
      {([['reply','回复'],['all','回复全部']] as const).map(([action,name])=>
        <button key={action} role="menuitem" onClick={()=>{ menuHide(true); void compose(action) }}>{name}</button>)}
    </PopoverSurface>
    <button className="reader-action" aria-label="转发" title="转发" disabled={busy} onClick={()=>void compose('forward')}><Forward size={17}/></button>
    {hasHistory && <button className="reader-action" title={label} aria-label={label} aria-pressed={thread}
      onClick={toggleThread}><MessagesSquare size={17}/></button>}
  </>
}

export default function Correspondence({ id, target }: { id: string; target?: HTMLElement | null }) {
  return <CorrespondenceProvider id={id} target={target}>
    <CorrespondenceControls />
  </CorrespondenceProvider>
}
