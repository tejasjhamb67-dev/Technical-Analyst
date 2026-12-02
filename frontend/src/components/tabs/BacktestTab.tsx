import { createChart, LineSeries, type UTCTimestamp } from 'lightweight-charts'
import { useEffect, useRef, useState } from 'react'
import { api } from '../../api'
import { fmt } from '../../lib/chartmath'
import { useStore } from '../../store'
import type { Analysis } from '../../types'
import { KV, Section, SourceTag } from '../common'

function Equity({ eq, bh, dd, dark }: { eq: [number, number][]; bh: [number, number][]; dd: [number, number][]; dark: boolean }) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!ref.current) return
    const c = createChart(ref.current, { autoSize: true, layout: { background: { color: 'transparent' }, textColor: dark ? '#e5e7eb' : '#0b1f4d', attributionLogo: true, fontSize: 10 },
      grid: { vertLines: { visible: false }, horzLines: { color: dark ? '#1f2937' : '#eee' } }, rightPriceScale: { borderVisible: false }, timeScale: { borderVisible: false } })
    c.addSeries(LineSeries, { color: '#1d4ed8', lineWidth: 2, title: 'strategy' }).setData(eq.map(([t, v]) => ({ time: t as UTCTimestamp, value: v })))
    c.addSeries(LineSeries, { color: '#9ca3af', lineWidth: 1, title: 'buy & hold' }).setData(bh.map(([t, v]) => ({ time: t as UTCTimestamp, value: v })))
    c.addSeries(LineSeries, { color: '#dc2626', lineWidth: 1, title: 'drawdown %' }, 1).setData(dd.map(([t, v]) => ({ time: t as UTCTimestamp, value: v })))
    c.panes()[1]?.setHeight(60)
    c.timeScale().fitContent()
    return () => c.remove()
  }, [eq, bh, dd, dark])
  return <div ref={ref} className="h-56 w-full" data-testid="equity-chart" />
}

export default function BacktestTab({ a }: { a: Analysis }) {
  const s = useStore()
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const bt = s.backtest && s.backtest.symbol === a.symbol ? s.backtest : null
  const run = async () => {
    setBusy(true); setErr(null)
    try {
      const r = await api.backtest(a.symbol, 10)
      s.set({ backtest: r })
      const fresh = await api.analysis(a.symbol, { capital: s.capital, risk_pct: s.riskPct, horizon: s.horizon ?? undefined })
      s.set({ analysis: fresh })
    } catch (e) { setErr(String(e)) } finally { setBusy(false) }
  }
  const m = bt?.backtest?.metrics
  const wf = bt?.walk_forward
  const rd: Record<string, number> = bt?.backtest?.r_distribution ?? {}
  const maxR = Math.max(1, ...Object.values(rd))
  return (
    <div data-testid="tab-backtest">
      <button onClick={run} disabled={busy} className="mb-2 rounded bg-brand-500 px-3 py-1 text-xs font-semibold text-white disabled:opacity-50" data-testid="run-backtest">
        {busy ? 'Running 10-year backtest…' : bt ? 'Re-run backtest' : 'Run 10-year backtest + walk-forward'}</button>
      {err && <div className="text-xs text-red-600">{err}</div>}
      {m && (
        <>
          <Equity eq={bt.backtest.equity} bh={bt.backtest.buy_hold} dd={bt.backtest.drawdown} dark={s.dark} />
          <Section title={`Results ${m.start} → ${m.end} (net of Indian costs)`}>
            <KV rows={[
              ['CAGR / buy & hold', `${fmt(m.cagr_pct)}% / ${fmt(m.buy_hold_cagr_pct)}%`], ['Total return / buy & hold', `${fmt(m.total_return_pct)}% / ${fmt(m.buy_hold_return_pct)}%`],
              ['Max drawdown', `${fmt(m.max_drawdown_pct)}%`], ['Sharpe / Sortino', `${fmt(m.sharpe)} / ${fmt(m.sortino)}`], ['Trades', m.trades],
              ['Win rate', `${fmt(m.win_rate_pct, 1)}%`], ['Avg win / loss', `${fmt(m.avg_win, 0)} / ${fmt(m.avg_loss, 0)}`], ['Expectancy', `${fmt(m.expectancy_r)}R`],
              ['Profit factor', fmt(m.profit_factor)], ['Exposure', `${fmt(m.exposure_pct, 1)}%`], ['Avg holding', `${fmt(m.avg_holding_bars, 0)} bars`], ['Total costs', fmt(m.total_costs, 0)],
            ]} />
          </Section>
          <Section title="R-multiple distribution">
            {Object.entries(rd).map(([k, v]) => <div key={k} className="flex items-center gap-1 text-[10px]"><span className="w-20">{k}</span><div className="h-2 bg-brand-500" style={{ width: `${(v / maxR) * 70}%` }} /><span>{v}</span></div>)}
          </Section>
          {wf && (
            <Section title="Walk-forward (in-sample vs out-of-sample)">
              {wf.overfit_warning && <div className="mb-1 rounded bg-amber-100 px-2 py-1 text-[11px] text-amber-900">{wf.overfit_warning}</div>}
              <table className="w-full text-[11px]"><thead><tr className="text-neutral-500"><th className="text-left">Metric</th><th>In-sample</th><th>Out-of-sample</th></tr></thead><tbody>
                {['trades', 'avg_cagr_pct', 'avg_sharpe', 'avg_expectancy_r', 'worst_drawdown_pct', 'avg_win_rate_pct'].map((k) => (
                  <tr key={k} className="border-t border-neutral-100 dark:border-neutral-800"><td>{k}</td><td className="text-center">{fmt(wf.is_summary?.[k])}</td><td className="text-center">{fmt(wf.oos_summary?.[k])}</td></tr>
                ))}
              </tbody></table>
              <p className="text-[10px] text-neutral-500">{wf.windows.length} windows · {wf.combos_tested} parameter combinations per window.</p>
            </Section>
          )}
          <label className="text-xs"><input type="checkbox" checked={s.overlays.trades} onChange={() => s.toggleOverlay('trades')} /> show trades on chart</label>
          <SourceTag source={bt.source} asOf={new Date().toISOString()} />
        </>
      )}
      {!m && <p className="text-xs text-neutral-500">Replays the plan's exact entry/exit rules bar by bar (next-bar fills, no look-ahead) with STT, stamp duty, exchange, SEBI, GST and slippage. Scenario probabilities update from the result.</p>}
    </div>
  )
}
