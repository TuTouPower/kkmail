import { usePopover } from '../design-system/usePopover'
import { PopoverSurface } from '../design-system/PopoverSurface'
import { createPortal } from 'react-dom'
import { Link, FileCode, Ellipsis } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { apiRequest } from '../api/client'
import { mailCoreToMailItem, postMailCoreSyncMessageBody, type MailCoreMessage } from '../api/mailCore'
import { copyTextToClipboard } from '../lib/clipboard'
import { useMailStore } from '../store/mailStore'

function messagePath(id: string) {
  return '/#message=' + id
}

export function MailTarget() {
  const [error, setError] = useState('')
  useEffect(() => {
    let pending: AbortController | undefined
    let resetting = false
    const unsubscribe = useMailStore.subscribe((state, previous) => {
      if (resetting || (state.selectedKey === previous.selectedKey && state.view === previous.view && state.outboxOpen === previous.outboxOpen && state.codesOpen === previous.codesOpen)) return
      pending?.abort()
      setError('')
      if (state.selectedKey || location.hash.startsWith('#message=')) {
        history.replaceState(history.state, '', state.selectedKey ? messagePath(state.selectedKey) : '/')
      }
    })

    async function locate() {
      pending?.abort()
      setError('')
      const hash = location.hash
      // Clear the old reader without removing the incoming fragment.
      resetting = true
      useMailStore.getState().setSelectedKey(null)
      resetting = false
      if (!hash.startsWith('#message=')) return
      const id = hash.slice(9).toLowerCase()
      if (!/^[a-f\d]{8}(?:-[a-f\d]{4}){3}-[a-f\d]{12}$/.test(id)) {
        setError('邮件链接无效')
        return
      }
      const controller = new AbortController()
      pending = controller
      try {
        const row = await apiRequest<MailCoreMessage>('/api/mail/messages/' + id + '/locate', { signal: controller.signal })
        if (controller.signal.aborted || location.hash !== hash) return
        if (row.id !== id) throw new Error()
        useMailStore.setState({ selectedKey: row.id, linkedMail: mailCoreToMailItem(row), mobileView: 'detail',
          outboxOpen: false, outboxAccountId: undefined, codesOpen: false, codesAccountId: undefined,
          outgoingId: undefined, settingsOpen: false, selectedIds: [], mobileSidebarOpen: false })
      } catch {
        if (!controller.signal.aborted && location.hash === hash) setError('邮件不存在或无法访问')
      }
    }
    void locate()
    window.addEventListener('hashchange', locate)
    return () => { unsubscribe(); pending?.abort(); window.removeEventListener('hashchange', locate) }
  }, [])
  return error ? <div role="alert" style={{ position: 'fixed', top: 8, left: 12, padding: 12, background: 'var(--surface)', zIndex: 2000 }}>
    {error} <button className="sort-btn" onClick={() => {
      window.history.replaceState(null, '', location.pathname)
      setError('')
    }}>关闭</button>
  </div> : null
}

async function loadSource(id: string, signal: AbortSignal, syncing: boolean) {
  const read = () => apiRequest<string>('/api/mail/messages/' + id + '/source', { signal })
  for (let attempt = 0; attempt < 16; attempt++) {
    try { return await read() }
    catch (e) {
      if (signal.aborted || (e as {status?:number}).status !== 409) throw e
      if (!attempt && !syncing) await postMailCoreSyncMessageBody(id, signal)
      await new Promise(resolve => setTimeout(resolve, 1000))
      if (signal.aborted) throw e
    }
  }
  throw new Error('source unavailable')
}

export function MessageTools({ id, syncing = false, target, compact, children }: { id: string; syncing?: boolean; target?: HTMLElement | null; compact?: boolean; children?: React.ReactNode }) {
  const { open: moreOpen, anchorRef: moreAnchorRef, popoverRef: morePopoverRef, placement: morePlacement, transformOrigin: moreTransformOrigin, portalTarget: morePortalTarget, toggle: moreToggle, hide: moreHide } = usePopover<HTMLButtonElement>({align:'end'})
  const [feedback, setFeedback] = useState('')
  const [open, setOpen] = useState(false)
  const [source, setSource] = useState<string>()
  const [error, setError] = useState(false)
  const request = useRef<AbortController | null>(null)
  const anchor = useRef<HTMLDivElement>(null)
  const scroll = useRef(0)
  useEffect(() => () => request.current?.abort(), [])
  async function copy() {
    try {
      await copyTextToClipboard(location.origin + messagePath(id))
      setFeedback('链接已复制')
    } catch { setFeedback('复制失败，请重试') }
  }
  function toggle() {
    request.current?.abort()
    setOpen(!open)
    setError(false)
    setSource(undefined)
    const pane = anchor.current?.closest('.reader-scroll')
    if (open) {
      if (pane) pane.scrollTop = scroll.current
      return
    }
    scroll.current = pane?.scrollTop ?? 0
    const controller = new AbortController()
    request.current = controller
    void loadSource(id, controller.signal, syncing).then(value => {
      if (!controller.signal.aborted) setSource(value)
    }).catch(() => { if (!controller.signal.aborted) setError(true) })
  }
  const label = open ? '关闭原文' : '查看原始邮件'
  const content = <div ref={anchor}>
    {feedback && <span role="status">{feedback}</span>}
    {open && (error ? <span role="alert">暂时无法获取原文，关闭后可重试</span> :
      source === undefined ? <span role="status">正在获取原文…</span> :
        <pre style={{ maxHeight: '40dvh', overflow: 'auto', fontSize: 12 }}>{source}</pre>)}
  </div>
  const actions = <>
    <button className="reader-action" title="复制邮件链接" aria-label="复制邮件链接" onClick={()=>void copy()}><Link size={17}/></button>
    <button className="reader-action" title={label} aria-label={label} onClick={toggle}><FileCode size={17}/></button>
    {children}
  </>
  return <>
    {compact ? <>
      <button className="reader-action" aria-label="更多操作" title="更多操作" ref={moreAnchorRef}
        aria-expanded={moreOpen} onClick={moreToggle}><Ellipsis size={18}/></button>
      <PopoverSurface controller={{ open: moreOpen, popoverRef: morePopoverRef, placement: morePlacement, transformOrigin: moreTransformOrigin, portalTarget: morePortalTarget }} className="remote-image-menu" role="group" aria-label="更多邮件操作">
        <div className="reader-overflow" onClick={()=>moreHide(true)}>{actions}</div>
      </PopoverSurface>
    </> : actions}
    {target ? createPortal(content,target) : content}
  </>
}

export function AttachmentLinks({ href, name, mime, size }: { href?: string; name: string; mime?: string; size?: string }) {
  const types: Record<string,string> = { pdf:'application/pdf', txt:'text/plain', png:'image/png', jpg:'image/jpeg', jpeg:'image/jpeg', gif:'image/gif', webp:'image/webp' }
  const suffix = name.split('.').pop()?.toLowerCase() || ''
  const preview = href && mime && types[suffix] === mime.toLowerCase()
  return <span className="attachment-chip">
    <a href={href} download={name || true} target="_blank" rel="noopener noreferrer"><strong>{name}</strong> {size && <small>{size}</small>} · 下载</a>
    {preview && <a href={href + '/open'} target="_blank" rel="noopener noreferrer">新标签页预览</a>}
  </span>
}
