/**
 * Unified translation provider: selects on-device vs server engine, batches
 * server requests inside the effective limits, and classifies failures so the
 * reader can show category-specific feedback.
 */
import { fetchTranslationLimits, translateMessage } from '../api/mailCore'
import { isApiError } from '../api/client'
import { translateInBrowser, type TranslationProgress } from './browserTranslation'
import { joinLongSegment, protectLiterals, restoreLiterals, splitLongSegment, unicodeLength } from './mailTranslation'

export type TranslationEngine = 'browser' | 'server'

export interface TranslationOutcome {
  translations: string[]
  targetLang: string
  engine: TranslationEngine
}

export type TranslationFailureKind = 'not_configured' | 'input_limit' | 'timeout' | 'unavailable'

export class TranslationRequestError extends Error {
  readonly kind: TranslationFailureKind

  constructor(kind: TranslationFailureKind, message: string) {
    super(message)
    this.name = 'TranslationRequestError'
    this.kind = kind
  }
}

const NOT_CONFIGURED_MESSAGE =
  '浏览器翻译不可用，且未配置服务端翻译。阅读页右上角「翻译」按钮可直接测试；'
  + '也可在「设置 → 通用 → 翻译服务」配置服务端翻译或检查浏览器是否支持内置翻译。'

export class TranslationNotConfiguredError extends TranslationRequestError {
  constructor() {
    super('not_configured', NOT_CONFIGURED_MESSAGE)
    this.name = 'TranslationNotConfiguredError'
  }
}

/** Wait longer than the server-side upstream timeout so the client never wins the race. */
export const CLIENT_TIMEOUT_MARGIN_MS = 5000

/** Whole-operation wall-clock budget, independent of the number of server batches. */
export const TRANSLATION_TOTAL_BUDGET_MS = 10 * 60_000

/** Bounded batch fan-out; beyond this the body is rejected with an explicit input error. */
export const MAX_TRANSLATION_BATCHES = 200

export function clientTimeoutMs(serverTimeoutS: number): number {
  return Math.ceil(Math.max(0, serverTimeoutS) * 1000) + CLIENT_TIMEOUT_MARGIN_MS
}

/** A single batch may always use its full server timeout; the total caps the rest. */
export function translationTotalBudgetMs(serverTimeoutS: number): number {
  return Math.max(TRANSLATION_TOTAL_BUDGET_MS, clientTimeoutMs(serverTimeoutS))
}

export interface PlannedUnit {
  segmentIndex: number
  partIndex: number
  text: string
}

export interface SplitPlan {
  segmentIndex: number
  gaps: string[]
}

export interface ServerTranslationPlan {
  original: string[]
  identity: Array<string | null>
  units: PlannedUnit[]
  batches: PlannedUnit[][]
  splits: SplitPlan[]
}

/**
 * Plan outbound server work: blank segments stay local identity items, a
 * single over-limit segment is split at sentence/whitespace boundaries, and
 * units are greedily batched inside both the character and count budgets.
 */
export function planServerTranslation(
  segments: string[],
  maxChars: number,
  maxSegments: number,
): ServerTranslationPlan {
  if (maxChars < 1 || maxSegments < 1) throw new RangeError('invalid translation limits')
  const identity: Array<string | null> = []
  const units: PlannedUnit[] = []
  const splits: SplitPlan[] = []
  segments.forEach((segment, segmentIndex) => {
    if (!segment.trim()) {
      identity[segmentIndex] = segment
      return
    }
    identity[segmentIndex] = null
    const { cores, gaps } = splitLongSegment(segment, maxChars)
    if (cores.length === 0) {
      identity[segmentIndex] = segment
      return
    }
    if (cores.some((core) => unicodeLength(core) > maxChars)) {
      throw new TranslationRequestError('input_limit', '正文中的受保护内容超出单批字符上限，请调高字符上限后重试。')
    }
    splits.push({ segmentIndex, gaps })
    cores.forEach((core, partIndex) => units.push({ segmentIndex, partIndex, text: core }))
  })

  const batches: PlannedUnit[][] = []
  let current: PlannedUnit[] = []
  let currentChars = 0
  for (const unit of units) {
    const length = unicodeLength(unit.text)
    if (current.length > 0 && (current.length >= maxSegments || currentChars + length > maxChars)) {
      batches.push(current)
      current = []
      currentChars = 0
    }
    current.push(unit)
    currentChars += length
  }
  if (current.length > 0) batches.push(current)

  return { original: [...segments], identity, units, batches, splits }
}

/** Put translated units back in original segment order, restoring split gaps. */
export function restoreServerTranslations(plan: ServerTranslationPlan, translatedUnits: string[]): string[] {
  if (translatedUnits.length !== plan.units.length) {
    throw new TranslationRequestError('unavailable', '翻译服务返回片段数量不一致，请重试。')
  }
  const grouped = new Map<number, string[]>()
  plan.units.forEach((unit, index) => {
    const list = grouped.get(unit.segmentIndex) ?? []
    list.push(translatedUnits[index])
    grouped.set(unit.segmentIndex, list)
  })
  const splitGaps = new Map(plan.splits.map((split) => [split.segmentIndex, split.gaps]))
  return plan.original.map((original, segmentIndex) => {
    const identity = plan.identity[segmentIndex]
    if (identity !== null) return identity
    const parts = grouped.get(segmentIndex) ?? []
    const gaps = splitGaps.get(segmentIndex)
    return gaps ? joinLongSegment(parts, gaps) : (parts[0] ?? original)
  })
}

function throwIfAborted(signal: AbortSignal): void {
  if (signal.aborted) throw new DOMException('translation aborted', 'AbortError')
}

function classifyServerFailure(err: unknown): unknown {
  if (err instanceof TranslationRequestError) return err
  if (isApiError(err)) {
    if (err.status === 503) return new TranslationNotConfiguredError()
    if (err.status === 422) {
      return new TranslationRequestError('input_limit', '正文超出翻译服务限制，请缩短内容后重试。')
    }
    if (err.code === 'timeout') {
      return new TranslationRequestError('timeout', '等待翻译服务响应超时，请重试。')
    }
    if (err.status === 502) {
      return new TranslationRequestError('unavailable', '翻译服务暂时不可用或超时，请稍后重试。')
    }
    return new TranslationRequestError('unavailable', '翻译失败，请重试。')
  }
  return err
}

export async function translateSegments(
  segments: string[],
  messageId: string,
  signal: AbortSignal,
  onProgress?: (progress: TranslationProgress) => void,
): Promise<TranslationOutcome> {
  const browser = await translateInBrowser(segments, onProgress)
  if (browser) {
    return { translations: browser, targetLang: 'zh-CN', engine: 'browser' }
  }

  const limits = await fetchTranslationLimits(signal)
  const protectedSegments = protectLiterals(segments)
  const plan = planServerTranslation(protectedSegments.segments, limits.max_chars, limits.max_segments)
  if (plan.batches.length > MAX_TRANSLATION_BATCHES) {
    throw new TranslationRequestError(
      'input_limit',
      `正文超出单次翻译分批上限（${MAX_TRANSLATION_BATCHES} 批），请缩短内容后重试。`,
    )
  }
  const deadline = Date.now() + translationTotalBudgetMs(limits.timeout_s)
  const translatedUnits: string[] = []
  let targetLang = 'zh-CN'
  for (const batch of plan.batches) {
    throwIfAborted(signal)
    const remainingMs = deadline - Date.now()
    if (remainingMs <= 0) {
      throw new TranslationRequestError('timeout', '翻译等待超时，请重试或缩短正文。')
    }
    let result
    try {
      result = await translateMessage(
        messageId,
        batch.map((unit) => unit.text),
        { signal, timeoutMs: Math.min(clientTimeoutMs(limits.timeout_s), remainingMs) },
      )
    } catch (err) {
      if (signal.aborted) throw err
      throw classifyServerFailure(err)
    }
    if (result.translations.length !== batch.length) {
      throw new TranslationRequestError('unavailable', '翻译服务返回片段数量不一致，请重试。')
    }
    translatedUnits.push(...result.translations)
    targetLang = result.target_lang
    throwIfAborted(signal)
  }
  return {
    translations: restoreLiterals(restoreServerTranslations(plan, translatedUnits), protectedSegments.literals),
    targetLang,
    engine: 'server',
  }
}
