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

interface LanguageDetectorResult {
  detectedLanguage: string
  confidence: number
}

interface LanguageDetectorInstance {
  detect(input: string): Promise<LanguageDetectorResult[]>
  destroy(): void
}

interface LanguageDetectorConstructor {
  availability(): Promise<Availability>
  create(options?: { monitor?: (monitor: Monitor) => void }): Promise<LanguageDetectorInstance>
}

interface TranslatorInstance {
  translate(input: string): Promise<string>
  destroy(): void
}

interface Monitor {
  addEventListener: (type: string, listener: (event: { loaded: number; total?: number }) => void) => void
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
  LanguageDetector?: LanguageDetectorConstructor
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

/** Map detected BCP 47 codes to the codes Chrome's Translator understands. */
function normalizeLanguage(code: string | undefined): string | null {
  if (!code) return null
  const lower = code.toLowerCase()
  if (lower.startsWith('zh-hant') || lower === 'zh-tw' || lower === 'zh-hk') return 'zh-Hant'
  if (lower.startsWith('zh')) return 'zh'
  const base = lower.split('-')[0]
  return /^[a-z]{2,3}$/.test(base) ? base : null
}

export async function detectSourceLanguage(
  sample: string,
  onProgress?: (progress: TranslationProgress) => void,
): Promise<string | null> {
  const Detector = host.LanguageDetector
  if (!Detector) return null
  try {
    const availability = await withTimeout(Detector.availability(), 'detector availability')
    if (availability === 'unavailable') return null
    const monitor = (m: Monitor) => {
      m.addEventListener('downloadprogress', (event) => {
        onProgress?.({ loaded: event.loaded, total: event.total ?? null })
      })
    }
    const detector = await withTimeout(
      Detector.create({ monitor }),
      'detector create',
      availability === 'available' ? STEP_TIMEOUT_MS : DOWNLOAD_TIMEOUT_MS,
    )
    try {
      const results = await detector.detect(sample)
      const best = results.sort((a, b) => b.confidence - a.confidence)[0]
      return normalizeLanguage(best?.detectedLanguage)
    } finally {
      detector.destroy()
    }
  } catch {
    return null
  }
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
    const sourceLanguage = await withTimeout(detectSourceLanguage(sample), 'language detection')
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
