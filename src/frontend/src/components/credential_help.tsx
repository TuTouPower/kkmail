import { ExternalLink, X } from 'lucide-react'
import { useEffect, useRef } from 'react'
import { SmoothHeight } from '../design-system/motion'
import { vendors, type Protocol, type Vendor } from '../lib/account_providers'

export default function CredentialHelp({
  vendor,
  protocol,
  onClose,
}: {
  vendor: Vendor
  protocol: Protocol
  onClose: () => void
}) {
  const ref = useRef<HTMLDialogElement>(null)

  useEffect(() => {
    const previous = document.activeElement
    const dialog = ref.current!
    return () => {
      if (dialog.open) dialog.close()
      if (previous instanceof HTMLElement && previous.isConnected) previous.focus()
    }
  }, [])

  useEffect(() => {
    const dialog = ref.current
    if (dialog && !dialog.open) dialog.showModal()
  }, [vendor, protocol])

  const info = vendors[vendor]

  return (
    <dialog
      className="settings-dialog credential-help-dialog"
      ref={ref}
      aria-labelledby="credential-help-title"
      onCancel={(event) => {
        event.preventDefault()
        event.stopPropagation()
        onClose()
      }}
    >
      <div className="settings-dialog-head">
        <div>
          <h2 id="credential-help-title">
            {info.label} · {protocol === 'imap' || vendor === 'google' ? 'IMAP 凭据获取' : 'OAuth 登录配置'}
          </h2>
        </div>
        <button type="button" className="settings-icon-button" aria-label="关闭窗口" onClick={onClose}>
          <X size={18} />
        </button>
      </div>
      <SmoothHeight>
        <ol className="credential-help-steps">
          {info.steps.map((step) => (
            <li key={step} className="credential-help-step">
              {step}
            </li>
          ))}
        </ol>
        {info.url && (
          <p className="credential-help-link-row">
            <a className="credential-help-link" href={info.url} target="_blank" rel="noreferrer">
              <span>{vendor === 'google' ? '打开 Google 应用专用密码页面' : '查看供应商官方帮助'}</span>
              <ExternalLink size={14} aria-hidden="true" />
            </a>
          </p>
        )}
      </SmoothHeight>
      <div className="settings-dialog-actions">
        <button type="button" className="settings-button is-primary" aria-label="关闭凭据帮助" onClick={onClose}>
          关闭说明
        </button>
      </div>
    </dialog>
  )
}
