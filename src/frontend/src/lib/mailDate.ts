const MONTHS: Record<string, number> = { jan: 0, feb: 1, mar: 2, apr: 3, may: 4, jun: 5, jul: 6, aug: 7, sep: 8, oct: 9, nov: 10, dec: 11 }
export function parseMailDate(value?: string | null): number { if (!value) return NaN
  const imap = /^\s*(\d{1,2})-([A-Za-z]{3})-(\d{4}) (\d{2}):(\d{2}):(\d{2}) ([+-])(\d{2})(\d{2})\s*$/.exec(value)
  if (imap) { const [, d, mon, y, hh, mm, ss, sign, oh, om] = imap
    const month = MONTHS[mon.toLowerCase()]
    if (month === undefined) return NaN
    const offset = (Number(oh) * 60 + Number(om)) * (sign === '+' ? 1 : -1)
    return Date.UTC(Number(y), month, Number(d), Number(hh), Number(mm), Number(ss)) - offset * 60_000 }
  return Date.parse(value) }
export function compareMailDates(a?: string | null, b?: string | null, newestFirst = true, idA?: string, idB?: string,): number { const ta = parseMailDate(a)
  const tb = parseMailDate(b)
  const na = Number.isNaN(ta)
  const nb = Number.isNaN(tb)
  if (na || nb) { if (na !== nb) return na ? 1 : -1 } else if (ta !== tb) { return newestFirst ? tb - ta : ta - tb }
  if (idA !== undefined && idB !== undefined && idA !== idB) { return newestFirst ? (idB > idA ? 1 : -1) : (idA > idB ? 1 : -1) }
  return 0 }
