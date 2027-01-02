import { api } from '../api/client'
import { errorMessage } from '../lib/actions'
import { useMailStore } from './mailStore'
import {
  applyPendingPreferences,
  configurePreferenceRetry,
  configurePreferenceSync,
  fromApiPreferences,
  readLegacyPreferences,
  resetPreferenceSync,
  toApiPreferencesPatch,
} from './preferences'

function isAborted(signal?: AbortSignal): boolean {
  return Boolean(signal?.aborted)
}

async function loadPreferences(signal?: AbortSignal): Promise<void> {
  if (isAborted(signal)) return
  try {
    const response = await api.getPreferences({ signal })
    if (isAborted(signal)) return
    let preferences = fromApiPreferences(response.preferences)
    if (!response.initialized) {
      const legacy = readLegacyPreferences()
      if (Object.keys(legacy).length > 0) {
        const migrated = await api.updatePreferences(toApiPreferencesPatch(legacy), {
          onlyIfUninitialized: true,
          signal,
        })
        if (isAborted(signal)) return
        preferences = fromApiPreferences(migrated.preferences)
      }
    }
    useMailStore.setState({
      ...applyPendingPreferences(preferences),
      preferencesError: null,
    })
    configurePreferenceSync({
      transport: async (patch) =>
        fromApiPreferences((await api.updatePreferences(toApiPreferencesPatch(patch), { signal })).preferences),
      onError: (message) => useMailStore.setState({ preferencesError: `偏好保存失败：${message}` }),
      onSuccess: () => useMailStore.setState({ preferencesError: null }),
    })
    configurePreferenceRetry(null)
  } catch (err) {
    if (isAborted(signal)) return
    useMailStore.setState({
      preferencesError: `偏好读取失败：${errorMessage(err, '请检查网络后重试')}`,
    })
    configurePreferenceRetry(async () => {
      await loadPreferences()
    })
  }
}

export async function startPreferencesSync(signal?: AbortSignal): Promise<void> {
  resetPreferenceSync()
  await loadPreferences(signal)
}

export function stopPreferencesSync(): void {
  resetPreferenceSync()
  if (useMailStore.getState().preferencesError !== null) {
    useMailStore.setState({ preferencesError: null })
  }
}
