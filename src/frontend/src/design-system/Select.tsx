import { useId, useState, type KeyboardEvent } from 'react'
import { PopoverSurface } from './PopoverSurface'
import { usePopover } from './usePopover'
import './select.css'

export interface SelectOption {
  value: string
  label: string
}

interface CommonProps {
  id?: string
  value: string
  options: SelectOption[]
  onChange: (value: string) => void
  ariaLabel?: string
  disabled?: boolean
  placeholder?: string
}

type SelectProps = CommonProps

export function Select({ id, value, options, onChange, ariaLabel, disabled, placeholder }: SelectProps) {
  const [activeIndex, setActiveIndex] = useState(0)
  const popover = usePopover<HTMLButtonElement>({ matchAnchorWidth: true, maxHeight: 240 })
  const { anchorRef } = popover
  const listId = useId()
  const selectedIndex = options.findIndex(option => option.value === value)
  const current = selectedIndex >= 0 ? options[selectedIndex] : undefined

  const commit = (index: number) => {
    const option = options[index]
    if (!option) return
    onChange(option.value)
    popover.hide(true)
  }

  const show = () => {
    setActiveIndex(selectedIndex >= 0 ? selectedIndex : 0)
    popover.show()
  }

  const onKeyDown = (event: KeyboardEvent<HTMLButtonElement>) => {
    if (disabled) return
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      if (!popover.open) {
        show()
        return
      }
      const delta = event.key === 'ArrowDown' ? 1 : -1
      setActiveIndex(current => (current + delta + options.length) % options.length)
      return
    }
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      if (!popover.open) show()
      else commit(activeIndex)
      return
    }
    if (event.key === 'Tab' && popover.open) popover.hide(false)
  }

  return <div className="ds-select">
    <button
      ref={anchorRef}
      type="button"
      id={id}
      className="ds-select-trigger"
      data-select-value={value}
      role="combobox"
      aria-haspopup="listbox"
      aria-expanded={popover.open}
      aria-controls={listId}
      aria-label={ariaLabel}
      aria-activedescendant={popover.open ? `${listId}-option-${activeIndex}` : undefined}
      disabled={disabled}
      onClick={() => popover.open ? popover.hide(false) : show()}
      onKeyDown={onKeyDown}
    ><span className="ds-select-value">{current?.label ?? placeholder ?? ''}</span></button>
    <PopoverSurface controller={popover} className="ds-select-popover" id={listId} role="listbox" data-select-open="true" data-select-popover-for={id ?? ariaLabel ?? ''}>
      {options.map((option, index) => <div
        key={option.value}
        id={`${listId}-option-${index}`}
        className={`ds-select-option${index === activeIndex ? ' is-active' : ''}`}
        role="option"
        aria-selected={option.value === value}
        data-option-value={option.value}
        onMouseEnter={() => setActiveIndex(index)}
        onClick={() => commit(index)}
      >{option.label}</div>)}
    </PopoverSurface>
  </div>
}

export function Combobox({ id, value, options, onChange, ariaLabel, disabled, placeholder }: CommonProps) {
  const [activeIndex, setActiveIndex] = useState(0)
  const popover = usePopover<HTMLInputElement>({ matchAnchorWidth: true, maxHeight: 240 })
  const { anchorRef } = popover
  const listId = useId()
  const filterOptions = (input: string) => options.filter(option => !input || option.value.toLowerCase().includes(input.toLowerCase()) || option.label.toLowerCase().includes(input.toLowerCase()))
  const matches = filterOptions(value)

  const commit = (index: number) => {
    const option = matches[index]
    if (!option) return
    onChange(option.value)
    popover.hide(true)
  }

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (disabled) return
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      if (!popover.open) {
        setActiveIndex(0)
        if (matches.length) popover.show()
        return
      }
      if (!matches.length) return
      const delta = event.key === 'ArrowDown' ? 1 : -1
      setActiveIndex(current => (current + delta + matches.length) % matches.length)
      return
    }
    if (event.key === 'Enter' && popover.open && matches[activeIndex]) {
      event.preventDefault()
      commit(activeIndex)
      return
    }
    if (event.key === 'Tab' && popover.open) popover.hide(false)
  }

  return <div className="ds-select ds-combobox">
    <input
      ref={anchorRef}
      id={id}
      className="ds-select-trigger ds-combobox-input"
      role="combobox"
      aria-autocomplete="list"
      aria-expanded={popover.open}
      aria-controls={listId}
      aria-label={ariaLabel}
      aria-activedescendant={popover.open && matches[activeIndex] ? `${listId}-option-${activeIndex}` : undefined}
      disabled={disabled}
      value={value}
      placeholder={placeholder}
      onChange={event => {
        const next = event.target.value
        onChange(next)
        setActiveIndex(0)
        if (filterOptions(next).length) popover.show()
        else popover.hide(false)
      }}
      onClick={() => filterOptions(value).length ? popover.show() : popover.hide(false)}
      onKeyDown={onKeyDown}
    />
    <PopoverSurface controller={popover} className="ds-select-popover" id={listId} role="listbox" data-select-open="true" data-select-popover-for={id ?? ariaLabel ?? ''}>
      {matches.map((option, index) => <div
        key={option.value}
        id={`${listId}-option-${index}`}
        className={`ds-select-option${index === activeIndex ? ' is-active' : ''}`}
        role="option"
        aria-selected={option.value === value}
        data-option-value={option.value}
        onMouseEnter={() => setActiveIndex(index)}
        onClick={() => commit(index)}
      ><span>{option.value}</span>{option.label && option.label !== option.value && <small>{option.label}</small>}</div>)}
    </PopoverSurface>
  </div>
}
