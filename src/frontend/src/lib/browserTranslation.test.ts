// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  checkBrowserTranslation,
  detectScriptLanguage,
  detectSourceLanguage,
  translateInBrowser,
} from './browserTranslation'

type TranslateFn = (input: string) => Promise<string>

function installTranslator(
  availability: (options: { sourceLanguage: string; targetLanguage: string }) => Promise<string>,
  translate: TranslateFn,
) {
  const translator = {
    translate: vi.fn(translate),
    destroy: vi.fn(),
  }
  vi.stubGlobal('Translator', {
    availability: vi.fn(availability),
    create: vi.fn(async (options?: { monitor?: (m: { addEventListener: (type: string, cb: (e: { loaded: number; total?: number }) => void) => void }) => void }) => {
      options?.monitor?.({
        addEventListener: (type, cb) => {
          if (type === 'downloadprogress') cb({ loaded: 0.4, total: 1 })
        },
      })
      return translator
    }),
  })
  return { translator }
}

function installDetector(
  availability: () => Promise<string>,
  detect: () => Promise<Array<{ detectedLanguage: string; confidence: number }>>,
) {
  const detector = {
    detect: vi.fn(detect),
    destroy: vi.fn(),
  }
  vi.stubGlobal('LanguageDetector', {
    availability: vi.fn(availability),
    create: vi.fn(async () => detector),
  })
  return { detector }
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('detectScriptLanguage (local fallback)', () => {
  it('detects non-Latin scripts without a built-in model and never guesses Latin', () => {
    expect(detectScriptLanguage('你好世界')).toBe('zh')
    expect(detectScriptLanguage('こんにちは世界')).toBe('ja')
    expect(detectScriptLanguage('안녕하세요')).toBe('ko')
    expect(detectScriptLanguage('Привет мир')).toBe('ru')
    expect(detectScriptLanguage('Hello world')).toBeNull()
    expect(detectScriptLanguage('Bonjour le monde')).toBeNull()
    expect(detectScriptLanguage('   ')).toBeNull()
  })

  it('maps traditional Chinese source text to zh-Hant', () => {
    expect(detectScriptLanguage('㐀 emacs')).toBe('zh-Hant')
  })
})

describe('detectSourceLanguage (LanguageDetector gate)', () => {
  it('uses the detector only when its model is already available', async () => {
    const { detector } = installDetector(async () => 'available', async () => [{ detectedLanguage: 'fr', confidence: 0.97 }])
    expect(await detectSourceLanguage('Bonjour le monde')).toBe('fr')
    expect(detector.detect).toHaveBeenCalledTimes(1)
    expect(detector.destroy).toHaveBeenCalled()
  })

  it('never creates a downloadable detector and falls back for non-Latin text', async () => {
    const Detector = { availability: vi.fn(async () => 'downloadable'), create: vi.fn() }
    vi.stubGlobal('LanguageDetector', Detector)
    expect(await detectSourceLanguage('Привет мир')).toBe('ru')
    expect(Detector.create).not.toHaveBeenCalled()
  })

  it('returns null for Latin text when the detector is not available, so the caller uses the server', async () => {
    const Detector = { availability: vi.fn(async () => 'downloadable'), create: vi.fn() }
    vi.stubGlobal('LanguageDetector', Detector)
    expect(await detectSourceLanguage('Bonjour le monde')).toBeNull()
    expect(Detector.create).not.toHaveBeenCalled()
  })

  it('returns null for Latin text when the detector API is absent', async () => {
    vi.stubGlobal('LanguageDetector', undefined)
    expect(await detectSourceLanguage('Hello world')).toBeNull()
  })
})

describe('checkBrowserTranslation (settings diagnostic)', () => {
  it('reports en→zh success with the translated sample and an independent reader-path note', async () => {
    installTranslator(async () => 'available', async (text) => `译:${text}`)
    installDetector(async () => 'downloadable', async () => [{ detectedLanguage: 'en', confidence: 1 }])
    const result = await checkBrowserTranslation()
    expect(result.supported).toBe(true)
    expect(result.apiPresent).toBe(true)
    expect(result.translated).toBe('译:Hello, this is a translation test.')
    expect(result.message).toContain('浏览器翻译可用')
    expect(result.message).toContain('阅读页')
    expect(result.message).toContain('en→zh')
    const Detector = (globalThis as unknown as { LanguageDetector: { create: ReturnType<typeof vi.fn> } }).LanguageDetector
    expect(Detector.create).not.toHaveBeenCalled()
  })

  it('reports unsupported when the API is absent', async () => {
    vi.stubGlobal('Translator', undefined)
    const result = await checkBrowserTranslation()
    expect(result.supported).toBe(false)
    expect(result.apiPresent).toBe(false)
    expect(result.message).toContain('不提供内置翻译 API')
  })

  it('reports unavailable when the language pair is not supported', async () => {
    installTranslator(async () => 'unavailable', async (text) => text)
    const result = await checkBrowserTranslation()
    expect(result.supported).toBe(false)
    expect(result.availability).toBe('unavailable')
    expect(result.message).toContain('unavailable')
  })
})

describe('browserTranslation', () => {
  it('translates on-device with the detected language and never touches the network', async () => {
    const { translator } = installTranslator(async () => 'available', async (text) => `译:${text}`)
    installDetector(async () => 'available', async () => [{ detectedLanguage: 'en', confidence: 0.99 }])
    const fetchSpy = vi.spyOn(globalThis, 'fetch')

    const result = await translateInBrowser(['Hello', 'World'])

    expect(result).toEqual(['译:Hello', '译:World'])
    expect(translator.translate).toHaveBeenCalledTimes(2)
    expect(translator.destroy).toHaveBeenCalled()
    expect(fetchSpy).not.toHaveBeenCalled()
    fetchSpy.mockRestore()
  })

  it('passes zh target and the real detected source code to Translator', async () => {
    installTranslator(async () => 'available', async (text) => text)
    installDetector(async () => 'available', async () => [{ detectedLanguage: 'fr', confidence: 0.96 }])
    const TranslatorCtor = (globalThis as unknown as { Translator: { availability: ReturnType<typeof vi.fn> } }).Translator
    await translateInBrowser(['Bonjour le monde'])
    expect(TranslatorCtor.availability).toHaveBeenCalledWith({ sourceLanguage: 'fr', targetLanguage: 'zh' })
  })

  it('does not call Translator for Latin text when no detector model is available', async () => {
    const { translator } = installTranslator(async () => 'available', async (text) => text)
    vi.stubGlobal('LanguageDetector', {
      availability: vi.fn(async () => 'downloadable'),
      create: vi.fn(),
    })
    const TranslatorCtor = (globalThis as unknown as { Translator: { availability: ReturnType<typeof vi.fn>; create: ReturnType<typeof vi.fn> } }).Translator
    expect(await translateInBrowser(['Bonjour le monde'])).toBeNull()
    expect(TranslatorCtor.availability).not.toHaveBeenCalled()
    expect(TranslatorCtor.create).not.toHaveBeenCalled()
    expect(translator.translate).not.toHaveBeenCalled()
  })

  it('returns null for unavailable state, but triggers create() for downloadable/downloading', async () => {
    installTranslator(async () => 'unavailable', async (text) => text)
    installDetector(async () => 'available', async () => [{ detectedLanguage: 'en', confidence: 0.99 }])
    expect(await translateInBrowser(['Hello'])).toBeNull()
    vi.unstubAllGlobals()

    for (const state of ['downloadable', 'downloading'] as const) {
      const { translator } = installTranslator(async () => state, async (text) => `译:${text}`)
      installDetector(async () => 'available', async () => [{ detectedLanguage: 'en', confidence: 0.99 }])
      const result = await translateInBrowser(['Hello'])
      expect(result).toEqual(['译:Hello'])
      const TranslatorCtor = (globalThis as unknown as { Translator: { create: ReturnType<typeof vi.fn> } }).Translator
      expect(TranslatorCtor.create).toHaveBeenCalledTimes(1)
      expect(translator.translate).toHaveBeenCalledTimes(1)
      vi.unstubAllGlobals()
    }
  })

  it('reports Translator download progress', async () => {
    installTranslator(async () => 'downloadable', async (text) => text)
    installDetector(async () => 'available', async () => [{ detectedLanguage: 'en', confidence: 0.99 }])
    const progress: Array<{ loaded: number; total: number | null }> = []
    await translateInBrowser(['Hello'], (p) => progress.push(p))
    expect(progress.length).toBeGreaterThan(0)
    expect(progress.every(p => p.loaded >= 0 && p.loaded <= (p.total ?? 1))).toBe(true)
  })

  it('returns null when the browser has no built-in AI APIs', async () => {
    vi.stubGlobal('Translator', undefined)
    expect(await translateInBrowser(['Hello'])).toBeNull()
  })

  it('returns null when on-device translation throws, so caller can fall back', async () => {
    installTranslator(async () => 'available', async () => { throw new Error('model failed') })
    installDetector(async () => 'available', async () => [{ detectedLanguage: 'en', confidence: 0.99 }])
    expect(await translateInBrowser(['Hello'])).toBeNull()
  })

  it('falls back when availability never settles (hung browser API)', async () => {
    vi.useFakeTimers()
    try {
      vi.stubGlobal('Translator', {
        availability: vi.fn(() => new Promise(() => {})),
        create: vi.fn(),
      })
      installDetector(async () => 'available', async () => [{ detectedLanguage: 'en', confidence: 0.99 }])
      const pending = translateInBrowser(['Hello'])
      await vi.advanceTimersByTimeAsync(9000)
      expect(await pending).toBeNull()
    } finally {
      vi.useRealTimers()
    }
  })

  it('uses the script fallback for non-Latin text without a detector', async () => {
    installTranslator(async () => 'available', async (text) => text)
    vi.stubGlobal('LanguageDetector', undefined)
    const TranslatorCtor = (globalThis as unknown as { Translator: { availability: ReturnType<typeof vi.fn> } }).Translator
    await translateInBrowser(['㐀 emacs'])
    expect(TranslatorCtor.availability).toHaveBeenCalledWith({ sourceLanguage: 'zh-Hant', targetLanguage: 'zh' })
  })
})
