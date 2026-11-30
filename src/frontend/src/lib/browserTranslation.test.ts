// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { checkBrowserTranslation, detectSourceLanguage, translateInBrowser } from './browserTranslation'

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

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('detectSourceLanguage (local heuristic)', () => {
  it('detects languages by Unicode ranges without a built-in model', () => {
    expect(detectSourceLanguage('Hello world')).toBe('en')
    expect(detectSourceLanguage('你好世界')).toBe('zh')
    expect(detectSourceLanguage('Bonjour le monde')).toBe('en')
    expect(detectSourceLanguage('こんにちは世界')).toBe('ja')
    expect(detectSourceLanguage('안녕하세요')).toBe('ko')
    expect(detectSourceLanguage('Привет мир')).toBe('ru')
    expect(detectSourceLanguage('   ')).toBeNull()
  })
})

describe('checkBrowserTranslation (settings diagnostic)', () => {
  it('reports success with the translated sample when the browser can translate', async () => {
    installTranslator(async () => 'available', async (text) => `译:${text}`)
    const result = await checkBrowserTranslation()
    expect(result.supported).toBe(true)
    expect(result.apiPresent).toBe(true)
    expect(result.translated).toBe('译:Hello, this is a translation test.')
    expect(result.message).toContain('浏览器翻译可用')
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

describe('browserTranslation (t103 AC-004, AC-008)', () => {
  it('translates on-device with detected source language and never touches the network', async () => {
    const { translator } = installTranslator(async () => 'available', async (text) => `译:${text}`)
    const fetchSpy = vi.spyOn(globalThis, 'fetch')

    const result = await translateInBrowser(['Hello', 'World'])

    expect(result).toEqual(['译:Hello', '译:World'])
    expect(translator.translate).toHaveBeenCalledTimes(2)
    expect(translator.destroy).toHaveBeenCalled()
    expect(fetchSpy).not.toHaveBeenCalled()
    fetchSpy.mockRestore()
  })

  it('passes zh target and normalized source code to Translator', async () => {
    installTranslator(async () => 'available', async (text) => text)
    const TranslatorCtor = (globalThis as unknown as { Translator: { availability: ReturnType<typeof vi.fn>; create: ReturnType<typeof vi.fn> } }).Translator
    await translateInBrowser(['Привет мир'])
    expect(TranslatorCtor.availability).toHaveBeenCalledWith({ sourceLanguage: 'ru', targetLanguage: 'zh' })
  })

  it('returns null for unavailable state, but triggers create() for downloadable/downloading', async () => {
    installTranslator(async () => 'unavailable', async (text) => text)
    expect(await translateInBrowser(['Hello'])).toBeNull()
    vi.unstubAllGlobals()

    for (const state of ['downloadable', 'downloading'] as const) {
      const { translator } = installTranslator(async () => state, async (text) => `译:${text}`)
      const result = await translateInBrowser(['Hello'])
      expect(result).toEqual(['译:Hello'])
      const TranslatorCtor = (globalThis as unknown as { Translator: { create: ReturnType<typeof vi.fn> } }).Translator
      expect(TranslatorCtor.create).toHaveBeenCalledTimes(1)
      expect(translator.translate).toHaveBeenCalledTimes(1)
      vi.unstubAllGlobals()
    }
  })

  it('reports download progress from the Translator model', async () => {
    installTranslator(async () => 'downloadable', async (text) => text)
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
    expect(await translateInBrowser(['Hello'])).toBeNull()
  })

  it('falls back when availability never settles (hung browser API)', async () => {
    vi.useFakeTimers()
    try {
      vi.stubGlobal('Translator', {
        availability: vi.fn(() => new Promise(() => {})),
        create: vi.fn(),
      })
      const pending = translateInBrowser(['Hello'])
      await vi.advanceTimersByTimeAsync(9000)
      expect(await pending).toBeNull()
    } finally {
      vi.useRealTimers()
    }
  })

  it('maps traditional Chinese source text to zh-Hant', async () => {
    installTranslator(async () => 'available', async (text) => text)
    const TranslatorCtor = (globalThis as unknown as { Translator: { availability: ReturnType<typeof vi.fn> } }).Translator
    await translateInBrowser(['㐀 emacs'])
    expect(TranslatorCtor.availability).toHaveBeenCalledWith({ sourceLanguage: 'zh-Hant', targetLanguage: 'zh' })
  })
})
