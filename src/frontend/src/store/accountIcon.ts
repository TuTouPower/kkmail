export type AccountIconMode = 'none' | 'brand' | 'initials'
export type BrandType = | '163'
  | '126'
  | 'yeah'
  | 'qq'
  | 'exchange'
  | 'outlook'
  | 'enterprise'
  | 'default-mail'
  | 'gmail'
  | 'google'
  | 'yahoo'
  | 'yandex'
  | 'icloud'
  | 'protonmail'
  | '139'
  | '189'
  | 'foxmail'
  | 'sina'
  | 'sohu'
  | 'aliyun'
  | 'generic'
export const EMAIL_DOMAIN_BRAND_MAP: Record<string, BrandType> = { '163.com': '163', 'vip.163.com': '163', 'netease.com': '163', '126.com': '126', 'vip.126.com': '126', 'yeah.net': 'yeah',
  'qq.com': 'qq', 'vip.qq.com': 'qq', 'foxmail.com': 'foxmail', 'outlook.com': 'outlook', 'hotmail.com': 'outlook', 'live.com': 'outlook', 'msn.com': 'outlook', 'office365.com': 'outlook',
  'gmail.com': 'gmail', 'googlemail.com': 'gmail', 'google.com': 'google', 'yahoo.com': 'yahoo', 'yahoo.co.jp': 'yahoo', 'yahoo.com.cn': 'yahoo', 'ymail.com': 'yahoo', 'yandex.com': 'yandex',
  'yandex.ru': 'yandex', 'ya.ru': 'yandex', 'yandex.by': 'yandex', 'yandex.kz': 'yandex', 'yandex.ua': 'yandex', 'icloud.com': 'icloud', 'me.com': 'icloud', 'mac.com': 'icloud', '139.com': '139',
  '189.cn': '189', 'sina.com': 'sina', 'sina.cn': 'sina', 'vip.sina.com': 'sina', 'sohu.com': 'sohu', 'aliyun.com': 'aliyun', 'proton.me': 'protonmail', 'protonmail.com': 'protonmail', }
export const BRAND_TITLES: Record<string, string> = { '163': '163邮箱', '126': '126邮箱', 'yeah': 'Yeah.net邮箱', 'qq': 'QQ邮箱', 'exchange': 'Exchange', 'outlook': 'Outlook', 'enterprise': '企业邮箱',
  'default-mail': '默认邮箱', 'generic': '默认邮箱', 'gmail': 'Gmail', 'google': 'Google Workspace', 'yahoo': 'Yahoo', 'yandex': 'Yandex', 'icloud': 'iCloud', 'protonmail': 'Proton Mail', '139': '139邮箱',
  '189': '189邮箱', 'foxmail': 'Foxmail', 'sina': '新浪邮箱', 'sohu': '搜狐邮箱', 'aliyun': '阿里云邮箱', }
export function getEmailDomain(email?: string): string { if (!email || !email.includes('@')) return ''
  const parts = email.split('@')
  return (parts[parts.length - 1] || '').trim().toLowerCase() }
export function detectAccountBrand(email?: string, provider?: string, accountType?: string): BrandType { const domain = getEmailDomain(email)
  const prov = (provider || '').toLowerCase()
  const accType = (accountType || '').toLowerCase()
  if (domain && EMAIL_DOMAIN_BRAND_MAP[domain]) { return EMAIL_DOMAIN_BRAND_MAP[domain] }
  if (prov === 'graph') { return 'outlook' }
  if (prov === 'exchange' || accType === 'exchange') { return 'exchange' }
  if (accType === 'enterprise') { return 'enterprise' }
  return 'default-mail' }
export function getEmailInitial(email?: string): string | null { if (!email || !email.includes('@')) return null
  const username = email.split('@')[0].trim()
  if (!username) return null
  for (const ch of [...username]) { if (!ch.trim()) continue
    if (/\p{M}/u.test(ch)) continue
    const upper = ch.toUpperCase()
    if ([...upper].length !== 1) continue
    return upper }
  return null }
