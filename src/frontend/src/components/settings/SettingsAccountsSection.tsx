import { Inbox, LoaderCircle, Pencil, Plus, RefreshCw, Search, Trash2 } from 'lucide-react'
import type { RefObject } from 'react'
import type { AccountSummary } from '../../api/client'
import type { GroupItem } from '../../api/queries'
import { Select } from '../../design-system/Select'
import { CollapseDisclosure, RollingNumber } from '../../design-system/motion'
import { errorMessage } from '../../lib/actions'
import AccountIcon from '../AccountIcon'
import CopyAddress from '../CopyAddress'
import { Status } from './settingsShared'
import {
  accountHealth,
  healthIsError,
  healthLabels,
  providers,
  type Feedback,
} from './settingsUtils'

export interface SettingsAccountsSectionProps {
  accounts: AccountSummary[]
  filtered: AccountSummary[]
  groups: GroupItem[]
  domains: string[]
  accountsPending: boolean
  accountsError: unknown
  accountsIsError: boolean
  groupsError: unknown
  groupsIsError: boolean
  groupsIsSuccess: boolean
  onRetryAccounts: () => void
  onRetryGroups: () => void
  pendingAccounts: boolean
  syncAllRunning: boolean
  bulkSyncRunning: boolean
  syncingAccountIds: ReadonlySet<string>
  search: string
  onSearchChange: (next: string) => void
  groupFilter: string
  onGroupFilterChange: (next: string) => void
  stateFilter: string
  onStateFilterChange: (next: string) => void
  domainFilter: string
  onDomainFilterChange: (next: string) => void
  selected: Set<string>
  selectedCount: number
  allSelected: boolean
  selectAllRef: RefObject<HTMLInputElement | null>
  onToggleSelectAll: (checked: boolean) => void
  onToggleSelectAccount: (accountId: string, checked: boolean) => void
  onClearSelection: () => void
  bulkGroup: string
  onBulkGroupChange: (next: string) => void
  onBatch: (action: 'move' | 'enable' | 'disable') => void
  onSyncAllNow: () => void
  onSyncSelectedNow: () => void
  onSyncAccountNow: (account: AccountSummary) => void
  onOpenAdd: () => void
  onOpenEdit: (account: AccountSummary) => void
  onMoveAccountGroup: (account: AccountSummary, groupId: string) => void
  onToggleSyncPreference: (account: AccountSummary) => void
  onDeleteAccount: (account: AccountSummary) => void
  feedback?: Feedback
}

export function SettingsAccountsSection({
  accounts,
  filtered,
  groups,
  domains,
  accountsPending,
  accountsError,
  accountsIsError,
  groupsError,
  groupsIsError,
  groupsIsSuccess,
  onRetryAccounts,
  onRetryGroups,
  pendingAccounts,
  syncAllRunning,
  bulkSyncRunning,
  syncingAccountIds,
  search,
  onSearchChange,
  groupFilter,
  onGroupFilterChange,
  stateFilter,
  onStateFilterChange,
  domainFilter,
  onDomainFilterChange,
  selected,
  selectedCount,
  allSelected,
  selectAllRef,
  onToggleSelectAll,
  onToggleSelectAccount,
  onClearSelection,
  bulkGroup,
  onBulkGroupChange,
  onBatch,
  onSyncAllNow,
  onSyncSelectedNow,
  onSyncAccountNow,
  onOpenAdd,
  onOpenEdit,
  onMoveAccountGroup,
  onToggleSyncPreference,
  onDeleteAccount,
  feedback,
}: SettingsAccountsSectionProps) {
  const syncedCount = accounts.filter((a) => a.sync_enabled !== false).length
  const pausedCount = accounts.filter((a) => a.sync_enabled === false).length

  return (
    <>
      <div className="settings-section-head">
        <div>
          <h1>账户管理</h1>
        </div>
      </div>
      {accountsIsError && (
        <div className="settings-feedback is-error" role="alert">
          加载账户失败：{errorMessage(accountsError)}{' '}
          <button type="button" className="settings-text-button" onClick={onRetryAccounts}>
            重试
          </button>
        </div>
      )}
      {groupsIsError && (
        <div className="settings-feedback is-error" role="alert">
          加载分组失败：{errorMessage(groupsError)}{' '}
          <button type="button" className="settings-text-button" onClick={onRetryGroups}>
            重试
          </button>
        </div>
      )}
      <div className="settings-accounts-first-row">
        <div className="settings-summary">
          <span>
            账户总数{' '}
            <strong className="ds-tabular-num">
              <RollingNumber value={accountsPending ? null : accounts.length} />
            </strong>
          </span>
          <span>
            已显示{' '}
            <strong className="ds-tabular-num">
              <RollingNumber value={accountsPending ? null : filtered.length} />
            </strong>
          </span>
          <span>
            已同步{' '}
            <strong className="ds-tabular-num">
              <RollingNumber value={accountsPending ? null : syncedCount} />
            </strong>
          </span>
          <span>
            已暂停同步{' '}
            <strong className="ds-tabular-num">
              <RollingNumber value={accountsPending ? null : pausedCount} />
            </strong>
          </span>
        </div>
        <div className="settings-accounts-actions">
          <button
            data-ui="ST14"
            type="button"
            className="settings-button is-primary"
            onClick={onOpenAdd}
            disabled={pendingAccounts}
          >
            <Plus size={15} />
            添加账户
          </button>
          <button
            data-ui="ST15"
            type="button"
            className="settings-button"
            disabled={pendingAccounts || accountsPending || accountsIsError}
            onClick={onSyncAllNow}
          >
            <RefreshCw size={14} className={syncAllRunning ? 'spin' : ''} />
            立即同步
          </button>
        </div>
        <div className="settings-toolbar">
          <label className="settings-search">
            <Search size={15} />
            <input
              type="search"
              aria-label="搜索账户"
              placeholder="搜索邮箱、域名、服务商或分组"
              value={search}
              onChange={(event) => onSearchChange(event.target.value)}
            />
          </label>
          <Select
            ariaLabel="按分组筛选"
            value={groupFilter}
            onChange={onGroupFilterChange}
            disabled={groupsIsError}
            options={[
              { value: 'all', label: '所有分组' },
              { value: 'ungrouped', label: '未分组' },
              ...groups.map((group) => ({ value: group.id, label: group.name })),
            ]}
          />
          <Select
            ariaLabel="按同步状态筛选"
            value={stateFilter}
            onChange={onStateFilterChange}
            options={[
              { value: 'all', label: '全部状态' },
              { value: 'enabled', label: '已启用同步' },
              { value: 'disabled', label: '已暂停同步' },
              { value: 'invalid', label: '认证失败' },
              { value: 'paused', label: '已暂停·探测失败' },
              { value: 'unreachable', label: '网络不可达' },
              { value: 'degraded', label: '网络异常·重试中' },
              { value: 'syncing', label: '同步中' },
              { value: 'idle', label: '空闲' },
            ]}
          />
          <Select
            ariaLabel="按邮箱域名筛选"
            value={domainFilter}
            onChange={onDomainFilterChange}
            options={[{ value: 'all', label: '所有域名' }, ...domains.map((domain) => ({ value: domain, label: domain }))]}
          />
        </div>
      </div>
      <CollapseDisclosure open={selectedCount > 0}>
        {selectedCount > 0 && (
          <div className="settings-bulk-bar" aria-label="批量账户操作">
            <strong className="ds-tabular-num">
              已选 <RollingNumber value={selectedCount} /> 个账户
            </strong>
            <Select
              ariaLabel="批量移动分组"
              value={bulkGroup}
              onChange={onBulkGroupChange}
              disabled={pendingAccounts || groupsIsError}
              options={[
                { value: '', label: '移至未分组' },
                ...groups.map((group) => ({ value: group.id, label: group.name })),
              ]}
            />
            <button
              className="settings-button"
              type="button"
              disabled={pendingAccounts || groupsIsError}
              onClick={() => onBatch('move')}
            >
              移动分组
            </button>
            <button className="settings-button" type="button" disabled={pendingAccounts} onClick={onSyncSelectedNow}>
              <RefreshCw size={14} className={bulkSyncRunning ? 'spin' : ''} />
              立即同步
            </button>
            <button className="settings-button" type="button" disabled={pendingAccounts} onClick={() => onBatch('enable')}>
              启用同步
            </button>
            <button
              className="settings-button"
              type="button"
              disabled={pendingAccounts}
              onClick={() => onBatch('disable')}
            >
              暂停同步
            </button>
            <button className="settings-text-button" type="button" disabled={pendingAccounts} onClick={onClearSelection}>
              取消选择
            </button>
          </div>
        )}
      </CollapseDisclosure>
      <Status value={feedback} />
      <div
        className="settings-account-table"
        role="region"
        aria-label="账户列表"
        aria-busy={accountsPending || pendingAccounts}
      >
        <div className="settings-account-head">
          <input
            ref={selectAllRef}
            type="checkbox"
            aria-label="选择当前筛选的全部账户"
            checked={allSelected}
            disabled={pendingAccounts || !filtered.length}
            onChange={(event) => onToggleSelectAll(event.target.checked)}
          />
          <span className="ds-tabular-num">
            账户 · <RollingNumber value={filtered.length} />
          </span>
          <span>所属分组</span>
          <span>同步状态</span>
          <span>同步开关</span>
          <span>操作</span>
        </div>
        <div className="settings-account-rows">
          {accountsPending ? (
            <div className="settings-empty">
              <LoaderCircle size={20} className="settings-spin" />
              正在加载账户…
            </div>
          ) : (
            filtered.map((account) => (
              <div className="settings-account-row" key={account.id}>
                <input
                  type="checkbox"
                  aria-label={`选择 ${account.email}`}
                  checked={selected.has(account.id)}
                  disabled={pendingAccounts}
                  onChange={(event) => onToggleSelectAccount(account.id, event.target.checked)}
                />
                <div className="settings-account-identity">
                  <AccountIcon
                    email={account.email}
                    provider={account.provider}
                    accountType={account.account_type}
                    groupColor={account.group_color}
                  />
                  <div>
                    <strong title={account.email}>
                      <CopyAddress address={account.email} className="settings-copy-email">
                        {account.email}
                      </CopyAddress>
                    </strong>
                    <small>
                      {providers[account.provider] || account.provider}
                      {account.group_name ? ` · ${account.group_name}` : ''}
                    </small>
                  </div>
                </div>
                <Select
                  ariaLabel={`移动 ${account.email}`}
                  value={account.group_id ?? ''}
                  disabled={pendingAccounts || !groupsIsSuccess}
                  onChange={(groupId) => onMoveAccountGroup(account, groupId)}
                  options={[
                    { value: '', label: '不加入分组' },
                    ...groups.map((group) => ({ value: group.id, label: group.name })),
                  ]}
                />
                <span className={`settings-sync-status${healthIsError(accountHealth(account)) ? ' is-error' : ''}`}>
                  <i />
                  {healthLabels[accountHealth(account)]}
                </span>
                <button
                  className="settings-switch"
                  type="button"
                  role="switch"
                  aria-checked={account.sync_enabled !== false}
                  aria-label={`${account.sync_enabled === false ? '启用' : '暂停'}同步 ${account.email}`}
                  disabled={pendingAccounts}
                  onClick={() => onToggleSyncPreference(account)}
                >
                  <span />
                </button>
                <div className="settings-row-actions">
                  <button
                    type="button"
                    className="settings-icon-button"
                    title="编辑账户"
                    aria-label={`编辑账户 ${account.email}`}
                    disabled={pendingAccounts}
                    onClick={() => onOpenEdit(account)}
                  >
                    <Pencil size={14} />
                  </button>
                  <button
                    type="button"
                    className="settings-icon-button"
                    title="立即同步"
                    aria-label={`同步 ${account.email}`}
                    disabled={pendingAccounts || account.sync_enabled === false}
                    onClick={() => onSyncAccountNow(account)}
                  >
                    <RefreshCw size={14} className={syncingAccountIds.has(account.id) ? 'spin' : ''} />
                  </button>
                  <button
                    type="button"
                    className="settings-icon-button is-danger"
                    aria-label={`删除账户 ${account.email}`}
                    title="删除账户"
                    disabled={pendingAccounts}
                    onClick={() => onDeleteAccount(account)}
                  >
                    <Trash2 size={14} />
                    <span className="settings-sr-only">删除</span>
                  </button>
                </div>
              </div>
            ))
          )}
          {!accountsPending && !accountsIsError && !filtered.length && (
            <div className="settings-empty">
              <Inbox size={26} />
              <strong>{accounts.length ? '没有匹配的账户' : '还没有添加账户'}</strong>
            </div>
          )}
        </div>
      </div>
    </>
  )
}
