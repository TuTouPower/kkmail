import { act, useState } from 'react'
import { afterEach, expect, it, vi } from 'vitest'
import { Combobox, Select } from './Select'
import { cleanup, click, render, typeInto } from '../test/render'

afterEach(() => cleanup())

const options = [
  { value: 'google', label: 'Google' },
  { value: 'microsoft', label: 'Microsoft' },
]

function Harness() {
  const [value, setValue] = useState('google')
  const [typed, setTyped] = useState('')
  return <div>
    <Select id="vendor" ariaLabel="邮箱供应商" value={value} onChange={setValue} options={options} />
    <output data-testid="value">{value}</output>
    <Combobox id="tenant" ariaLabel="租户" value={typed} onChange={setTyped} options={options} />
    <output data-testid="typed">{typed}</output>
  </div>
}

it('opens an in-app popover, selects an option and restores focus to the trigger', async () => {
  const { container } = await render(<Harness />)
  const trigger = container.querySelector('#vendor') as HTMLButtonElement
  expect(trigger.textContent).toBe('Google')
  expect(trigger.getAttribute('aria-expanded')).toBe('false')
  await click(trigger)
  expect(trigger.getAttribute('aria-expanded')).toBe('true')
  const popover = document.querySelector('[data-select-open="true"]') as HTMLElement
  expect(popover.getAttribute('role')).toBe('listbox')
  expect(popover.style.position).toBe('fixed')
  expect(popover.parentElement).toBe(document.body)
  expect(trigger.getAttribute('aria-activedescendant')).toBe(document.querySelector('.ds-select-option.is-active')?.id ?? '')
  expect([...popover.querySelectorAll('[role="option"]')].map(option => option.textContent)).toEqual(['Google', 'Microsoft'])
  await click(popover.querySelector('[data-option-value="microsoft"]'))
  expect(container.querySelector('[data-testid="value"]')?.textContent).toBe('microsoft')
  expect(trigger.getAttribute('aria-expanded')).toBe('false')
  expect(document.activeElement).toBe(trigger)
})

it('supports arrow keys, Enter and Escape with an accessible name and disabled state', async () => {
  const { container } = await render(<Harness />)
  const trigger = container.querySelector('#vendor') as HTMLButtonElement
  expect(trigger.getAttribute('aria-label')).toBe('邮箱供应商')
  await act(async () => { trigger.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true })) })
  expect(trigger.getAttribute('aria-expanded')).toBe('true')
  await act(async () => { trigger.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true })) })
  const activeId = trigger.getAttribute('aria-activedescendant')
  expect(activeId).not.toBeNull()
  expect(document.getElementById(activeId as string)?.getAttribute('data-option-value')).toBe('microsoft')
  await act(async () => { trigger.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true })) })
  expect(container.querySelector('[data-testid="value"]')?.textContent).toBe('microsoft')
  await act(async () => { trigger.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true })) })
  await act(async () => { trigger.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })) })
  expect(trigger.getAttribute('aria-expanded')).toBe('false')
  expect(document.activeElement).toBe(trigger)

  const { container: disabledContainer } = await render(<Select value="google" onChange={vi.fn()} options={options} disabled ariaLabel="禁用" />)
  const disabledTrigger = disabledContainer.querySelector('[role="combobox"]') as HTMLButtonElement
  await click(disabledTrigger)
  expect(document.querySelector('[data-select-open="true"]')).toBeNull()
})

it('combobox keeps free text input and offers themed suggestions', async () => {
  const { container } = await render(<Harness />)
  const input = container.querySelector('#tenant') as HTMLInputElement
  await typeInto(input, 'goo')
  expect(container.querySelector('[data-testid="typed"]')?.textContent).toBe('goo')
  const popover = document.querySelector('[data-select-open="true"]') as HTMLElement
  expect([...popover.querySelectorAll('[data-option-value]')].map(option => option.getAttribute('data-option-value'))).toEqual(['google'])
  await click(popover.querySelector('[data-option-value="google"]'))
  expect(container.querySelector('[data-testid="typed"]')?.textContent).toBe('google')
  expect(document.activeElement).toBe(input)
  expect(document.querySelector('[data-select-open="true"]')).toBeNull()
  await click(input)
  expect(document.querySelector('[data-select-open="true"]')).not.toBeNull()
})

it('combobox selects suggestions with the keyboard and exposes aria-activedescendant', async () => {
  const { container } = await render(<Harness />)
  const input = container.querySelector('#tenant') as HTMLInputElement
  await click(input)
  const popover = document.querySelector('[data-select-open="true"]') as HTMLElement
  expect(popover.getAttribute('role')).toBe('listbox')
  expect(input.getAttribute('aria-expanded')).toBe('true')
  expect(input.getAttribute('aria-activedescendant')).toBe(popover.querySelector('.ds-select-option.is-active')?.id ?? '')

  await act(async () => { input.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true })) })
  const activeId = input.getAttribute('aria-activedescendant')
  expect(activeId).not.toBeNull()
  expect(document.getElementById(activeId as string)?.getAttribute('data-option-value')).toBe('microsoft')

  await act(async () => { input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true })) })
  expect(container.querySelector('[data-testid="typed"]')?.textContent).toBe('microsoft')
  expect(document.querySelector('[data-select-open="true"]')).toBeNull()
  expect(document.activeElement).toBe(input)

  await click(input)
  expect(document.querySelector('[data-select-open="true"]')).not.toBeNull()
  await act(async () => {
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }))
  })
  expect(document.querySelector('[data-select-open="true"]')).toBeNull()
  expect(document.activeElement).toBe(input)
})

it('combobox does not render an empty listbox when nothing matches', async () => {
  const { container } = await render(<Harness />)
  const input = container.querySelector('#tenant') as HTMLInputElement
  await typeInto(input, 'zzz')
  expect(input.getAttribute('aria-expanded')).toBe('false')
  expect(document.querySelector('[data-select-open="true"]')).toBeNull()
  await typeInto(input, 'goo')
  expect(document.querySelector('[data-select-open="true"]')).not.toBeNull()
})
