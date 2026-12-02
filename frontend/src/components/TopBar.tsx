import { useEffect, useRef, useState } from 'react'
import { api } from '../api'
import { fmt, pct } from '../lib/chartmath'
import { useStore } from '../store'
import { INTERVALS, type SearchHit } from '../types'

export default function TopBar() {
  const s = useStore()
  const [q, setQ] = useState('')
  const [hits, setHits] = useState<SearchHit[]>([])
  const [open, setOpen] = useState(false)
  const timer = useRef<number>()
  useEffect(() => {
    window.clearTimeout(timer.current)
    if (!q.trim()) { setHits([]); return }
    timer.current = window.setTimeout(() => api.search(q).then(setHits).catch(() => setHits([])), 200)
  }, [q])
  const pick = (sym: string) => { s.set({ symbol: sym, backtest: null }); setQ(''); setOpen(false) }
  const a = s.analysis, qt = s.quote
  const price = qt?.price ?? a?.price
  const chg = qt?.change_pct ?? (a && a.prev_close ? (a.price / a.prev_close - 1) * 100 : undefined)
  const status = s.streamStatus
  const dot = status === 'live' ? 'bg-green-500' : status === 'delayed' ? 'bg-amber-500' : 'bg-neutral-400'
  return (
    <header className="flex flex-wrap items-center gap-3 bg-brand-900 px-3 py-2 text-white" data-testid="topbar">
      <span className="font-semibold tracking-tight">Technical Analysis</span>
      <div className="relative">
        <input value={q} onChange={(e) => { setQ(e.target.value); setOpen(true) }} placeholder="Search: reliance, 500325, AAPL…" data-testid="symbol-search"
          onKeyDown={(e) => { if (e.key === 'Enter' && hits[0]) pick(hits[0].symbol) }}
          className="w-64 rounded bg-white/10 px-2 py-1 text-sm placeholder:text-brand-100 focus:bg-white focus:text-black focus:outline-none" />
        {open && hits.length > 0 && (
          <ul className="absolute z-30 mt-1 max-h-72 w-80 overflow-auto rounded bg-white text-sm text-black shadow-lg dark:bg-neutral-900 dark:text-neutral-100" data-testid="search-results">
            {hits.map((h) => (
              <li key={h.symbol} onMouseDown={() => pick(h.symbol)} className="cursor-pointer px-2 py-1 hover:bg-brand-50 dark:hover:bg-neutral-800">
                <b>{h.symbol}</b> <span className="text-neutral-500">{h.name}</span> <span className="text-xs text-neutral-400">{h.exchange}</span>
              </li>
            ))}
          </ul>
        )}
      </div>
      <div className="flex items-baseline gap-2" data-testid="price-block">
        <span className="text-lg font-semibold">{s.symbol}</span>
        {a && <span className="rounded bg-white/15 px-1.5 text-xs">{a.exchange}</span>}
        <span className="text-lg tabular-nums">{fmt(price)}</span>
        <span className={`text-sm tabular-nums ${chg !== undefined && chg >= 0 ? 'text-green-300' : 'text-red-300'}`}>{pct(chg)}</span>
      </div>
      <div className="flex items-center gap-1 text-xs" data-testid="status">
        <span className={`inline-block h-2 w-2 rounded-full ${dot}`} />
        <span className="capitalize">{status}</span>
        <span className="text-brand-100">· {qt?.source ?? a?.source ?? '—'} · {qt ? new Date(qt.time).toLocaleTimeString() : a ? new Date(a.as_of).toLocaleTimeString() : ''}</span>
      </div>
      <div className="ml-auto flex items-center gap-1 text-xs">
        {INTERVALS.map((iv) => (
          <button key={iv} onClick={() => s.set({ interval: iv })} className={`rounded px-1.5 py-0.5 ${s.interval === iv ? 'bg-white text-brand-900' : 'hover:bg-white/10'}`} data-testid={`iv-${iv}`}>{iv}</button>
        ))}
        <select value={s.chartType} onChange={(e) => s.set({ chartType: e.target.value as never })} className="ml-2 rounded bg-white/10 px-1 py-0.5" aria-label="Chart type">
          <option value="candles">Candles</option><option value="bars">Bars</option><option value="line">Line</option><option value="heikin">Heikin-Ashi</option>
        </select>
        <button onClick={() => s.set({ logScale: !s.logScale })} className="rounded px-1.5 py-0.5 hover:bg-white/10">{s.logScale ? 'Log' : 'Linear'}</button>
        <button onClick={() => s.set({ asTraded: !s.asTraded })} className="rounded px-1.5 py-0.5 hover:bg-white/10" title="Toggle adjusted / as-traded prices">{s.asTraded ? 'As traded' : 'Adjusted'}</button>
        <select value={s.layout} onChange={(e) => s.set({ layout: Number(e.target.value) as 1 | 2 | 4 })} className="rounded bg-white/10 px-1 py-0.5" aria-label="Layout">
          <option value={1}>1 chart</option><option value={2}>2 charts</option><option value={4}>4 charts</option>
        </select>
        <a href={api.reportUrl(s.symbol, 'docx')} className="rounded bg-white px-2 py-0.5 font-semibold text-brand-900" data-testid="download-report">Report .docx</a>
        <a href={api.reportUrl(s.symbol, 'html')} target="_blank" rel="noreferrer" className="rounded px-1.5 py-0.5 hover:bg-white/10">HTML</a>
        <button onClick={() => s.set({ dark: !s.dark })} className="rounded px-1.5 py-0.5 hover:bg-white/10" aria-label="Toggle dark mode">{s.dark ? '☀' : '☾'}</button>
      </div>
    </header>
  )
}
