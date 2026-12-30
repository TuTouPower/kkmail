export function maskCodes(text: string, codes: string[] | undefined, hidden: boolean) {
  if (!hidden || !codes?.length) return text
  return text.replace(/[0-9]+/g, value => codes.includes(value) ? '••••••' : value)
}
