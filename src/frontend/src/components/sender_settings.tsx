import { useEffect, useState } from 'react'
import { apiRequest } from '../api/client'
import type { schemas } from '../api/schemaTypes'
import { errorMessage } from '../lib/actions'

type Sender = schemas['SenderOut']

export default function SenderSettings({ id, graph, requestSend, onRequest }: {
  id: string
  graph: boolean
  requestSend: boolean
  onRequest: (value: boolean) => void
}) {
  const [sender, setSender] = useState<Sender>()
  const [password, setPassword] = useState('')
  const [status, setStatus] = useState('')
  const [busy, setBusy] = useState(false)
  const [revision, setRevision] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    void apiRequest<Sender[]>('/api/senders', { signal: controller.signal }).then(rows => {
      if (!controller.signal.aborted) setSender(rows.find(row => row.id === id))
    }).catch(() => { if (!controller.signal.aborted) setStatus('发信设置读取失败') })
    return () => controller.abort()
  }, [id, revision])
  if (!sender) return status ? <p className="settings-feedback is-error" aria-live="polite">{status}</p> : null
  const change = (patch: Partial<Sender>) => {
    setSender({ ...sender, ...patch })
    setPassword('')
    setStatus('')
  }
  const submit = async (action: 'test' | 'enable' | 'disable' | 'default') => {
    const smtp = action === 'enable' || action === 'test'
    const target = smtp ? 'smtp?test_only=' + (action === 'test') : action
    setBusy(true)
    setStatus('')
    try {
      await apiRequest('/api/senders/' + id + '/' + target, {
        method: 'POST', timeoutMs: 60000,
        body: smtp ? JSON.stringify({
          host: sender.host, port: sender.port, username: sender.username,
          tls: sender.starttls ? 'starttls' : 'implicit', password: password || null,
        }) : undefined,
      })
      setStatus(({ test: '连接成功，未发送邮件', enable: '发信已启用', disable: '发信已关闭', default: '已设为默认发件账号' })[action])
      if (action !== 'test') {
        setPassword('')
        setRevision(r => r + 1)
        if (graph) onRequest(false)
      }
    } catch (e) {
      setStatus(errorMessage(e, '发信设置失败'))
    } finally { setBusy(false) }
  }
  return <fieldset className="settings-advanced" disabled={busy}>
    <legend>发信 · {sender.enabled ? '已启用' : '未启用'}</legend>
    <span>{sender.email}{sender.available && sender.is_default ? '（默认发件账号）' : ''}</span>
    {graph ? <label><input type="checkbox" checked={requestSend} onChange={e => onRequest(e.target.checked)} />重新授权时启用发信（Mail.Send）</label> : <>
      <label className="settings-field">SMTP 服务器<input value={sender.host} onChange={e => change({ host: e.target.value })} /></label>
      <label className="settings-field">SMTP 端口<input inputMode="numeric" value={sender.port || ''} onChange={e => change({ port: Number(e.target.value) || 0 })} /></label>
      <label><input type="checkbox" checked={sender.starttls} onChange={e => change({ starttls: e.target.checked })} />使用 STARTTLS（关闭时使用隐式 TLS）</label>
      <label className="settings-field">发信用户名<input value={sender.username} onChange={e => change({ username: e.target.value })} /></label>
      <label className="settings-field">发信授权码<input type="password" autoComplete="new-password" value={password} onChange={e => setPassword(e.target.value)} /></label>
      <button type="button" className="settings-button" onClick={() => void submit('test')}>测试发信连接</button>
      <button type="button" className="settings-button" onClick={() => void submit('enable')}>保存并启用发信</button>
    </>}
    {sender.enabled && <button type="button" className="settings-button" onClick={() => void submit('disable')}>关闭发信</button>}
    {sender.available && !sender.is_default && <button type="button" className="settings-button" onClick={() => void submit('default')}>设为默认发件账号</button>}
    {status && <p role="status" className="settings-feedback">{status}</p>}
  </fieldset>
}
