import { act } from 'react'
import { afterEach, test, expect, vi } from 'vitest'
import { cleanup, render, click, waitFor } from '../test/render'
import { MailTarget, MessageTools } from './message_tools'
import { useMailStore } from '../store/mailStore'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  window.history.replaceState(null, '', '/')
  useMailStore.setState({ selectedKey:null, linkedMail:undefined })
})

test('invalid and absent message links cannot redirect to an external page', async () => {
  const fetch = vi.fn().mockResolvedValue(Response.json({detail:'missing'}, {status:404}))
  vi.stubGlobal('fetch', fetch)
  window.history.replaceState(null, '', '/#message=https://example.org')
  const { container } = await render(<MailTarget />)
  await waitFor(() => expect(container.querySelector('[role=alert]')).toBeTruthy())
  expect(fetch).not.toHaveBeenCalled()
  await act(async () => {
    window.location.hash = 'message=17263510-8509-4301-902f-30011b03bdaa'
  })
  await waitFor(() => expect(fetch).toHaveBeenCalled())
  expect(useMailStore.getState().selectedKey).toBeNull()
})

test('source is inert and copy can be retried', async () => {
  const writeText = vi.fn().mockRejectedValueOnce(new Error()).mockResolvedValueOnce(undefined)
  vi.stubGlobal('navigator', {clipboard:{writeText}})
  vi.stubGlobal('fetch', async () => Response.json('Received: a\r\n\r\n<img src="https://example.org">'))
  const { container } = await render(<MessageTools id="uid" />)
  await click(container.querySelector('button'))
  await waitFor(() => expect(container.textContent).toContain('复制失败'))
  await click(container.querySelector('button'))
  expect(writeText.mock.calls[1][0]).toBe(location.origin + '/#message=uid')
  await click(container.querySelectorAll('button')[1])
  await waitFor(() => expect(container.querySelector('pre')?.textContent).toContain('<img'))
  expect(container.querySelector('img')).toBeNull()
})

test('closing restores the reader scroll and switching cannot reveal an old request', async () => {
  let release!: (r: Response) => void
  const late = new Promise<Response>(resolve => { release = resolve })
  const fetch = vi.fn()
    .mockResolvedValueOnce(Response.json('old source'))
    .mockReturnValueOnce(late)
    .mockResolvedValueOnce(Response.json({detail:'pending'}, {status:409}))
    .mockResolvedValueOnce(Response.json({detail:'offline'}, {status:503}))
  vi.stubGlobal('fetch', fetch)
  function Reader() {
    const [id, select] = React.useState('a')
    return <div className="reader-scroll"><MessageTools key={id} id={id} /><p>body {id}</p><button onClick={() => select('b')}>next</button></div>
  }
  const React = await import('react')
  const { container } = await render(<Reader />)
  const scroll = container.querySelector('.reader-scroll')!
  const toggle = () => click(container.querySelectorAll('button')[1])
  scroll.scrollTop = 120
  await toggle()
  await waitFor(() => expect(container.querySelector('pre')?.textContent).toBe('old source'))
  scroll.scrollTop = 340
  await toggle()
  expect(scroll.scrollTop).toBe(120)
  expect(container.querySelector('pre, a[download]')).toBeNull()
  await toggle()
  expect(container.textContent).toContain('正在获取原文')
  await click(container.querySelectorAll('button')[2])
  await toggle()
  await waitFor(() => expect(container.textContent).toContain('暂时无法获取原文'))
  await act(async () => { release(Response.json('previous secret')) })
  expect(container.textContent).not.toContain('previous secret')
  expect(container.textContent).toContain('body b')
})

test.each([200, 404])('late locate %i cannot replace a later selection or raise an alert', async status => {
  const a = '17263510-8509-4301-902f-30011b03bdaa'
  const b = '17263510-8509-4301-902f-30011b03bdab'
  let release!: (r: Response) => void
  const delayed = new Promise<Response>(resolve => { release = resolve })
  vi.stubGlobal('fetch', () => delayed)
  window.history.replaceState(null, '', '/#message=' + a)
  const { container } = await render(<MailTarget />)
  await act(async () => {
    useMailStore.getState().setSelectedKey(b)
    release(Response.json({ id: a }, { status }))
  })
  expect(location.hash).toBe('#message=' + b)
  expect(useMailStore.getState().selectedKey).toBe(b)
  expect(container.querySelector('[role=alert]')).toBeNull()
  await act(async () => useMailStore.getState().setSelectedKey(null))
  expect(location.hash).toBe('')
})

test('invalid links clear the previous reader and recover on selection', async () => {
  const id = '17263510-8509-4301-902f-30011b03bdaa'
  useMailStore.getState().setSelectedKey(id)
  window.history.replaceState(null, '', '/#message=https://example.org')
  const { container } = await render(<MailTarget />)
  await waitFor(() => expect(container.querySelector('[role=alert]')).toBeTruthy())
  expect(useMailStore.getState().selectedKey).toBeNull()
  await act(async () => useMailStore.getState().setSelectedKey(id))
  expect(container.querySelector('[role=alert]')).toBeNull()
  expect(location.hash).toBe('#message=' + id)
})
