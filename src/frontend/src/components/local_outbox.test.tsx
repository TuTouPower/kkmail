import { act } from 'react'
import { afterEach, test, vi, expect } from 'vitest'
import { cleanup, click, render, waitFor } from '../test/render'
import { queryClient } from '../api/queries'
import { useMailStore } from '../store/mailStore'
import { OutboxList, OutboxReader } from './local_outbox'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  queryClient.clear()
  useMailStore.getState().setView({ type: 'allInbox' })
  useMailStore.setState({composePanel:null, composeSeed:undefined})
})

const item = (id: string) => ({id, subject:id, state:'draft', refused:[], revision:1, updated_at:new Date().toISOString()})
async function open() {
  useMailStore.getState().openOutbox()
  const {container} = await render(<><OutboxList/><OutboxReader/></>)
  const button = (name:string) => [...container.querySelectorAll('button')].find(b=>b.textContent?.includes(name))!
  return {container,button}
}

test('local outbox reads without editing, closes a hidden item and never sends', async () => {
  const calls:string[] = []
  let rows = [item('first'),item('second')]
  vi.stubGlobal('fetch', async (url:string) => {
    calls.push(url)
    return Response.json(url.includes('?') ? rows : {...rows[0],draft:{to:'a@example.org',text:'saved text',files:[]}})
  })
  const {container,button} = await open()
  await waitFor(()=>expect(button('first')).toBeTruthy())
  expect(calls[0]).toContain('visible_only=true')
  await click(button('first'))
  await waitFor(()=>expect(container.textContent).toContain('saved text'))
  expect(useMailStore.getState().composePanel).toBeFalsy()
  rows = rows.slice(1)
  await act(async()=>{await queryClient.invalidateQueries({queryKey:['outgoing']})})
  await waitFor(()=>expect(useMailStore.getState().mobileView).toBe('list'))
  expect(container.textContent).not.toContain('saved text')
  expect(calls.every(url=>!url.includes('/send'))).toBe(true)
})

test('older page can be deleted without reappearing, expired waiting has no undo', async () => {
  const head = Array.from({length:50},(_,i)=>item('subject'+i))
  let deleted = false
  vi.stubGlobal('confirm',()=>true)
  vi.stubGlobal('fetch',async (url:string,init?:RequestInit)=>{
    if(url.includes('/auth/me')) return Response.json({csrf_token:'local'})
    if(init?.method==='DELETE'){deleted=true;return Response.json(true)}
    if(url.includes('before_id=subject49')) return Response.json([...(deleted?[]:[item('old')]),{...item('late'), state:'waiting',due_at:new Date(0).toISOString()}])
    if(url.endsWith('/old')) return Response.json({...item('old'),draft:{files:[]}})
    return Response.json(head)
  })
  const {button,container}=await open()
  await waitFor(()=>expect(button('加载更早邮件')).toBeTruthy())
  await click(button('加载更早邮件'))
  await waitFor(()=>expect(button('old')).toBeTruthy())
  await click(button('old'))
  await click(button('删除'))
  await waitFor(()=>expect(button('old')).toBeFalsy())
  expect(deleted).toBe(true)
  await click(button('late'))
  await waitFor(()=>expect(container.textContent).toContain('已结束撤销窗口'))
  expect(button('撤销发送')).toBeFalsy()
})

test('undo returns the waiting record to pending without starting another submission', async () => {
  let row = {...item('undo'),state:'waiting',due_at:new Date(Date.now()+10000).toISOString()}
  const posted:string[]=[]
  vi.stubGlobal('fetch',async (url:string,init:RequestInit)=>{
    if (url.includes('/auth/me')) return Response.json({csrf_token:'local'})
    if (init.method==='POST') {
      posted.push(url)
      row={...row,state:'draft',revision:2}
      return Response.json(row)
    }
    if (url.includes('visible_only')) return Response.json([row])
    return Response.json({...row,draft:{files:[],text:'saved'}})
  })
  const {button}=await open()
  await waitFor(()=>expect(button('等待发送')).toBeTruthy())
  await click(button('等待发送'))
  await click(button('撤销发送'))
  await waitFor(()=>expect(button('继续编辑')?.disabled).toBe(false))
  expect(button('待发送')).toBeTruthy()
  expect(posted).toEqual(['/api/outgoing/undo/undo?revision=1'])
})

test('history and unknown results cannot be edited or automatically retried',async()=>{
  const rows=[{...item('receipt'),state:'partial',history:true,refused:['lost@example.org']},
    {...item('uncertain'),state:'unknown'}]
  const calls:string[]=[]
  vi.stubGlobal('fetch',async (url:string)=>{
    calls.push(url)
    return Response.json(url.includes('visible_only')?rows:{...rows[1],draft:{files:[]}})
  })
  const {button,container}=await open()
  await waitFor(()=>expect(button('receipt')).toBeTruthy())
  await click(button('receipt'))
  expect(container.textContent).toContain('lost@example.org')
  expect(button('编辑拒收地址')).toBeFalsy()
  await click(button('uncertain'))
  await waitFor(()=>expect(calls).toContain('/api/outgoing/uncertain'))
  expect(button('继续编辑')).toBeFalsy()
  expect(calls.some(url=>url.includes('/receipt')||url.includes('/send'))).toBe(false)
})
