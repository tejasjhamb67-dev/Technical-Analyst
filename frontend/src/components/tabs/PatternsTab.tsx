import { fmt } from '../../lib/chartmath'
import type { Analysis } from '../../types'
import { Badge, Section, SourceTag } from '../common'

const d = (t: number) => new Date(t * 1000).toLocaleDateString()

export default function PatternsTab({ a }: { a: Analysis }) {
  return (
    <div data-testid="tab-patterns">
      <Section title={`Chart patterns (${a.patterns.length})`}>
        {a.patterns.length === 0 && <p className="text-xs text-neutral-500">No active (forming or confirmed) patterns.</p>}
        {a.patterns.map((p) => (
          <div key={p.name + p.breakout_level} className="mb-2 rounded border border-neutral-200 p-2 text-xs dark:border-neutral-800">
            <div className="flex items-center gap-1"><b className="capitalize">{p.name}</b><Badge tone={p.direction === 'bullish' ? 'good' : p.direction === 'bearish' ? 'bad' : 'neutral'}>{p.direction}</Badge><Badge tone="info">{p.status}</Badge></div>
            <div>Breakout {fmt(p.breakout_level)}{p.breakout_time ? ` on ${d(p.breakout_time)}` : ''} · volume {p.volume_confirmed === undefined || p.volume_confirmed === null ? '—' : p.volume_confirmed ? 'confirmed (≥1.5×)' : 'not confirmed'}</div>
            <div>Target {fmt(p.target)} · invalidation {fmt(p.invalidation)}</div>
            {p.reliability?.avg_move_pct !== undefined && (
              <div className="text-neutral-500">Bulkowski: avg move {p.reliability.avg_move_pct}% · failure {p.reliability.failure_rate_pct}% · perf rank {p.reliability.performance_rank}/{p.reliability.performance_rank_of} · failure rank {p.reliability.failure_rank}/{p.reliability.failure_rank_of}{p.reliability.approximate ? ' (approx.)' : ''}</div>
            )}
            <div className="mt-1 text-neutral-500">{p.explain}</div>
          </div>
        ))}
      </Section>
      <Section title="Candle signals at levels">
        {a.candles.length === 0 ? <p className="text-xs text-neutral-500">None in the last 60 bars.</p> : (
          <ul className="text-xs">{a.candles.slice(-12).reverse().map((c) => <li key={c.time + c.name}>{d(c.time)} — <b>{c.name}</b> ({c.direction}) at {c.near_zone}; {c.confirmed === null || c.confirmed === undefined ? 'awaiting confirmation' : c.confirmed ? 'confirmed' : 'not confirmed'}</li>)}</ul>
        )}
      </Section>
      <Section title="Divergences">
        {a.divergences.length === 0 ? <p className="text-xs text-neutral-500">None in the last 60 bars.</p> : (
          <ul className="text-xs">{a.divergences.map((v) => <li key={v.indicator + v.t2 + v.kind}>{d(v.t2)} — <b>{v.kind}</b> on {v.indicator} (price {fmt(v.price1)} → {fmt(v.price2)})</li>)}</ul>
        )}
      </Section>
      <Section title="Crossovers">
        <ul className="text-xs">
          {(() => {
            const i = a.indicators, out: string[] = []
            if (i.sma50 && i.sma200) out.push(`SMA50 ${i.sma50 > i.sma200 ? 'above' : 'below'} SMA200 (${i.sma50 > i.sma200 ? 'golden' : 'death'}-cross regime)`)
            if (i.macd !== null && i.macd_signal !== null && i.macd !== undefined && i.macd_signal !== undefined) out.push(`MACD ${i.macd > i.macd_signal ? 'above' : 'below'} its signal line`)
            if (i.supertrend_dir) out.push(`Supertrend ${i.supertrend_dir > 0 ? 'bullish' : 'bearish'}`)
            if (i.psar_trend) out.push(`Parabolic SAR ${i.psar_trend > 0 ? 'below price (up)' : 'above price (down)'}`)
            return out.map((x) => <li key={x}>{x}</li>)
          })()}
        </ul>
      </Section>
      <SourceTag source={a.sources.prices} asOf={a.as_of} />
    </div>
  )
}
