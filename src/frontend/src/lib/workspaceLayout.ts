export const RESIZE_TRACK_PX = 5
export type WorkspaceLayoutInput = { wide: boolean
  sidebarCollapsed: boolean
  settingsOpen: boolean
  sidebarWidth: number
  listWidth: number }
export function workspaceGridColumns(input: WorkspaceLayoutInput): string | undefined { const { wide, sidebarCollapsed, settingsOpen, sidebarWidth, listWidth } = input
  if (!wide) return undefined
  const resize = `${RESIZE_TRACK_PX}px`
  if (sidebarCollapsed) { if (settingsOpen) return `minmax(0, 1fr)`
    return `${listWidth}px ${resize} minmax(0, 1fr)` }
  if (settingsOpen) return `${sidebarWidth}px ${resize} minmax(0, 1fr)`
  return `${sidebarWidth}px ${resize} ${listWidth}px ${resize} minmax(0, 1fr)` }
