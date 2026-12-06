import { forwardRef, useEffect, useImperativeHandle, useMemo, useRef, useState } from 'react'
import maplibregl from 'maplibre-gl'
import type { GeoJSONSource, LngLatBoundsLike, Map as MapLibreMap, Popup } from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import type * as GeoJSON from 'geojson'
import type { Checkpoint, HeatLayer, HeatmapData, Place, PlanResponse, RestStop, Route } from '../types'
import { HeatmapOverlay } from '../lib/heatmapOverlay'
import { boundsOf, cumulativeMiles, ownedRanges, sliceByMile } from '../lib/geo'
import { LEVEL_COLOR, LEVEL_LABEL } from '../lib/levels'
import { formatEtaTz, formatRange, formatRestLength } from '../lib/time'
import { isMobileLayout, prefersReducedMotion } from '../lib/motion'

const STYLE_URL = 'https://tiles.openfreemap.org/styles/positron'
const EMPTY: GeoJSON.FeatureCollection = { type: 'FeatureCollection', features: [] }
const MUTED = '#9AA3AF'
const ACCENT = '#2563EB'

export interface MapHandle {
  setHour: (hour: number) => void
  setScrub: (lonLat: [number, number] | null) => void
}

interface Props {
  plan: PlanResponse | null
  selectedId: string | null
  hoverId: string | null
  origin: Place | null
  destination: Place | null
  heatData: HeatmapData | null
  heatLayer: HeatLayer
  heatOpacity: number
  loading: boolean
  onSelect: (id: string) => void
  onHover: (id: string | null) => void
  onPick: (kind: 'origin' | 'destination', lat: number, lon: number) => void
}

const levelMatch = (): maplibregl.ExpressionSpecification => [
  'match',
  ['get', 'level'],
  'LOW', LEVEL_COLOR.LOW,
  'MODERATE', LEVEL_COLOR.MODERATE,
  'HIGH', LEVEL_COLOR.HIGH,
  'SEVERE', LEVEL_COLOR.SEVERE,
  'NO_TRAVEL', LEVEL_COLOR.NO_TRAVEL,
  '#888888',
]

function originEl(): HTMLElement {
  const el = document.createElement('div')
  el.className = 'pin pin-origin'
  el.setAttribute('role', 'img')
  el.setAttribute('aria-label', 'Origin')
  el.innerHTML = '<svg width="24" height="24" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="10" fill="#111827" stroke="#fff" stroke-width="2.5"/><circle cx="12" cy="12" r="3.6" fill="#fff"/></svg>'
  return el
}

function destEl(): HTMLElement {
  const el = document.createElement('div')
  el.className = 'pin pin-dest'
  el.setAttribute('role', 'img')
  el.setAttribute('aria-label', 'Destination')
  el.innerHTML = '<svg width="30" height="40" viewBox="0 0 30 40" aria-hidden="true"><path d="M7 37V4" stroke="#111827" stroke-width="3" stroke-linecap="round"/><path d="M8.5 5h17l-4.2 6.2 4.2 6.3h-17z" fill="#2563EB" stroke="#fff" stroke-width="2" stroke-linejoin="round"/><circle cx="7" cy="37" r="3" fill="#111827" stroke="#fff" stroke-width="1.5"/></svg>'
  return el
}

function placePopup(kind: 'Origin' | 'Destination', label: string): HTMLElement {
  const root = document.createElement('div')
  root.className = 'cp-popup'
  const k = document.createElement('strong')
  k.textContent = kind
  const l = document.createElement('div')
  l.textContent = label
  root.append(k, l)
  return root
}

/** 40px round glyph icons for rest stops: "P" for a 30 min break, a bed for the 10 h reset. */
function restIcon(kind: RestStop['kind']): ImageData {
  const c = document.createElement('canvas')
  c.width = c.height = 44
  const g = c.getContext('2d')!
  g.beginPath(); g.arc(22, 22, 19, 0, Math.PI * 2)
  g.fillStyle = '#334155'; g.fill()
  g.lineWidth = 3; g.strokeStyle = '#fff'; g.stroke()
  g.fillStyle = '#fff'; g.strokeStyle = '#fff'
  if (kind === 'break') {
    g.font = '700 22px Inter, Arial, sans-serif'; g.textAlign = 'center'; g.textBaseline = 'middle'
    g.fillText('P', 22, 23.5)
  } else {
    g.fillRect(11, 17, 3, 12) // headboard
    g.fillRect(11, 24, 22, 4) // mattress
    g.fillRect(31, 20, 2.6, 8) // footboard
    g.beginPath(); g.roundRect(15, 19, 7, 4, 1.5); g.fill() // pillow
  }
  return g.getImageData(0, 0, 44, 44)
}

function restPopup(r: RestStop, routeId: string): HTMLElement {
  const root = document.createElement('div')
  root.className = 'cp-popup'
  const h = document.createElement('strong')
  h.textContent = r.kind === 'break' ? `30 min break (route ${routeId})` : `10 h off-duty reset (route ${routeId})`
  const d = document.createElement('div')
  d.className = 'cp-popup-grid'
  d.textContent = `Mile ${r.mile.toFixed(0)} · ${formatRange(r.start, r.end)} · ${formatRestLength(r.duration_s)}`
  root.append(h, d)
  return root
}

function checkpointPopup(cp: Checkpoint, routeId: string): HTMLElement {
  const root = document.createElement('div')
  root.className = 'cp-popup'
  const head = document.createElement('div')
  head.className = 'cp-popup-head'
  const pill = document.createElement('span')
  pill.className = 'pill'
  pill.style.setProperty('--c', LEVEL_COLOR[cp.level])
  pill.textContent = LEVEL_LABEL[cp.level]
  const t = document.createElement('strong')
  t.textContent = `Route ${routeId} · mile ${cp.mile.toFixed(0)}`
  const eta = document.createElement('span')
  eta.className = 'muted'
  eta.textContent = `ETA ${formatEtaTz(cp.eta)}`
  head.append(t, pill, eta)
  const w = cp.weather
  const grid = document.createElement('div')
  grid.className = 'cp-popup-grid'
  grid.textContent = `Wind ${w.wind_mph.toFixed(0)} mph (gust ${w.gust_mph.toFixed(0)}) · Rain ${w.rain_in_hr.toFixed(2)} in/hr · Snow ${w.snow_in_hr.toFixed(2)} in/hr · ${w.temp_f.toFixed(0)}°F`
  const ul = document.createElement('ul')
  for (const line of cp.explanation) {
    const li = document.createElement('li')
    li.textContent = line
    ul.append(li)
  }
  root.append(head, grid, ul)
  return root
}

export const MapView = forwardRef<MapHandle, Props>(function MapView(props, ref) {
  const { plan, selectedId, hoverId, origin, destination, heatData, heatLayer, heatOpacity, loading } = props
  const host = useRef<HTMLDivElement>(null)
  const mapRef = useRef<MapLibreMap | null>(null)
  const heatRef = useRef<HeatmapOverlay | null>(null)
  const popupRef = useRef<Popup | null>(null)
  const pinsRef = useRef<{ a?: maplibregl.Marker; b?: maplibregl.Marker }>({})
  const cb = useRef(props)
  cb.current = props
  const lastHover = useRef<string | null>(null)
  const [ready, setReady] = useState(false)
  const fitted = useRef<string | null>(null)

  useImperativeHandle(ref, () => ({
    setHour: (h) => heatRef.current?.setHour(h),
    setScrub: (p) => {
      const src = mapRef.current?.getSource('scrub') as GeoJSONSource | undefined
      src?.setData(p ? { type: 'Feature', properties: {}, geometry: { type: 'Point', coordinates: p } } : EMPTY)
    },
  }), [])

  // Create the map once.
  useEffect(() => {
    if (!host.current) return
    const map = new maplibregl.Map({
      container: host.current,
      style: STYLE_URL,
      center: [-96, 38.5],
      zoom: 3.4,
      attributionControl: { compact: true },
      dragRotate: false,
      pitchWithRotate: false,
      maxZoom: 14,
    })
    map.touchZoomRotate.disableRotation()
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'top-right')
    mapRef.current = map
    if (import.meta.env.DEV) (window as unknown as { __map?: MapLibreMap }).__map = map

    map.on('load', () => {
      const firstSymbol = map.getStyle().layers.find((l) => l.type === 'symbol')?.id
      // Weather field first (under basemap labels), then routes above it.
      heatRef.current = new HeatmapOverlay(map, firstSymbol)

      map.addSource('routes', { type: 'geojson', data: EMPTY, promoteId: 'id' })
      map.addSource('levels', { type: 'geojson', data: EMPTY })
      map.addSource('checkpoints', { type: 'geojson', data: EMPTY })
      map.addSource('rests', { type: 'geojson', data: EMPTY })
      map.addSource('scrub', { type: 'geojson', data: EMPTY })

      const sel: maplibregl.ExpressionSpecification = ['boolean', ['feature-state', 'selected'], false]
      const hov: maplibregl.ExpressionSpecification = ['boolean', ['feature-state', 'hover'], false]
      const cap = { 'line-cap': 'round', 'line-join': 'round' } as const

      map.addLayer({ id: 'route-muted', type: 'line', source: 'routes', layout: cap, paint: {
        'line-color': ['case', hov, ACCENT, MUTED], 'line-width': ['case', hov, 6, 4], 'line-opacity': ['case', sel, 0, 0.9] } })
      map.addLayer({ id: 'route-outline', type: 'line', source: 'routes', layout: cap, paint: {
        'line-color': '#1f2937', 'line-width': 12, 'line-opacity': ['case', sel, 0.28, 0], 'line-blur': 1 } })
      map.addLayer({ id: 'route-casing', type: 'line', source: 'routes', layout: cap, paint: {
        'line-color': '#ffffff', 'line-width': 10, 'line-opacity': ['case', sel, 1, 0] } })
      map.addLayer({ id: 'route-levels', type: 'line', source: 'levels', layout: cap, paint: {
        'line-color': levelMatch(), 'line-width': ['interpolate', ['linear'], ['zoom'], 3, 5, 9, 7] } })
      map.addLayer({ id: 'route-hit', type: 'line', source: 'routes', layout: cap, paint: { 'line-color': '#000', 'line-width': 18, 'line-opacity': 0 } })
      map.addImage('rest-break', restIcon('break'), { pixelRatio: 2 })
      map.addImage('rest-reset', restIcon('reset'), { pixelRatio: 2 })
      map.addLayer({ id: 'rests', type: 'symbol', source: 'rests', layout: {
        'icon-image': ['match', ['get', 'kind'], 'reset', 'rest-reset', 'rest-break'], 'icon-allow-overlap': true, 'icon-size': ['interpolate', ['linear'], ['zoom'], 3, 0.7, 9, 1] } })
      map.addLayer({ id: 'checkpoints', type: 'circle', source: 'checkpoints', paint: {
        'circle-radius': ['interpolate', ['linear'], ['zoom'], 3, 2.2, 6, 3.4, 9, 5.2, 12, 7],
        'circle-color': levelMatch(), 'circle-stroke-color': '#ffffff', 'circle-stroke-width': ['interpolate', ['linear'], ['zoom'], 3, 0.8, 9, 1.6] } })
      map.addLayer({ id: 'scrub', type: 'circle', source: 'scrub', paint: {
        'circle-radius': 8, 'circle-color': '#111827', 'circle-stroke-color': '#ffffff', 'circle-stroke-width': 3 } })

      map.on('mousemove', 'route-hit', (e) => {
        const id = e.features?.[0]?.properties?.id as string | undefined
        map.getCanvas().style.cursor = 'pointer'
        if (id && id !== lastHover.current) cb.current.onHover(id)
      })
      map.on('mouseleave', 'route-hit', () => {
        map.getCanvas().style.cursor = ''
        cb.current.onHover(null)
      })
      for (const id of ['checkpoints', 'rests']) {
        map.on('mouseenter', id, () => { map.getCanvas().style.cursor = 'pointer' })
        map.on('mouseleave', id, () => { map.getCanvas().style.cursor = '' })
      }

      map.on('click', (e) => {
        popupRef.current?.remove()
        const rs = map.queryRenderedFeatures(e.point, { layers: ['rests'] })
        if (rs.length) {
          const p = rs[0].properties as { routeId: string; index: number }
          const stop = cb.current.plan?.routes.find((r) => r.id === p.routeId)?.rest_stops[p.index]
          if (stop) popupRef.current = new maplibregl.Popup({ offset: 14, maxWidth: '300px' }).setLngLat([stop.lon, stop.lat]).setDOMContent(restPopup(stop, p.routeId)).addTo(map)
          return
        }
        const cps = map.queryRenderedFeatures(e.point, { layers: ['checkpoints'] })
        if (cps.length) {
          const p = cps[0].properties as { routeId: string; index: number }
          const route = cb.current.plan?.routes.find((r) => r.id === p.routeId)
          const cp = route?.checkpoints[p.index]
          if (cp) popupRef.current = new maplibregl.Popup({ offset: 10, maxWidth: '300px' }).setLngLat([cp.lon, cp.lat]).setDOMContent(checkpointPopup(cp, route!.id)).addTo(map)
          return
        }
        const hit = map.queryRenderedFeatures(e.point, { layers: ['route-hit'] })
        if (hit.length) {
          cb.current.onSelect(hit[0].properties?.id as string)
          return
        }
        const box = document.createElement('div')
        box.className = 'pick-popup'
        for (const [kind, label] of [['origin', 'Set as origin'], ['destination', 'Set as destination']] as const) {
          const b = document.createElement('button')
          b.type = 'button'
          b.textContent = label
          b.addEventListener('click', () => {
            cb.current.onPick(kind, e.lngLat.lat, e.lngLat.lng)
            popupRef.current?.remove()
          })
          box.append(b)
        }
        popupRef.current = new maplibregl.Popup({ closeButton: false, offset: 6 }).setLngLat(e.lngLat).setDOMContent(box).addTo(map)
      })
      setReady(true)
    })

    return () => {
      heatRef.current?.destroy()
      heatRef.current = null
      map.remove()
      mapRef.current = null
    }
  }, [])

  // Pins for origin/destination.
  useEffect(() => {
    const map = mapRef.current
    if (!map) return
    const set = (key: 'a' | 'b', place: Place | null, el: () => HTMLElement, anchor: 'center' | 'bottom', kind: 'Origin' | 'Destination') => {
      const cur = pinsRef.current[key]
      if (!place) {
        cur?.remove()
        pinsRef.current[key] = undefined
        return
      }
      cur?.remove()
      pinsRef.current[key] = new maplibregl.Marker({ element: el(), anchor })
        .setLngLat([place.lon, place.lat])
        .setPopup(new maplibregl.Popup({ offset: 18, closeButton: false }).setDOMContent(placePopup(kind, place.label)))
        .addTo(map)
    }
    set('a', origin, originEl, 'center', 'Origin')
    set('b', destination, destEl, 'bottom', 'Destination')
  }, [origin, destination, ready])

  // Route geometry and checkpoints (updated with setData, layers are never recreated).
  useEffect(() => {
    const map = mapRef.current
    if (!map || !ready) return
    const src = map.getSource('routes') as GeoJSONSource
    popupRef.current?.remove()
    if (!plan) {
      src.setData(EMPTY)
      return
    }
    src.setData({
      type: 'FeatureCollection',
      features: plan.routes.map((r) => ({ type: 'Feature', properties: { id: r.id }, geometry: { type: 'LineString', coordinates: r.geometry } })),
    })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [plan, ready])

  // Selected-route detail layers.
  const selectedRoute: Route | undefined = useMemo(() => plan?.routes.find((r) => r.id === selectedId), [plan, selectedId])
  useEffect(() => {
    const map = mapRef.current
    if (!map || !ready) return
    const levels = map.getSource('levels') as GeoJSONSource
    const cps = map.getSource('checkpoints') as GeoJSONSource
    const rests = map.getSource('rests') as GeoJSONSource
    map.removeFeatureState({ source: 'routes' })
    if (!selectedRoute) {
      levels.setData(EMPTY)
      cps.setData(EMPTY)
      rests.setData(EMPTY)
      return
    }
    map.setFeatureState({ source: 'routes', id: selectedRoute.id }, { selected: true })
    if (hoverId) map.setFeatureState({ source: 'routes', id: hoverId }, { hover: true })
    const cum = cumulativeMiles(selectedRoute.geometry, selectedRoute.distance_mi)
    const ranges = ownedRanges(selectedRoute.checkpoints, selectedRoute.distance_mi)
    const features: GeoJSON.Feature[] = []
    selectedRoute.checkpoints.forEach((cp, i) => {
      const coords = sliceByMile(selectedRoute.geometry, cum, ranges[i][0], ranges[i][1])
      const prev = features[features.length - 1]
      if (prev && prev.properties?.level === cp.level) (prev.geometry as GeoJSON.LineString).coordinates.push(...coords.slice(1))
      else features.push({ type: 'Feature', properties: { level: cp.level }, geometry: { type: 'LineString', coordinates: coords } })
    })
    levels.setData({ type: 'FeatureCollection', features })
    cps.setData({
      type: 'FeatureCollection',
      features: selectedRoute.checkpoints.map((cp) => ({
        type: 'Feature', properties: { level: cp.level, index: cp.index, routeId: selectedRoute.id }, geometry: { type: 'Point', coordinates: [cp.lon, cp.lat] } })),
    })
    rests.setData({
      type: 'FeatureCollection',
      features: selectedRoute.rest_stops.map((s, index) => ({
        type: 'Feature', properties: { kind: s.kind, index, routeId: selectedRoute.id }, geometry: { type: 'Point', coordinates: [s.lon, s.lat] } })),
    })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedRoute, ready])

  // Hover sync (feature-state only; no data updates).
  useEffect(() => {
    const map = mapRef.current
    if (!map || !ready) return
    const prev = lastHover.current
    if (prev && prev !== hoverId) map.setFeatureState({ source: 'routes', id: prev }, { hover: false })
    if (hoverId) map.setFeatureState({ source: 'routes', id: hoverId }, { hover: true })
    lastHover.current = hoverId
  }, [hoverId, ready])

  // Fit bounds when a new result arrives.
  useEffect(() => {
    const map = mapRef.current
    if (!map || !ready || !plan || fitted.current === plan.generated_at) return
    fitted.current = plan.generated_at
    const b = boundsOf(plan.routes.map((r) => r.geometry))
    if (!b) return
    const mobile = isMobileLayout()
    const pad = mobile
      ? { top: 175, bottom: Math.round(window.innerHeight * 0.48) + 24, left: 28, right: 28 }
      : { top: 60, bottom: 150, left: 440, right: 70 }
    map.fitBounds(b as LngLatBoundsLike, { padding: pad, duration: prefersReducedMotion() ? 0 : 900, maxZoom: 9 })
  }, [plan, ready])

  // Dim the previous routes while a re-plan is loading (paint properties only).
  useEffect(() => {
    const map = mapRef.current
    if (!map || !ready) return
    const k = loading ? 0.35 : 1
    const sel: maplibregl.ExpressionSpecification = ['boolean', ['feature-state', 'selected'], false]
    map.setPaintProperty('route-muted', 'line-opacity', ['case', sel, 0, 0.9 * k])
    map.setPaintProperty('route-outline', 'line-opacity', ['case', sel, 0.28 * k, 0])
    map.setPaintProperty('route-casing', 'line-opacity', ['case', sel, k, 0])
    map.setPaintProperty('route-levels', 'line-opacity', k)
    map.setPaintProperty('checkpoints', 'circle-opacity', k)
    map.setPaintProperty('checkpoints', 'circle-stroke-opacity', k)
    map.setPaintProperty('rests', 'icon-opacity', k)
  }, [loading, ready])

  // Heatmap data, layer and opacity (frames pre-rendered inside the overlay).
  useEffect(() => {
    if (ready) heatRef.current?.setData(heatData)
  }, [heatData, ready])
  useEffect(() => {
    if (ready) heatRef.current?.setLayer(heatLayer)
  }, [heatLayer, ready])
  useEffect(() => {
    if (ready) heatRef.current?.setMasterOpacity(heatOpacity)
  }, [heatOpacity, ready])

  return (
    <>
      <div ref={host} className="map" role="region" aria-label="Route map" />
      {loading && <div className="map-loading" role="status"><span className="spinner inline" aria-hidden="true" />Updating routes…</div>}
      {(origin || destination || plan) && (
        <ul className="mapkey" aria-label="Map key">
          <li><i className="k-origin" />Origin</li>
          <li><svg width="12" height="14" viewBox="0 0 30 40" aria-hidden="true"><path d="M7 37V4" stroke="#111827" strokeWidth="4"/><path d="M8.5 5h17l-4.2 6.2 4.2 6.3h-17z" fill="#2563EB"/></svg>Destination</li>
          {plan && selectedRoute?.rest_stops.length ? <li><i className="k-rest">P</i>Rest stop</li> : null}
        </ul>
      )}
    </>
  )
})
