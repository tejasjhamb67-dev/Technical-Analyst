import type { Candle, Interval } from '../types'

/** Heikin-Ashi candles from regular OHLC. */
export function heikinAshi(c: Candle[]): Candle[] {
  const out: Candle[] = []
  for (let i = 0; i < c.length; i++) {
    const close = (c[i].open + c[i].high + c[i].low + c[i].close) / 4
    const open = i === 0 ? (c[i].open + c[i].close) / 2 : (out[i - 1].open + out[i - 1].close) / 2
    out.push({ time: c[i].time, open, close, high: Math.max(c[i].high, open, close), low: Math.min(c[i].low, open, close), volume: c[i].volume })
  }
  return out
}

/** Volume-by-price histogram over the visible candles (typical price bucketed). */
export function volumeProfile(c: Candle[], bins = 40): { price: number; low: number; high: number; volume: number }[] {
  if (!c.length) return []
  let lo = Infinity, hi = -Infinity
  for (const k of c) { lo = Math.min(lo, k.low); hi = Math.max(hi, k.high) }
  if (hi <= lo) return [{ price: lo, low: lo, high: hi, volume: c.reduce((s, k) => s + k.volume, 0) }]
  const step = (hi - lo) / bins
  const vol = new Array(bins).fill(0)
  for (const k of c) {
    const tp = (k.high + k.low + k.close) / 3
    vol[Math.min(bins - 1, Math.floor((tp - lo) / step))] += k.volume
  }
  return vol.map((v, i) => ({ price: lo + (i + 0.5) * step, low: lo + i * step, high: lo + (i + 1) * step, volume: v }))
}

/** VWAP anchored at `anchor` (unix seconds); NaN before the anchor. */
export function anchoredVwap(c: Candle[], anchor: number): { time: number; value: number }[] {
  let pv = 0, v = 0
  const out: { time: number; value: number }[] = []
  for (const k of c) {
    if (k.time < anchor) continue
    pv += ((k.high + k.low + k.close) / 3) * k.volume
    v += k.volume
    if (v > 0) out.push({ time: k.time, value: pv / v })
  }
  return out
}

export const INTERVAL_SECONDS: Record<Interval, number> = { '1m': 60, '5m': 300, '15m': 900, '30m': 1800, '1h': 3600, '1d': 86400, '1wk': 604800, '1mo': 2592000 }

/** Future bar times after `last` (skipping weekends for daily bars), for projections such as the cone and Ichimoku. */
export function futureTimes(last: number, interval: Interval, n: number): number[] {
  const out: number[] = []
  let t = last
  const step = INTERVAL_SECONDS[interval]
  while (out.length < n) {
    t += step
    if (interval === '1d') {
      const d = new Date(t * 1000).getUTCDay()
      if (d === 0 || d === 6) continue
    }
    out.push(t)
  }
  return out
}

/** Map a unix time to a fractional bar index (logical) using sorted bar times; extrapolates beyond the ends. */
export function timeToLogical(times: number[], t: number): number {
  const n = times.length
  if (!n) return 0
  if (t <= times[0]) return 0
  if (t >= times[n - 1]) {
    const step = n > 1 ? times[n - 1] - times[n - 2] : 86400
    return n - 1 + (t - times[n - 1]) / step
  }
  let lo = 0, hi = n - 1
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1
    if (times[mid] <= t) lo = mid; else hi = mid
  }
  return lo + (t - times[lo]) / (times[hi] - times[lo])
}

/** Distance from point (px,py) to segment (x1,y1)-(x2,y2). */
export function distToSegment(px: number, py: number, x1: number, y1: number, x2: number, y2: number): number {
  const dx = x2 - x1, dy = y2 - y1
  const len = dx * dx + dy * dy
  const u = len ? Math.max(0, Math.min(1, ((px - x1) * dx + (py - y1) * dy) / len)) : 0
  return Math.hypot(px - (x1 + u * dx), py - (y1 + u * dy))
}

export const fmt = (v: number | null | undefined, d = 2) =>
  v === null || v === undefined || Number.isNaN(v) ? '—' : v.toLocaleString('en-IN', { minimumFractionDigits: d, maximumFractionDigits: d })
export const pct = (v: number | null | undefined, d = 2) => (v === null || v === undefined ? '—' : `${v >= 0 ? '+' : ''}${v.toFixed(d)}%`)
export const money = (v: number | null | undefined, ccy = 'INR') =>
  v === null || v === undefined ? '—' : v.toLocaleString(ccy === 'INR' ? 'en-IN' : 'en-US', { style: 'currency', currency: ccy, maximumFractionDigits: 0 })
export const ago = (iso?: string) => {
  if (!iso) return '—'
  const d = new Date(iso)
  return `${d.toLocaleDateString()} ${d.toLocaleTimeString()}`
}
