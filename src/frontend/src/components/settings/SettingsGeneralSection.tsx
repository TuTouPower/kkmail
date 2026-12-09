import { Check, Monitor, Moon, Sun } from 'lucide-react'
import type { FormEvent } from 'react'
import type { fetchAllowedSenders } from '../../api/mailCore'
import { Combobox, Select } from '../../design-system/Select'
import { CollapseDisclosure, GlidingPill, SmoothHeight } from '../../design-system/motion'
import { errorMessage } from '../../lib/actions'
import type { BrowserTranslationCheck } from '../../lib/browserTranslation'
import { formatShortcut, getDefaultShortcut, type Shortcut } from '../../lib/ui_shortcut'
import type { useMailStore } from '../../store/mailStore'
import { Status } from './settingsShared'
import type { Feedback, Scope } from './settingsUtils'

type MailStoreState = ReturnType<typeof useMailStore.getState>
type AllowedSenderItem = Awaited<ReturnType<typeof fetchAllowedSenders>>[number]

const OPENAI_ENDPOINT_PLACEHOLDER = ['https:', '//', 'api.example.com'].join('')

export interface TranslationFormValues {
  enabled: string
  engine: string
  provider: string
  allowPrivateHosts: string
  endpoint: string
  model: string
  maxChars: string
  timeoutS: string
}

export interface SettingsGeneralSectionProps {
  theme: MailStoreState['theme']
  onThemeChange: MailStoreState['setTheme']
  accountIconMode: MailStoreState['accountIconMode']
  onAccountIconModeChange: MailStoreState['setAccountIconMode']
  mailBodyDarkMode: NonNullable<MailStoreState['mailBodyDarkMode']>
  onMailBodyDarkModeChange: MailStoreState['setMailBodyDarkMode']
  allowedSenders: AllowedSenderItem[]
  allowedSendersPending: boolean
  allowedSendersIsError: boolean
  allowedSendersError: unknown
  onRetryAllowedSenders: () => void
  pendingAllowedSenders: boolean
  onRemoveSender: (senderId: string, email: string) => void
  uiReferenceEnabled: boolean
  onToggleUiReference: () => void
  uiReferenceShortcut: Shortcut | null
  onResetUiReferenceShortcut: () => void
  settingsIsSuccess: boolean
  settingsIsError: boolean
  settingsError: unknown
  onRetrySettings: () => void
  pendingGeneral: boolean
  timezone: string
  timeoutSeconds: string
  onTimezoneChange: (next: string) => void
  onTimeoutChange: (next: string) => void
  onSubmitGeneral: (event: FormEvent<HTMLFormElement>) => void
  translation: TranslationFormValues
  translationApiKeyConfigured: boolean
  translationApiKeyDraft: string
  onTranslationDraftChange: (key: string, value: string) => void
  onTranslationApiKeyDraftChange: (next: string) => void
  translationCheck: BrowserTranslationCheck | null
  translationChecking: boolean
  onRunTranslationCheck: () => void
  pendingTranslation: boolean
  onSubmitTranslation: (event: FormEvent<HTMLFormElement>) => void
  onClearTranslationApiKey: () => void
  pendingPassword: boolean
  currentPassword: string
  newPassword: string
  confirmPassword: string
  onCurrentPasswordChange: (next: string) => void
  onNewPasswordChange: (next: string) => void
  onConfirmPasswordChange: (next: string) => void
  onSubmitPassword: (event: FormEvent<HTMLFormElement>) => void
  onLogout: () => void
  feedback: Partial<Record<Scope, Feedback>>
}

export function SettingsGeneralSection({
  theme,
  onThemeChange,
  accountIconMode,
  onAccountIconModeChange,
  mailBodyDarkMode,
  onMailBodyDarkModeChange,
  allowedSenders,
  allowedSendersPending,
  allowedSendersIsError,
  allowedSendersError,
  onRetryAllowedSenders,
  pendingAllowedSenders,
  onRemoveSender,
  uiReferenceEnabled,
  onToggleUiReference,
  uiReferenceShortcut,
  onResetUiReferenceShortcut,
  settingsIsSuccess,
  settingsIsError,
  settingsError,
  onRetrySettings,
  pendingGeneral,
  timezone,
  timeoutSeconds,
  onTimezoneChange,
  onTimeoutChange,
  onSubmitGeneral,
  translation,
  translationApiKeyConfigured,
  translationApiKeyDraft,
  onTranslationDraftChange,
  onTranslationApiKeyDraftChange,
  translationCheck,
  translationChecking,
  onRunTranslationCheck,
  pendingTranslation,
  onSubmitTranslation,
  onClearTranslationApiKey,
  pendingPassword,
  currentPassword,
  newPassword,
  confirmPassword,
  onCurrentPasswordChange,
  onNewPasswordChange,
  onConfirmPasswordChange,
  onSubmitPassword,
  onLogout,
  feedback,
}: SettingsGeneralSectionProps) {
  return (
    <>
      <div className="settings-section-head">
        <div>
          <h1>通用</h1>
        </div>
      </div>
      <section className="settings-card">
        <h2>外观</h2>
        <div className="settings-theme-grid" data-ui="ST06">
          {(
            [
              ['light', '亮色', Sun],
              ['dark', '深色', Moon],
              ['system', '跟随系统', Monitor],
            ] as const
          ).map(([value, label, Icon]) => (
            <button
              key={value}
              type="button"
              className={`settings-theme-card${theme === value ? ' is-active' : ''}`}
              aria-pressed={theme === value}
              aria-label={label}
              onClick={() => onThemeChange(value)}
            >
              {theme === value && <GlidingPill layoutId="settings-theme-ring" className="ds-theme-gliding-ring" />}
              <span className={`settings-theme-preview theme-${value}`} aria-hidden="true">
                <i />
                <span>
                  <b />
                  <b />
                  <b />
                </span>
              </span>
              <span className="settings-theme-label">
                <Icon size={15} />
                {label}
                {theme === value && <Check size={15} />}
              </span>
            </button>
          ))}
        </div>
        <div className="settings-control-row">
          <div>
            <strong>账号图标</strong>
          </div>
          <div className="settings-segmented" data-ui="ST07">
            {(
              [
                ['none', '不展示'],
                ['brand', '品牌图标'],
                ['initials', '首字母'],
              ] as const
            ).map(([mode, label]) => (
              <button
                type="button"
                key={mode}
                aria-pressed={accountIconMode === mode}
                onClick={() => onAccountIconModeChange(mode)}
              >
                {accountIconMode === mode && <GlidingPill layoutId="settings-account-icon-pill" />}
                <span className="segment-btn-label">{label}</span>
              </button>
            ))}
          </div>
        </div>
        <div className="settings-control-row">
          <div>
            <strong>邮件正文深色渲染</strong>
          </div>
          <div className="settings-segmented">
            {(
              [
                ['smart', '智能深色'],
                ['original', '保留原色纸张'],
              ] as const
            ).map(([mode, label]) => (
              <button
                type="button"
                key={mode}
                aria-pressed={mailBodyDarkMode === mode}
                onClick={() => onMailBodyDarkModeChange(mode)}
              >
                {mailBodyDarkMode === mode && <GlidingPill layoutId="settings-body-dark-pill" />}
                <span className="segment-btn-label">{label}</span>
              </button>
            ))}
          </div>
        </div>
      </section>
      <section className="settings-card">
        <h2>远程图片放行</h2>
        {allowedSendersPending ? (
          <div className="settings-empty">正在加载发件人白名单…</div>
        ) : allowedSendersIsError ? (
          <div className="settings-feedback is-error" role="alert">
            加载失败：{errorMessage(allowedSendersError)}{' '}
            <button className="settings-text-button" type="button" onClick={onRetryAllowedSenders}>
              重试
            </button>
          </div>
        ) : allowedSenders.length === 0 ? (
          <div className="settings-empty">暂无已放行的发件人</div>
        ) : (
          <div className="settings-sender-allowlist" style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            {allowedSenders.map((s) => (
              <div key={s.id} className="sender-allow-row">
                <div style={{ display: 'flex', flexDirection: 'column' }}>
                  <strong style={{ fontSize: 13 }}>{s.from_address}</strong>
                </div>
                <button
                  type="button"
                  className="settings-button is-danger"
                  style={{ fontSize: 12, padding: '4px 8px' }}
                  aria-label={`移除 ${s.from_address} 放行`}
                  disabled={pendingAllowedSenders}
                  onClick={() => onRemoveSender(s.id, s.from_address)}
                >
                  移除
                </button>
              </div>
            ))}
          </div>
        )}
        <Status value={feedback.allowedSenders} />
      </section>
      <section className="settings-card">
        <h2>元素序号浮层</h2>
        <div className="settings-control-row">
          <div>
            <strong>启用元素序号浮层</strong>
          </div>
          <button
            type="button"
            className={`settings-switch${uiReferenceEnabled ? ' is-active' : ''}`}
            aria-pressed={uiReferenceEnabled}
            aria-label="启用元素序号浮层"
            onClick={onToggleUiReference}
          >
            <span />
          </button>
        </div>
        <div className="settings-control-row">
          <div>
            <strong>唤出快捷键</strong>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <span style={{ fontSize: 12, color: 'var(--muted)' }}>
              {formatShortcut(uiReferenceShortcut || getDefaultShortcut())}
            </span>
            {uiReferenceShortcut && (
              <button type="button" className="settings-button" onClick={onResetUiReferenceShortcut}>
                恢复默认
              </button>
            )}
          </div>
        </div>
      </section>
      <section className="settings-card" data-ui="ST08">
        <h2>时间与同步</h2>
        {settingsIsError && (
          <div className="settings-feedback is-error" role="alert">
            加载设置失败：{errorMessage(settingsError)}{' '}
            <button className="settings-text-button" type="button" onClick={onRetrySettings}>
              重试
            </button>
          </div>
        )}
        <form onSubmit={onSubmitGeneral}>
          <fieldset disabled={pendingGeneral || !settingsIsSuccess}>
            <div className="settings-fields">
              <label className="settings-field" htmlFor="settings-timezone">
                <span>时区</span>
                <Combobox
                  id="settings-timezone"
                  value={timezone}
                  onChange={onTimezoneChange}
                  placeholder="Asia/Shanghai"
                  options={['Asia/Shanghai', 'Asia/Tokyo', 'America/New_York', 'Europe/London', 'UTC'].map(
                    (value) => ({ value, label: '' }),
                  )}
                />
              </label>
              <label className="settings-field" htmlFor="settings-timeout">
                <span>拉信超时（秒）</span>
                <input
                  id="settings-timeout"
                  type="number"
                  step="any"
                  value={timeoutSeconds}
                  onChange={(event) => onTimeoutChange(event.target.value)}
                  placeholder="30"
                />
              </label>
            </div>
            <button className="settings-button is-primary" type="submit">
              保存
            </button>
          </fieldset>
        </form>
        <Status value={feedback.general} />
      </section>
      <section className="settings-card" data-ui="ST17">
        <h2>翻译服务</h2>
        <div className="settings-control-row">
          <div>
            <strong>测试浏览器翻译</strong>
          </div>
          <button
            type="button"
            className="settings-button"
            data-ui="ST18"
            disabled={translationChecking}
            onClick={onRunTranslationCheck}
          >
            {translationChecking ? '测试中…' : '测试浏览器翻译'}
          </button>
        </div>
        <CollapseDisclosure open={Boolean(translationCheck)}>
          {translationCheck && (
            <div
              className={`settings-feedback${translationCheck.supported ? '' : ' is-error'}`}
              role={translationCheck.supported ? 'status' : 'alert'}
            >
              {translationCheck.message}
              {translationCheck.translated && (
                <div style={{ marginTop: 4 }}>
                  样例：{translationCheck.sample} → {translationCheck.translated}
                </div>
              )}
            </div>
          )}
        </CollapseDisclosure>
        {settingsIsError && (
          <div className="settings-feedback is-error" role="alert">
            加载设置失败：{errorMessage(settingsError)}{' '}
            <button className="settings-text-button" type="button" onClick={onRetrySettings}>
              重试
            </button>
          </div>
        )}
        <form noValidate onSubmit={onSubmitTranslation}>
          <fieldset disabled={pendingTranslation || !settingsIsSuccess}>
            <SmoothHeight>
              <div className="settings-fields">
                <div className="settings-field">
                  <span>翻译服务</span>
                  <Select
                    value={translation.provider}
                    onChange={(value) => {
                      onTranslationDraftChange('translation_provider', value)
                      if (value === 'google') onTranslationApiKeyDraftChange('')
                    }}
                    options={[
                      { value: 'openai', label: 'OpenAI 兼容' },
                      { value: 'google', label: 'Google 翻译' },
                    ]}
                    ariaLabel="翻译服务"
                  />
                </div>
                <div className="settings-field">
                  <span>翻译引擎</span>
                  <Select
                    value={translation.engine}
                    onChange={(value) => onTranslationDraftChange('translation_engine', value)}
                    options={[
                      { value: 'auto', label: '自动（优先浏览器）' },
                      { value: 'browser', label: '仅浏览器' },
                      { value: 'server', label: '仅服务端' },
                    ]}
                    ariaLabel="翻译引擎"
                  />
                </div>
                <div className="settings-field">
                  <span>启用服务端翻译</span>
                  <Select
                    value={translation.enabled}
                    onChange={(value) => onTranslationDraftChange('translation_enabled', value)}
                    options={[
                      { value: '0', label: '关闭' },
                      { value: '1', label: '启用' },
                    ]}
                    ariaLabel="启用服务端翻译"
                  />
                </div>
                {translation.provider === 'google' ? (
                  <div className="settings-feedback" role="status">
                    Google 翻译无需端点、模型或 API 密钥。
                  </div>
                ) : (
                  <>
                    <div className="settings-field">
                      <span>允许私有/回环端点</span>
                      <Select
                        value={translation.allowPrivateHosts}
                        onChange={(value) => onTranslationDraftChange('translation_allow_private_hosts', value)}
                        options={[
                          { value: '0', label: '关闭' },
                          { value: '1', label: '允许' },
                        ]}
                        ariaLabel="允许私有/回环端点"
                      />
                    </div>
                    <label className="settings-field">
                      <span>服务端点</span>
                      <input
                        type="url"
                        value={translation.endpoint}
                        onChange={(event) => onTranslationDraftChange('translation_endpoint', event.target.value)}
                        placeholder={OPENAI_ENDPOINT_PLACEHOLDER}
                      />
                    </label>
                    <label className="settings-field">
                      <span>模型</span>
                      <input
                        value={translation.model}
                        onChange={(event) => onTranslationDraftChange('translation_model', event.target.value)}
                        placeholder="gpt-4o-mini"
                      />
                    </label>
                    <label className="settings-field">
                      <span>API 密钥{translationApiKeyConfigured ? '（已保存密钥）' : ''}</span>
                      <input
                        type="password"
                        autoComplete="new-password"
                        value={translationApiKeyDraft}
                        onChange={(event) => onTranslationApiKeyDraftChange(event.target.value)}
                        placeholder={translationApiKeyConfigured ? '留空保持不变' : ''}
                      />
                    </label>
                    <label className="settings-field">
                      <span>单批字符上限</span>
                      <input
                        type="number"
                        step="1"
                        min="1"
                        max="2000000"
                        value={translation.maxChars}
                        onChange={(event) => onTranslationDraftChange('translation_max_chars', event.target.value)}
                      />
                    </label>
                    <label className="settings-field">
                      <span>超时（秒）</span>
                      <input
                        type="number"
                        step="any"
                        min="1"
                        max="600"
                        value={translation.timeoutS}
                        onChange={(event) => onTranslationDraftChange('translation_timeout_s', event.target.value)}
                      />
                    </label>
                  </>
                )}
              </div>
            </SmoothHeight>
            <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
              <button className="settings-button is-primary" type="submit">
                保存
              </button>
              {translationApiKeyConfigured && (
                <button className="settings-button is-danger" type="button" onClick={onClearTranslationApiKey}>
                  清除密钥
                </button>
              )}
            </div>
          </fieldset>
        </form>
        <Status value={feedback.translation} />
      </section>
      <section className="settings-card">
        <h2>登录安全</h2>
        <form data-ui="ST09" onSubmit={onSubmitPassword}>
          <fieldset disabled={pendingPassword}>
            <div className="settings-fields settings-password-fields">
              <label className="settings-field" htmlFor="current-password">
                <span>当前密码</span>
                <input
                  id="current-password"
                  name="current-password"
                  type="password"
                  autoComplete="current-password"
                  value={currentPassword}
                  onChange={(event) => onCurrentPasswordChange(event.target.value)}
                  required
                />
              </label>
              <label className="settings-field" htmlFor="new-password">
                <span>新密码</span>
                <input
                  id="new-password"
                  name="new-password"
                  type="password"
                  autoComplete="new-password"
                  minLength={8}
                  value={newPassword}
                  onChange={(event) => onNewPasswordChange(event.target.value)}
                  placeholder="至少 8 位"
                  required
                />
              </label>
              <label className="settings-field" htmlFor="confirm-password">
                <span>确认新密码</span>
                <input
                  id="confirm-password"
                  name="confirm-password"
                  type="password"
                  autoComplete="new-password"
                  minLength={8}
                  value={confirmPassword}
                  onChange={(event) => onConfirmPasswordChange(event.target.value)}
                  required
                />
              </label>
            </div>
            <button className="settings-button is-primary" type="submit">
              更新密码
            </button>
          </fieldset>
        </form>
        <Status value={feedback.password} />
        <div className="settings-control-row">
          <div>
            <strong>退出登录</strong>
          </div>
          <button
            data-ui="ST16"
            id="logout-button"
            type="button"
            className="settings-button is-danger"
            disabled={pendingPassword}
            onClick={onLogout}
          >
            退出登录
          </button>
        </div>
      </section>
    </>
  )
}
