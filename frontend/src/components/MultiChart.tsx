import { useState } from 'react'
import ChartView from '../chart/ChartView'
import { useStore } from '../store'
import { INTERVALS, type Interval } from '../types'

export default function MultiChart({ n }: { n: 2 | 4 }) {
  const s = useStore()
  const [cells, setCells] = useState<{ symbol: string; interval: Interval }[]>(() => {
    const base = s.symbol
    const ivs: Interval[] = ['1d', '1wk', '1h', '15m']
    return Array.from({ length: 4 }, (_, i) => ({ symbol: i < 2 ? base : s.watchlist[i] ?? base, interval: ivs[i] }))
  })
  return (
    <div className={`grid h-full min-h-0 gap-1 p-1 ${n === 2 ? 'grid-cols-2' : 'grid-cols-2 grid-rows-2'}`} data-testid="multi-chart">
      {cells.slice(0, n).map((c, i) => (
        <div key={i} className="flex min-h-0 flex-col rounded border border-neutral-200 dark:border-neutral-800">
          <div className="flex items-center gap-1 px-1 text-[11px]">
            <select value={c.symbol} onChange={(e) => setCells(cells.map((x, j) => (j === i ? { ...x, symbol: e.target.value } : x)))} className="bg-transparent">
              {[...new Set([s.symbol, ...s.watchlist])].map((w) => <option key={w}>{w}</option>)}
            </select>
            <select value={c.interval} onChange={(e) => setCells(cells.map((x, j) => (j === i ? { ...x, interval: e.target.value as Interval } : x)))} className="bg-transparent">
              {INTERVALS.map((iv) => <option key={iv}>{iv}</option>)}
            </select>
            <span className="text-neutral-400">crosshair synced</span>
          </div>
          <div className="min-h-0 flex-1"><ChartView symbol={c.symbol} interval={c.interval} compact syncId="grid" /></div>
        </div>
      ))}
    </div>
  )
}
