import { useRef, useState } from 'react'
import { api } from '../api/client'
export default function LoginPage({ onSuccess }: { onSuccess: () => void }) { const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const submittingRef = useRef(false)
  async function submit(e: React.FormEvent) { e.preventDefault()
    if (submittingRef.current) return
    submittingRef.current = true
    setError('')
    setLoading(true)
    try { await api.login(password)
      onSuccess() } catch (err: unknown) { const message = err && typeof err === 'object' && 'message' in err ? String((err as { message: string }).message) : '登录失败'
      setError(message) } finally { submittingRef.current = false
      setLoading(false) } }
  return (<div style={{ minHeight: '100dvh', display: 'grid', placeItems: 'center', background: 'var(--canvas)', color: 'var(--text)', padding: 20 }}>
      <form onSubmit={submit} style={{ width: 'min(420px, 100%)', background: 'var(--surface)', border: '1px solid var(--line)', borderRadius: 16, padding: 28, boxShadow: 'var(--shadow)', }} >
        <div data-ui="LG01" style={{ fontSize: 20, fontWeight: 700, letterSpacing: '-0.3px', marginBottom: 20 }}>kkmail</div>
        <input type="text" name="username" autoComplete="username" value="kkmail" readOnly hidden aria-hidden="true" />
        <label htmlFor="login-password" style={{ display: "block", fontSize: 12, color: "var(--muted)", marginBottom: 6 }}>登录密码</label>
        <input id="login-password" name="password"
          data-ui="LG02"
          type="password"
          autoComplete="current-password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          autoFocus
          required
          style={{ width: '100%', height: 40, borderRadius: 10, border: '1px solid var(--line)', background: 'var(--surface-2)', padding: '0 12px', marginBottom: 14, }} />
        {error && <div data-ui="LG04" role="alert" style={{ color: 'var(--red)', fontSize: 12, marginBottom: 12 }}>{error}</div>}
        <button data-ui="LG03" type="submit" disabled={loading} style={{ width: '100%', height: 40, border: 0, borderRadius: 10, background: 'var(--blue)', color: '#fff', fontWeight: 650, }} >
          {loading ? '登录中…' : '登录'}
        </button>
      </form>
    </div>) }
