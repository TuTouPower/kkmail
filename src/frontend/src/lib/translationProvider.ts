/**
 * Unified translation provider: selects on-device vs server engine and
 * classifies failures, so the reader no longer hardcodes the dual-path flow.
 */
import { translateMessage } from '../api/mailCore'
import { translateInBrowser, type TranslationProgress } from './browserTranslation'

export type TranslationEngine = 'browser' | 'server'

export interface TranslationOutcome {
  translations: string[]
  targetLang: string
  engine: TranslationEngine
}

export class TranslationNotConfiguredError extends Error {
  constructor() {
    super('translation service is not configured')
    this.name = 'TranslationNotConfiguredError'
  }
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
  try {
    const result = await translateMessage(messageId, segments, signal)
    return { translations: result.translations, targetLang: result.target_lang, engine: 'server' }
  } catch (err) {
    if ((err as { status?: number })?.status === 503) throw new TranslationNotConfiguredError()
    throw err
  }
}
