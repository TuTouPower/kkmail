import { trackMailWrites } from './mail_writes'
import { expect, test, type Page } from '@playwright/test'
import { createMockMessages, setupStubApi } from './stubApi'

async function inbox(page: Page) {
  const messages = createMockMessages().slice(0, 3).map(m => ({ ...m, id: m.id.slice(4), is_read: false }))
  const [a,b,c] = messages
  c.accountId = 'second'
  c.accountEmail = 'second@example.com'
  await setupStubApi(page, { authedInitially: true, messages })
  const summary = (m: typeof a) => ({
    id: m.id, account_id: m.accountId, account_email: m.accountEmail, from_address: m.from,
    subject: m.subject, sort_time: m.date, is_read: false,
  })
  await page.route('**/messages/*/locate', route => {
    const hit = messages.find(m => route.request().url().includes(m.id))
    return route.fulfill(hit ? { json: summary(hit) } : { status: 404, json: {} })
  })
  await page.route('**/verification-codes**', route => route.fulfill({ json: {items:[{...summary(b),verification:{codes:['001234']}}], indexing:false} }))
  const writes = trackMailWrites(page)
  await page.goto('/')
  const row = (m: typeof a) => page.locator('.message-row').filter({ hasText: m.subject })
  const reading = async (m: typeof a) => {
    await expect(page).toHaveURL('/#message=' + m.id)
    await expect(page.locator('.detail-subject')).toHaveText(m.subject)
    await expect(page.locator('iframe.email-body-frame')).toHaveAttribute('srcdoc', new RegExp(m.body_html.match(/>[^<]{3,}</)?.[0].slice(1,-1) ?? m.body_preview))
  }
  return {a,b,c,row,reading,writes}
}

test('menu, checkbox, keyboard, search, codes and reload track the reader', async ({ page }) => {
  const {a,b,row,reading,writes} = await inbox(page)
  await row(a).click()
  await reading(a)
  await row(b).getByRole('checkbox').click()
  await row(a).getByRole('checkbox').click()
  await reading(a)
  await row(b).click({button:'right'})
  await expect(page.getByRole('menuitem',{name:'打开'})).toBeVisible()
  await reading(a)
  await page.keyboard.press('Escape')
  await reading(a)
  expect(writes.some(url => url.includes(b.id))).toBe(false)
  await row(b).click({button:'right'})
  await page.getByRole('menuitem',{name:'打开'}).click()
  await reading(b)
  await page.reload()
  await reading(b)
  await row(a).press('Enter')
  await reading(a)
  await row(b).press('Space')
  await reading(b)
  await row(a).click()
  await page.locator('input[name=search]').fill('安全')
  await expect(row(a)).toHaveCount(0)
  await row(b).click()
  await reading(b)
  await page.locator('input[name=search]').fill('')
  await row(a).click()
  await page.getByRole('button',{name:'验证码',exact:true}).click()
  await page.getByRole('button',{name:/打开原信/}).click()
  await reading(b)
})

test('off-list direct link survives two reloads without mutations and rejects missing target', async ({ page }) => {
  const {c,reading,writes} = await inbox(page)
  await page.route('**/api/mail/inbox**', route => route.fulfill({json:{items:[], next_cursor:null}}))
  await page.goto('/#message=' + c.id)
  for (let i = 0; i < 2; i++) {
    await page.reload()
    await reading(c)
    await expect(page.locator('.reader-location')).toContainText(c.accountEmail)
    await expect(page.locator('.message-row')).toHaveCount(0)
  }
  expect(writes).toEqual([])
  await page.goto('/#message=11111111-1111-1111-1111-111111111111')
  await expect(page.getByText('邮件不存在或无法访问')).toBeVisible()
  await expect(page.locator('.detail-subject')).toHaveCount(0)
})

test('failed, late and successful delete respect the current reader', async ({ page }) => {
  const {a,b,row,reading} = await inbox(page)
  page.on('dialog', dialog => dialog.accept())
  const remove = page.getByRole('button',{name:'移到废纸篓（删除）'})
  await row(a).click()
  await page.route('**/trash', route => route.fulfill({json:{success:false}}))
  await remove.click()
  await expect(page.getByText('删除失败',{exact:true})).toBeVisible()
  await reading(a)
  let release!: () => void
  const pending = new Promise<void>(resolve => { release = resolve })
  await page.route('**/trash', async route => {
    await pending
    await route.fulfill({json:{success:true}})
  })
  const request = page.waitForRequest('**/trash')
  await remove.click()
  await request
  await row(b).click()
  const response = page.waitForResponse('**/trash')
  release()
  await response
  await reading(b)
  await remove.click()
  await expect(page).toHaveURL('/')
  await page.reload()
  await expect(page.locator('.message-row').first()).toBeVisible()
  await expect(page.locator('.detail-subject')).toHaveCount(0)
})

test('write observer detects a send request with revision', async ({ page }) => {
  const { writes } = await inbox(page)
  await page.route('**/test-draft/send?revision=7', route => route.fulfill({ json: {} }))
  await page.evaluate(() => fetch('/test-draft/send?revision=7', { method: 'POST' }).then(r => r.json()))
  expect(writes).toEqual(['/test-draft/send'])
})

test('junk verification mail opens without marking read or loading external images',async({page})=>{
  const m={...createMockMessages()[0],id:'17263510-8509-4301-902f-30011b03bdaa',
    body_html:'<p>Untrusted content</p><img src="https://images.invalid/pixel">'}
  await setupStubApi(page,{authedInitially:true,messages:[m]})
  const record={id:m.id,account_id:m.accountId,account_email:m.accountEmail,from_address:m.from,
    subject:m.subject,sort_time:m.date,verification:{codes:['001234']},locations:[{role:'junk',folder_id:'spam'}]}
  await page.route('**/verification-codes**',r=>r.fulfill({json:{items:[record],indexing:false}}))
  await page.route('**/messages/*/locate',r=>r.fulfill({json:record}))
  const network: string[] = []
  const blocked = page.waitForEvent('requestfailed', req => req.url() === 'https://images.invalid/pixel')
  page.on('request', req => {
    if (req.url().includes('/remote-images') || (req.method() !== 'GET' && req.url().includes('/api/mail/'))) {
      network.push(req.url())
    }
  })
  await page.route('https://images.invalid/**', route => {
    network.push(route.request().url())
    return route.abort()
  })
  await page.goto('/')
  await page.getByRole('button',{name:'验证码',exact:true}).click()
  await page.getByRole('button',{name:/打开原信/}).click()
  await expect(page).toHaveURL('/#message='+m.id)
  await expect(page.getByText('远程图片已拦截',{exact:true})).toBeVisible()
  await expect(page.frameLocator('iframe.email-body-frame').locator('body')).toContainText('Untrusted content')
  expect((await blocked).failure()?.errorText).toBe('csp')
  expect(network).toEqual([])
})

test('sender filter returns to the scrolled second verification page', async ({ page }) => {
  const { b } = await inbox(page)
  const record = { id:b.id, account_id:b.accountId, account_email:b.accountEmail, from_address:b.from,
    subject:b.subject, sort_time:b.date, verification:{codes:['001234']} }
  const first = Array.from({length:24},(_,i)=>({...record,id:'other-'+i,from_address:'first@example.org'}))
  await page.route('**/verification-codes**', route => route.fulfill({json:
    route.request().url().includes('cursor=next') ? {items:[record],indexing:false} :
      {items:first,next_cursor:'next',indexing:false}}))
  await page.getByRole('button',{name:'验证码',exact:true}).click()
  await page.getByRole('button',{name:'加载更早验证码'}).click()
  const target = page.getByRole('button',{name:'打开原信 '+b.from})
  await target.click()
  const list = page.locator('.list-pane .message-list')
  const top = await list.evaluate(el=>el.scrollTop)
  expect(top).toBeGreaterThan(0)
  await page.getByRole('button',{name:'发件人菜单'}).click()
  await page.getByRole('menuitem',{name:'查看该地址的来信'}).click()
  await expect(page.getByLabel('搜索邮件',{exact:true})).toHaveValue(b.from)
  await page.getByRole('button',{name:'返回之前的列表'}).click()
  await expect(target).toBeInViewport()
  expect(await list.evaluate(el=>el.scrollTop)).toBe(top)
})
