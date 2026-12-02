import type { IChartApi, ISeriesApi, ISeriesPrimitive, SeriesType, Time } from 'lightweight-charts'
import { timeToLogical } from '../lib/chartmath'

/** A generic shape drawn by the primitive. Coordinates are (unix time, price). */
export type Shape =
  | { type: 'zone'; id: string; t0: number; t1?: number; p0: number; p1: number; fill: string; stroke?: string; label?: string }
  | { type: 'hline'; id: string; t0?: number; price: number; color: string; dash?: number[]; label?: string; width?: number }
  | { type: 'segment'; id: string; a: [number, number]; b: [number, number]; color: string; dash?: number[]; width?: number; extend?: boolean; label?: string }
  | { type: 'polyline'; id: string; pts: [number, number][]; color: string; dash?: number[]; width?: number; labels?: string[] }
  | { type: 'box'; id: string; a: [number, number]; b: [number, number]; fill: string; stroke: string }
  | { type: 'cone'; id: string; t0: number; p0: number; pts: { t: number; lo1: number; hi1: number; lo2: number; hi2: number }[]; fill1: string; fill2: string }
  | { type: 'vprofile'; id: string; bins: { low: number; high: number; volume: number }[]; color: string }
  | { type: 'text'; id: string; t: number; p: number; text: string; color: string }

interface Scope { context: CanvasRenderingContext2D; horizontalPixelRatio: number; verticalPixelRatio: number; bitmapSize: { width: number; height: number } }

export class OverlayPrimitive implements ISeriesPrimitive<Time> {
  shapes: Shape[] = []
  selected: string | null = null
  private chart: IChartApi | null = null
  private series: ISeriesApi<SeriesType> | null = null
  private request: (() => void) | null = null
  constructor(private getTimes: () => number[], private zOrder: 'bottom' | 'normal' | 'top' = 'normal') {}

  attached(p: { chart: IChartApi; series: ISeriesApi<SeriesType>; requestUpdate: () => void }) {
    this.chart = p.chart
    this.series = p.series
    this.request = p.requestUpdate
  }
  detached() { this.chart = null; this.series = null; this.request = null }
  setShapes(s: Shape[]) { this.shapes = s; this.request?.() }
  update() { this.request?.() }

  x(t: number): number | null {
    if (!this.chart) return null
    const ts = this.chart.timeScale()
    const direct = ts.timeToCoordinate(t as Time)
    if (direct !== null) return direct
    const c = ts.logicalToCoordinate(timeToLogical(this.getTimes(), t) as never)
    return c === null ? null : c
  }
  y(p: number): number | null { return this.series ? this.series.priceToCoordinate(p) : null }
  /** Inverse mapping used by drawing tools. */
  timeAt(x: number): number | null {
    if (!this.chart) return null
    const times = this.getTimes()
    const lg = this.chart.timeScale().coordinateToLogical(x)
    if (lg === null || !times.length) return null
    const i = Math.floor(lg), f = lg - i
    if (i >= times.length - 1) {
      const step = times.length > 1 ? times[times.length - 1] - times[times.length - 2] : 86400
      return times[times.length - 1] + (lg - (times.length - 1)) * step
    }
    if (i < 0) return times[0]
    return times[i] + f * (times[i + 1] - times[i])
  }
  priceAt(y: number): number | null { return this.series ? this.series.coordinateToPrice(y) : null }

  paneViews() {
    return [{
      zOrder: () => this.zOrder,
      renderer: () => ({
        draw: (target: { useBitmapCoordinateSpace: (f: (s: Scope) => void) => void }) => target.useBitmapCoordinateSpace((s) => this.draw(s)),
      }),
    }]
  }

  private draw(s: Scope) {
    const ctx = s.context
    const hr = s.horizontalPixelRatio, vr = s.verticalPixelRatio
    const W = s.bitmapSize.width
    const X = (t: number) => { const v = this.x(t); return v === null ? null : v * hr }
    const Y = (p: number) => { const v = this.y(p); return v === null ? null : v * vr }
    ctx.save()
    ctx.font = `${11 * vr}px system-ui, sans-serif`
    for (const sh of this.shapes) {
      const sel = sh.id === this.selected
      ctx.setLineDash([])
      switch (sh.type) {
        case 'zone': {
          const x0 = X(sh.t0) ?? 0, x1 = sh.t1 !== undefined ? X(sh.t1) ?? W : W
          const y0 = Y(sh.p1), y1 = Y(sh.p0)
          if (y0 === null || y1 === null) break
          ctx.fillStyle = sh.fill
          ctx.fillRect(Math.max(0, x0), y0, x1 - Math.max(0, x0), Math.max(1, y1 - y0))
          if (sh.stroke) { ctx.strokeStyle = sh.stroke; ctx.lineWidth = sel ? 2 * hr : hr; ctx.strokeRect(Math.max(0, x0), y0, x1 - Math.max(0, x0), y1 - y0) }
          if (sh.label) { ctx.fillStyle = sh.stroke ?? '#333'; ctx.fillText(sh.label, Math.max(4 * hr, x0 + 4 * hr), y0 - 3 * vr) }
          break
        }
        case 'hline': {
          const y = Y(sh.price)
          if (y === null) break
          const x0 = sh.t0 !== undefined ? Math.max(0, X(sh.t0) ?? 0) : 0
          ctx.strokeStyle = sh.color; ctx.lineWidth = (sh.width ?? 1) * hr * (sel ? 2 : 1); ctx.setLineDash((sh.dash ?? []).map((d) => d * hr))
          ctx.beginPath(); ctx.moveTo(x0, y); ctx.lineTo(W, y); ctx.stroke()
          if (sh.label) { ctx.fillStyle = sh.color; ctx.fillText(sh.label, x0 + 4 * hr, y - 3 * vr) }
          break
        }
        case 'segment': {
          let xa = X(sh.a[0]), xb = X(sh.b[0])
          let ya = Y(sh.a[1]), yb = Y(sh.b[1])
          if (xa === null || xb === null || ya === null || yb === null) break
          if (sh.extend && xb !== xa) { const k = (yb - ya) / (xb - xa); yb = yb + k * (W - xb); xb = W }
          ctx.strokeStyle = sh.color; ctx.lineWidth = (sh.width ?? 1.5) * hr * (sel ? 2 : 1); ctx.setLineDash((sh.dash ?? []).map((d) => d * hr))
          ctx.beginPath(); ctx.moveTo(xa, ya); ctx.lineTo(xb, yb); ctx.stroke()
          if (sel) { ctx.fillStyle = sh.color; for (const [x, y] of [[xa, ya], [xb, yb]] as const) { ctx.beginPath(); ctx.arc(x, y, 4 * hr, 0, 7); ctx.fill() } }
          if (sh.label) { ctx.fillStyle = sh.color; ctx.fillText(sh.label, xa + 4 * hr, ya - 4 * vr) }
          xa = ya = null
          break
        }
        case 'polyline': {
          ctx.strokeStyle = sh.color; ctx.lineWidth = (sh.width ?? 1.5) * hr * (sel ? 2 : 1); ctx.setLineDash((sh.dash ?? []).map((d) => d * hr))
          ctx.beginPath()
          let started = false
          sh.pts.forEach(([t, p], i) => {
            const x = X(t), y = Y(p)
            if (x === null || y === null) return
            if (!started) { ctx.moveTo(x, y); started = true } else ctx.lineTo(x, y)
            if (sh.labels?.[i]) { ctx.save(); ctx.fillStyle = sh.color; ctx.fillText(sh.labels[i], x + 3 * hr, y - 4 * vr); ctx.restore() }
          })
          ctx.stroke()
          break
        }
        case 'box': {
          const xa = X(sh.a[0]), xb = X(sh.b[0]), ya = Y(sh.a[1]), yb = Y(sh.b[1])
          if (xa === null || xb === null || ya === null || yb === null) break
          ctx.fillStyle = sh.fill; ctx.strokeStyle = sh.stroke; ctx.lineWidth = hr * (sel ? 2 : 1)
          ctx.fillRect(Math.min(xa, xb), Math.min(ya, yb), Math.abs(xb - xa), Math.abs(yb - ya))
          ctx.strokeRect(Math.min(xa, xb), Math.min(ya, yb), Math.abs(xb - xa), Math.abs(yb - ya))
          break
        }
        case 'cone': {
          const x0 = X(sh.t0), y0 = Y(sh.p0)
          if (x0 === null || y0 === null) break
          for (const [k, fill] of [[2, sh.fill2], [1, sh.fill1]] as const) {
            ctx.fillStyle = fill
            ctx.beginPath(); ctx.moveTo(x0, y0)
            for (const q of sh.pts) { const x = X(q.t), y = Y(k === 1 ? q.hi1 : q.hi2); if (x !== null && y !== null) ctx.lineTo(x, y) }
            for (const q of [...sh.pts].reverse()) { const x = X(q.t), y = Y(k === 1 ? q.lo1 : q.lo2); if (x !== null && y !== null) ctx.lineTo(x, y) }
            ctx.closePath(); ctx.fill()
          }
          break
        }
        case 'vprofile': {
          const maxV = Math.max(...sh.bins.map((b) => b.volume), 1)
          const maxW = W * 0.18
          ctx.fillStyle = sh.color
          for (const b of sh.bins) {
            const y0 = Y(b.high), y1 = Y(b.low)
            if (y0 === null || y1 === null) continue
            const w = (b.volume / maxV) * maxW
            ctx.fillRect(W - w, y0 + vr, w, Math.max(1, y1 - y0 - 2 * vr))
          }
          break
        }
        case 'text': {
          const x = X(sh.t), y = Y(sh.p)
          if (x === null || y === null) break
          ctx.fillStyle = sh.color; ctx.fillText(sh.text, x, y)
          break
        }
      }
    }
    ctx.restore()
  }
}
