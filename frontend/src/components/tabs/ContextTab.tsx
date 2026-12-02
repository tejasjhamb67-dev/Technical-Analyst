import { useState } from 'react'
import { api } from '../../api'
import { fmt, pct } from '../../lib/chartmath'
import type { Analysis } from '../../types'
import { Badge, KV, Section, SourceTag } from '../common'

function RRG({ trail }: { trail: [number, number][] }) {
  if (!trail?.length) return null
  const xs = trail.map((t) => t[0]), ys = trail.map((t) => t[1])
  const lo = Math.min(96, ...xs, ...ys), hi = Math.max(104, ...xs, ...ys)
  const sc = (v: number) => ((v - lo) / (hi - lo)) * 140 + 10
  return (
    <svg viewBox="0 0 160 160" className="w-40" data-testid="rrg">
      <rect x="80" y="10" width="70" height="70" fill="#dcfce7" /><rect x="10" y="10" width="70" height="70" fill="#dbeafe" />
      <rect x="10" y="80" width="70" height="70" fill="#fee2e2" /><rect x="80" y="80" width="70" height="70" fill="#fef9c3" />
      <text x="146" y="20" fontSize="7" textAnchor="end">Leading</text><text x="14" y="20" fontSize="7">Improving</text>
      <text x="14" y="146" fontSize="7">Lagging</text><text x="146" y="146" fontSize="7" textAnchor="end">Weakening</text>
      <polyline fill="none" stroke="#1d4ed8" strokeWidth="1.5" points={trail.map(([r, m]) => `${sc(r)},${160 - sc(m)}`).join(' ')} />
      {trail.map(([r, m], i) => <circle key={i} cx={sc(r)} cy={160 - sc(m)} r={i === trail.length - 1 ? 3.5 : 1.5} fill="#1d4ed8" />)}
    </svg>
  )
}

function Heatmap({ heat }: { heat: Record<string, Record<string, number>> }) {
  const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
  const years = Object.keys(heat).sort().slice(-12)
  const col = (v?: number) => (v === undefined ? 'transparent' : v >= 0 ? `rgba(22,163,74,${Math.min(0.85, Math.abs(v) / 12 + 0.1)})` : `rgba(220,38,38,${Math.min(0.85, Math.abs(v) / 12 + 0.1)})`)
  return (
    <table className="w-full text-[9px]" data-testid="seasonality-heatmap"><thead><tr><th />{months.map((m) => <th key={m}>{m[0]}</th>)}</tr></thead><tbody>
      {years.map((y) => <tr key={y}><td className="pr-1">{y}</td>{months.map((m) => <td key={m} title={heat[y][m] !== undefined ? `${y} ${m}: ${heat[y][m]}%` : ''} style={{ background: col(heat[y][m]) }} className="h-3" />)}</tr>)}
    </tbody></table>
  )
}

export default function ContextTab({ a }: { a: Analysis }) {
  const [news, setNews] = useState<any>(null)
  const rg = a.regime, rs = a.relative_strength, ind = a.india, se = a.seasonality
  return (
    <div data-testid="tab-context">
      {rg && (
        <Section title="Market regime" right={<Badge tone={rg.label === 'risk-on' ? 'good' : rg.label === 'risk-off' ? 'bad' : 'neutral'}>{rg.label}</Badge>}>
          <ul className="list-disc pl-4 text-[11px]">{rg.reasons.map((r: string) => <li key={r}>{r}</li>)}</ul>
          <KV rows={[
            ['Volatility index', rg.vix ? `${fmt(rg.vix)} (1y pct ${fmt(rg.vix_percentile_1y, 0)})` : 'unavailable'],
            ['FII / DII 5d (₹ cr)', rg.flows ? `${fmt(rg.flows.fii_net_5d, 0)} / ${fmt(rg.flows.dii_net_5d, 0)}` : 'unavailable'],
            ['FII / DII 20d (₹ cr)', rg.flows ? `${fmt(rg.flows.fii_net_20d, 0)} / ${fmt(rg.flows.dii_net_20d, 0)}` : 'unavailable'],
            ['USD/INR', rg.usdinr ? `${fmt(rg.usdinr.last)} ${rg.usdinr.direction} (${pct(rg.usdinr.change_20d_pct)} 20d)` : '—'],
            ['Brent', rg.brent ? `${fmt(rg.brent.last)} ${rg.brent.direction} (${pct(rg.brent.change_20d_pct)} 20d)` : '—'],
          ]} />
        </Section>
      )}
      {rs?.benchmark && (
        <Section title={`Relative strength vs ${rs.benchmark.against}${rs.sector ? ` and ${rs.sector.against}` : ''}`}>
          <div className="flex gap-2">
            <RRG trail={rs.benchmark.rrg_trail} />
            <KV rows={[
              ['RRG quadrant', rs.benchmark.rrg_quadrant ?? '—'], ['Mansfield RS', fmt(rs.benchmark.mansfield)], ['RS 52w position', `${fmt(rs.benchmark.rs_pct_of_52w_range, 0)}%`],
              ['3m / 6m / 12m rel.', ['3m', '6m', '12m'].map((k) => pct(rs.benchmark.relative[k], 1)).join(' / ')],
              ['Sector 6m rel.', rs.sector ? pct(rs.sector.relative['6m'], 1) : '—'], ['Universe quintile', rs.universe_quintile ? `${rs.universe_quintile}/5 of ${rs.universe_size}` : '—'],
            ]} />
          </div>
        </Section>
      )}
      {ind && (
        <Section title="India data">
          <KV rows={[
            ['Delivery %', ind.delivery ? `${fmt(ind.delivery.latest_pct, 1)}% (20d avg ${fmt(ind.delivery.avg_20d, 1)}%, ${ind.delivery.trend})` : 'unavailable'],
            ['Price band', ind.band ? `${ind.band.category}${ind.band.upper ? ` · ${fmt(ind.band.lower)}–${fmt(ind.band.upper)} (ref close ${fmt(ind.band.reference_close)})` : ''}${ind.band.near_circuit ? ' · near circuit' : ''}${ind.band.note ? ' · ⚠ ' + ind.band.note : ''}` : 'unavailable'],
            ['OI / price', ind.fno ? `${ind.fno.quadrant} (OI ${pct(ind.fno.oi_change_pct, 1)}, fut ${fmt(ind.fno.future_change)})` : '—'],
            ['PCR (near expiry)', ind.fno ? `${fmt(ind.fno.pcr_oi)} · all ${fmt(ind.fno.pcr_oi_all)}` : '—'],
            ['Max call / put OI', ind.fno ? `${fmt(ind.fno.max_call_oi_strike, 0)} / ${fmt(ind.fno.max_put_oi_strike, 0)} (exp ${ind.fno.options_expiry})` : '—'],
          ]} />
          {ind.unavailable?.length > 0 && <div className="text-[10px] text-amber-700">Unavailable: {ind.unavailable.join(', ')}</div>}
          <SourceTag source={[a.sources['delivery %'], a.sources['F&O']].filter(Boolean).join(' · ')} asOf={ind.fno?.as_of ?? ind.delivery?.as_of} />
        </Section>
      )}
      {se && (
        <Section title={`Seasonality (${se.years} years${se.sufficient ? '' : ', < 10 years'})`}>
          <Heatmap heat={se.heatmap} />
          <div className="mt-1 grid grid-cols-4 gap-x-2 text-[10px]">{se.months.map((m: any) => <div key={m.month}>{m.month} {pct(m.mean_pct, 1)} · {fmt(m.hit_rate_pct, 0)}%</div>)}</div>
          {se.results && <div className="mt-1 text-[11px]">Results reaction ({se.results.events} events): avg {pct(se.results.avg_move_pct)}, avg |move| {fmt(se.results.avg_abs_move_pct)}%, up {fmt(se.results.up_pct, 0)}% · next {se.results.next_date ?? '—'}</div>}
        </Section>
      )}
      <Section title="News sentiment (context only, zero weight)" right={<button className="text-[11px] text-brand-500 underline" onClick={() => api.news(a.symbol).then(setNews)}>fetch (uses 1 AV request)</button>}>
        {news && (news.available ? (
          <div className="text-[11px]">Avg sentiment {fmt(news.avg_sentiment, 3)} over {news.articles} articles<ul className="list-disc pl-4">{news.headlines.map((h: any) => <li key={h.title}>{h.title} <span className="text-neutral-500">({h.source}, {h.sentiment})</span></li>)}</ul></div>
        ) : <div className="text-[11px] text-neutral-500">{news.reason}</div>)}
      </Section>
    </div>
  )
}
