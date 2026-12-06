import { useEffect, useId, useRef, useState } from 'react'
import { geocode, isAbort, Canceller } from '../api'
import type { GeocodeResult, Place } from '../types'

interface Props {
  label: string
  value: Place | null
  onChange: (p: Place | null) => void
  error?: string
  placeholder?: string
}

export function Autocomplete({ label, value, onChange, error, placeholder }: Props) {
  const uid = useId()
  const listId = `${uid}-list`
  const [text, setText] = useState(value?.label ?? '')
  const [items, setItems] = useState<GeocodeResult[]>([])
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(-1)
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState('')
  const canceller = useRef(new Canceller())
  const timer = useRef<number>()

  // Sync from outside (sample chips, swap, map click).
  const typing = useRef(false)
  const prev = useRef<Place | null>(value)
  useEffect(() => {
    if (value) setText(value.label)
    else if (prev.current && !typing.current) setText('')
    typing.current = false
    prev.current = value
    setOpen(false)
  }, [value])

  useEffect(() => () => { window.clearTimeout(timer.current); canceller.current.cancel() }, [])

  const search = (q: string) => {
    window.clearTimeout(timer.current)
    if (q.trim().length < 2) {
      canceller.current.cancel()
      setItems([]); setOpen(false); setBusy(false); setNote('')
      return
    }
    timer.current = window.setTimeout(async () => {
      setBusy(true)
      try {
        const res = await geocode(q.trim(), canceller.current.next())
        setItems(res); setActive(res.length ? 0 : -1); setOpen(true); setBusy(false)
        setNote(res.length ? `${res.length} suggestions` : 'No matches')
      } catch (e) {
        if (isAbort(e)) return
        setItems([]); setBusy(false); setOpen(true); setNote('Search is unavailable right now')
      }
    }, 250)
  }

  const pick = (r: GeocodeResult) => {
    setOpen(false)
    setText(r.label)
    onChange({ lat: r.lat, lon: r.lon, label: r.label })
  }

  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === 'ArrowDown') {
      e.preventDefault()
      if (!open && items.length) setOpen(true)
      else setActive((a) => Math.min(items.length - 1, a + 1))
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      setActive((a) => Math.max(0, a - 1))
    } else if (e.key === 'Enter' && open && active >= 0 && items[active]) {
      e.preventDefault()
      pick(items[active])
    } else if (e.key === 'Escape') {
      setOpen(false)
    }
  }

  const expanded = open && items.length > 0
  return (
    <div className="field">
      <label htmlFor={`${uid}-in`}>{label}</label>
      <div className="combo">
        <input
          id={`${uid}-in`}
          role="combobox"
          aria-expanded={expanded}
          aria-controls={listId}
          aria-autocomplete="list"
          aria-activedescendant={expanded && active >= 0 ? `${uid}-opt-${active}` : undefined}
          aria-invalid={!!error}
          aria-describedby={error ? `${uid}-err` : undefined}
          autoComplete="off"
          spellCheck={false}
          placeholder={placeholder}
          value={text}
          onChange={(e) => {
            setText(e.target.value)
            if (value) {
              typing.current = true
              onChange(null)
            }
            search(e.target.value)
          }}
          onKeyDown={onKey}
          onBlur={() => window.setTimeout(() => setOpen(false), 120)}
          onFocus={() => items.length > 0 && !value && setOpen(true)}
        />
        {busy && <span className="spinner" aria-hidden="true" />}
        <ul id={listId} role="listbox" aria-label={`${label} suggestions`} hidden={!expanded} className="listbox">
          {items.map((r, i) => (
            <li
              key={`${r.lat},${r.lon},${i}`}
              id={`${uid}-opt-${i}`}
              role="option"
              aria-selected={i === active}
              className={i === active ? 'active' : ''}
              onMouseDown={(e) => { e.preventDefault(); pick(r) }}
              onMouseEnter={() => setActive(i)}
            >
              {r.label}
            </li>
          ))}
        </ul>
      </div>
      <span className="sr-only" role="status" aria-live="polite">{open ? note : ''}</span>
      {error && <p className="field-error" id={`${uid}-err`}>{error}</p>}
    </div>
  )
}
