import { afterEach, expect, test, vi } from 'vitest'
import { cleanup, click, render, waitFor } from '../test/render'
import { useMailStore } from '../store/mailStore'
import { CodeFolder } from './verification_codes'

afterEach(()=>{
  cleanup()
  vi.unstubAllGlobals()
  useMailStore.setState({hideCodes:true, selectedKey:null})
})

test('a failed read can retry, explicit copy preserves leading zeros and failed copy hides the code',async()=>{
  const writeText=vi.fn().mockRejectedValueOnce(new Error('001234')).mockResolvedValue(undefined)
  vi.stubGlobal('navigator',{clipboard:{writeText}})
  const row={id:'one',from_address:'from@example.org',account_email:'box@example.org',
    verification:{codes:['001234','002345'],expires_at:'2026-01-01T00:00:00Z'}}
  const fetch=vi.fn().mockResolvedValueOnce(Response.json({},{status:500}))
    .mockResolvedValueOnce(Response.json({items:[row],indexing:false}))
    .mockResolvedValueOnce(Response.json({},{status:404}))
  vi.stubGlobal('fetch',fetch)
  const {container}=await render(<CodeFolder/>)
  const button=(name:string)=>[...container.querySelectorAll('button')].find(b=>b.textContent?.includes(name))!
  await waitFor(()=>expect(button('重试')).toBeTruthy())
  await click(button('重试'))
  await waitFor(()=>expect(container.textContent).toContain('已过期'))
  expect(writeText).not.toHaveBeenCalled()
  await click(button('复制码1'))
  await waitFor(()=>expect(container.textContent).toContain('复制失败'))
  expect(container.textContent).not.toContain('001234')
  await click(button('复制码2'))
  expect(writeText.mock.calls).toEqual([['001234'],['002345']])
  await click(button('from@example.org'))
  await waitFor(()=>expect(container.textContent).toContain('原信不可用'))
  expect(useMailStore.getState().selectedKey).toBeNull()
})

test('shows partial results while indexing, then allows paging and distinguishes an empty refresh',async()=>{
  const m={id:'a',from_address:'a@example.org',account_email:'box@example.org',verification:{codes:['000123']}}
  const fetch=vi.fn()
    .mockResolvedValueOnce(Response.json({items:[m],indexing:true}))
    .mockResolvedValueOnce(Response.json({items:[m],indexing:false,next_cursor:'page-2'}))
    .mockResolvedValueOnce(Response.json({items:[{...m,id:'b',from_address:'b@example.org'}],indexing:false}))
    .mockResolvedValueOnce(Response.json({items:[],indexing:false}))
  vi.stubGlobal('fetch',fetch)
  const {container}=await render(<CodeFolder/>)
  await waitFor(()=>expect(container.textContent).toContain('正在整理历史邮件'))
  expect(container.textContent).toContain('a@example.org')
  await waitFor(()=>expect(container.textContent).toContain('加载更早验证码'),3000)
  await click([...container.querySelectorAll('button')].find(b=>b.textContent==='加载更早验证码')!)
  await waitFor(()=>expect(container.textContent).toContain('b@example.org'))
  expect(fetch.mock.calls[2][0]).toContain('cursor=page-2')
  await click(container.querySelector('[aria-label="刷新验证码"]'))
  await waitFor(()=>expect(container.textContent).toContain('暂无验证码'))
  expect(container.querySelectorAll('article')).toHaveLength(0)
})
