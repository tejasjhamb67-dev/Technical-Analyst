import type { SeriesMarker, Time } from 'lightweight-charts'
import { futureTimes, volumeProfile } from '../lib/chartmath'
import type { OverlayKey } from '../store'
import type { Analysis, Candle } from '../types'
import type { Shape } from './OverlayPrimitive'

export interface Palette { up: string; down: string; text: string; grid: string; bg: string; support: string; resistance: string; info: string; plan: string; stop: string; target: string; neutral: string }
export const LIGHT: Palette = { up: '#16a34a', down: '#dc2626', text: '#0b1f4d', grid: '#e5e7eb', bg: '#ffffff', support: '#16a34a', resistance: '#dc2626', info: '#1d4ed8', plan: '#1d4ed8', stop: '#b91c1c', target: '#15803d', neutral: '#6b7280' }
export const DARK: Palette = { ...LIGHT, text: '#e5e7eb', grid: '#1f2937', bg: '#0a0a0a', info: '#60a5fa', plan: '#60a5fa', neutral: '#9ca3af' }

const alpha = (hex: string, a: number) => {
  const n = parseInt(hex.slice(1), 16)
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`
}

export function roleColor(role: string, p: Palette): string {
  return ({ support: p.support, bull: p.up, resistance: p.resistance, bear: p.down, stop: p.stop, target: p.target, entry: p.plan, info: p.info } as Record<string, string>)[role] ?? p.neutral
}

const dashOf = (s: string) => (s === 'dashed' ? [6, 4] : s === 'dotted' ? [2, 3] : [])

const GROUP_TOGGLE: Record<string, OverlayKey> = { levels: 'zones', trendlines: 'trendlines', fibonacci: 'fib', patterns: 'patterns', divergence: 'divergence', structure: 'structure' }

export interface BuiltShapes { shapes: Shape[]; markers: SeriesMarker<Time>[]; explain: Record<string, { title: string; text: string }> }

export function buildShapes(a: Analysis | null, on: Record<OverlayKey, boolean>, candles: Candle[], p: Palette, backtest?: any): BuiltShapes {
  const shapes: Shape[] = []
  const markers: SeriesMarker<Time>[] = []
  const explain: BuiltShapes['explain'] = {}
  if (on.vprofile && candles.length) {
    shapes.push({ type: 'vprofile', id: 'vprofile', bins: volumeProfile(candles.slice(-250), 40), color: alpha(p.info, 0.18) })
  }
  if (!a) return { shapes, markers, explain }
  for (const o of a.overlays) {
    const tog = GROUP_TOGGLE[o.group]
    if (o.group === 'candles') {
      if (!on.candles) continue
      const up = o.role === 'bull'
      // arrow only (names would crowd the chart); the Patterns & Signals tab lists each signal
      markers.push({ time: o.points[0].time as Time, position: up ? 'belowBar' : 'aboveBar', color: up ? p.up : p.down, shape: up ? 'arrowUp' : 'arrowDown', text: '' })
      continue
    }
    if (!tog || !on[tog]) continue
    const c = roleColor(o.role, p)
    explain[o.id] = { title: o.label || o.group, text: o.explain }
    if (o.kind === 'zone' && o.price !== undefined && o.price2 !== undefined) {
      shapes.push({ type: 'zone', id: o.id, t0: o.time_from ?? candles[0]?.time ?? 0, p0: o.price, p1: o.price2, fill: alpha(c, 0.13), stroke: alpha(c, 0.7), label: o.label })
    } else if (o.kind === 'hline' && o.price !== undefined) {
      shapes.push({ type: 'hline', id: o.id, t0: o.time_from, price: o.price, color: c, dash: dashOf(o.style), label: o.label })
    } else if (o.kind === 'line' && o.points.length >= 2) {
      shapes.push({ type: 'segment', id: o.id, a: [o.points[0].time, o.points[0].value], b: [o.points[1].time, o.points[1].value], color: c, dash: dashOf(o.style), label: o.group === 'patterns' ? undefined : undefined })
    } else if (o.kind === 'polyline') {
      const labels = o.group === 'patterns' ? o.points.map((_, i) => (i === 0 ? o.label : '')) : undefined
      shapes.push({ type: 'polyline', id: o.id, pts: o.points.map((q) => [q.time, q.value]), color: c, dash: dashOf(o.style), labels, width: o.group === 'patterns' ? 2 : 1 })
    } else if (o.kind === 'label' && o.points.length) {
      shapes.push({ type: 'text', id: o.id, t: o.points[0].time, p: o.points[0].value, text: o.label, color: c })
    }
  }
  const plan = a.plan
  if (on.plan && plan && plan.entries?.length) {
    const t0 = candles.length ? candles[Math.max(0, candles.length - 30)].time : undefined
    for (const e of plan.entries) {
      const id = `plan-${e.name}`
      shapes.push({ type: 'zone', id, t0: t0 ?? 0, p0: e.zone_low, p1: e.zone_high, fill: alpha(p.plan, 0.15), stroke: p.plan, label: `${e.name} ${Math.round(e.weight * 100)}% (${e.quantity})` })
      explain[id] = { title: `Entry ${e.name}`, text: `${e.condition}. Order: ${e.order_type}.` }
    }
    if (plan.stop) {
      shapes.push({ type: 'hline', id: 'plan-stop', t0, price: plan.stop, color: p.stop, dash: [6, 4], width: 1.5, label: `Stop ${plan.stop.toFixed(2)}` })
      explain['plan-stop'] = { title: 'Stop', text: String(plan.stop_detail?.rule ?? '') }
    }
    for (const x of plan.exits) {
      if (!x.price) continue
      const id = `plan-${x.name}`
      shapes.push({ type: 'hline', id, t0, price: x.price, color: p.target, dash: [6, 4], label: `${x.name} ${x.price.toFixed(2)}` })
      explain[id] = { title: x.name, text: x.rule }
    }
  }
  if (on.cone && plan?.cone?.length && candles.length) {
    const last = candles[candles.length - 1]
    const ft = futureTimes(last.time, '1d', 60)
    shapes.push({ type: 'cone', id: 'cone', t0: last.time, p0: a.price, fill1: alpha(p.info, 0.14), fill2: alpha(p.info, 0.07),
      pts: plan.cone.map((c) => ({ t: ft[Math.min(ft.length - 1, c.sessions - 1)], lo1: c.low_1s, hi1: c.high_1s, lo2: c.low_2s, hi2: c.high_2s })) })
    explain.cone = { title: 'Expected range cone', text: plan.cone.map((c) => `${c.sessions} sessions: ±${c.sigma_pct.toFixed(1)}% (1σ)`).join('; ') }
  }
  if (on.trades && backtest?.backtest?.trades) {
    for (const t of backtest.backtest.trades as any[]) {
      const et = Math.floor(new Date(t.entry_time).getTime() / 1000), xt = Math.floor(new Date(t.exit_time).getTime() / 1000)
      markers.push({ time: et as Time, position: 'belowBar', color: p.plan, shape: 'arrowUp', text: 'BT buy' })
      markers.push({ time: xt as Time, position: 'aboveBar', color: t.pnl >= 0 ? p.up : p.down, shape: 'arrowDown', text: `${t.r_multiple.toFixed(1)}R` })
    }
  }
  markers.sort((x, y) => (x.time as number) - (y.time as number))
  return { shapes, markers, explain }
}
