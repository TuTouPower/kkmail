import { Component, type ErrorInfo, type ReactNode } from 'react'
import { copyTextToClipboard } from '../lib/clipboard'
import { exportDiagnosticsAsText, logDiagnostic } from '../lib/diagnostics'
import { trimStackPaths } from '../lib/error_stack'
type Props = { children: ReactNode
  inline?: boolean
  fallbackTitle?: string
  resetKey?: string | number | null }
type State = { error: Error | null; copied: boolean; copyFailed: boolean; resetKey: Props['resetKey'] }
export default class ErrorBoundary extends Component<Props, State> { private copyFeedbackTimer: ReturnType<typeof setTimeout> | null = null
  private mounted = false
  constructor(props: Props) { super(props)
    this.state = { error: null, copied: false, copyFailed: false, resetKey: props.resetKey } }
  static getDerivedStateFromProps(props: Props, state: State): Partial<State> | null { if (props.resetKey !== state.resetKey) { return { error: null, copied: false, copyFailed: false, resetKey: props.resetKey } }
    return null }
  static getDerivedStateFromError(error: Error): Partial<State> { return { error, copied: false, copyFailed: false } }
  componentDidCatch(error: Error, info: ErrorInfo) { console.error('[ErrorBoundary]', error, info.componentStack)
    logDiagnostic('error', 'ui', error.message || 'React 渲染异常', undefined, trimStackPaths(`${error.stack || ''}\n${info.componentStack || ''}`),) }
  componentDidMount() { this.mounted = true }
  componentDidUpdate(prevProps: Props) { if (prevProps.resetKey !== this.props.resetKey) { this.clearCopyFeedbackTimer() } }
  componentWillUnmount() { this.mounted = false
    this.clearCopyFeedbackTimer() }
  private clearCopyFeedbackTimer() { if (this.copyFeedbackTimer !== null) { clearTimeout(this.copyFeedbackTimer)
      this.copyFeedbackTimer = null } }
  private showCopyFeedback(copied: boolean) { if (!this.mounted) return
    this.clearCopyFeedbackTimer()
    this.setState({ copied, copyFailed: !copied })
    this.copyFeedbackTimer = setTimeout(() => { this.copyFeedbackTimer = null
      this.setState({ copied: false, copyFailed: false }) }, 2000) }
  copyReport = async () => { try { await copyTextToClipboard(exportDiagnosticsAsText())
      this.showCopyFeedback(true) } catch { this.showCopyFeedback(false) } }
  render() {
    if (!this.state.error) return this.props.children
    const isInline = Boolean(this.props.inline)
    return (
      <div role="alert" className={isInline ? 'error-boundary-inline' : 'error-boundary-screen'}>
        <div className="error-boundary-card">
          <strong className="error-boundary-title">{this.props.fallbackTitle || '页面出错了'}</strong>
          <div className="error-boundary-actions">
            <button
              type="button"
              className="settings-button is-primary"
              onClick={() => {
                if (isInline) {
                  this.clearCopyFeedbackTimer()
                  this.setState({ error: null, copied: false, copyFailed: false })
                } else {
                  window.location.reload()
                }
              }}
            >
              {isInline ? '重试模块' : '刷新页面'}
            </button>
            <button
              type="button"
              className={`settings-button${this.state.copyFailed ? ' is-danger' : ''}`}
              onClick={this.copyReport}
            >
              {this.state.copied ? '已复制日志' : this.state.copyFailed ? '复制失败' : '复制诊断日志'}
            </button>
          </div>
        </div>
      </div>
    )
  }
}
