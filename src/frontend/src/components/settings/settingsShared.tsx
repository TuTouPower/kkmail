import { CollapseDisclosure } from '../../design-system/motion'
import type { Feedback } from './settingsUtils'

export function Status({ value }: { value?: Feedback }) {
  return (
    <CollapseDisclosure open={Boolean(value)}>
      {value && (
        <div
          className={`settings-feedback${value.error ? ' is-error' : ''}`}
          role={value.error ? 'alert' : 'status'}
        >
          {value.message}
        </div>
      )}
    </CollapseDisclosure>
  )
}
