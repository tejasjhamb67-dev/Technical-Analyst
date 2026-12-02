import type { Shape } from './OverlayPrimitive'

export type DrawingType = 'trendline' | 'hray' | 'fib' | 'rect' | 'measure'
export const DRAWING_LABELS: Record<DrawingType, string> = { trendline: 'Trendline', hray: 'Horizontal ray', fib: 'Fib retracement / extension', rect: 'Rectangle zone', measure: 'Measured move' }
export interface Drawing { id: string; type: DrawingType; points: [number, number][] }

export const pointsNeeded = (t: DrawingType) => (t === 'hray' ? 1 : 2)
const FIB = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1, 1.272, 1.618]

export function drawingShapes(d: Drawing, color: string): Shape[] {
  const [a, b] = d.points
  switch (d.type) {
    case 'trendline':
      return b ? [{ type: 'segment', id: d.id, a, b, color, width: 2, extend: true }] : []
    case 'hray':
      return [{ type: 'hline', id: d.id, t0: a[0], price: a[1], color, width: 1.5, label: a[1].toFixed(2) }]
    case 'rect':
      return b ? [{ type: 'box', id: d.id, a, b, fill: 'rgba(29,78,216,0.10)', stroke: color }] : []
    case 'fib': {
      if (!b) return []
      const move = b[1] - a[1]
      return FIB.map((r, i) => ({ type: 'segment' as const, id: i === 0 ? d.id : `${d.id}:${r}`, a: [a[0], b[1] - r * move] as [number, number],
        b: [b[0], b[1] - r * move] as [number, number], color, width: 1, dash: r === 0 || r === 1 ? [] : [4, 3], extend: false, label: `${(r * 100).toFixed(1)}%  ${(b[1] - r * move).toFixed(2)}` }))
    }
    case 'measure': {
      if (!b) return []
      const dp = b[1] - a[1], dt = b[0] - a[0]
      const pctMove = (dp / a[1]) * 100
      return [
        { type: 'segment', id: d.id, a, b, color, width: 2, label: `${pctMove >= 0 ? '+' : ''}${pctMove.toFixed(2)}%` },
        { type: 'segment', id: `${d.id}:proj`, a: b, b: [b[0] + dt, b[1] + dp], color, width: 1, dash: [5, 4], label: `target ${(b[1] + dp).toFixed(2)}` },
      ]
    }
  }
}

/** The drawing id of a shape id (fib levels and projections share their parent's id prefix). */
export const drawingIdOf = (shapeId: string) => shapeId.split(':')[0]

export function moveDrawing(d: Drawing, handle: number | 'all', dt: number, dp: number): Drawing {
  const pts = d.points.map(([t, p], i) => (handle === 'all' || handle === i ? [t + dt, p + dp] : [t, p])) as [number, number][]
  return { ...d, points: pts }
}

const KEY = (s: string) => `ta.drawings.${s}`
export function loadLocal(symbol: string): Drawing[] {
  try { return JSON.parse(localStorage.getItem(KEY(symbol)) ?? '[]') as Drawing[] } catch { return [] }
}
export function saveLocal(symbol: string, d: Drawing[]) {
  try { localStorage.setItem(KEY(symbol), JSON.stringify(d)) } catch { /* ignore */ }
}
