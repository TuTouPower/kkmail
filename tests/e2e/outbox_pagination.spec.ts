import { expect, test, type Page } from '@playwright/test'
import { setupStubApi } from './stubApi'

function makeRows(count: number) {
  return Array.from({length:count}, (_, i) => ({
    id: String(count-i).padStart(4,'0'), subject:'Mail '+(count-i), revision:1, state:'draft',
    refused:[], updated_at:'2026-01-01T00:00:00'+(i===count-1?'':'.'+String(count-i-1).padStart(6,'0'))+'Z',
  }))
}

async function enter(page: Page) {
  await page.goto('/')
  await page.getByRole('button',{name:'本地发件箱',exact:true}).click()
  return page.getByRole('region',{name:'本地发件箱列表'})
}

for (const count of [50,51,100]) {
  test('loaded outbox retains the last row and cursor after refresh '+count,async({page})=>{
    await setupStubApi(page,{authedInitially:true})
    const rows=makeRows(count)
    const cursors:string[]=[]
    const empty:string[]=[]
    await page.route('**/api/outgoing?**',route=>{
      const params=new URL(route.request().url()).searchParams
      const start=rows.findIndex(r=>r.id===params.get('before_id'))+1
      if(start) cursors.push(params.get('before_updated_at')!)
      const items=rows.slice(start,start+Number(params.get('limit')))
      if (!items.length) empty.push(route.request().url())
      return route.fulfill({json:items})
    })
    const list=await enter(page)
    const more=list.getByText('加载更早邮件')
    if(count>50) await more.click()
    await expect(list.locator('.message-row')).toHaveCount(count)
    await expect(more).toHaveCount(0)
    if(count>50) expect(cursors[0]).toBe(rows[49].updated_at)
    rows.unshift({...makeRows(count+1)[0],updated_at:'2026-01-01T00:00:01Z'})
    await list.getByLabel('刷新本地发件箱').click()
    await expect(list.locator('.message-row strong')).toHaveText(rows.map(r=>r.subject))
    await expect(more).toHaveCount(0)
    expect(empty).toEqual([])
  })
}

test('late pages cannot reopen accepted mail, undo retry and older deletion stay local',async({page})=>{
  await setupStubApi(page,{authedInitially:true})
  let rows=makeRows(53)
  rows[0].state='waiting'
  rows[1].state='unknown'
  rows[2].state='partial'
  rows[3].state='rejected'
  const writes:string[]=[]
  let failDetail=false
  let hold=false
  let release!:()=>void
  const stalled = new Promise<void>(done=>{release=done})
  await page.route('**/api/outgoing**',async route=>{
    const req=route.request()
    const url=new URL(req.url())
    const id=url.pathname.split('/')[3]
    const item=rows.find(r=>r.id===id)
    if(req.method()!=='GET') writes.push(req.method()+' '+url.pathname)
    if(req.method()==='DELETE'){
      rows=rows.filter(r=>r!==item)
      return route.fulfill({json:true})
    }
    if(url.pathname.endsWith('/undo')){
      Object.assign(item!,{state:'draft',revision:2})
      failDetail=true
      return route.fulfill({json:item})
    }
    if(id){
      if(!item) return route.fulfill({json:{id,state:'accepted',revision:2}})
      if(failDetail){
        failDetail=false
        return route.fulfill({status:503,json:{detail:'retry'}})
      }
      return route.fulfill({json:{...item,draft:{text:'body '+id,files:[]}}})
    }
    const start=rows.findIndex(r=>r.id===url.searchParams.get('before_id'))+1
    const data=rows.slice(start,start+Number(url.searchParams.get('limit'))).map(r=>({...r,due_at:new Date(Date.now()+60000).toISOString()}))
    if(start && hold){hold=false;await stalled}
    await route.fulfill({json:data})
  })
  const list=await enter(page)
  const reader=page.getByRole('region',{name:'本地发件详情'})
  const pick=(id:number)=>list.getByText('Mail '+id,{exact:true})
  await list.getByText('加载更早邮件').click()
  await pick(53).click()
  await reader.getByText('撤销发送').click()
  await reader.getByText('重新读取详情').click()
  await expect(reader.getByText('继续编辑')).toBeEnabled()
  await expect(pick(53)).toHaveCount(1)
  await pick(1).click()
  await expect(reader).toContainText('body 0001')
  const refresh=list.getByLabel('刷新本地发件箱')
  hold=true
  const pending=page.waitForRequest(req=>req.url().includes('before_id='))
  await refresh.click()
  await pending
  rows=rows.filter(r=>r.id!=='0001' && r.id!=='0053')
  await refresh.click()
  await expect(reader).toContainText('未选择邮件')
  release()
  await pick(2).click()
  await expect(reader).toContainText('body 0002')
  await expect(pick(1)).toHaveCount(0)
  await expect(pick(53)).toHaveCount(0)
  page.on('dialog',dialog=>dialog.accept())
  await reader.getByText('删除',{exact:true}).click()
  await expect(pick(2)).toHaveCount(0)
  await expect(list).toContainText('结果待核实')
  await expect(list).toContainText('部分拒收')
  await expect(list).toContainText('发送失败')
  expect(writes).toEqual(['POST /api/outgoing/0053/undo','DELETE /api/outgoing/0002'])
})
