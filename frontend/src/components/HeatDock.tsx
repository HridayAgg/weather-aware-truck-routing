import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { HeatLayer, HeatmapData } from '../types'
import { LAYER_META, valueToRgba } from '../lib/heatmap'
import { formatSliderLabel } from '../lib/time'
import { prefersReducedMotion } from '../lib/motion'
import { PauseIcon, PlayIcon } from './Icons'

export type HeatStatus = 'idle' | 'loading' | 'ready' | 'error'

interface Props {
  status: HeatStatus
  data: HeatmapData | null
  layer: HeatLayer
  opacity: number
  markers: { dep: number; arr: number } | null
  initialHour: number
  onLayer: (l: HeatLayer) => void
  onOpacity: (o: number) => void
  onHour: (h: number) => void
  onRetry: () => void
}

const LAYERS: HeatLayer[] = ['risk', 'wind', 'rain', 'snow']
const SPEED_HPS = 2.6 // hours of forecast per second of animation

function Legend({ layer }: { layer: HeatLayer }) {
  const meta = LAYER_META[layer]
  const gradient = useMemo(() => {
    const stops = meta.ticks.map((t, i) => {
      const [r, g, b, a] = valueToRgba(layer, t)
      return `rgba(${r},${g},${b},${Math.max(0.35, a / 255).toFixed(2)}) ${(i / (meta.ticks.length - 1)) * 100}%`
    })
    return `linear-gradient(90deg, ${stops.join(', ')})`
  }, [layer, meta])
  return (
    <div className="legend" aria-label={`${meta.label} legend`}>
      <div className="legend-bar" style={{ background: gradient }} />
      <div className="legend-ticks">
        {meta.ticks.map((t) => <span key={t}>{meta.fmt(t)}</span>)}
      </div>
      {meta.unit && <span className="legend-unit">{meta.unit}</span>}
    </div>
  )
}

export function HeatDock({ status, data, layer, opacity, markers, initialHour, onLayer, onOpacity, onHour, onRetry }: Props) {
  const max = data ? data.hours - 1 : 48
  const [hour, setHourState] = useState(0)
  const [playing, setPlaying] = useState(false)
  const hourRef = useRef(0)
  const track = useRef<HTMLDivElement>(null)
  const raf = useRef(0)

  const apply = useCallback((h: number) => {
    const v = Math.max(0, Math.min(max, h))
    hourRef.current = v
    setHourState(v)
    onHour(v)
  }, [max, onHour])

  // Start at the departure hour when new data arrives.
  useEffect(() => {
    if (data) apply(Math.min(initialHour, data.hours - 1))
    setPlaying(false)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data])

  // Playback: crossfade by rAF; with reduced motion step whole hours slowly.
  useEffect(() => {
    if (!playing || !data) return
    if (prefersReducedMotion()) {
      const id = window.setInterval(() => {
        const next = Math.floor(hourRef.current) + 1
        if (next > max) { setPlaying(false); return }
        apply(next)
      }, 900)
      return () => window.clearInterval(id)
    }
    let last = performance.now()
    if (hourRef.current >= max) apply(0)
    const tick = (now: number) => {
      const dt = Math.min(0.1, (now - last) / 1000)
      last = now
      const next = hourRef.current + dt * SPEED_HPS
      if (next >= max) { apply(max); setPlaying(false); return }
      apply(next)
      raf.current = requestAnimationFrame(tick)
    }
    raf.current = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf.current)
  }, [playing, data, max, apply])

  const fromPointer = (clientX: number) => {
    const r = track.current!.getBoundingClientRect()
    apply(((clientX - r.left) / r.width) * max)
  }
  const dragging = useRef(false)

  const onKey = (e: React.KeyboardEvent) => {
    const h = hourRef.current
    const stepKeys: Record<string, number> = { ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1, PageUp: 6, PageDown: -6 }
    if (e.key in stepKeys) {
      e.preventDefault(); setPlaying(false)
      const base = stepKeys[e.key] > 0 ? Math.floor(h + 1e-6) : Math.ceil(h - 1e-6)
      apply(base + stepKeys[e.key])
    } else if (e.key === 'Home') { e.preventDefault(); setPlaying(false); apply(0) }
    else if (e.key === 'End') { e.preventDefault(); setPlaying(false); apply(max) }
    else if (e.key === ' ' || e.key === 'Spacebar') { e.preventDefault(); setPlaying((p) => !p) }
  }

  const pct = (h: number) => `${(h / max) * 100}%`
  const ready = status === 'ready' && !!data
  const label = data ? formatSliderLabel(data.start_time, hour) : '—'

  return (
    <div className="dock" aria-busy={status === 'loading'}>
      <div className="dock-top">
        <div className="seg compact" role="radiogroup" aria-label="Weather layer">
          {LAYERS.map((l) => (
            <button key={l} type="button" role="radio" aria-checked={layer === l} className={layer === l ? 'on' : ''} onClick={() => onLayer(l)}>
              {LAYER_META[l].label}
            </button>
          ))}
        </div>
        <label className="opacity">
          <span>Opacity</span>
          <input type="range" min={0.2} max={1} step={0.05} value={opacity} onChange={(e) => onOpacity(Number(e.target.value))} aria-label="Overlay opacity" />
        </label>
      </div>

      <div className="dock-time">
        <button type="button" className="play" onClick={() => setPlaying((p) => !p)} disabled={!ready} aria-label={playing ? 'Pause weather animation' : 'Play weather animation'}>
          {playing ? <PauseIcon /> : <PlayIcon />}
        </button>
        <div className="slider-col">
          <div className="time-label" aria-live="off">
            {status === 'loading' && <span className="loading-text">Loading 48 h forecast field…</span>}
            {status === 'error' && <span>Weather map unavailable. <button type="button" className="link" onClick={onRetry}>Retry</button></span>}
            {status === 'idle' && <span className="muted">Plan a trip to see the weather map</span>}
            {ready && <span>{label}</span>}
          </div>
          <div
            className={`slider${ready ? '' : ' disabled'}`}
            ref={track}
            role="slider"
            tabIndex={ready ? 0 : -1}
            aria-label="Forecast hour"
            aria-valuemin={0}
            aria-valuemax={max}
            aria-valuenow={Math.round(hour)}
            aria-valuetext={label}
            aria-disabled={!ready}
            onKeyDown={ready ? onKey : undefined}
            onPointerDown={(e) => {
              if (!ready) return
              dragging.current = true
              setPlaying(false)
              e.currentTarget.setPointerCapture(e.pointerId)
              fromPointer(e.clientX)
            }}
            onPointerMove={(e) => dragging.current && fromPointer(e.clientX)}
            onPointerUp={() => { dragging.current = false }}
            onPointerCancel={() => { dragging.current = false }}
          >
            <div className="rail" />
            {ready && markers && (
              <>
                <span className="mark" style={{ left: pct(markers.dep) }}><i>Depart</i></span>
                <span className="mark arr" style={{ left: pct(markers.arr) }}><i>Arrive</i></span>
              </>
            )}
            {ready && <div className="fill" style={{ width: pct(hour) }} />}
            {ready && <div className="thumb" style={{ left: pct(hour) }} />}
          </div>
          <div className="slider-scale" aria-hidden="true">
            {[0, 12, 24, 36, 48].map((h) => <span key={h}>+{h}h</span>)}
          </div>
        </div>
      </div>
      <Legend layer={layer} />
    </div>
  )
}
