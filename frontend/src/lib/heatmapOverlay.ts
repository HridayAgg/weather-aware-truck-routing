import type { CanvasSource, Map as MapLibreMap } from 'maplibre-gl'
import type { HeatLayer, HeatmapData } from '../types'
import { FrameCache, gridCorners, splitHour } from './heatmap'

type Corners = [[number, number], [number, number], [number, number], [number, number]]

interface Slot {
  id: string
  canvas: HTMLCanvasElement
  ctx: CanvasRenderingContext2D
  frame: number // frame index currently painted, -1 if none
  opacity: number
}

const PLACEHOLDER: Corners = [[-1, 1], [1, 1], [1, -1], [-1, -1]]

/**
 * Owns the two canvas sources / raster layers that show the weather field.
 * Frames are rendered once (FrameCache); playback only repaints the hidden slot at an hour
 * boundary and changes raster-opacity, so the slider never fetches or re-renders anything.
 * Layers and sources are created once and reused for every result.
 */
export class HeatmapOverlay {
  private readonly map: MapLibreMap
  private slots: [Slot, Slot]
  private cache: FrameCache | null = null
  private layer: HeatLayer = 'risk'
  private hour = 0
  private master = 0.8
  private anchor: string | undefined
  private upperId = 'heat-b'

  constructor(map: MapLibreMap, beforeId?: string) {
    this.map = map
    this.anchor = beforeId
    const mk = (id: string): Slot => {
      const canvas = document.createElement('canvas')
      canvas.width = canvas.height = 2
      const ctx = canvas.getContext('2d')!
      map.addSource(id, { type: 'canvas', canvas, coordinates: PLACEHOLDER, animate: false })
      map.addLayer(
        {
          id,
          type: 'raster',
          source: id,
          paint: { 'raster-opacity': 0, 'raster-fade-duration': 0, 'raster-resampling': 'linear' },
        },
        beforeId,
      )
      return { id, canvas, ctx, frame: -1, opacity: 0 }
    }
    this.slots = [mk('heat-a'), mk('heat-b')]
  }

  /** Install new data (or clear). Re-uses sources and layers. */
  setData(data: HeatmapData | null): void {
    this.cache?.dispose()
    this.cache = null
    for (const s of this.slots) {
      s.frame = -1
      this.setOpacity(s, 0)
    }
    if (!data) return
    this.cache = new FrameCache(data)
    const corners = gridCorners(data.grid)
    for (const s of this.slots) {
      s.canvas.width = this.cache.width
      s.canvas.height = this.cache.height
      ;(this.map.getSource(s.id) as CanvasSource).setCoordinates(corners)
    }
    this.hour = Math.min(this.hour, this.cache.maxHour)
    this.cache.prebuild(this.layer)
    this.render()
  }

  setLayer(layer: HeatLayer): void {
    if (layer === this.layer) return
    this.layer = layer
    for (const s of this.slots) s.frame = -1
    // Pre-render this layer's frames lazily, the first time it is chosen.
    this.cache?.prebuild(layer)
    this.render()
  }

  setMasterOpacity(o: number): void {
    this.master = o
    this.render(true)
  }

  setHour(hour: number): void {
    this.hour = hour
    this.render()
  }

  get hourValue(): number {
    return this.hour
  }

  private paintSlot(s: Slot, frame: number): void {
    if (!this.cache) return
    if (s.frame === frame) return
    s.ctx.clearRect(0, 0, s.canvas.width, s.canvas.height)
    s.ctx.drawImage(this.cache.frame(this.layer, frame), 0, 0)
    s.frame = frame
    // Force the canvas texture to re-upload now (play()+pause() uploads once, then stops animating).
    const src = this.map.getSource(s.id) as CanvasSource
    src.play()
    src.pause()
  }

  private setOpacity(s: Slot, o: number): void {
    if (s.opacity === o) return
    s.opacity = o
    this.map.setPaintProperty(s.id, 'raster-opacity', o)
  }

  private render(force = false): void {
    if (!this.cache) return
    const { lo, hi, t } = splitHour(this.hour, this.cache.maxHour)
    const [a, b] = this.slots
    // Pick the slot already showing `lo` (or the one not holding `hi`) as the bottom.
    const bottom = a.frame === lo ? a : b.frame === lo ? b : a.frame === hi ? b : a
    const top = bottom === a ? b : a
    if (hi === lo) {
      this.paintSlot(bottom, lo)
      this.setOpacity(bottom, this.master)
      this.setOpacity(top, 0)
      if (force) this.map.triggerRepaint()
      return
    }
    // The top slot must sit above the bottom slot in the layer stack.
    if (top.frame !== hi) this.paintSlot(top, hi)
    if (bottom.frame !== lo) this.paintSlot(bottom, lo)
    if (this.upperId !== top.id) {
      this.map.moveLayer(bottom.id, top.id) // bottom goes just below top
      this.upperId = top.id
    }
    this.setOpacity(bottom, this.master)
    this.setOpacity(top, this.master * t)
  }

  /** Overlay raster ids, e.g. to pin routes above them. */
  get layerIds(): string[] {
    return this.slots.map((s) => s.id)
  }

  get anchorId(): string | undefined {
    return this.anchor
  }

  destroy(): void {
    this.cache?.dispose()
    for (const s of this.slots) {
      if (this.map.getLayer(s.id)) this.map.removeLayer(s.id)
      if (this.map.getSource(s.id)) this.map.removeSource(s.id)
    }
  }
}
