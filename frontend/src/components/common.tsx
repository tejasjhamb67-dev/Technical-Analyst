import type { ReactNode } from 'react'
import { ago } from '../lib/chartmath'

export function SourceTag({ source, asOf, className = '' }: { source?: string; asOf?: string; className?: string }) {
  return <div className={`text-[10px] text-neutral-500 ${className}`} data-testid="source-tag">Source: {source ?? '—'} · as of {ago(asOf)}</div>
}

export function Section({ title, children, right }: { title: string; children: ReactNode; right?: ReactNode }) {
  return (
    <section className="mb-3">
      <div className="mb-1 flex items-center justify-between"><h3 className="text-xs font-semibold uppercase tracking-wide text-brand-600 dark:text-brand-100">{title}</h3>{right}</div>
      {children}
    </section>
  )
}

export function KV({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <table className="w-full text-xs"><tbody>
      {rows.map(([k, v]) => <tr key={k} className="border-b border-neutral-100 dark:border-neutral-800"><td className="py-0.5 pr-2 text-neutral-500">{k}</td><td className="py-0.5 text-right font-medium">{v}</td></tr>)}
    </tbody></table>
  )
}

export const signColor = (v?: number | null) => (v === undefined || v === null ? '' : v > 0 ? 'text-green-600' : v < 0 ? 'text-red-600' : '')

export function Badge({ children, tone = 'neutral' }: { children: ReactNode; tone?: 'neutral' | 'good' | 'bad' | 'warn' | 'info' }) {
  const c = { neutral: 'bg-neutral-100 text-neutral-700 dark:bg-neutral-800 dark:text-neutral-200', good: 'bg-green-100 text-green-800', bad: 'bg-red-100 text-red-800',
    warn: 'bg-amber-100 text-amber-800', info: 'bg-brand-100 text-brand-700' }[tone]
  return <span className={`inline-block rounded px-1.5 py-0.5 text-[10px] font-semibold ${c}`}>{children}</span>
}

export function verdictTone(v: string): 'good' | 'bad' | 'neutral' {
  return v.includes('bullish') ? 'good' : v.includes('bearish') ? 'bad' : 'neutral'
}
