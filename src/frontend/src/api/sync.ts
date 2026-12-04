import { api, type SyncPlanOut } from './client'
export const SYNC_POLL_INTERVAL_MS = 200
export const SYNC_POLL_MAX_CONSECUTIVE_FAILURES = 3
export function isSyncPlanTerminal(plan: SyncPlanOut): boolean { return plan.state === 'complete' || plan.state === 'failed' || plan.state === 'cancelled' }
export function syncPlanFailureDetail(plan: SyncPlanOut): string | null { if (plan.state !== 'failed') return null
  const message = (plan.errors ?? []).map((error) => error.safe_message).find((text) => !!text)
  return message ?? '同步失败' }
export function zeroTargetNote(reason: string | null | undefined): string | null { if (!reason) return null
  switch (reason) { case 'account_sync_disabled':
      return '账户同步已停用，未执行同步'
    case 'no_enabled_accounts':
      return '没有启用的账户，未执行同步'
    case 'folder_not_found':
    case 'folder_deleted':
      return '文件夹已不存在，未执行同步'
    case 'derived_view':
    case 'folder_not_selectable':
    case 'no_matching_folders':
      return '当前视图没有可同步的文件夹'
    case 'account_not_found':
      return '账户已不存在，未执行同步'
    default:
      return '当前视图没有可同步的目标' } }
export interface SyncPlanProgress { satisfied: number
  total: number
  running: boolean }
export function syncPlanProgress(plan: SyncPlanOut): SyncPlanProgress { return { satisfied: plan.satisfied_count, total: plan.target_count, running: plan.running_count > 0 || plan.queued_count > 0, }
}
export interface WaitForSyncPlanOptions { isCancelled?: () => boolean
  pollIntervalMs?: number
  onProgress?: (plan: SyncPlanOut) => void }
export interface SyncPlanWaitResult { plan: SyncPlanOut
  cancelled: boolean }
export async function waitForSyncPlan(initial: SyncPlanOut, options: WaitForSyncPlanOptions = {},): Promise<SyncPlanWaitResult> { const interval = options.pollIntervalMs ?? SYNC_POLL_INTERVAL_MS
  let current = initial
  let consecutivePollFailures = 0
  for (;;) { if (options.isCancelled?.()) return { plan: current, cancelled: true }
    if (isSyncPlanTerminal(current)) return { plan: current, cancelled: false }
    options.onProgress?.(current)
    await new Promise<void>((resolve) => setTimeout(resolve, interval))
    if (options.isCancelled?.()) return { plan: current, cancelled: true }
    try { current = await api.getSyncPlan(current.id)
      consecutivePollFailures = 0 } catch (error) { consecutivePollFailures += 1
      if (consecutivePollFailures >= SYNC_POLL_MAX_CONSECUTIVE_FAILURES) throw error } } }
