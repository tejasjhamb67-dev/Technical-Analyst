import { useEffect } from 'react'
import { api, openStream } from './api'
import ChartView from './chart/ChartView'
import LeftPanel from './components/LeftPanel'
import MultiChart from './components/MultiChart'
import RightPanel from './components/RightPanel'
import TopBar from './components/TopBar'
import Watchlist from './components/Watchlist'
import { useStore } from './store'

export function DegradedBanner() {
  const a = useStore((s) => s.analysis)
  const status = useStore((s) => s.streamStatus)
  if (!a) return null
  const issues: string[] = []
  if (a.delayed && status !== 'live') issues.push('prices are delayed (no live feed: log in to Upstox for real-time NSE/BSE ticks)')
  if (a.score.degraded) issues.push(`some inputs are unavailable: ${a.score.components.filter((c) => !c.available).map((c) => c.name).join(', ') || 'see Context'}`)
  for (const [k, v] of Object.entries(a.sources)) if (v === 'unavailable') issues.push(`${k} unavailable`)
  a.warnings.forEach((w) => issues.push(w))
  if (!issues.length) return null
  return <div className="border-b border-amber-300 bg-amber-100 px-3 py-1 text-xs text-amber-900" data-testid="degraded-banner">⚠ Data degraded: {issues.join(' · ')}</div>
}

function ExplainModal() {
  const s = useStore()
  if (!s.explain) return null
  return (
    <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/30" onClick={() => s.set({ explain: null })}>
      <div className="max-w-md rounded bg-white p-4 text-sm shadow-xl dark:bg-neutral-900" onClick={(e) => e.stopPropagation()} data-testid="explain-modal">
        <h3 className="mb-1 font-semibold">{s.explain.title}</h3>
        <p className="text-neutral-700 dark:text-neutral-300">{s.explain.text || 'No explanation recorded.'}</p>
        <button className="mt-3 rounded bg-brand-500 px-3 py-1 text-white" onClick={() => s.set({ explain: null })}>Close</button>
      </div>
    </div>
  )
}

export default function App() {
  const s = useStore()
  useEffect(() => { document.documentElement.classList.toggle('dark', s.dark) }, [s.dark])

  // analysis (re-runs on symbol / indicator-parameter change)
  useEffect(() => {
    let live = true
    s.set({ loading: true, analysisError: null })
    api.analysis(s.symbol, { capital: s.capital, risk_pct: s.riskPct, horizon: s.horizon ?? undefined, params: Object.keys(s.params).length ? s.params : undefined })
      .then((a) => live && s.set({ analysis: a, loading: false, streamStatus: a.market === 'open' ? (a.delayed ? 'delayed' : 'live') : 'closed' }))
      .catch((e) => live && s.set({ analysisError: String(e), loading: false }))
    return () => { live = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [s.symbol, JSON.stringify(s.params)])

  // live stream
  useEffect(() => {
    const sym = s.symbol
    const close = openStream(sym, ['1m', '5m', '15m', '1h', '1d'], (m) => {
      const st = useStore.getState()
      if (m.type === 'hello') st.set({ streamStatus: m.market === 'open' ? (m.live ? 'live' : 'delayed') : 'closed' })
      else if (m.type === 'tick') st.set({ quote: m.quote, streamStatus: m.status })
      else if (m.type === 'candle') st.set({ liveCandle: { symbol: sym, candle: m.candle } })
      else if (m.type === 'status') st.set({ streamStatus: 'closed' })
      else if (m.type === 'light' && m.tracker && st.analysis) st.set({ analysis: { ...st.analysis, tracker: m.tracker } })
      else if (m.type === 'analysis' && st.analysis && Math.abs(m.score - st.analysis.score.total) >= 0.5) {
        api.analysis(sym, { capital: st.capital, risk_pct: st.riskPct, horizon: st.horizon ?? undefined }).then((a) => useStore.getState().set({ analysis: a }))
      }
    })
    return close
  }, [s.symbol])

  return (
    <div className="flex h-screen flex-col bg-white text-black dark:bg-neutral-950 dark:text-neutral-100">
      <TopBar />
      <DegradedBanner />
      <div className="flex min-h-0 flex-1">
        <div className="flex w-52 shrink-0 flex-col">
          <div className="min-h-0 flex-1 overflow-y-auto"><LeftPanel /></div>
          <Watchlist />
        </div>
        <main className="min-w-0 flex-1">
          {s.layout === 1 ? <ChartView symbol={s.symbol} interval={s.interval} tz={s.analysis?.timezone ?? 'Asia/Kolkata'} /> : <MultiChart n={s.layout} />}
        </main>
        <RightPanel />
      </div>
      <ExplainModal />
    </div>
  )
}
