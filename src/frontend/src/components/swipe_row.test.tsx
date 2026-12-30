import { act } from 'react'
import { test, expect, vi, afterEach } from 'vitest'
import { cleanup, click, render } from '../test/render'
import { SwipeRow } from './swipe_row'
import { useState } from 'react'

afterEach(cleanup)
test('horizontal swipes only reveal actions, diagonals and reversals do not delete', async () => {
  const remove = vi.fn()
  const read = vi.fn()
  function Rows() {
    const [active, setActive] = useState('')
    return <>{['one','two'].map(id => <SwipeRow key={id} id={id} active={active} setActive={setActive}
      height={90} read={id === 'two'} toggle={() => read(id)} remove={() => remove(id)}><article>{id}</article></SwipeRow>)}</>
  }
  const { container } = await render(<Rows />)
  async function swipe(index:number, dx:number, dy:number) {
    const el = container.querySelectorAll('article')[index]
    await act(async () => {
      for (const [type,x,y] of [['touchstart',0,0],['touchend',dx,dy]] as const) {
        const points = [{clientX:x,clientY:y}]
        el.dispatchEvent(Object.assign(new Event(type, {bubbles:true}), {touches: points, changedTouches:points}))
      }
    })
  }
  await swipe(0,-50,60)
  expect(container.querySelector('button')).toBeNull()
  await swipe(0,-80,2)
  expect(container.textContent).toContain('删除')
  expect(remove).not.toHaveBeenCalled()
  await swipe(0,80,0)
  expect(container.querySelector('button')).toBeNull()
  await swipe(0,-80,0)
  await swipe(1,80,0)
  expect(container.textContent).toContain('标为未读')
  await click(container.querySelector('button'))
  expect(read).toHaveBeenCalledWith('two')
  expect(remove).not.toHaveBeenCalled()
})

test('SwipeRow owns action width: content shrinks only while an action is open', async () => {
  async function row(active = '', disabled = false) {
    return render(
      <SwipeRow id="m1" active={active} setActive={vi.fn()} disabled={disabled} height={96}
        read={false} toggle={vi.fn()} remove={vi.fn()}>
        <article>Subject m1</article>
      </SwipeRow>,
    )
  }
  const open = await row('+m1')
  const openSlot = open.container.querySelector('.message-row-slot')!
  expect(openSlot.querySelector(':scope > button')).toBeTruthy()
  expect((openSlot.querySelector(':scope > div') as HTMLElement).style.width).toBe('calc(100% - 78px)')
  expect((openSlot.querySelector('article') as HTMLElement).style.width).toBe('')
  cleanup()
  for (const [active, disabled] of [['', false], ['+m1', true]] as const) {
    const { container } = await row(active, disabled)
    const slot = container.querySelector('.message-row-slot')!
    expect(slot.querySelector(':scope > button')).toBeNull()
    expect((slot.querySelector(':scope > div') as HTMLElement).style.width).not.toBe('calc(100% - 78px)')
    cleanup()
  }
})
