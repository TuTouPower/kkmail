import { SquarePen } from 'lucide-react'
import { useMailStore } from '../store/mailStore'

export function ComposeButton() {
  const label = useMailStore(s => s.composePanel ? '继续写信' : '写信')
  return <button className="list-primary-btn" aria-label={label} title={label}
    onClick={() => useMailStore.setState({ composePanel: 'edit', mobileSidebarOpen: false })}>
    <SquarePen size={16} />
  </button>
}
