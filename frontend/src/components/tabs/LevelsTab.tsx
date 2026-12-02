import { fmt, pct } from '../../lib/chartmath'
import type { Analysis, Zone } from '../../types'
import { Section, SourceTag } from '../common'

function ZoneTable({ zones, kind }: { zones: Zone[]; kind: string }) {
  return (
    <table className="w-full text-[11px]" data-testid={`zones-${kind}`}>
      <thead><tr className="text-neutral-500"><th className="text-left">Zone</th><th>Score</th><th>Dist</th><th>ATRs</th></tr></thead>
      <tbody>
        {zones.map((z) => (
          <tr key={z.mid} className="border-t border-neutral-100 align-top dark:border-neutral-800">
            <td className="py-1"><div className="font-medium">{fmt(z.low)}–{fmt(z.high)}</div><div className="text-neutral-500">{z.tools.join('; ')}</div></td>
            <td className="text-center">{z.score.toFixed(1)}</td><td className="text-center">{pct(z.distance_pct)}</td><td className="text-center">{z.distance_atr.toFixed(1)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

export default function LevelsTab({ a }: { a: Analysis }) {
  const f = a.fibonacci
  return (
    <div data-testid="tab-levels">
      <Section title="Resistance"><ZoneTable zones={[...a.levels.resistance].reverse()} kind="resistance" /></Section>
      <div className="my-1 rounded bg-brand-50 px-2 py-1 text-xs dark:bg-neutral-800">Price {fmt(a.price)} · ATR(14) {fmt(a.atr)}</div>
      <Section title="Support"><ZoneTable zones={a.levels.support} kind="support" /></Section>
      {f?.levels?.length > 0 && (
        <Section title={`Fibonacci (${f.direction} leg ${fmt(f.anchor_from)} → ${fmt(f.anchor_to)})`}>
          <div className="grid grid-cols-2 gap-x-2 text-[11px]">
            {f.levels.map((l: any) => <div key={`${l.kind}${l.ratio}`}>{l.kind === 'extension' ? 'ext' : 'ret'} {(l.ratio * 100).toFixed(1)}%: <b>{fmt(l.price)}</b>{l.confluence?.length ? ' ★' : ''}</div>)}
          </div>
        </Section>
      )}
      <Section title="Structure">
        <div className="text-xs">Daily: <b>{a.structure_daily.trend}</b> — {a.structure_daily.trend_reason}</div>
        {a.structure_weekly && <div className="text-xs">Weekly: <b>{a.structure_weekly.trend}</b> — {a.structure_weekly.trend_reason}</div>}
      </Section>
      <SourceTag source={a.sources.prices} asOf={a.as_of} />
    </div>
  )
}
