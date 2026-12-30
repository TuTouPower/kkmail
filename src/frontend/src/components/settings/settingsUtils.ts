import type { AccountSummary } from '../../api/client'

export type Section = 'accounts' | 'groups' | 'general' | 'storage'
export type Scope = Section | 'translation' | 'allowedSenders' | 'password'
export type Feedback = { message: string; error?: boolean }

export const providers: Record<string, string> = { imap: 'IMAP', graph: 'Microsoft Graph' }

export type HealthState = 'invalid' | 'paused' | 'unreachable' | 'degraded' | 'syncing' | 'idle'

export const healthLabels: Record<HealthState, string> = {
  invalid: '认证失败',
  paused: '已暂停·探测失败',
  unreachable: '网络不可达',
  degraded: '网络异常·重试中',
  syncing: '同步中',
  idle: '空闲',
}

export const healthIsError = (state: HealthState) =>
  state === 'invalid' || state === 'paused' || state === 'unreachable' || state === 'degraded'

export function accountHealth(account: AccountSummary): HealthState {
  if (account.credential_state === 'invalid') return 'invalid'
  if (account.sync_enabled === false && account.connectivity_state === 'unreachable') return 'paused'
  if (account.connectivity_state === 'unreachable') return 'unreachable'
  if (account.connectivity_state === 'degraded') return 'degraded'
  if (account.sync_activity === 'syncing') return 'syncing'
  return 'idle'
}

export const accountDomain = (email: string) => email.slice(email.lastIndexOf('@') + 1).trim().toLowerCase()
