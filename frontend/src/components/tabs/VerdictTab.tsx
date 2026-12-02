import { fmt } from '../../lib/chartmath'
import type { Analysis } from '../../types'
import { Badge, Section, signColor, SourceTag, verdictTone } from '../common'

export function Gauge({ value }: { value: number }) {
  const a = ((value + 100) / 200) * Math.PI
  const x = 60 - 34 * Math.cos(a), y = 60 - 34 * Math.sin(a)
  return (
    <svg viewBox="0 0 120 82" className="w-40" data-testid="score-gauge">
      <path d="M12 60 A48 48 0 0 1 108 60" fill="none" stroke="#e5e7eb" strokeWidth="10" />
      <path d="M12 60 A48 48 0 0 1 36 18.4" fill="none" stroke="#dc2626" strokeWidth="10" />
      <path d="M84 18.4 A48 48 0 0 1 108 60" fill="none" stroke="#16a34a" strokeWidth="10" />
      <line x1="60" y1="60" x2={x} y2={y} stroke="currentColor" strokeWidth="3" />
      <circle cx="60" cy="60" r="3" fill="currentColor" />
      <text x="60" y="80" textAnchor="middle" fontSize="15" fontWeight="700" fill="currentColor">{value > 0 ? '+' : ''}{value.toFixed(0)}</text>
    </svg>
  )
}

export default function VerdictTab({ a }: { a: Analysis }) {
  const sc = a.score
  return (
    <div data-testid="tab-verdict">
      <div className="flex items-center gap-3">
        <Gauge value={sc.total} />
        <div>
          <div className="text-lg font-semibold capitalize">{sc.verdict}</div>
          <Badge tone={verdictTone(sc.verdict)}>score {sc.total.toFixed(1)}</Badge> <Badge tone={sc.confidence === 'High' ? 'good' : sc.confidence === 'Low' ? 'warn' : 'info'}>{sc.confidence} confidence</Badge>
        </div>
      </div>
      <ul className="mb-2 mt-1 list-disc pl-4 text-[11px] text-neutral-600 dark:text-neutral-300">{sc.confidence_reasons.map((r) => <li key={r}>{r}</li>)}</ul>
      <Section title="Top evidence"><ol className="list-decimal pl-4 text-xs">{sc.top_evidence.map((e) => <li key={e}>{e}</li>)}</ol></Section>
      <Section title="Score breakdown">
        <table className="w-full text-[11px]" data-testid="score-table">
          <thead><tr className="text-neutral-500"><th className="text-left">Component</th><th>Wt</th><th>Sub</th><th>Contrib</th></tr></thead>
          <tbody>
            {sc.components.map((c) => (
              <tr key={c.key} className="border-t border-neutral-100 align-top dark:border-neutral-800" title={JSON.stringify(c.inputs)}>
                <td className="py-1 pr-1"><div className="font-medium">{c.name}{!c.available && <Badge tone="warn">n/a</Badge>}</div><div className="text-neutral-500">{c.explain}</div></td>
                <td className="text-center">{c.weight}</td>
                <td className={`text-center ${signColor(c.sub_score)}`}>{c.sub_score.toFixed(2)}</td>
                <td className={`text-center font-semibold ${signColor(c.contribution)}`}>{c.contribution.toFixed(1)}</td>
              </tr>
            ))}
            <tr className="border-t-2 border-neutral-300 font-semibold"><td>Total</td><td className="text-center">100</td><td /><td className={`text-center ${signColor(sc.total)}`}>{sc.total.toFixed(1)}</td></tr>
          </tbody>
        </table>
        <p className="mt-1 text-[10px] text-neutral-500">Hover a row for its raw inputs. Weights: config/scoring.yaml.</p>
      </Section>
      <Section title="Key indicators">
        <div className="grid grid-cols-3 gap-1 text-[11px]">
          {['rsi', 'adx', 'macd', 'atr', 'cmf', 'mfi', 'stoch_k', 'cci', 'hv20'].map((k) => <div key={k}><span className="text-neutral-500">{k}</span> {fmt(a.indicators[k] ?? null)}</div>)}
        </div>
      </Section>
      <SourceTag source={a.sources.prices} asOf={a.as_of} />
    </div>
  )
}
