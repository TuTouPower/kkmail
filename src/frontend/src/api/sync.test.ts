import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  isSyncPlanTerminal,
  syncPlanFailureDetail,
  syncPlanProgress,
  waitForSyncPlan,
  zeroTargetNote,
} from './sync'
import { __resetCsrfForTests, type SyncPlanOut } from './client'

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

function plan(over: Partial<SyncPlanOut> = {}): SyncPlanOut {
  return {
    id: 'plan-1',
    client_request_id: 'client-1',
    mode: 'delta',
    trigger: 'manual',
    priority_class: 'foreground',
    state: 'running',
    intent: { scope: { kind: 'all', folder_role: 'inbox' } },
    target_count: 1,
    queued_count: 0,
    running_count: 1,
    satisfied_count: 0,
    failed_count: 0,
    created_at: '2026-10-28T00:00:00Z',
    finished_at: null,
    zero_target_reason: null,
    targets: [],
    errors: [],
    ...over,
  } as SyncPlanOut
}

afterEach(() => {
  vi.unstubAllGlobals()
  __resetCsrfForTests()
})

describe('plan state helpers', () => {
  it('treats queued/running as non-terminal and complete/failed/cancelled as terminal', () => {
    expect(isSyncPlanTerminal(plan({ state: 'queued' }))).toBe(false)
    expect(isSyncPlanTerminal(plan({ state: 'running' }))).toBe(false)
    expect(isSyncPlanTerminal(plan({ state: 'complete' }))).toBe(true)
    expect(isSyncPlanTerminal(plan({ state: 'failed' }))).toBe(true)
    expect(isSyncPlanTerminal(plan({ state: 'cancelled' }))).toBe(true)
  })

  it('reports the first safe failure message, with a generic fallback', () => {
    expect(syncPlanFailureDetail(plan({ state: 'running' }))).toBeNull()
    expect(
      syncPlanFailureDetail(
        plan({
          state: 'failed',
          errors: [{ target_id: 't1', code: 'auth_failed', safe_message: '密码错误' }],
        }),
      ),
    ).toBe('密码错误')
    expect(syncPlanFailureDetail(plan({ state: 'failed', errors: [] }))).toBe('同步失败')
  })

  it('derives progress from plan counters, including background targets', () => {
    expect(syncPlanProgress(plan({ target_count: 3, satisfied_count: 1, running_count: 2 }))).toEqual({
      satisfied: 1,
      total: 3,
      running: true,
    })
    expect(syncPlanProgress(plan({ target_count: 3, satisfied_count: 3, running_count: 0 }))).toEqual({
      satisfied: 3,
      total: 3,
      running: false,
    })
  })

  it('maps zero-target reasons to explicit user-facing notes', () => {
    expect(zeroTargetNote(null)).toBeNull()
    expect(zeroTargetNote('account_sync_disabled')).toContain('同步已停用')
    expect(zeroTargetNote('no_matching_folders')).toContain('没有可同步的文件夹')
    expect(zeroTargetNote('folder_deleted')).toContain('已不存在')
    expect(zeroTargetNote('something_else')).toContain('没有可同步的目标')
  })
})

describe('waitForSyncPlan', () => {
  it('keeps polling while a plan is open and returns the terminal plan', async () => {
    const responses = [
      plan({ state: 'running', running_count: 1 }),
      plan({ state: 'running', running_count: 1, satisfied_count: 1, target_count: 2 }),
      plan({ state: 'complete', running_count: 0, satisfied_count: 2, target_count: 2 }),
    ]
    vi.stubGlobal('fetch', vi.fn(async () => json(responses.shift() ?? responses[0])))

    const progress: number[] = []
    const result = await waitForSyncPlan(plan({ target_count: 2 }), {
      pollIntervalMs: 1,
      onProgress: (current) => progress.push(current.satisfied_count),
    })
    expect(result.cancelled).toBe(false)
    expect(result.plan.state).toBe('complete')
    expect(progress.length).toBeGreaterThan(0)
  })

  it('waits endlessly when the plan keeps making progress (no deadline)', async () => {
    let calls = 0
    vi.stubGlobal('fetch', vi.fn(async () => {
      calls += 1
      if (calls < 8) return json(plan({ state: 'running' }))
      return json(plan({ state: 'complete', running_count: 0, satisfied_count: 1 }))
    }))
    const result = await waitForSyncPlan(plan(), { pollIntervalMs: 1 })
    expect(calls).toBe(8)
    expect(result.plan.state).toBe('complete')
  })

  it('reports cancellation instead of overwriting a retired generation', async () => {
    let releasePoll!: () => void
    const pollGate = new Promise<void>((resolve) => { releasePoll = resolve })
    let signalStarted!: () => void
    const started = new Promise<void>((resolve) => { signalStarted = resolve })
    vi.stubGlobal('fetch', vi.fn(async () => {
      signalStarted()
      await pollGate
      return json(plan({ state: 'complete', running_count: 0, satisfied_count: 1 }))
    }))

    let active = true
    const pending = waitForSyncPlan(plan(), { pollIntervalMs: 1, isCancelled: () => !active })
    await started
    active = false
    releasePoll()
    const result = await pending
    expect(result.cancelled).toBe(true)
  })

  it('tolerates transient poll failures until the consecutive budget is exhausted', async () => {
    let calls = 0
    vi.stubGlobal('fetch', vi.fn(async () => {
      calls += 1
      if (calls < 3) return json({ detail: 'blip' }, 500)
      return json(plan({ state: 'complete', running_count: 0, satisfied_count: 1 }))
    }))
    const result = await waitForSyncPlan(plan(), { pollIntervalMs: 1 })
    expect(result.plan.state).toBe('complete')
  })

  it('surfaces a sustained poll outage', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => json({ detail: 'down' }, 503)))
    await expect(waitForSyncPlan(plan(), { pollIntervalMs: 1 })).rejects.toThrow()
  })
})
