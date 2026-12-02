import { useState } from 'react'
import { api } from '../../api'
import { fmt, money } from '../../lib/chartmath'
import { useStore } from '../../store'
import type { Analysis } from '../../types'
import { Badge, KV, Section, SourceTag } from '../common'

export default function PlanTab({ a }: { a: Analysis }) {
  const s = useStore()
  const p = a.plan
  const [fills, setFills] = useState<Record<string, string>>({})
  const ccy = a.currency
  const recalc = async (body: Record<string, unknown>) => {
    const r = await api.plan(a.symbol, { capital: s.capital, risk_pct: s.riskPct, horizon: s.horizon, ...body })
    s.set({ analysis: { ...a, plan: r.plan, tracker: r.tracker } })
  }
  const taken = Object.fromEntries((a.tracker?.tranches ?? []).filter((t) => t.taken).map((t) => [t.name, t.entry]))
  return (
    <div data-testid="tab-plan">
      <div className="mb-2 grid grid-cols-3 gap-1 text-xs">
        <label>Capital<input type="number" className="w-full rounded border border-neutral-300 bg-transparent px-1 dark:border-neutral-700" value={s.capital} data-testid="plan-capital"
          onChange={(e) => s.set({ capital: Number(e.target.value) })} onBlur={() => recalc({})} /></label>
        <label>Risk %<input type="number" step={0.25} min={0.25} max={2} className="w-full rounded border border-neutral-300 bg-transparent px-1 dark:border-neutral-700" value={s.riskPct}
          data-testid="plan-risk" onChange={(e) => s.set({ riskPct: Math.min(2, Math.max(0.25, Number(e.target.value))) })} onBlur={() => recalc({})} /></label>
        <label>Horizon<select className="w-full rounded border border-neutral-300 bg-transparent dark:border-neutral-700" value={s.horizon ?? ''} data-testid="plan-horizon"
          onChange={(e) => { const h = e.target.value || null; s.set({ horizon: h }); recalc({ horizon: h }) }}>
          <option value="">auto ({p.horizon})</option><option>Swing</option><option>Positional</option><option>Long-term</option></select></label>
      </div>
      <Section title="Bias & thesis">
        <div className="text-xs"><Badge tone={p.status === 'trade' ? 'good' : 'warn'}>{p.status}</Badge> {p.bias} · {p.horizon} ({p.horizon_reason})</div>
        <ol className="mt-1 list-decimal pl-4 text-[11px]">{p.thesis.map((t) => <li key={t}>{t}</li>)}</ol>
        {p.no_trade_reasons.length > 0 && <ul className="mt-1 list-disc pl-4 text-[11px] text-amber-700">{p.no_trade_reasons.map((r) => <li key={r}>{r}</li>)}</ul>}
      </Section>
      {p.entries.length > 0 && (
        <>
          <Section title="Staggered entries">
            <table className="w-full text-[11px]"><thead><tr className="text-neutral-500"><th className="text-left">Tranche</th><th>Zone</th><th>Qty</th><th>Taken @</th></tr></thead><tbody>
              {p.entries.map((e) => (
                <tr key={e.name} className="border-t border-neutral-100 align-top dark:border-neutral-800">
                  <td className="py-1"><b>{e.name}</b> {Math.round(e.weight * 100)}%<div className="text-neutral-500">{e.condition} · {e.order_type}</div></td>
                  <td className="text-center">{fmt(e.zone_low)}–{fmt(e.zone_high)}</td><td className="text-center">{e.quantity}</td>
                  <td className="text-center">
                    <input className="w-16 rounded border border-neutral-300 bg-transparent px-1 dark:border-neutral-700" placeholder={taken[e.name] ? String(taken[e.name]) : 'fill'} value={fills[e.name] ?? ''}
                      onChange={(ev) => setFills({ ...fills, [e.name]: ev.target.value })} />
                    <button className="ml-1 text-brand-500" onClick={() => recalc({ taken: { ...taken, ...(fills[e.name] ? { [e.name]: Number(fills[e.name]) } : {}) } })}>mark</button>
                  </td>
                </tr>))}
            </tbody></table>
            <p className="mt-1 text-[10px] text-neutral-500">Never average down below the stop.</p>
          </Section>
          <Section title="Stop & size">
            <KV rows={[
              ['Stop', <span key="s" className="text-red-600">{fmt(p.stop)}</span>], ['Rule', String(p.stop_detail?.rule ?? '')],
              ['Reward:risk to first resistance', p.reward_risk_t1 ? `${p.reward_risk_t1.toFixed(2)}R` : '—'],
              ['Shares (total)', p.sizing?.shares], ['₹ at risk', money(p.sizing?.risk_amount, ccy)], ['Deployed', `${money(p.sizing?.deployed, ccy)} (${fmt(p.sizing?.deployed_pct, 1)}%)`],
              ['Gap-risk size', `${p.sizing?.gap_risk_shares} shares (95th pct gap ${fmt(p.sizing?.gap_95_pct)}%)`], ['Portfolio heat', `${fmt(p.sizing?.heat_pct)}% of ${fmt(p.sizing?.max_heat_pct, 0)}%`],
            ]} />
          </Section>
          <Section title="Staggered exits">
            <ul className="text-[11px]">{p.exits.map((x) => <li key={x.name}><b>{x.name}</b> {Math.round(x.weight * 100)}% @ {fmt(x.price)} — {x.rule}</li>)}</ul>
            <div className="mt-1 text-[11px]"><b>Time stop:</b> {p.time_stop}</div><div className="text-[11px]"><b>Thesis stop:</b> {p.thesis_stop}</div>
          </Section>
        </>
      )}
      {a.tracker && (
        <Section title="Live tracker">
          <div className="text-xs">Open qty {a.tracker.open_quantity} · unrealised {money(a.tracker.unrealised_pnl, ccy)} · next: {a.tracker.next_rule}</div>
          {a.tracker.alerts.map((al) => <div key={al.message} className="mt-1 rounded bg-amber-100 px-2 py-0.5 text-[11px] text-amber-900">{al.message}</div>)}
        </Section>
      )}
      <Section title="Calendar">
        <ul className="text-[11px]">{p.calendar.map((c) => <li key={c.date + c.event}>{c.date} — {c.event} {c.in_horizon && <Badge tone="warn">in horizon</Badge>}</li>)}</ul>
      </Section>
      <SourceTag source={a.sources.prices} asOf={a.as_of} />
    </div>
  )
}
