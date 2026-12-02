// API types (subset of the backend's pydantic models used by the UI)
export type Interval = '1m' | '5m' | '15m' | '30m' | '1h' | '1d' | '1wk' | '1mo'
export const INTERVALS: Interval[] = ['1m', '5m', '15m', '30m', '1h', '1d', '1wk', '1mo']

export interface Candle { time: number; open: number; high: number; low: number; close: number; volume: number }
export interface HistoryResp { symbol: string; interval: Interval; source: string; as_of: string; adjusted: boolean; delayed: boolean; notes: string[]; candles: Candle[] }
export interface Quote { symbol: string; price: number; prev_close?: number; change?: number; change_pct?: number; time: string; source: string; delayed: boolean; as_of: string; status?: 'live' | 'delayed' | 'closed' }
export interface Instrument { symbol: string; name: string; exchange: string; kind: string; currency: string; timezone: string; benchmark?: string; sector?: string; sector_index?: string; fno?: boolean }
export interface SearchHit { symbol: string; name: string; exchange?: string }

export interface Point { time: number; value: number }
export interface Overlay {
  id: string; group: string; kind: 'line' | 'hline' | 'zone' | 'marker' | 'label' | 'polyline' | 'box' | 'cone'
  label: string; role: string; style: 'solid' | 'dashed' | 'dotted'; points: Point[]; price?: number; price2?: number
  time_from?: number; time_to?: number; shape?: string; explain: string; meta: Record<string, any>
}
export interface Component { key: string; name: string; family: string; weight: number; sub_score: number; contribution: number; inputs: Record<string, any>; explain: string; available: boolean }
export interface Score { total: number; verdict: string; confidence: string; confidence_reasons: string[]; components: Component[]; top_evidence: string[]; degraded: boolean }
export interface Zone { low: number; high: number; mid: number; score: number; kind: string; tools: string[]; distance_pct: number; distance_atr: number; touches: number }
export interface Pattern { name: string; key: string; direction: string; status: string; breakout_level: number; breakout_time?: number; volume_confirmed?: boolean; target: number; invalidation: number; reliability: Record<string, any>; explain: string; points: { time: number; price: number; label: string }[] }
export interface Tranche { name: string; weight: number; zone_low: number; zone_high: number; ref_price: number; condition: string; order_type: string; quantity: number }
export interface Exit { name: string; weight: number; price?: number; rule: string }
export interface Scenario { name: string; probability?: number; sample_size?: number; probability_source: string; trigger: string; trigger_level: number; path: string; targets: number[]; action: string }
export interface Cone { sessions: number; sigma_pct: number; low_1s: number; high_1s: number; low_2s: number; high_2s: number }
export interface Plan {
  status: string; direction: string; horizon: string; horizon_reason: string; bias: string; thesis: string[]; no_trade_reasons: string[]
  stop?: number; stop_detail: Record<string, any>; reward_risk_t1?: number; entries: Tranche[]; exits: Exit[]; sizing?: Record<string, any>
  time_stop: string; thesis_stop: string; scenarios: Scenario[]; cone: Cone[]; calendar: { date: string; event: string; in_horizon: boolean }[]; notes: string[]
}
export interface Tracker { price: number; tranches: { name: string; taken: boolean; quantity: number; entry?: number; pnl?: number; pnl_pct?: number }[]; open_quantity: number; unrealised_pnl: number; next_rule: string; alerts: { kind: string; message: string }[] }
export interface Analysis {
  symbol: string; name: string; exchange: string; currency: string; timezone: string; price: number; prev_close?: number; as_of: string; bar_time: string
  source: string; delayed: boolean; atr: number; indicators: Record<string, number | null>; score: Score; overlays: Overlay[]
  levels: { price: number; atr: number; support: Zone[]; resistance: Zone[] }; patterns: Pattern[]
  candles: { time: number; name: string; direction: string; near_zone?: string; confirmed?: boolean }[]
  divergences: { kind: string; indicator: string; t1: number; t2: number; price1: number; price2: number }[]
  relative_strength?: any; regime?: any; india?: any; seasonality?: any; structure_daily: any; structure_weekly?: any; fibonacci: any
  next_results_date?: string; sources: Record<string, string>; warnings: string[]; plan: Plan; tracker?: Tracker; market: string; instrument: Instrument
}
export interface IndicatorResp { symbol: string; interval: string; source: string; as_of: string; series: Record<string, [number, number | null][]> }
