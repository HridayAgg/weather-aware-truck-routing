import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Canceller, fetchHeatmap, isAbort, planRoutes, reverseGeocode, ApiError } from './api'
import type { DepartureOption, HeatLayer, HeatmapData, PlanRequest, PlanResponse, Place } from './types'
import { MapView, type MapHandle } from './components/MapView'
import { TripForm, type FormState } from './components/TripForm'
import { EmptyState, Recommendation, RestList, ResultsSkeleton, RouteCard } from './components/Results'
import { RiskChart } from './components/RiskChart'
import { CheckpointTable } from './components/CheckpointTable'
import { DepartureAdvisor } from './components/DepartureAdvisor'
import { HeatDock, type HeatStatus } from './components/HeatDock'
import { Toasts, type Toast } from './components/Toasts'
import { ChevronIcon, TruckIcon } from './components/Icons'
import { prefersReducedMotion } from './lib/motion'
import { cumulativeMiles, pointAtMile } from './lib/geo'
import { hourFromStart, localInputToUtcIso, nextWholeHour, toLocalInputValue, utcIsoToLocalInput } from './lib/time'

type Sheet = 'peek' | 'half' | 'full'

export default function App() {
  const [form, setForm] = useState<FormState>(() => ({
    origin: null,
    destination: null,
    departure: toLocalInputValue(nextWholeHour()),
    load: '38000',
    interval: 25,
    hos: false,
  }))
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [plan, setPlan] = useState<PlanResponse | null>(null)
  const [planBusy, setPlanBusy] = useState(false)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [hoverId, setHoverId] = useState<string | null>(null)
  const [heat, setHeat] = useState<{ status: HeatStatus; data: HeatmapData | null }>({ status: 'idle', data: null })
  const [layer, setLayer] = useState<HeatLayer>('risk')
  const [opacity, setOpacity] = useState(0.8)
  const [toasts, setToasts] = useState<Toast[]>([])
  const [sheet, setSheet] = useState<Sheet>('half')
  const planCancel = useRef(new Canceller())
  const heatCancel = useRef(new Canceller())
  const mapRef = useRef<MapHandle>(null)
  const toastId = useRef(0)
  const panelScroll = useRef<HTMLDivElement>(null)

  const toast = useCallback((message: string) => {
    const id = ++toastId.current
    setToasts((t) => [...t.slice(-2), { id, message }])
    window.setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 8000)
  }, [])

  const patchForm = useCallback((p: Partial<FormState>) => {
    setForm((f) => ({ ...f, ...p }))
    setErrors((e) => {
      const next = { ...e }
      for (const k of Object.keys(p)) {
        delete next[k]
        if (k === 'load') delete next.load_lb
      }
      return next
    })
  }, [])

  const loadHeat = useCallback(async (p: PlanResponse) => {
    setHeat({ status: 'loading', data: null })
    try {
      const data = await fetchHeatmap(p.routes.map((r) => r.geometry), p.request.load_lb, heatCancel.current.next())
      setHeat({ status: 'ready', data })
    } catch (e) {
      if (isAbort(e)) return
      setHeat({ status: 'error', data: null })
      toast(e instanceof ApiError ? `Weather map: ${e.message}` : 'Weather map failed to load.')
    }
  }, [toast])

  const submit = useCallback(async (departureIso?: string) => {
    const errs: Record<string, string> = {}
    if (!form.origin) errs.origin = 'Choose an origin from the suggestions.'
    if (!form.destination) errs.destination = 'Choose a destination from the suggestions.'
    const load = Number(form.load)
    if (form.load.trim() === '' || !Number.isFinite(load) || load < 0) errs.load_lb = 'Enter a load weight in pounds.'
    else if (load > 80000) errs.load_lb = 'Loads above 80,000 lb exceed the US federal gross limit.'
    let departure = departureIso
    if (!departure) {
      try {
        departure = localInputToUtcIso(form.departure)
      } catch {
        errs.departure = 'Enter a valid departure time.'
      }
    }
    setErrors(errs)
    if (Object.keys(errs).length || !form.origin || !form.destination || !departure) return

    const req: PlanRequest = { origin: form.origin, destination: form.destination, departure, load_lb: load, interval_miles: form.interval, hos: form.hos }
    heatCancel.current.cancel()
    setPlanBusy(true)
    setHeat({ status: 'idle', data: null })
    setSheet((s) => (s === 'peek' ? 'half' : s))
    try {
      const res = await planRoutes(req, planCancel.current.next())
      setPlan(res)
      setSelectedId(res.recommended_route_id)
      setPlanBusy(false)
      // Bring the results into view (the form sits above them, especially in the mobile sheet).
      window.setTimeout(() => {
        const sc = panelScroll.current
        const r = sc?.querySelector('.results') as HTMLElement | null
        if (sc && r) sc.scrollTo({ top: Math.max(0, sc.scrollTop + r.getBoundingClientRect().top - sc.getBoundingClientRect().top - 8), behavior: prefersReducedMotion() ? 'auto' : 'smooth' })
      }, 50)
      void loadHeat(res)
    } catch (e) {
      if (isAbort(e)) return
      setPlanBusy(false)
      const msg = e instanceof ApiError ? e.message : 'Something went wrong while planning.'
      if (e instanceof ApiError && e.field) setErrors({ [e.field]: msg })
      toast(msg)
    }
  }, [form, loadHeat, toast])

  const useDeparture = (o: DepartureOption) => {
    setForm((f) => ({ ...f, departure: utcIsoToLocalInput(o.departure) }))
    void submit(o.departure)
  }

  // Map picks (reverse geocoded).
  const reverseCancel = useRef({ origin: new Canceller(), destination: new Canceller() })
  const onPick = useCallback((kind: 'origin' | 'destination', lat: number, lon: number) => {
    const fallback = `${lat.toFixed(4)}, ${lon.toFixed(4)}`
    setForm((f) => ({ ...f, [kind]: { lat, lon, label: fallback } }))
    reverseGeocode(lat, lon, reverseCancel.current[kind].next())
      .then((label) => setForm((f) => (f[kind]?.lat === lat && f[kind]?.lon === lon ? { ...f, [kind]: { lat, lon, label } } : f)))
      .catch((e) => { if (!isAbort(e)) toast('Could not look up that address; using coordinates.') })
  }, [toast])

  const selected = useMemo(() => plan?.routes.find((r) => r.id === selectedId) ?? null, [plan, selectedId])
  const cum = useMemo(() => (selected ? cumulativeMiles(selected.geometry, selected.distance_mi) : []), [selected])
  const scrub = useCallback((mile: number | null) => {
    if (!selected || mile === null) return mapRef.current?.setScrub(null)
    mapRef.current?.setScrub(pointAtMile(selected.geometry, cum, mile))
  }, [selected, cum])

  useEffect(() => { mapRef.current?.setScrub(null) }, [selectedId])

  const markers = useMemo(() => {
    if (!heat.data || !plan || !selected) return null
    return { dep: hourFromStart(heat.data.start_time, plan.request.departure), arr: hourFromStart(heat.data.start_time, selected.arrival) }
  }, [heat.data, plan, selected])

  const onHour = useCallback((h: number) => mapRef.current?.setHour(h), [])
  const onFocusPoint = useCallback((cp: { lat: number; lon: number } | null) => mapRef.current?.setScrub(cp ? [cp.lon, cp.lat] : null), [])

  const cycleSheet = () => setSheet((s) => (s === 'peek' ? 'half' : s === 'half' ? 'full' : 'peek'))
  const places: { o: Place | null; d: Place | null } = { o: form.origin, d: form.destination }

  return (
    <div className="app">
      <aside className={`panel sheet-${sheet}`} aria-label="Trip planner">
        <button type="button" className="sheet-handle" onClick={cycleSheet} aria-expanded={sheet !== 'peek'} aria-label="Resize planner panel">
          <span />
        </button>
        <header className="brand">
          <span className="logo"><TruckIcon width={18} height={18} /></span>
          <div>
            <h1>HaulSafe</h1>
            <p>Weather-aware truck routing</p>
          </div>
          <button type="button" className="icon-btn sheet-toggle" onClick={cycleSheet} aria-label="Expand or collapse panel"><ChevronIcon className={sheet === 'full' ? 'flip' : ''} /></button>
        </header>
        <div className="panel-scroll" ref={panelScroll}>
          <TripForm form={form} errors={errors} busy={planBusy} onChange={patchForm} onSubmit={() => void submit()} />
          <div className="results" aria-live="polite" aria-busy={planBusy}>
            {planBusy && <ResultsSkeleton />}
            {!planBusy && !plan && <EmptyState />}
            {!planBusy && plan && (
              <>
                <Recommendation plan={plan} />
                <div className="cards" role="group" aria-label="Route options">
                  {plan.routes.map((r) => (
                    <RouteCard
                      key={r.id}
                      route={r}
                      selected={r.id === selectedId}
                      hovered={r.id === hoverId}
                      recommended={r.id === plan.recommended_route_id}
                      hos={plan.request.hos}
                      onSelect={() => setSelectedId(r.id)}
                      onHover={(on) => setHoverId(on ? r.id : null)}
                    />
                  ))}
                </div>
                {selected && (
                  <section className="detail" aria-label={`Route ${selected.id} detail`}>
                    <RiskChart key={selected.id} route={selected} onScrub={scrub} />
                    {plan.request.hos && <RestList stops={selected.rest_stops} onFocus={onFocusPoint} />}
                    <CheckpointTable key={`t${selected.id}`} checkpoints={selected.checkpoints} onFocusPoint={onFocusPoint} />
                  </section>
                )}
                <DepartureAdvisor
                  options={plan.departure_advisor.options}
                  bestOffset={plan.departure_advisor.best_departure_offset_h}
                  currentOffset={0}
                  busy={planBusy}
                  onUse={useDeparture}
                />
              </>
            )}
          </div>
        </div>
      </aside>

      <main className="stage">
        <MapView
          ref={mapRef}
          plan={plan}
          loading={planBusy}
          selectedId={selectedId}
          hoverId={hoverId}
          origin={places.o}
          destination={places.d}
          heatData={heat.data}
          heatLayer={layer}
          heatOpacity={opacity}
          onSelect={setSelectedId}
          onHover={setHoverId}
          onPick={onPick}
        />
        <HeatDock
          status={heat.status}
          data={heat.data}
          layer={layer}
          opacity={opacity}
          markers={markers}
          initialHour={markers?.dep ?? 0}
          onLayer={setLayer}
          onOpacity={setOpacity}
          onHour={onHour}
          onRetry={() => plan && void loadHeat(plan)}
        />
        <Toasts toasts={toasts} onDismiss={(id) => setToasts((t) => t.filter((x) => x.id !== id))} />
      </main>
    </div>
  )
}
