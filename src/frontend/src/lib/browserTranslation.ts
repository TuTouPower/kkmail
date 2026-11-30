/**
 * t103: on-device translation via the browser Built-in AI Translator API.
 *
 * Available on desktop Chrome 138+ / Edge 148+ only. Once the language pack is
 * downloaded, text is translated on the device and never leaves it. This
 * module is called from the host page (top-level): a sandboxed mail iframe has
 * an opaque origin and has no Translator.
 *
 * Returns null when the browser or language pair is unsupported, or when the
 * on-device path fails, so the caller can fall back to the configured server.
 */

import { protectLiterals, restoreLiterals } from './mailTranslation'

type Availability = 'available' | 'downloadable' | 'downloading' | 'unavailable'

interface Monitor {
  addEventListener: (type: string, listener: (event: { loaded: number; total?: number }) => void) => void
}

interface TranslatorInstance {
  translate(input: string): Promise<string>
  destroy(): void
}

interface TranslatorOptions {
  sourceLanguage: string
  targetLanguage: string
  monitor?: (monitor: Monitor) => void
}

interface TranslatorConstructor {
  availability(options: TranslatorOptions): Promise<Availability>
  create(options: TranslatorOptions): Promise<TranslatorInstance>
}

type BuiltInAiHost = {
  Translator?: TranslatorConstructor
}

const host = self as unknown as BuiltInAiHost
const TARGET_LANGUAGE = 'zh'
const STEP_TIMEOUT_MS = 8000
const DOWNLOAD_TIMEOUT_MS = 300_000

/** Bound every on-device step so a hung browser API falls back to the server. */
function withTimeout<T>(promise: Promise<T>, label: string, timeoutMs = STEP_TIMEOUT_MS): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error(`browser translation ${label} timed out`)), timeoutMs)
    promise.then(
      (value) => { clearTimeout(timer); resolve(value) },
      (error) => { clearTimeout(timer); reject(error) },
    )
  })
}

/**
 * Detect the source language from the text itself, without a second built-in
 * model. Chrome's LanguageDetector model can remain `downloadable` forever on
 * some hosts, which blocks on-device translation; a Unicode-range heuristic
 * is enough to pick a supported source language for the Translator API.
 */
export function detectSourceLanguage(sample: string): string | null {
  if (!sample.trim()) return null
  // Extension A / compatibility ideographs skew Traditional; keep distinct from zh.
  if (/[\u3400-\u4dbf\uf900-\ufaff]/.test(sample)) return 'zh-Hant'
  if (/[\u3040-\u30ff]/.test(sample)) return 'ja'
  if (/[\uac00-\ud7af]/.test(sample)) return 'ko'
  if (/[\u4e00-\u9fff]/.test(sample)) return 'zh'
  if (/[\u0400-\u04ff]/.test(sample)) return 'ru'
  if (/[\u0590-\u05ff]/.test(sample)) return 'he'
  if (/[\u0600-\u06ff]/.test(sample)) return 'ar'
  if (/[\u0900-\u097f]/.test(sample)) return 'hi'
  if (/[\u0e00-\u0e7f]/.test(sample)) return 'th'
  return 'en'
}

export type TranslationProgress = { loaded: number; total: number | null }

/**
 * Translate visible text segments on-device.
 * Returns null (no fallback signal) when unsupported or when any step fails.
 * `downloadable` / `downloading` trigger the language-pack download via
 * create() (the caller's click supplies user activation) with progress feedback.
 */
export async function translateInBrowser(
  segments: string[],
  onProgress?: (progress: TranslationProgress) => void,
): Promise<string[] | null> {
  const Translator = host.Translator
  if (!Translator || segments.length === 0) return null

  let translator: TranslatorInstance | null = null
  try {
    const sample = segments.join(' ').slice(0, 1000)
    const sourceLanguage = detectSourceLanguage(sample)
    if (!sourceLanguage) return null

    const availability = await withTimeout(
      Translator.availability({ sourceLanguage, targetLanguage: TARGET_LANGUAGE }),
      'availability',
    )
    if (availability === 'unavailable') return null

    const downloadMonitor = (monitor: Monitor) => {
      monitor.addEventListener('downloadprogress', (event) => {
        onProgress?.({ loaded: event.loaded, total: event.total ?? null })
      })
    }

    translator = await withTimeout(
      Translator.create({
        sourceLanguage,
        targetLanguage: TARGET_LANGUAGE,
        monitor: downloadMonitor,
      }),
      'create',
      availability === 'available' ? STEP_TIMEOUT_MS : DOWNLOAD_TIMEOUT_MS,
    )

    const { segments: protectedSegments, literals } = protectLiterals(segments)
    const translations: string[] = []
    for (const segment of protectedSegments) {
      translations.push(await withTimeout(translator.translate(segment), 'translate'))
    }
    if (translations.length !== protectedSegments.length) return null
    return restoreLiterals(translations, literals)
  } catch {
    return null
  } finally {
    translator?.destroy()
  }
}

export interface BrowserTranslationCheck {
  supported: boolean
  apiPresent: boolean
  availability: string
  sample: string
  translated: string | null
  message: string
}

/** Diagnose the browser's built-in translation capability by actually translating a sample. */
export async function checkBrowserTranslation(
  onProgress?: (progress: TranslationProgress) => void,
): Promise<BrowserTranslationCheck> {
  const sample = 'Hello, this is a translation test.'
  const Translator = host.Translator
  if (!Translator) {
    return {
      supported: false, apiPresent: false, availability: 'none', sample, translated: null,
      message: '当前浏览器不提供内置翻译 API，请使用桌面 Chrome 138+ 或 Edge 148+。',
    }
  }
  let translator: TranslatorInstance | null = null
  try {
    const availability = await withTimeout(
      Translator.availability({ sourceLanguage: 'en', targetLanguage: TARGET_LANGUAGE }),
      'availability',
    )
    if (availability === 'unavailable') {
      return {
        supported: false, apiPresent: true, availability, sample, translated: null,
        message: '浏览器报告该语言对不可用（unavailable）。',
      }
    }
    const downloadMonitor = (monitor: Monitor) => {
      monitor.addEventListener('downloadprogress', (event) => {
        onProgress?.({ loaded: event.loaded, total: event.total ?? null })
      })
    }
    translator = await withTimeout(
      Translator.create({ sourceLanguage: 'en', targetLanguage: TARGET_LANGUAGE, monitor: downloadMonitor }),
      'create',
      availability === 'available' ? STEP_TIMEOUT_MS : DOWNLOAD_TIMEOUT_MS,
    )
    const translated = await withTimeout(translator.translate(sample), 'translate')
    return {
      supported: true, apiPresent: true, availability, sample, translated,
      message: availability === 'available'
        ? '浏览器翻译可用，可直接在邮件中点「翻译」使用。'
        : `语言包已下载（原状态 ${availability}），浏览器翻译可用。`,
    }
  } catch (err) {
    return {
      supported: false, apiPresent: true, availability: 'error', sample, translated: null,
      message: `浏览器翻译测试失败：${String((err as { message?: string })?.message || err)}`,
    }
  } finally {
    translator?.destroy()
  }
}
