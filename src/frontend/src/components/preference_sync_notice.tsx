import { retryPreferences } from '../store/preferences'
import { useMailStore } from '../store/mailStore'

export function PreferenceSyncNotice() {
  const error = useMailStore((state) => state.preferencesError)
  if (!error) return null
  return (
    <div className="preference-sync-notice" role="alert">
      <span>{error}</span>
      <button type="button" onClick={() => retryPreferences()}>
        重试
      </button>
    </div>
  )
}
