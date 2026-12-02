import { fmt } from '../../lib/chartmath'
import type { Analysis } from '../../types'
import { Section, SourceTag } from '../common'

const tone: Record<string, string> = { Bull: 'border-green-500', Base: 'border-neutral-400', Bear: 'border-red-500' }

export default function ScenariosTab({ a }: { a: Analysis }) {
  const p = a.plan
  return (
    <div data-testid="tab-scenarios">
      {p.scenarios.map((sc) => (
        <div key={sc.name} className={`mb-2 rounded border-l-4 ${tone[sc.name]} bg-neutral-50 p-2 text-xs dark:bg-neutral-900`}>
          <div className="flex justify-between"><b>{sc.name}</b><span>{sc.probability === null || sc.probability === undefined ? 'probability pending backtest' : `${(sc.probability * 100).toFixed(0)}% (n=${sc.sample_size})`}</span></div>
          <div><b>Trigger:</b> {sc.trigger}</div><div><b>Path:</b> {sc.path}</div>
          <div><b>Targets:</b> {sc.targets.map((t) => fmt(t)).join(', ')}</div><div><b>Tranches:</b> {sc.action}</div>
          <div className="text-[10px] text-neutral-500">Probability source: {sc.probability_source}</div>
        </div>
      ))}
      <Section title="Expected ranges (volatility cone)">
        <table className="w-full text-[11px]"><thead><tr className="text-neutral-500"><th className="text-left">Sessions</th><th>1σ</th><th>±1σ range</th><th>±2σ range</th></tr></thead><tbody>
          {p.cone.map((c) => <tr key={c.sessions} className="border-t border-neutral-100 dark:border-neutral-800"><td>{c.sessions}</td><td className="text-center">{c.sigma_pct.toFixed(1)}%</td>
            <td className="text-center">{fmt(c.low_1s)}–{fmt(c.high_1s)}</td><td className="text-center">{fmt(c.low_2s)}–{fmt(c.high_2s)}</td></tr>)}
        </tbody></table>
        <p className="text-[10px] text-neutral-500">1σ ≈ price × σ_daily × √n, from 60-day log-return volatility. Drawn as the cone on the chart.</p>
      </Section>
      <SourceTag source={a.sources.prices} asOf={a.as_of} />
    </div>
  )
}
