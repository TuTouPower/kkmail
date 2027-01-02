import { act } from 'react'
import { afterEach, test, vi, expect } from 'vitest'
import { cleanup, click, render, waitFor } from '../test/render'
import { queryClient, queryKeys } from '../api/queries'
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
async function open(openStore: () => void = () => useMailStore.getState().openOutbox()) {
  openStore()
  const {container} = await render(<><OutboxList/><OutboxReader/></>)
  const button = (name:string) => [...container.querySelectorAll('button')].find(b=>b.textContent?.includes(name))!
  return {container,button}
}

test('local outbox does not expose the verification-code hide toggle', async () => {
  vi.stubGlobal('fetch', async (url: string) => Response.json(url.includes('visible_only') ? [item('none')] : item('none')))
  const { container, button } = await open()
  await waitFor(() => expect(button('none')).toBeTruthy())
  expect(container.textContent).not.toContain('隐藏验证码')
  expect(container.querySelector('.code-hidden-toggle')).toBeNull()
})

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

test('account filter scopes every outbox page and resets to aggregate view', async () => {
  const accountRows = sortedRows(51).map(row => ({ ...row, sender_id: 'acc-a' }))
  const other = { ...item('other-account'), sender_id: 'acc-b', updated_at: '2027-01-02T00:00:00Z' }
  const allRows = [other, ...accountRows]
  const listParams: URLSearchParams[] = []
  vi.stubGlobal('fetch', async (url: string) => {
    const target = new URL(url, 'http://localhost')
    if (target.pathname === '/api/outgoing' && target.searchParams.has('visible_only')) {
      listParams.push(target.searchParams)
      const accountId = target.searchParams.get('account_id')
      const filtered = allRows.filter(row => !accountId || row.sender_id === accountId)
      const start = filtered.findIndex(row => row.id === target.searchParams.get('before_id')) + 1
      return Response.json(filtered.slice(start, start + Number(target.searchParams.get('limit'))))
    }
    const hit = allRows.find(row => url.endsWith(row.id))
    return Response.json({ ...hit, draft: { files: [], text: 'scoped detail' } })
  })
  const { container, button } = await open(() => useMailStore.getState().openOutboxAccount('acc-a'))
  await waitFor(() => expect(button('row-051')).toBeTruthy())
  expect(button('other-account')).toBeFalsy()
  expect(listParams.every(params => params.get('account_id') === 'acc-a')).toBe(true)

  await click(button('加载更早邮件'))
  await waitFor(() => expect(button('row-001')).toBeTruthy())
  expect(listParams[1].get('account_id')).toBe('acc-a')
  expect(listParams[1].get('before_id')).toBeTruthy()
  expect(button('other-account')).toBeFalsy()

  await click(button('row-001'))
  await waitFor(() => expect(container.textContent).toContain('scoped detail'))

  await act(async () => { useMailStore.getState().openOutbox() })
  await waitFor(() => expect(button('other-account')).toBeTruthy())
  expect(listParams.at(-1)?.get('account_id')).toBeNull()
})

test('account filter keeps delete, undo and polling scoped while refreshing aggregate cache', async () => {
  interface Row {
    id: string
    subject: string
    state: string
    refused: string[]
    revision: number
    updated_at: string
    sender_id: string
    due_at?: string
  }
  let rows: Row[] = [
    { id: 'draft-a', subject: 'draft-a', state: 'draft', refused: [], revision: 1, sender_id: 'acc-a', updated_at: '2027-01-02T03:00:00Z' },
    { id: 'wait-a', subject: 'wait-a', state: 'waiting', refused: [], revision: 1, sender_id: 'acc-a', updated_at: '2027-01-02T02:00:00Z', due_at: new Date(Date.now() + 30000).toISOString() },
    { id: 'other-b', subject: 'other-b', state: 'draft', refused: [], revision: 1, sender_id: 'acc-b', updated_at: '2027-01-02T01:00:00Z' },
  ]
  const listParams: URLSearchParams[] = []
  let deleted = false
  let undone = false
  vi.stubGlobal('confirm', () => true)
  vi.stubGlobal('fetch', async (url: string, init?: RequestInit) => {
    if (url.includes('/auth/me')) return Response.json({ csrf_token: 'local' })
    const method = init?.method || 'GET'
    if (method === 'DELETE') {
      deleted = true
      rows = rows.filter(row => row.id !== 'draft-a')
      return Response.json(true)
    }
    if (method === 'POST' && url.includes('/undo')) {
      undone = true
      rows = rows.map(row => row.id === 'wait-a'
        ? { ...row, state: 'draft', revision: row.revision + 1, due_at: undefined }
        : row)
      return Response.json(rows.find(row => row.id === 'wait-a'))
    }
    if (url.includes('visible_only')) {
      const target = new URL(url, 'http://localhost')
      listParams.push(target.searchParams)
      const accountId = target.searchParams.get('account_id')
      return Response.json(rows.filter(row => !accountId || row.sender_id === accountId))
    }
    const hit = rows.find(row => url.endsWith('/' + row.id))
    return Response.json({ ...hit, draft: { files: [], text: 'scoped detail' } })
  })
  queryClient.setQueryData(queryKeys.outgoing, { pages: [{ rows: rows.map(row => ({ ...row })) }], pageParams: [null] })
  const { button } = await open(() => useMailStore.getState().openOutboxAccount('acc-a'))
  await waitFor(() => expect(button('draft-a')).toBeTruthy())
  expect(button('other-b')).toBeFalsy()

  await click(button('draft-a'))
  await click(button('删除'))
  await waitFor(() => expect(button('draft-a')).toBeFalsy())
  expect(deleted).toBe(true)
  expect(listParams.length).toBeGreaterThan(0)
  expect(listParams.every(params => params.get('account_id') === 'acc-a')).toBe(true)
  const aggregate = queryClient.getQueryData<{ pages: Array<{ rows: Array<{ id: string }> }> }>(queryKeys.outgoing)
  expect(aggregate?.pages[0].rows.some(row => row.id === 'draft-a')).toBe(false)

  await click(button('wait-a'))
  await click(button('撤销发送'))
  await waitFor(() => expect(undone).toBe(true))
  await waitFor(() => expect(button('继续编辑')?.disabled).toBe(false))
  expect(listParams.every(params => params.get('account_id') === 'acc-a')).toBe(true)
  const refreshedAggregate = queryClient.getQueryData<{ pages: Array<{ rows: Array<{ id: string; state: string }> }> }>(queryKeys.outgoing)
  expect(refreshedAggregate?.pages[0].rows.find(row => row.id === 'wait-a')?.state).toBe('draft')

  const beforePoll = listParams.length
  rows = [{ id: 'poll-a', subject: 'poll-a', state: 'draft', refused: [], revision: 1, sender_id: 'acc-a', updated_at: new Date().toISOString() }, ...rows]
  await act(async () => { await new Promise(resolve => setTimeout(resolve, 2800)) })
  expect(listParams.length).toBeGreaterThan(beforePoll)
  expect(listParams.slice(beforePoll).every(params => params.get('account_id') === 'acc-a')).toBe(true)
  await waitFor(() => expect(button('poll-a')).toBeTruthy())
  expect(button('other-b')).toBeFalsy()
})

test('delete an older draft, ignoring a delayed refresh and preserving an expired waiting item',async()=>{
  const rows=sortedRows(52)
  const late={...rows[51],state:'waiting',due_at:new Date(0).toISOString()}
  let deleted=false
  let stall=false
  let release!: (response:Response)=>void
  vi.stubGlobal('confirm',()=>true)
  vi.stubGlobal('fetch',async (url:string,init?:RequestInit)=>{
    if(url.includes('/auth/me')) return Response.json({csrf_token:'local'})
    if(init?.method==='DELETE'){deleted=true;return Response.json(true)}
    if(url.includes('before_id=')){
      if(stall && !deleted) return new Promise<Response>(done=>{release=done})
      return Response.json(deleted?[late]:[rows[50],late])
    }
    if(url.includes('visible_only')) return Response.json(deleted?[...rows.slice(0,50),late]:rows.slice(0,51))
    return Response.json({...rows[50],draft:{files:[]}})
  })
  const {button,container}=await open()
  await waitFor(()=>expect(button('加载更早邮件')).toBeTruthy())
  await click(button('加载更早邮件'))
  await waitFor(()=>expect(button('row-002')).toBeTruthy())
  await click(button('row-002'))
  stall=true
  await click(container.querySelector('[aria-label="刷新本地发件箱"]'))
  await waitFor(()=>expect(release).toBeTruthy())
  await click(button('删除'))
  await waitFor(()=>expect(button('row-002')).toBeFalsy())
  expect(deleted).toBe(true)
  await act(async()=>release(Response.json([rows[50],late])))
  expect(button('row-002')).toBeFalsy()
  await click(button('row-001'))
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

function sortedRows(count: number) {
  return Array.from({length: count}, (_, index) => ({
    ...item('row-' + String(count-index).padStart(3, '0')),
    updated_at: '2026-01-01T00:00:00' + (index === count-1 ? '' : '.' + String(count-index-1).padStart(6,'0')) + 'Z',
  }))
}

test.each([50,51,100])('an exhausted %i row range stays complete after new arrivals',async count=>{
  let rows=sortedRows(count)
  const calls: URLSearchParams[]=[]
  vi.stubGlobal('fetch',async (url:string)=>{
    const p=new URL(url,'http://localhost').searchParams
    calls.push(p)
    const start=rows.findIndex(r=>r.id===p.get('before_id'))+1
    return Response.json(rows.slice(start,start+Number(p.get('limit'))))
  })
  const {button,container}=await open()
  await waitFor(()=>expect(button('row-')).toBeTruthy())
  if(count>50){
    await click(button('加载更早邮件'))
    await waitFor(()=>expect(button('row-001')).toBeTruthy())
    expect(calls[1].get('before_updated_at')).toBe(rows[49].updated_at)
  }
  expect(button('加载更早邮件')).toBeFalsy()
  rows=[{...item('new')},...rows]
  await act(async()=>{await queryClient.invalidateQueries({queryKey:['outgoing']})})
  await waitFor(()=>expect(button("new")).toBeTruthy())
  expect(button('加载更早邮件')).toBeFalsy()
  expect([...container.querySelectorAll('.message-row strong')].map(n=>n.textContent)).toEqual(rows.map(r=>r.id))
})

test('an undo followed by a failed detail read retries only the read', async () => {
  let undone=false
  let reads=0
  const writes:string[]=[]
  const row=()=>({...item('retry'),revision:undone?2:1,state:undone?'draft':'waiting',due_at:new Date(Date.now()+30000).toISOString()})
  vi.stubGlobal('fetch',async(url:string,init:RequestInit)=>{
    if(url.includes('/auth/me')) return Response.json({csrf_token:'local'})
    if(init.method==='POST'){
      writes.push(url)
      undone=true
      return Response.json(row())
    }
    if(url.includes('visible_only')) return Response.json([row()])
    if(undone && !reads++) return Response.json({},{status:503})
    return Response.json({...row(),draft:{files:[],text:'draft body'}})
  })
  const {button,container}=await open()
  await waitFor(()=>expect(button('retry')).toBeTruthy())
  await click(button('retry'))
  await click(button('撤销发送'))
  await waitFor(()=>expect(button('重新读取详情')).toBeTruthy())
  expect(button('撤销发送')).toBeFalsy()
  await click(button('重新读取详情'))
  await waitFor(()=>expect(button('继续编辑')?.disabled).toBe(false))
  expect(container.querySelectorAll('.message-row')).toHaveLength(1)
  expect(writes).toEqual(['/api/outgoing/retry/undo?revision=1'])
})

test('a selected tail moving to the head between refresh requests stays open',async()=>{
  const rows=sortedRows(51)
  let move=false
  vi.stubGlobal('fetch',async(url:string)=>{
    if(!url.includes('visible_only')) return Response.json({...rows.find(r=>url.endsWith(r.id)),draft:{files:[]}})
    const id=new URL(url,'http://localhost').searchParams.get('before_id')
    if(id && move){
      move=false
      rows.unshift({...rows.pop()!,revision:2,updated_at:'2026-01-02T00:00:00Z'})
    }
    const offset=rows.findIndex(r=>r.id===id)+1
    return Response.json(rows.slice(offset,offset+51))
  })
  const {button,container}=await open()
  await waitFor(()=>expect(button('加载更早邮件')).toBeTruthy())
  await click(button('加载更早邮件'))
  await waitFor(()=>expect(button('row-001')).toBeTruthy())
  await click(button('row-001'))
  move=true
  await click(container.querySelector('[aria-label="刷新本地发件箱"]'))
  await waitFor(()=>expect(container.querySelector('.message-row strong')?.textContent).toBe('row-001'))
  expect(useMailStore.getState().outgoingId).toBe('row-001')
  expect(container.querySelectorAll('.message-row')).toHaveLength(51)
})

test('a non-boundary selected tail moving to the head between refresh requests stays open',async()=>{
  const rows=sortedRows(52)
  let move=false
  vi.stubGlobal('fetch',async(url:string)=>{
    if(!url.includes('visible_only')) return Response.json({...rows.find(r=>url.endsWith(r.id)),draft:{files:[]}})
    const id=new URL(url,'http://localhost').searchParams.get('before_id')
    if(id && move){
      move=false
      rows.unshift({...rows.pop()!,state:'partial',revision:2,updated_at:'2026-01-02T00:00:00Z'})
    }
    const offset=rows.findIndex(r=>r.id===id)+1
    return Response.json(rows.slice(offset,offset+51))
  })
  const {button,container}=await open()
  await waitFor(()=>expect(button('加载更早邮件')).toBeTruthy())
  await click(button('加载更早邮件'))
  await waitFor(()=>expect(button('row-001')).toBeTruthy())
  await click(button('row-001'))
  move=true
  await click(container.querySelector('[aria-label="刷新本地发件箱"]'))
  await waitFor(()=>expect(container.querySelector('.message-row strong')?.textContent).toBe('row-001'))
  expect(useMailStore.getState().outgoingId).toBe('row-001')
  expect(container.querySelectorAll('.message-row')).toHaveLength(52)
})

test('deleting the selected draft exits mobile detail even if the next list read fails',async()=>{
  let deleted=false
  vi.stubGlobal('confirm',()=>true)
  vi.stubGlobal('fetch',async(url:string,init:RequestInit)=>{
    if(url.includes('/auth/me')) return Response.json({csrf_token:'local'})
    if(init.method==='DELETE'){deleted=true;return Response.json(true)}
    if(deleted) return Response.json({},{status:503})
    return Response.json(url.includes('visible_only')?[item('draft')]:{...item('draft'),draft:{files:[]}})
  })
  const {button}=await open()
  await waitFor(()=>expect(button('draft')).toBeTruthy())
  await click(button('draft'))
  await click(button('删除'))
  await waitFor(()=>expect(useMailStore.getState().mobileView).toBe('list'))
  expect(useMailStore.getState().outgoingId).toBeUndefined()
})

test('a historical detail cannot be converted to a retry by an outdated summary',async()=>{
  const row={...item('receipt-only'),state:'partial',history:false,refused:['lost@example.org']}
  const calls:string[]=[]
  vi.stubGlobal('fetch',async(url:string,init:RequestInit)=>{
    calls.push(init.method+' '+url)
    return Response.json(url.includes('visible_only')?[row]:{...row,history:true})
  })
  const {button,container}=await open()
  await waitFor(()=>expect(button('receipt-only')).toBeTruthy())
  await click(button('receipt-only'))
  await waitFor(()=>expect(container.textContent).toContain('历史回执'))
  expect(button('编辑拒收地址')).toBeFalsy()
  expect(button('删除')).toBeFalsy()
  expect(calls.every(call=>call.startsWith('GET '))).toBe(true)
})
