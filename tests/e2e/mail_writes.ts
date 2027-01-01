import type { Page } from '@playwright/test'

export function trackMailWrites(page: Page) {
  const writes: string[] = []
  page.on('request', request => {
    const path = new URL(request.url()).pathname
    if (request.method() === 'POST' && /\/(read|flag|send)$/.test(path)) writes.push(path)
  })
  return writes
}
