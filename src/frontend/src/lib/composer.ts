import type { schemas } from '../api/schemaTypes'
import { newUuid } from './account_providers'

export type Draft = Omit<schemas['Draft'], 'files'> & { files: schemas['File'][] }
export type OutgoingState = 'draft' | 'waiting' | 'sending' | 'accepted' | 'partial' | 'rejected' | 'unknown'
export type Outgoing = Omit<schemas['OutgoingSummary'], 'state' | 'refused' | 'subject'> & {
  state: OutgoingState
  refused: string[]
  subject: string | null
}
export type OutgoingDetail = Omit<schemas['OutgoingDetail'], 'state' | 'refused' | 'subject' | 'draft'> & {
  state: OutgoingState
  refused: string[]
  subject: string | null
  draft: Draft
}
export type Editor = { id: string; revision: number; draft: Draft; state?: OutgoingState; refused?: string[] }
export type OutgoingCursor = { updated_at: string; id: string } | null
export function mergeOutgoingRows(previous: Outgoing[], incoming: Outgoing[]): Outgoing[] {
  const byId = new Map(previous.map(row => [row.id, row]))
  for (const row of incoming) byId.set(row.id, row)
  return [...byId.values()].sort((a, b) => {
    if (a.updated_at !== b.updated_at) return a.updated_at < b.updated_at ? 1 : -1
    if (a.id === b.id) return 0
    return a.id < b.id ? 1 : -1
  })
}
export function newEditor(sender_id?: string): Editor {
  return { id: newUuid(), revision: 0, draft: { sender_id, to: '', cc: '', bcc: '', subject: '', text: '', files: [] } }
}
export const limit = (provider?: string) => (provider === 'graph' ? 2 : 10) * 1048576

export function addresses(value: string) {
  const list: string[] = []
  let quote = false
  let start = 0
  for (let i = 0; i < value.length; i++) {
    if (value[i] === '"' && value[i-1] !== '\\') quote = !quote
    if (!quote && /[,;\n；，]/.test(value[i])) {
      list.push(value.slice(start, i).trim())
      start = i + 1
    }
  }
  return [...list, value.slice(start).trim()].filter(Boolean)
}

export function validateRecipients(fields: Pick<Draft, 'to' | 'cc' | 'bcc'>) {
  const seen = new Set<string>()
  for (const key of ['to', 'cc', 'bcc'] as const) {
    for (const address of addresses(fields[key])) {
      const email = (address.match(/^[^<>]*<([^<>]+)>$/)?.[1] ?? address).trim().toLowerCase()
      if (!/^[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+$/.test(email)) return '无效地址：' + address
      if (seen.has(email)) return '地址重复：' + email
      seen.add(email)
    }
  }
  return seen.size ? '' : '请填写收件地址'
}

export function link(label: string, url: string) {
  if ((label || url).length > 500 || !/^https?:\/\//i.test(url) || !new URL(url).hostname || /[\s)]/.test(url) || /[\n\]]/.test(label)) {
    throw new Error('请输入完整的 HTTP 或 HTTPS 地址')
  }
  return '[' + (label || url) + '](' + url + ')'
}

export function warnings(subject: string, text: string, count: number) {
  const messages = []
  if (!subject.trim()) messages.push('主题为空')
  if (!text.trim()) messages.push('正文为空')
  if (!count && /附件|attached|attachment/i.test(text)) messages.push('提到附件但尚未添加')
  return messages
}


export function removeImage(text: string, id: string) {
  return text.replace(/!\[[^\]\n]*\]\(([^)]+)\)/g, (original, key) => key === id ? '' : original)
}

export function referencedFiles(draft: Draft, text: string) {
  const keys = new Set([...text.matchAll(/!\[[^\]\n]*\]\(([^)]+)\)/g)].map(match => match[1]))
  return draft.files.filter(f => !f.inline || keys.has(f.id))
}
