import { useEffect, useState } from 'react'
import { api } from '../api'
import { pct } from '../lib/chartmath'
import { useStore } from '../store'
import { Badge, verdictTone } from './common'

interface Row { closes: number[]; change?: number; score?: number; verdict?: string; err?: boolean }

function Spark({ v }: { v: number[] }) {
  if (v.length < 2) return <svg className="h-5 w-16" />
  const lo = Math.min(...v), hi = Math.max(...v)
  const pts = v.map((x, i) => `${(i / (v.length - 1)) * 64},${20 - ((x - lo) / (hi - lo || 1)) * 18 - 1}`).join(' ')
  return <svg viewBox="0 0 64 20" className="h-5 w-16"><polyline fill="none" stroke={v[v.length - 1] >= v[0] ? '#16a34a' : '#dc2626'} strokeWidth="1.3" points={pts} /></svg>
}

export default function Watchlist() {
  const s = useStore()
  const [rows, setRows] = useState<Record<string, Row>>({})
  const [add, setAdd] = useState('')
  useEffect(() => {
    let live = true
    ;(async () => {
      for (const sym of s.watchlist) {
        try {
          const h = await api.history(sym, '1d', true, 60)
          const closes = h.candles.map((c) => c.close)
          if (live) setRows((r) => ({ ...r, [sym]: { ...r[sym], closes, change: closes.length > 1 ? (closes[closes.length - 1] / closes[closes.length - 2] - 1) * 100 : undefined } }))
          const a = await api.analysis(sym)
          if (live) setRows((r) => ({ ...r, [sym]: { ...r[sym], closes, score: a.score.total, verdict: a.score.verdict } }))
        } catch {
          if (live) setRows((r) => ({ ...r, [sym]: { closes: [], err: true } }))
        }
      }
    })()
    const t = setInterval(() => setRows((r) => ({ ...r })), 60000)
    return () => { live = false; clearInterval(t) }
  }, [s.watchlist.join(',')])
  return (
    <div className="border-t border-neutral-200 p-2 text-xs dark:border-neutral-800" data-testid="watchlist">
      <div className="mb-1 flex items-center justify-between"><h3 className="font-semibold uppercase tracking-wide text-brand-600 dark:text-brand-100">Watchlist</h3></div>
      {s.watchlist.map((sym) => {
        const r = rows[sym]
        return (
          <div key={sym} className={`flex cursor-pointer items-center gap-1 rounded px-1 py-0.5 hover:bg-neutral-100 dark:hover:bg-neutral-800 ${sym === s.symbol ? 'bg-brand-50 dark:bg-neutral-800' : ''}`}
            onClick={() => s.set({ symbol: sym, backtest: null })}>
            <span className="w-20 truncate font-medium">{sym}</span>
            <Spark v={r?.closes ?? []} />
            <span className={`w-12 text-right tabular-nums ${(r?.change ?? 0) >= 0 ? 'text-green-600' : 'text-red-600'}`}>{pct(r?.change, 1)}</span>
            {r?.score !== undefined ? <Badge tone={verdictTone(r.verdict ?? '')}>{r.score.toFixed(0)}</Badge> : <span className="w-6 text-neutral-400">{r?.err ? '!' : '…'}</span>}
            <button className="ml-auto text-neutral-400 hover:text-red-600" onClick={(e) => { e.stopPropagation(); s.set({ watchlist: s.watchlist.filter((w) => w !== sym) }) }} aria-label={`remove ${sym}`}>✕</button>
          </div>
        )
      })}
      <form onSubmit={(e) => { e.preventDefault(); if (add.trim()) { api.resolve(add.trim()).then((i) => s.set({ watchlist: [...new Set([...s.watchlist, i.symbol])] })).catch(() => undefined); setAdd('') } }}>
        <input value={add} onChange={(e) => setAdd(e.target.value)} placeholder="+ add symbol" className="mt-1 w-full rounded border border-neutral-300 bg-transparent px-1 dark:border-neutral-700" />
      </form>
    </div>
  )
}
