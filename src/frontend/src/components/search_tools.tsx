export function Highlight({ text, term, context }: { text: string; term: string; context?: boolean }) {
  if (!term) return text
  const start = context ? text.indexOf(' · ') + 3 : 0
  const at = text.toLowerCase().indexOf(term.toLowerCase(), start)
  if (at < 0) return text
  return <>{text.slice(0, at)}<mark>{text.slice(at, at + term.length)}</mark>{text.slice(at + term.length)}</>
}
