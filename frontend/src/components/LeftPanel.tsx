import { OVERLAYS, PANES, useStore, type OverlayKey, type PaneKey } from '../store'

const PARAMS: { key: string; label: string; def: number }[] = [
  { key: 'rsi', label: 'RSI', def: 14 }, { key: 'macd_fast', label: 'MACD fast', def: 12 }, { key: 'macd_slow', label: 'MACD slow', def: 26 },
  { key: 'macd_signal', label: 'MACD signal', def: 9 }, { key: 'adx', label: 'ADX', def: 14 }, { key: 'stoch_n', label: 'Stoch %K', def: 14 },
  { key: 'bb_n', label: 'Bollinger n', def: 20 }, { key: 'bb_k', label: 'Bollinger k', def: 2 }, { key: 'st_period', label: 'Supertrend n', def: 10 },
  { key: 'st_mult', label: 'Supertrend ×', def: 3 }, { key: 'atr', label: 'ATR', def: 14 },
]

export default function LeftPanel() {
  const s = useStore()
  const move = (i: number, d: number) => {
    const p = [...s.panes]
    const j = i + d
    if (j < 0 || j >= p.length) return
    ;[p[i], p[j]] = [p[j], p[i]]
    s.setPanes(p)
  }
  return (
    <aside className="w-52 shrink-0 overflow-y-auto border-r border-neutral-200 p-2 text-xs dark:border-neutral-800" data-testid="left-panel">
      <h3 className="mb-1 font-semibold uppercase tracking-wide text-brand-600 dark:text-brand-100">Overlays</h3>
      {(Object.keys(OVERLAYS) as OverlayKey[]).map((k) => (
        <label key={k} className="flex cursor-pointer items-center gap-1.5 py-0.5">
          <input type="checkbox" checked={s.overlays[k]} onChange={() => s.toggleOverlay(k)} data-testid={`ov-${k}`} /> {OVERLAYS[k]}
        </label>
      ))}
      <h3 className="mb-1 mt-3 font-semibold uppercase tracking-wide text-brand-600 dark:text-brand-100">Indicator panes</h3>
      {s.panes.map((p, i) => (
        <div key={p} className="flex items-center gap-1 py-0.5">
          <span className="flex-1">{PANES[p]}</span>
          <button onClick={() => move(i, -1)} aria-label="up">▲</button><button onClick={() => move(i, 1)} aria-label="down">▼</button>
          <button onClick={() => s.setPanes(s.panes.filter((x) => x !== p))} className="text-red-600" aria-label="remove">✕</button>
        </div>
      ))}
      <select className="mt-1 w-full rounded border border-neutral-300 bg-transparent p-0.5 dark:border-neutral-700" value="" data-testid="add-pane"
        onChange={(e) => e.target.value && s.setPanes([...s.panes, e.target.value as PaneKey])}>
        <option value="">+ add pane…</option>
        {(Object.keys(PANES) as PaneKey[]).filter((p) => !s.panes.includes(p)).map((p) => <option key={p} value={p}>{PANES[p]}</option>)}
      </select>
      <h3 className="mb-1 mt-3 font-semibold uppercase tracking-wide text-brand-600 dark:text-brand-100">Parameters</h3>
      {PARAMS.map((p) => (
        <label key={p.key} className="flex items-center justify-between py-0.5">
          {p.label}
          <input type="number" step={p.key.includes('mult') || p.key === 'bb_k' ? 0.5 : 1} className="w-14 rounded border border-neutral-300 bg-transparent px-1 dark:border-neutral-700"
            value={(s.params[p.key] as number | undefined) ?? p.def}
            onChange={(e) => { const v = Number(e.target.value); if (v > 0) s.setParam(p.key, v) }} />
        </label>
      ))}
      <button className="mt-1 text-brand-500 underline" onClick={() => s.set({ params: {} })}>reset to defaults</button>
    </aside>
  )
}
