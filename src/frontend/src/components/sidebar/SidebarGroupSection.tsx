import { useRef, type DragEvent, type FormEvent, type ReactNode } from 'react'
import {
  ArrowDownWideNarrow,
  Check as CheckIcon,
  ChevronDown,
  ChevronRight,
  ChevronsDownUp,
  ChevronsUpDown,
  Folder as FolderIcon,
  Inbox,
  MoreHorizontal,
  Pencil,
  Search,
  Trash2,
  X,
} from 'lucide-react'
import { motion } from 'motion/react'
import type { AccountSummary } from '../../api/client'
import type { GroupItem } from '../../api/queries'
import { AnimatedChevron, RollingNumber } from '../../design-system/motion'
import { PopoverSurface } from '../../design-system/PopoverSurface'
import { usePopover } from '../../design-system/usePopover'
import { useDismissLayer } from '../../design-system/useDismissLayer'
import { EASE_OUT_QUINT, IS_TEST_ENV } from '../../design-system/motionTokens'
import type { FavoriteCategory } from '../../store/mailStore'
import { CATEGORY_ITEMS, matchesAccountSearch, useScopedSearchDismiss } from './sidebarUtils'

export interface SidebarGroupSectionProps {
  group: GroupItem
  members: AccountSummary[]
  unreadCount: number | null
  layoutReady: boolean
  savingLayout: boolean
  savingRename: boolean
  collapsed: boolean
  searchOpen: boolean
  searchTerm: string
  searchActive: boolean
  onToggleSearch: () => void
  onSearchTermChange: (value: string) => void
  onCloseSearch: (restoreFocus?: boolean) => void
  active: boolean
  menuOpen: boolean
  editing: boolean
  editingName: string
  onToggle: () => void
  onOpenMenu: (button: HTMLButtonElement) => void
  onMenuClose: () => void
  onCloseEditing: (restoreFocus: boolean) => void
  onRenameStart: () => void
  onRenameName: (name: string) => void
  onRenameSubmit: (event: FormEvent<HTMLFormElement>) => void
  onRenameCancel: () => void
  onDelete: () => void
  onDragEnd: () => void
  renderCategory: (category: FavoriteCategory, label: string, Icon: typeof Inbox) => ReactNode
  onDragStart: (event: DragEvent<HTMLDivElement>) => void
  onDragOver: (event: DragEvent<HTMLDivElement>) => void
  onDrop: (event: DragEvent<HTMLDivElement>) => void
  renderAccount: (account: AccountSummary) => ReactNode
  allFoldersExpanded: boolean
  onToggleAllFolders: () => void
  onResetOrder: () => void
}

export function SidebarGroupSection(props: SidebarGroupSectionProps) {
  const unread = props.unreadCount
  const visibleMembers = props.searchActive
    ? props.members.filter((account) => matchesAccountSearch(account, props.searchTerm))
    : props.members

  function suppressDragDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault()
    event.stopPropagation()
    event.currentTarget.classList.remove('tree-drop-target')
  }

  const groupSearchContainerRef = useRef<HTMLDivElement | null>(null)
  const groupSearchTriggerRef = useRef<HTMLButtonElement | null>(null)
  const menuTriggerRef = useRef<HTMLButtonElement | null>(null)
  const renameFormRef = useRef<HTMLFormElement | null>(null)
  const menuPopover = usePopover<HTMLButtonElement>({
    open: props.menuOpen,
    onOpenChange: (next) => {
      if (next) {
        if (menuTriggerRef.current) props.onOpenMenu(menuTriggerRef.current)
      } else {
        props.onMenuClose()
      }
    },
    align: 'end',
    resolvePortalTarget: (anchor) => anchor?.closest<HTMLElement>('aside') ?? null,
  })
  const { anchorRef: menuAnchorRef } = menuPopover

  useScopedSearchDismiss({
    open: props.searchOpen,
    containerRef: groupSearchContainerRef,
    triggerRef: groupSearchTriggerRef,
    onClose: (restoreFocus) => {
      props.onCloseSearch(restoreFocus)
    },
  })

  useDismissLayer({
    open: props.editing,
    surfaceRef: renameFormRef,
    onDismiss: () => props.onCloseEditing(false),
    onEscape: () => props.onCloseEditing(true),
  })

  const menuItems = (
    <>
      <button type="button" role="menuitem" onClick={props.onRenameStart}>
        <Pencil size={14} />
        重命名分组
      </button>
      <button type="button" role="menuitem" className="danger" onClick={props.onDelete}>
        <Trash2 size={14} />
        删除分组
      </button>
    </>
  )

  const menus = (
    <PopoverSurface controller={menuPopover} className="tree-group-menu" role="menu">
      {menuItems}
    </PopoverSurface>
  )

  return (
    <div
      className="tree-group-block"
      data-group-id={props.group.id}
      onDragOver={(event) => (props.searchActive ? suppressDragDrop(event) : props.onDragOver(event))}
      onDrop={(event) => (props.searchActive ? suppressDragDrop(event) : props.onDrop(event))}
    >
      <div
        className={`tree-group-heading ${props.active ? 'active' : ''}`}
        draggable={!props.searchActive && !props.editing && !props.savingLayout && props.layoutReady}
        onDragStart={(event) => (props.searchActive ? suppressDragDrop(event) : props.onDragStart(event))}
        onDragEnd={props.onDragEnd}
      >
        <button
          type="button"
          data-no-drag="true"
          className="tree-disclosure"
          aria-label={props.collapsed ? `展开分组 ${props.group.name}` : `折叠分组 ${props.group.name}`}
          aria-expanded={!props.collapsed}
          onClick={props.onToggle}
        >
          {IS_TEST_ENV ? (
            props.collapsed ? (
              <ChevronRight size={14} />
            ) : (
              <ChevronDown size={14} />
            )
          ) : (
            <AnimatedChevron expanded={!props.collapsed}>
              <ChevronRight size={14} />
            </AnimatedChevron>
          )}
        </button>
        <button type="button" className="tree-group-select" onClick={props.onToggle}>
          <FolderIcon size={16} />
          <span className="tree-label">{props.group.name}</span>
          {unread === null ? (
            <span className="side-count unread-badge unread-badge-unknown">-</span>
          ) : unread > 0 ? (
            <span className="side-count unread-badge">
              <RollingNumber value={unread} />
            </span>
          ) : null}
        </button>
        <button
          data-ui="SB21"
          ref={groupSearchTriggerRef}
          type="button"
          data-search-toggle-group-id={props.group.id}
          data-no-drag="true"
          className="tree-icon-action"
          aria-label={props.searchOpen ? `关闭分组搜索 ${props.group.name}` : `搜索分组 ${props.group.name}`}
          aria-expanded={props.searchOpen}
          title={props.searchOpen ? '关闭搜索' : '搜索账号'}
          onClick={props.onToggleSearch}
        >
          <Search size={15} />
        </button>
        <button
          data-ui="SB22"
          ref={menuAnchorRef}
          type="button"
          data-no-drag="true"
          className="tree-icon-action"
          aria-label={`分组操作 ${props.group.name}`}
          aria-expanded={props.menuOpen}
          onClick={(event) => {
            menuTriggerRef.current = event.currentTarget
            props.onOpenMenu(event.currentTarget)
          }}
        >
          <MoreHorizontal size={16} />
        </button>
        <button
          data-ui="SB23"
          type="button"
          data-no-drag="true"
          className="tree-icon-action"
          aria-label={
            props.allFoldersExpanded ? `全部折叠 ${props.group.name} 目录` : `全部展开 ${props.group.name} 目录`
          }
          title={props.allFoldersExpanded ? '全部折叠目录' : '全部展开目录'}
          onClick={props.onToggleAllFolders}
        >
          {props.allFoldersExpanded ? <ChevronsDownUp size={15} /> : <ChevronsUpDown size={15} />}
        </button>
        <button
          data-ui="SB24"
          type="button"
          data-no-drag="true"
          className="tree-icon-action"
          aria-label={`恢复分组默认排序 ${props.group.name}`}
          title="恢复组内默认排序"
          onClick={props.onResetOrder}
        >
          <ArrowDownWideNarrow size={16} />
        </button>
        {menus}
      </div>
      {props.editing && (
        <form ref={renameFormRef} className="tree-inline-form" onSubmit={props.onRenameSubmit}>
          <input
            autoFocus
            aria-label="重命名分组"
            maxLength={128}
            value={props.editingName}
            disabled={props.savingRename}
            onChange={(event) => props.onRenameName(event.target.value)}
          />
          <button type="submit" aria-label="保存分组名称" disabled={props.savingRename}>
            <CheckIcon size={15} />
          </button>
          <button type="button" aria-label="取消重命名" disabled={props.savingRename} onClick={props.onRenameCancel}>
            <X size={15} />
          </button>
        </form>
      )}
      {props.searchOpen && (
        <div ref={groupSearchContainerRef} className="tree-account-search" data-no-drag="true">
          <Search size={14} aria-hidden="true" />
          <input
            data-search-group-id={props.group.id}
            aria-label={`搜索分组账号：${props.group.name}`}
            type="search"
            value={props.searchTerm}
            placeholder="搜索邮箱或名称"
            onChange={(event) => props.onSearchTermChange(event.target.value)}
            onKeyDown={(event) => {
              if (event.key !== 'Escape') return
              event.preventDefault()
              event.stopPropagation()
              props.onCloseSearch(true)
            }}
          />
          {props.searchTerm && (
            <button
              type="button"
              aria-label={`清除分组搜索 ${props.group.name}`}
              title="清除搜索"
              onClick={(event) => {
                const input = event.currentTarget.parentElement?.querySelector('input')
                props.onSearchTermChange('')
                requestAnimationFrame(() => input?.focus())
              }}
            >
              <X size={14} />
            </button>
          )}
        </div>
      )}
      {!props.collapsed &&
        (IS_TEST_ENV ? (
          <div className="tree-group-children">
            {CATEGORY_ITEMS.map(({ category, label, icon: Icon }) => props.renderCategory(category, label, Icon))}
            {props.searchActive && visibleMembers.length === 0 && (
              <div className="tree-no-search-results">未找到匹配账号</div>
            )}
            {visibleMembers.map(props.renderAccount)}
          </div>
        ) : (
          <motion.div
            className="tree-group-children"
            initial={{ opacity: 0, y: -3 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.14, ease: EASE_OUT_QUINT }}
          >
            {CATEGORY_ITEMS.map(({ category, label, icon: Icon }) => props.renderCategory(category, label, Icon))}
            {props.searchActive && visibleMembers.length === 0 && (
              <div className="tree-no-search-results">未找到匹配账号</div>
            )}
            {visibleMembers.map(props.renderAccount)}
          </motion.div>
        ))}
    </div>
  )
}
