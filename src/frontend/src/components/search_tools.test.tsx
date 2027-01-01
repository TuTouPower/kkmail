import { test, expect, afterEach } from 'vitest'
import { Highlight } from './search_tools'
import { cleanup, render } from '../test/render'

afterEach(cleanup)
test('literal search highlight never creates markup', async () => {
  const { container } = await render(<Highlight text="<img onerror=fail> [Test]" term="[test]" />)
  expect(container.querySelector('img')).toBeNull()
  expect(container.querySelector('mark')?.textContent).toBe('[Test]')
})
test('highlight only marks the excerpt when its field name matches too', async () => {
  const { container } = await render(<Highlight text="正文 · 请见正文附件" term="正文" context />)
  expect(container.querySelector('mark')?.previousSibling?.textContent).toContain('请见')
})
