import { useStore } from '../store'
import BacktestTab from './tabs/BacktestTab'
import ContextTab from './tabs/ContextTab'
import LevelsTab from './tabs/LevelsTab'
import PatternsTab from './tabs/PatternsTab'
import PlanTab from './tabs/PlanTab'
import ScenariosTab from './tabs/ScenariosTab'
import VerdictTab from './tabs/VerdictTab'

const TABS = [['verdict', 'Verdict'], ['levels', 'Levels'], ['patterns', 'Patterns & Signals'], ['plan', 'Plan'], ['scenarios', 'Scenarios'], ['backtest', 'Backtest'], ['context', 'Context']] as const

export default function RightPanel() {
  const s = useStore()
  const a = s.analysis
  return (
    <aside className="flex w-[25rem] shrink-0 flex-col border-l border-neutral-200 dark:border-neutral-800" data-testid="right-panel">
      <nav className="flex flex-wrap gap-0.5 border-b border-neutral-200 p-1 text-xs dark:border-neutral-800">
        {TABS.map(([k, label]) => (
          <button key={k} onClick={() => s.set({ tab: k })} data-testid={`tab-btn-${k}`}
            className={`rounded px-2 py-1 ${s.tab === k ? 'bg-brand-500 text-white' : 'hover:bg-neutral-100 dark:hover:bg-neutral-800'}`}>{label}</button>
        ))}
      </nav>
      <div className="min-h-0 flex-1 overflow-y-auto p-2">
        {s.loading && !a && <p className="text-xs text-neutral-500">Running analysis…</p>}
        {s.analysisError && <p className="text-xs text-red-600">Analysis failed: {s.analysisError}</p>}
        {a && (
          <>
            {s.tab === 'verdict' && <VerdictTab a={a} />}
            {s.tab === 'levels' && <LevelsTab a={a} />}
            {s.tab === 'patterns' && <PatternsTab a={a} />}
            {s.tab === 'plan' && <PlanTab a={a} />}
            {s.tab === 'scenarios' && <ScenariosTab a={a} />}
            {s.tab === 'backtest' && <BacktestTab a={a} />}
            {s.tab === 'context' && <ContextTab a={a} />}
          </>
        )}
      </div>
    </aside>
  )
}
