import type { ViewState } from '../store/mailStore'
export type ViewScopeKind = 'folder' | 'account' | 'group' | 'all'
export interface ViewScope { kind: ViewScopeKind
  accountId?: string
  groupId?: string
  folderId?: string
  folderRole: string }
const CATEGORY_ROLE: Record<string, string> = { inbox: 'inbox', unread: 'inbox', sent: 'sent', drafts: 'drafts', trash: 'trash', junk: 'junk', }
export function resolveViewScope(view: ViewState): ViewScope { switch (view.type) { case 'folder':
      return { kind: 'folder', accountId: view.accountId, folderId: view.folderId, folderRole: view.folderRole || 'other', }
    case 'account':
      return { kind: 'account', accountId: view.accountId, folderRole: 'inbox' }
    case 'group':
      return { kind: 'group', groupId: view.groupId, folderRole: CATEGORY_ROLE[view.category] ?? 'inbox', }
    case 'favorite':
      return { kind: view.accountId ? 'account' : 'all', accountId: view.accountId, folderRole: CATEGORY_ROLE[view.category] ?? 'inbox', }
    case 'allInbox':
    default:
      return { kind: 'all', folderRole: 'inbox' } } }
export function syncScopeForView(scope: ViewScope): Record<string, unknown> { switch (scope.kind) { case 'folder':
      return { kind: 'folder', folder_id: scope.folderId }
    case 'account':
      return { kind: 'account', account_id: scope.accountId, folder_role: scope.folderRole }
    case 'group':
      return { kind: 'group', group_id: scope.groupId, folder_role: scope.folderRole }
    case 'all':
      return { kind: 'all', folder_role: scope.folderRole } } }
export function maintenanceScope(accountId?: string): Record<string, unknown> { return accountId ? { kind: 'maintenance_account', account_id: accountId } : { kind: 'maintenance_all' } }
