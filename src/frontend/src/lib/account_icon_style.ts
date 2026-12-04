const SAFE_HEX_COLOR = /^#[0-9a-f]{3,8}$/i
export function safeCssBackground(color: string | null | undefined, fallback: string): string { const value = (color ?? '').trim()
  return SAFE_HEX_COLOR.test(value) ? value : fallback }
