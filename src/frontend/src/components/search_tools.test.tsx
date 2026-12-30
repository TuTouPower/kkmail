import { useMailStore } from '../store/mailStore'
import { canRemember } from '../lib/search_history'
import { test, expect, vi, afterEach } from 'vitest'
import { Highlight, SearchTools } from './search_tools'
import { cleanup, click, waitFor, render } from '../test/render'

afterEach(cleanup)
test('literal search highlight never creates markup', async () => {
  const { container } = await render(<Highlight text="<img onerror=fail> [Test]" term="[test]" />)
  expect(container.querySelector('img')).toBeNull()
  expect(container.querySelector('mark')?.textContent).toBe('[Test]')
})
test('sensitive queries are not remembered', () => {
  for (const q of ['001234', '验证码 1234', 'OTP 12459', 'token=abc', 'Bearer abc', 'eyJhbGciOiJIUzI1NiJ9.payload.signature']) expect(canRemember(q)).toBe(false)
  expect(canRemember('invoice')).toBe(true)
})

test('recent search supports removal, clearing and switching off', async () => {
  const { act } = await import('react')
  vi.useFakeTimers()
  try {
    localStorage.setItem('mail-search-tools',JSON.stringify({ disabled: false, recent:['older'], saved:[] }))
    const { container } = await render(<SearchTools term="invoice" />)
    await click(container.querySelector('summary'))
    await act(async () => { vi.advanceTimersByTime(1300) })
    await click(container.querySelector('[aria-label="删除记录 invoice"]'))
    expect(container.textContent).not.toContain('invoice')
    expect(container.textContent).toContain('older')
    await click([...container.querySelectorAll('button')].find(b => b.textContent === '清空记录')!)
    expect(container.textContent).not.toContain('older')
    await click(container.querySelector('input'))
    cleanup()
    const screen = await render(<SearchTools term="receipt" />)
    await act(async () => { vi.advanceTimersByTime(1300) })
    expect(screen.container.textContent).not.toContain('receipt')
  } finally { vi.useRealTimers(); localStorage.removeItem('mail-search-tools') }
})

test('missing account cannot expand a saved search', async () => {
  const previous = useMailStore.getState()
  vi.stubGlobal('fetch', async () => Response.json({ accounts: [], total: 0, offset: 0, limit: 200, has_more:false }))
  const saved = [{ name:'lost', query:'invoice', view:{type:'account',accountId:'gone'},filter:'all',exact:false }]
  localStorage.setItem('mail-search-tools', JSON.stringify({disabled:true,recent:[],saved}))
  try {
    const { container } = await render(<SearchTools term="" />)
    await click(container.querySelector('summary'))
    await click(container.querySelector('button'))
    await waitFor(() => expect(container.textContent).toContain('收藏范围已失效'))
    expect(useMailStore.getState().search).toBe(previous.search)
    expect(useMailStore.getState().view).toBe(previous.view)
    await click(container.querySelector('[aria-label="删除收藏 lost"]'))
    expect(container.textContent).not.toContain('lost')
  } finally { vi.unstubAllGlobals(); localStorage.removeItem('mail-search-tools') }
})

test('highlight only marks the excerpt when its field name matches too', async () => {
  const { container } = await render(<Highlight text="正文 · 请见正文附件" term="正文" context />)
  expect(container.querySelector('mark')?.previousSibling?.textContent).toContain('请见')
})

test('a pending timer respects another tab disabling history', async () => {
  const { act } = await import('react')
  vi.useFakeTimers()
  try {
    await render(<SearchTools term="invoice" />)
    const stopped = { disabled:true, recent:[], saved:[] }
    localStorage.setItem('mail-search-tools', JSON.stringify(stopped))
    await act(async () => { vi.advanceTimersByTime(1300) })
    expect(JSON.parse(localStorage.getItem('mail-search-tools')!)).toEqual(stopped)
  } finally { vi.useRealTimers(); localStorage.removeItem('mail-search-tools') }
})

test('deleting two records does not reinsert the active query', async () => {
  const { act } = await import('react')
  vi.useFakeTimers()
  try {
    localStorage.setItem('mail-search-tools',JSON.stringify({disabled:false, recent:['invoice','receipt'], saved:[]}))
    const { container } = await render(<SearchTools term="invoice" />)
    await click(container.querySelector('summary'))
    for (const q of ['invoice','receipt']) await click(container.querySelector('[aria-label="删除记录 ' + q + '"]'))
    await act(async () => { vi.advanceTimersByTime(1300) })
    expect(container.textContent).not.toContain('invoice')
  } finally { vi.useRealTimers(); localStorage.removeItem('mail-search-tools') }
})
