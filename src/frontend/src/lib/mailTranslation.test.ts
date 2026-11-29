// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import {
  applyTranslationsToHtml,
  extractVisibleTextSegments,
  joinPlainText,
  protectLiterals,
  restoreLiterals,
  splitPlainText,
} from './mailTranslation'

describe('mailTranslation', () => {
  it('extracts only visible text nodes in document order (t103 AC-008)', () => {
    const html = [
      '<div><p>Hello <b>world</b>!</p>',
      '<a href="https://tracker.test/click">Open link</a>',
      '<span hidden>hidden text</span>',
      '<span style="display:none">style hidden</span>',
      '<span aria-hidden="true">aria hidden</span>',
      '<script>var x = "script text"</script>',
      '<style>.a{content:"style text"}</style>',
      '<table><tr><td>Cell one</td><td>Cell two</td></tr></table></div>',
    ].join('')
    expect(extractVisibleTextSegments(html)).toEqual([
      'Hello ', 'world', '!', 'Open link', 'Cell one', 'Cell two',
    ])
  })

  it('writes translations back into the same structure without injecting markup (t103 AC-006)', () => {
    const html = '<div><p>Hello <b>world</b>!</p><a href="https://example.test">Open</a></div>'
    const out = applyTranslationsToHtml(html, ['你好 ', '世界', '！', '打开'])
    expect(out).toContain('<p>你好 <b>世界</b>！</p>')
    expect(out).toContain('href="https://example.test"')
    expect(out).not.toContain('<script')
  })

  it('escapes hostile translation text instead of executing it (t103 AC-008)', () => {
    const html = '<p>Hello</p>'
    const out = applyTranslationsToHtml(html, ['<script>alert(1)</script>'])
    expect(out).not.toContain('<script')
    expect(out).toContain('&lt;script&gt;')
  })

  it('refuses a partial write when translation count disagrees (t103 AC-005)', () => {
    expect(() => applyTranslationsToHtml('<p>a</p><p>b</p>', ['only one'])).toThrow()
  })

  it('round-trips plain-text paragraphs with their original separators (t103 AC-006)', () => {
    const body = 'First paragraph\n\n\nSecond paragraph\nThird line'
    const { segments, separators } = splitPlainText(body)
    expect(segments).toEqual(['First paragraph', 'Second paragraph\nThird line'])
    expect(joinPlainText(['第一段', '第二段\n第三行'], separators)).toBe('第一段\n\n\n第二段\n第三行')
  })

  it('protects URLs and codes per segment and restores them verbatim (t103 AC-006)', () => {
    const { segments, literals } = protectLiterals([
      'See https://example.test/a code 123456',
      'Another 987654 link www.test.org/x',
    ])
    expect(segments[0]).toContain('{{KK0}}')
    expect(segments[0]).toContain('{{KK1}}')
    expect(segments[1]).toContain('{{KK2}}')
    expect(segments[1]).toContain('{{KK3}}')
    expect(JSON.stringify(segments)).not.toContain('123456')
    expect(JSON.stringify(segments)).not.toContain('987654')

    const restored = restoreLiterals(['请见 {{KK0}} 验证码 {{KK1}}', '另一 {{KK2}} 地址 {{KK3}}'], literals)
    expect(restored[0]).toBe('请见 https://example.test/a 验证码 123456')
    expect(restored[1]).toBe('另一 987654 地址 www.test.org/x')
  })
})
