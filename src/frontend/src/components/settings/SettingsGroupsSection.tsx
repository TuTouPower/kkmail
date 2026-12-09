import { Folder, Pencil, Plus, Search, Trash2 } from 'lucide-react'
import type { FormEvent, RefObject } from 'react'
import type { GroupItem } from '../../api/queries'
import { RollingNumber } from '../../design-system/motion'
import { errorMessage } from '../../lib/actions'
import { Status } from './settingsShared'
import type { Feedback } from './settingsUtils'

export interface SettingsGroupsSectionProps {
  groups: GroupItem[]
  ungroupedCount: number | null
  groupsPending: boolean
  groupsIsSuccess: boolean
  groupsIsError: boolean
  groupsError: unknown
  onRetryGroups: () => void
  pendingGroups: boolean
  groupSearch: string
  onGroupSearchChange: (next: string) => void
  groupName: string
  onGroupNameChange: (next: string) => void
  groupInputRef: RefObject<HTMLInputElement | null>
  editingGroup: string | null
  rename: string
  onRenameChange: (next: string) => void
  onStartEditGroup: (group: GroupItem) => void
  onCancelEditGroup: () => void
  onSubmitRenameGroup: (event: FormEvent<HTMLFormElement>, group: GroupItem) => void
  onDeleteGroup: (group: GroupItem) => void
  onCreateGroup: (event: FormEvent<HTMLFormElement>) => void
  onShowGroupAccounts: (groupId: string) => void
  feedback?: Feedback
}

export function SettingsGroupsSection({
  groups,
  ungroupedCount,
  groupsPending,
  groupsIsSuccess,
  groupsIsError,
  groupsError,
  onRetryGroups,
  pendingGroups,
  groupSearch,
  onGroupSearchChange,
  groupName,
  onGroupNameChange,
  groupInputRef,
  editingGroup,
  rename,
  onRenameChange,
  onStartEditGroup,
  onCancelEditGroup,
  onSubmitRenameGroup,
  onDeleteGroup,
  onCreateGroup,
  onShowGroupAccounts,
  feedback,
}: SettingsGroupsSectionProps) {
  const normalizedSearch = groupSearch.trim().toLowerCase()
  const matchingGroups = groups.filter((group) => group.name.toLowerCase().includes(normalizedSearch))

  return (
    <>
      <div className="settings-section-head">
        <div>
          <h1>分组管理</h1>
        </div>
        <button
          data-ui="ST13"
          className="settings-button is-primary"
          type="button"
          onClick={() => groupInputRef.current?.focus()}
        >
          <Plus size={15} />
          新建分组
        </button>
      </div>
      <button className="settings-ungrouped" type="button" onClick={() => onShowGroupAccounts('ungrouped')}>
        <Folder size={21} />
        <span>
          <strong>未分组账户</strong>
        </span>
        <b className="ds-tabular-num">
          <RollingNumber value={ungroupedCount} /> 个
        </b>
      </button>
      <label className="settings-search">
        <Search size={15} />
        <input
          type="search"
          aria-label="搜索分组"
          placeholder="搜索分组名称"
          value={groupSearch}
          onChange={(event) => onGroupSearchChange(event.target.value)}
        />
      </label>
      <Status value={feedback} />
      {groupsIsError && (
        <div className="settings-feedback is-error" role="alert">
          加载分组失败：{errorMessage(groupsError)}{' '}
          <button className="settings-text-button" type="button" onClick={onRetryGroups}>
            重试
          </button>
        </div>
      )}
      <div className="settings-group-list">
        {groupsPending && <div className="settings-empty">正在加载分组…</div>}
        {matchingGroups.map((group) => (
          <div className="settings-group-row" key={group.id}>
            <span className="settings-group-icon">
              <Folder size={18} />
            </span>
            {editingGroup === group.id ? (
              <form className="settings-group-editor" onSubmit={(event) => onSubmitRenameGroup(event, group)}>
                <input
                  aria-label="分组名称"
                  value={rename}
                  onChange={(event) => onRenameChange(event.target.value)}
                  required
                  maxLength={128}
                  autoFocus
                  disabled={pendingGroups}
                />
                <button className="settings-button" disabled={pendingGroups} type="submit">
                  保存名称
                </button>
                <button
                  className="settings-text-button"
                  type="button"
                  disabled={pendingGroups}
                  onClick={onCancelEditGroup}
                >
                  取消
                </button>
              </form>
            ) : (
              <>
                <span className="settings-group-copy">
                  <strong className="ds-tabular-num">
                    {group.name}（<RollingNumber value={group.account_count || 0} />）
                  </strong>
                </span>
                <button
                  className="settings-count ds-tabular-num"
                  type="button"
                  onClick={() => onShowGroupAccounts(group.id)}
                  aria-label={`查看 ${group.name} 的账户`}
                >
                  <RollingNumber value={group.account_count || 0} /> 个账户
                </button>
                <button
                  className="settings-icon-button"
                  type="button"
                  aria-label={`重命名 ${group.name}`}
                  disabled={pendingGroups}
                  onClick={() => onStartEditGroup(group)}
                >
                  <Pencil size={15} />
                </button>
                <button
                  className="settings-icon-button is-danger"
                  type="button"
                  aria-label={`删除分组 ${group.name}`}
                  disabled={pendingGroups}
                  onClick={() => onDeleteGroup(group)}
                >
                  <Trash2 size={15} />
                  <span className="settings-sr-only">删除</span>
                </button>
              </>
            )}
          </div>
        ))}
        {groupsIsSuccess && !groups.length && <div className="settings-empty">暂无分组</div>}
        {groups.length > 0 && !matchingGroups.length && <div className="settings-empty">没有匹配的分组</div>}
      </div>
      <form className="settings-group-editor settings-card" onSubmit={onCreateGroup}>
        <label className="settings-field">
          <span>新分组名称</span>
          <input
            ref={groupInputRef}
            value={groupName}
            onChange={(event) => onGroupNameChange(event.target.value)}
            placeholder="新分组名"
            maxLength={128}
            required
            disabled={pendingGroups}
          />
        </label>
        <button type="submit" className="settings-button is-primary" disabled={pendingGroups}>
          创建
        </button>
      </form>
    </>
  )
}
