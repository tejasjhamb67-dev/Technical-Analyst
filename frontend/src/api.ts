import type { Analysis, HistoryResp, IndicatorResp, Instrument, Interval, Plan, Quote, SearchHit, Tracker } from './types'

const BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? ''

async function get<T>(path: string, params?: Record<string, string | number | boolean | undefined>): Promise<T> {
  const qs = params ? '?' + new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined).map(([k, v]) => [k, String(v)])).toString() : ''
  const r = await fetch(`${BASE}${path}${qs}`)
  if (!r.ok) throw new Error(`${r.status} ${(await r.text()).slice(0, 200)}`)
  return r.json() as Promise<T>
}

async function send<T>(method: string, path: string, body: unknown): Promise<T> {
  const r = await fetch(`${BASE}${path}`, { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  if (!r.ok) throw new Error(`${r.status} ${(await r.text()).slice(0, 200)}`)
  return r.json() as Promise<T>
}

const enc = encodeURIComponent

export const api = {
  search: (q: string) => get<SearchHit[]>('/api/search', { q }),
  resolve: (q: string) => get<Instrument & { market: string }>(`/api/resolve/${enc(q)}`),
  quote: (s: string) => get<Quote>(`/api/quote/${enc(s)}`),
  history: (s: string, interval: Interval, adjusted = true, limit = 5000) => get<HistoryResp>(`/api/history/${enc(s)}`, { interval, adjusted, limit }),
  indicators: (s: string, interval: Interval, columns: string[], params?: Record<string, unknown>) =>
    get<IndicatorResp>(`/api/indicators/${enc(s)}`, { interval, columns: columns.join(','), params: params ? JSON.stringify(params) : undefined }),
  analysis: (s: string, o: { capital?: number; risk_pct?: number; horizon?: string; params?: Record<string, unknown> } = {}) =>
    get<Analysis>(`/api/analysis/${enc(s)}`, { capital: o.capital, risk_pct: o.risk_pct, horizon: o.horizon, params: o.params ? JSON.stringify(o.params) : undefined }),
  plan: (s: string, body: Record<string, unknown>) => send<{ plan: Plan; tracker?: Tracker; as_of: string; source: string }>('POST', `/api/plan/${enc(s)}`, body),
  backtest: (s: string, years = 10) => get<any>(`/api/backtest/${enc(s)}`, { years, walk_forward: true }),
  drawings: (s: string) => get<any[]>(`/api/drawings/${enc(s)}`),
  saveDrawings: (s: string, d: unknown[]) => send<{ saved: number }>('PUT', `/api/drawings/${enc(s)}`, d),
  news: (s: string) => get<any>(`/api/news/${enc(s)}`),
  status: () => get<any>('/api/status'),
  reportUrl: (s: string, fmt: 'docx' | 'html') => `${BASE}/api/report/${enc(s)}?format=${fmt}`,
}

export type StreamMsg =
  | { type: 'hello'; symbol: string; market: string; live: boolean }
  | { type: 'tick'; quote: Quote; status: 'live' | 'delayed' }
  | { type: 'candle'; closed: boolean; candle: { interval: string; time: number; open: number; high: number; low: number; close: number; volume: number } }
  | { type: 'light'; price: number; zones: unknown[]; tracker?: Tracker }
  | { type: 'analysis'; score: number; verdict: string; confidence: string; as_of: string }
  | { type: 'status'; market: string; time: string }
  | { type: 'error'; detail: string }

export function openStream(symbol: string, intervals: string[], onMsg: (m: StreamMsg) => void): () => void {
  let closed = false
  let sock: WebSocket | null = null
  let retry = 1000
  const connect = () => {
    const proto = location.protocol === 'https:' ? 'wss' : 'ws'
    const host = BASE ? BASE.replace(/^https?:\/\//, '') : location.host
    sock = new WebSocket(`${proto}://${host}/ws/stream/${enc(symbol)}?intervals=${intervals.join(',')}`)
    sock.onmessage = (e) => { retry = 1000; onMsg(JSON.parse(e.data) as StreamMsg) }
    sock.onclose = () => { if (!closed) setTimeout(connect, (retry = Math.min(retry * 2, 30000))) }
  }
  connect()
  const ping = setInterval(() => sock?.readyState === 1 && sock.send('ping'), 25000)
  return () => { closed = true; clearInterval(ping); sock?.close() }
}
