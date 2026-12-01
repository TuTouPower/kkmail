import { describe, expect, it } from 'vitest'
import { maintenanceScope, resolveViewScope, syncScopeForView } from './viewScope'
import type { ViewState } from '../store/mailStore'

const cases: Array<[ViewState, string, Record<string, unknown>]> = [
  [{ type: 'allInbox' }, 'inbox', { kind: 'all', folder_role: 'inbox' }],
  [{ type: 'favorite', category: 'inbox' }, 'inbox', { kind: 'all', folder_role: 'inbox' }],
  [{ type: 'favorite', category: 'unread' }, 'inbox', { kind: 'all', folder_role: 'inbox' }],
  [{ type: 'favorite', category: 'sent' }, 'sent', { kind: 'all', folder_role: 'sent' }],
  [{ type: 'favorite', category: 'drafts' }, 'drafts', { kind: 'all', folder_role: 'drafts' }],
  [{ type: 'favorite', category: 'trash' }, 'trash', { kind: 'all', folder_role: 'trash' }],
  [{ type: 'favorite', category: 'junk' }, 'junk', { kind: 'all', folder_role: 'junk' }],
  [
    { type: 'favorite', category: 'sent', accountId: 'acc-1', email: 'a@x.test' },
    'sent',
    { kind: 'account', account_id: 'acc-1', folder_role: 'sent' },
  ],
  [{ type: 'account', accountId: 'acc-1', email: 'a@x.test' }, 'inbox', { kind: 'account', account_id: 'acc-1', folder_role: 'inbox' }],
  [
    { type: 'group', groupId: 'g-1', groupName: 'G', category: 'junk' },
    'junk',
    { kind: 'group', group_id: 'g-1', folder_role: 'junk' },
  ],
  [
    { type: 'folder', accountId: 'acc-1', email: 'a@x.test', folderId: 'f-9', folderName: 'Sent', folderRole: 'sent' },
    'sent',
    { kind: 'folder', folder_id: 'f-9' },
  ],
]

describe('resolveViewScope / syncScopeForView', () => {
  it.each(cases)('maps view to the same sync scope (%#)', (view, role, expected) => {
    const scope = resolveViewScope(view)
    expect(scope.folderRole).toBe(role)
    expect(syncScopeForView(scope)).toEqual(expected)
  })

  it('maintenance scopes stay account-level for settings and initialization', () => {
    expect(maintenanceScope()).toEqual({ kind: 'maintenance_all' })
    expect(maintenanceScope('acc-1')).toEqual({ kind: 'maintenance_account', account_id: 'acc-1' })
  })
})
