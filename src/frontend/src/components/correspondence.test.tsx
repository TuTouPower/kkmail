import { act } from 'react'
import { afterEach, test, vi, expect } from 'vitest'
import { cleanup, click, render, waitFor } from '../test/render'
import { useMailStore } from '../store/mailStore'
import Correspondence from './correspondence'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  useMailStore.setState({ composePanel: null, composeSeed: undefined, threadEnabled:true, hideCodes:true })
})

test('reply requires a choice and confirmation before exposing a primary address', async () => {
  const draft = {to:'destination@example.org',text:'> quoted',files:[]}
  vi.stubGlobal('fetch', async (url:string)=>Response.json(url.endsWith('conversation') ? [] :
    {draft,sender:'main@example.org',missing:[],warn_identity:true,changed_target:true}))
  const confirm = vi.fn().mockReturnValueOnce(false).mockReturnValue(true)
  vi.stubGlobal('confirm',confirm)
  const {container}=await render(<Correspondence id="1"/>)
  const choose = async (name:string)=>{
    await click(container.querySelector('[aria-label="回复"]'))
    expect(useMailStore.getState().composeSeed).toBeUndefined()
    await click([...document.querySelectorAll('button')].find(b=>b.textContent===name)!)
  }
  await choose('回复')
  await waitFor(()=>expect(confirm).toHaveBeenCalled())
  expect(confirm.mock.calls[0][0]).toContain(draft.to)
  expect(confirm.mock.calls[0][0]).toContain('main@example.org')
  await choose('回复全部')
  await waitFor(()=>expect(useMailStore.getState().composeSeed?.draft.text).toBe(draft.text))
})

test('history omits focus, masks codes and does not change target or bypass missing file warning', async () => {
  vi.stubGlobal('fetch',async (url:string)=>Response.json(url.endsWith('conversation') ?
    [{id:'1',text:'current'},{id:'2',subject:'验证码 123456',codes:['123456'],text:'previous'}] :
    {draft:{},missing:['lost.pdf']}))
  const confirm=vi.fn(()=>false)
  vi.stubGlobal('confirm',confirm)
  const before=useMailStore.getState().selectedKey
  const {container}=await render(<Correspondence id="1"/>)
  await waitFor(()=>expect(container.querySelectorAll('[aria-label=邮件会话] details')).toHaveLength(1))
  expect(container.textContent).not.toContain('current')
  expect(container.querySelector('[aria-label=邮件会话] summary')?.textContent).toContain('••••••')
  expect(container.querySelector('details')?.open).toBe(false)
  act(() => useMailStore.getState().setHideCodes(false))
  await waitFor(() => expect(container.querySelector('[aria-label=邮件会话] summary')?.textContent).toContain('123456'))
  act(() => useMailStore.getState().setHideCodes(true))
  await waitFor(() => expect(container.querySelector('[aria-label=邮件会话] summary')?.textContent).toContain('••••••'))
  await click(container.querySelector('[aria-label=转发]'))
  await waitFor(()=>expect(confirm).toHaveBeenCalledWith(expect.stringContaining('lost.pdf')))
  expect(useMailStore.getState().composeSeed).toBeUndefined()
  await click(container.querySelector('[aria-label=单封模式]'))
  expect(container.textContent).not.toContain('previous')
  expect(useMailStore.getState().selectedKey).toBe(before)
})
