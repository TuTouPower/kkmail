import { protectLiterals, restoreLiterals } from './mailTranslation'
type Availability = 'available' | 'downloadable' | 'downloading' | 'unavailable'
interface Monitor { addEventListener: (type: string, listener: (event: { loaded: number; total?: number }) => void) => void }
interface LanguageDetectorResult { detectedLanguage: string
  confidence: number }
interface LanguageDetectorInstance { detect(input: string): Promise<LanguageDetectorResult[]>
  destroy(): void }
interface LanguageDetectorConstructor { availability(): Promise<Availability>
  create(options?: { monitor?: (monitor: Monitor) => void }): Promise<LanguageDetectorInstance> }
interface TranslatorInstance { translate(input: string): Promise<string>
  destroy(): void }
interface TranslatorOptions { sourceLanguage: string
  targetLanguage: string
  monitor?: (monitor: Monitor) => void }
interface TranslatorConstructor { availability(options: TranslatorOptions): Promise<Availability>
  create(options: TranslatorOptions): Promise<TranslatorInstance> }
type BuiltInAiHost = { Translator?: TranslatorConstructor
  LanguageDetector?: LanguageDetectorConstructor }
const host = self as unknown as BuiltInAiHost
const TARGET_LANGUAGE = 'zh'
const STEP_TIMEOUT_MS = 8000
const DOWNLOAD_TIMEOUT_MS = 300_000
function withTimeout<T>(promise: Promise<T>, label: string, timeoutMs = STEP_TIMEOUT_MS): Promise<T> { return new Promise<T>((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error(`browser translation ${label} timed out`)), timeoutMs)
    promise.then((value) => { clearTimeout(timer); resolve(value) }, (error) => { clearTimeout(timer); reject(error) },) }) }
function normalizeLanguage(code: string | undefined): string | null { if (!code) return null
  const lower = code.toLowerCase()
  if (lower.startsWith('zh-hant') || lower === 'zh-tw' || lower === 'zh-hk') return 'zh-Hant'
  if (lower.startsWith('zh')) return 'zh'
  const base = lower.split('-')[0]
  return /^[a-z]{2,3}$/.test(base) ? base : null }
export function detectScriptLanguage(sample: string): string | null { if (!sample.trim()) return null
  if (/[\u3400-\u4dbf\uf900-\ufaff]/.test(sample)) return 'zh-Hant'
  if (/[\u3040-\u30ff]/.test(sample)) return 'ja'
  if (/[\uac00-\ud7af]/.test(sample)) return 'ko'
  if (/[\u4e00-\u9fff]/.test(sample)) return 'zh'
  if (/[\u0400-\u04ff]/.test(sample)) return 'ru'
  if (/[\u0590-\u05ff]/.test(sample)) return 'he'
  if (/[\u0600-\u06ff]/.test(sample)) return 'ar'
  if (/[\u0900-\u097f]/.test(sample)) return 'hi'
  if (/[\u0e00-\u0e7f]/.test(sample)) return 'th'
  return null }
export async function detectSourceLanguage(sample: string): Promise<string | null> { if (!sample.trim()) return null
  const Detector = host.LanguageDetector
  if (Detector) { let detector: LanguageDetectorInstance | null = null
    try { const availability = await withTimeout(Detector.availability(), 'detector availability')
      if (availability === 'available') { detector = await withTimeout(Detector.create(), 'detector create')
        const results = await withTimeout(detector.detect(sample), 'detect')
        const best = [...results].sort((a, b) => b.confidence - a.confidence)[0]
        const detected = normalizeLanguage(best?.detectedLanguage)
        if (detected) return detected } } catch {
      /* fall through to the script heuristic */
    } finally { detector?.destroy() } }
  return detectScriptLanguage(sample) }
export type TranslationProgress = { loaded: number; total: number | null }
export async function translateInBrowser(segments: string[], onProgress?: (progress: TranslationProgress) => void,): Promise<string[] | null> { const Translator = host.Translator
  if (!Translator || segments.length === 0) return null
  let translator: TranslatorInstance | null = null
  try { const sample = segments.join(' ').slice(0, 1000)
    const sourceLanguage = await withTimeout(detectSourceLanguage(sample), 'language detection')
    if (!sourceLanguage) return null
    const availability = await withTimeout(Translator.availability({ sourceLanguage, targetLanguage: TARGET_LANGUAGE }), 'availability',)
    if (availability === 'unavailable') return null
    const downloadMonitor = (monitor: Monitor) => { monitor.addEventListener('downloadprogress', (event) => { onProgress?.({ loaded: event.loaded, total: event.total ?? null }) }) }
    translator = await withTimeout(Translator.create({ sourceLanguage, targetLanguage: TARGET_LANGUAGE, monitor: downloadMonitor, }), 'create', availability === 'available' ? STEP_TIMEOUT_MS : DOWNLOAD_TIMEOUT_MS,)
    const { segments: protectedSegments, literals } = protectLiterals(segments)
    const translations: string[] = []
    for (const segment of protectedSegments) { translations.push(await withTimeout(translator.translate(segment), 'translate')) }
    if (translations.length !== protectedSegments.length) return null
    return restoreLiterals(translations, literals) } catch { return null } finally { translator?.destroy() } }
export interface BrowserTranslationCheck { supported: boolean
  apiPresent: boolean
  availability: string
  sample: string
  translated: string | null
  message: string }
const SELF_TEST_NOTE = '此自测只覆盖 en→zh 样例；阅读页会按正文实际检测语言翻译，两者需分别判断。'
export async function checkBrowserTranslation(onProgress?: (progress: TranslationProgress) => void,): Promise<BrowserTranslationCheck> { const sample = 'Hello, this is a translation test.'
  const Translator = host.Translator
  if (!Translator) { return { supported: false, apiPresent: false, availability: 'none', sample, translated: null, message: '当前浏览器不提供内置翻译 API，请使用桌面 Chrome 138+ 或 Edge 148+。', } }
  let translator: TranslatorInstance | null = null
  try { const availability = await withTimeout(Translator.availability({ sourceLanguage: 'en', targetLanguage: TARGET_LANGUAGE }), 'availability',)
    if (availability === 'unavailable') { return { supported: false, apiPresent: true, availability, sample, translated: null, message: '浏览器报告该语言对不可用（unavailable）。', } }
    const downloadMonitor = (monitor: Monitor) => { monitor.addEventListener('downloadprogress', (event) => { onProgress?.({ loaded: event.loaded, total: event.total ?? null }) }) }
    translator = await withTimeout(Translator.create({ sourceLanguage: 'en', targetLanguage: TARGET_LANGUAGE, monitor: downloadMonitor }), 'create',
      availability === 'available' ? STEP_TIMEOUT_MS : DOWNLOAD_TIMEOUT_MS,)
    const translated = await withTimeout(translator.translate(sample), 'translate')
    const detectorNote = host.LanguageDetector ? SELF_TEST_NOTE : '当前浏览器未提供语言检测 API，拉丁文字正文会回退服务端翻译。'
    return { supported: true, apiPresent: true, availability, sample, translated, message: availability === 'available'
        ? `浏览器翻译可用，可直接在邮件中点「翻译」使用。${detectorNote}`
        : `语言包已下载（原状态 ${availability}），浏览器翻译可用。${detectorNote}`, } } catch (err) { return { supported: false, apiPresent: true, availability: 'error', sample, translated: null, message: `浏览器翻译测试失败：${String((err as { message?: string })?.message || err)}`, } } finally { translator?.destroy() } }
