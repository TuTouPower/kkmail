import { motion } from 'motion/react'
import { useRef, useState } from 'react'
import { api } from '../api/client'
import { CollapseDisclosure, SmoothHeight } from '../design-system/motion'
import { EASE_OUT_QUINT, IS_TEST_ENV } from '../design-system/motionTokens'

export default function LoginPage({ onSuccess }: { onSuccess: () => void }) {
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [errorCount, setErrorCount] = useState(0)
  const [loading, setLoading] = useState(false)
  const submittingRef = useRef(false)

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    if (submittingRef.current) return
    submittingRef.current = true
    setError('')
    setLoading(true)
    try {
      await api.login(password)
      onSuccess()
    } catch (err: unknown) {
      const message =
        err && typeof err === 'object' && 'message' in err
          ? String((err as { message: string }).message)
          : '登录失败'
      setError(message)
      setErrorCount((count) => count + 1)
    } finally {
      submittingRef.current = false
      setLoading(false)
    }
  }

  const formContent = (
    <form className="login-card" onSubmit={submit}>
      <SmoothHeight>
        <div data-ui="LG01" className="login-brand">
          kkmail
        </div>
        <input type="text" name="username" autoComplete="username" value="kkmail" readOnly hidden aria-hidden="true" />
        <label htmlFor="login-password" className="login-label">
          登录密码
        </label>
        <input
          id="login-password"
          name="password"
          data-ui="LG02"
          className="login-input"
          type="password"
          autoComplete="current-password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          autoFocus
          required
        />
        <CollapseDisclosure open={Boolean(error)}>
          {error && (
            <div data-ui="LG04" role="alert" className="login-error">
              {error}
            </div>
          )}
        </CollapseDisclosure>
        <button data-ui="LG03" type="submit" disabled={loading} className="login-submit">
          {loading ? '登录中…' : '登录'}
        </button>
      </SmoothHeight>
    </form>
  )

  return (
    <div className="login-screen">
      {IS_TEST_ENV ? (
        formContent
      ) : (
        <motion.div
          key={errorCount}
          initial={errorCount === 0 ? { opacity: 0, y: 8, scale: 0.985 } : false}
          animate={
            errorCount > 0 && error
              ? { opacity: 1, y: 0, scale: 1, x: [0, -6, 6, -4, 4, 0] }
              : { opacity: 1, y: 0, scale: 1, x: 0 }
          }
          transition={{ duration: errorCount > 0 && error ? 0.32 : 0.24, ease: EASE_OUT_QUINT }}
          style={{ width: 'min(420px, 100%)' }}
        >
          {formContent}
        </motion.div>
      )}
    </div>
  )
}
