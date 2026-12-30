import { useEffect, useRef, useState } from 'react'

export const SEARCH_MIN_CHARS = 2
export const SEARCH_DEBOUNCE_MS = 250

function isCjkTrigger(q: string): boolean {
  const trimmed = q.trim()
  return trimmed.length >= 1 && /[\u4e00-\u9fa5]/.test(trimmed)
}

export function isSearchTrigger(q: string): boolean {
  const trimmed = q.trim()
  if (isCjkTrigger(trimmed)) { return true }
  return trimmed.length >= SEARCH_MIN_CHARS
}

export function useSearchInput(search: string, setSearch: (value: string) => void) {
  const [searchInput, setSearchInput] = useState(search)
  const previousSearch = useRef(search)
  const [isComposing, setIsComposing] = useState(false)
  useEffect(() => {
    // oxlint-disable-next-line react/set-state-in-effect -- sync local input when shared navigation search changes.
    setSearchInput(search)
  }, [search])
  useEffect(() => {
    if (previousSearch.current !== search) { previousSearch.current = search; return }
    if (searchInput === search) return
    if (isComposing) return
    const trimmed = searchInput.trim()
    if (!trimmed) {
      setSearch('')
      return
    }
    if (isCjkTrigger(trimmed)) {
      setSearch(searchInput)
      return
    }
    const timer = setTimeout(() => { setSearch(searchInput) }, SEARCH_DEBOUNCE_MS)
    return () => clearTimeout(timer)
  }, [searchInput, search, isComposing, setSearch])
  return { searchInput, setSearchInput, setIsComposing }
}
