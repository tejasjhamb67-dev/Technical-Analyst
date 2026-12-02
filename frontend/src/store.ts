import { create } from 'zustand'
import type { Analysis, Interval, Quote } from './types'

export type ChartType = 'candles' | 'bars' | 'line' | 'heikin'
export const OVERLAYS = {
  ma: 'Moving averages', bb: 'Bollinger', kc: 'Keltner', ichimoku: 'Ichimoku', supertrend: 'Supertrend', vwap: 'VWAP / anchored VWAPs',
  fib: 'Auto Fibonacci', zones: 'Support / resistance', trendlines: 'Trendlines & channels', patterns: 'Patterns', candles: 'Candle signals',
  divergence: 'Divergences', structure: 'Swing structure', vprofile: 'Volume profile', plan: 'Plan levels', cone: 'Scenario cone', trades: 'Backtest trades',
} as const
export type OverlayKey = keyof typeof OVERLAYS
export const PANES = { volume: 'Volume', rsi: 'RSI', macd: 'MACD', adx: 'ADX / DMI', stoch: 'Stochastic', obv: 'OBV', rs: 'RS vs benchmark' } as const
export type PaneKey = keyof typeof PANES

const load = <T,>(k: string, d: T): T => { try { const v = localStorage.getItem(k); return v ? (JSON.parse(v) as T) : d } catch { return d } }
const save = (k: string, v: unknown) => { try { localStorage.setItem(k, JSON.stringify(v)) } catch { /* private mode */ } }

interface State {
  symbol: string; interval: Interval; chartType: ChartType; logScale: boolean; dark: boolean; asTraded: boolean
  overlays: Record<OverlayKey, boolean>; panes: PaneKey[]; params: Record<string, number | number[]>
  analysis: Analysis | null; analysisError: string | null; loading: boolean; quote: Quote | null; streamStatus: string
  capital: number; riskPct: number; horizon: string | null; watchlist: string[]; layout: 1 | 2 | 4; tab: string
  backtest: any | null; explain: { title: string; text: string } | null
  liveCandle: { symbol: string; candle: { interval: string; time: number; open: number; high: number; low: number; close: number; volume: number } } | null
  set: (p: Partial<State>) => void
  toggleOverlay: (k: OverlayKey) => void
  setPanes: (p: PaneKey[]) => void
  setParam: (k: string, v: number | number[]) => void
}

export const useStore = create<State>((set, get) => ({
  symbol: new URLSearchParams(location.search).get('symbol') ?? load('ta.symbol', 'RELIANCE.NS'),
  interval: (new URLSearchParams(location.search).get('interval') as Interval | null) ?? load('ta.interval', '1d'), chartType: 'candles', logScale: false,
  dark: load('ta.dark', false), asTraded: false,
  overlays: load('ta.overlays', { ma: true, bb: false, kc: false, ichimoku: false, supertrend: false, vwap: false, fib: true, zones: true, trendlines: true,
    patterns: true, candles: true, divergence: true, structure: false, vprofile: true, plan: true, cone: true, trades: false }),
  panes: load('ta.panes', ['volume', 'rsi', 'macd']), params: load('ta.params', {}),
  analysis: null, analysisError: null, loading: false, quote: null, streamStatus: 'connecting',
  capital: load('ta.capital', 1000000), riskPct: load('ta.risk', 1), horizon: null,
  watchlist: load('ta.watchlist', ['RELIANCE.NS', 'TCS.NS', 'HDFCBANK.NS', 'INFY.NS', '^NSEI', 'AAPL']), layout: 1, tab: 'verdict',
  backtest: null, explain: null, liveCandle: null,
  set: (p) => {
    set(p)
    if (p.symbol) save('ta.symbol', p.symbol)
    if (p.interval) save('ta.interval', p.interval)
    if (p.dark !== undefined) save('ta.dark', p.dark)
    if (p.watchlist) save('ta.watchlist', p.watchlist)
    if (p.capital) save('ta.capital', p.capital)
    if (p.riskPct) save('ta.risk', p.riskPct)
  },
  toggleOverlay: (k) => { const o = { ...get().overlays, [k]: !get().overlays[k] }; set({ overlays: o }); save('ta.overlays', o) },
  setPanes: (p) => { set({ panes: p }); save('ta.panes', p) },
  setParam: (k, v) => { const p = { ...get().params, [k]: v }; set({ params: p }); save('ta.params', p) },
}))
