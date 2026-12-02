import {
  BarSeries, CandlestickSeries, createChart, createSeriesMarkers, CrosshairMode, HistogramSeries, LineSeries, LineStyle, PriceScaleMode,
  type IChartApi, type ISeriesApi, type MouseEventParams, type SeriesType, type Time, type UTCTimestamp,
} from 'lightweight-charts'
import { useEffect, useMemo, useRef, useState } from 'react'
import { api } from '../api'
import { anchoredVwap, distToSegment, fmt, futureTimes, heikinAshi } from '../lib/chartmath'
import { useStore, type PaneKey } from '../store'
import type { Candle, HistoryResp, Interval } from '../types'
import { drawingIdOf, drawingShapes, loadLocal, moveDrawing, pointsNeeded, saveLocal, type Drawing, type DrawingType } from './drawings'
import { OverlayPrimitive, type Shape } from './OverlayPrimitive'
import { buildShapes, DARK, LIGHT, type Palette } from './shapes'
import { crosshairBus } from './sync'

const OVERLAY_COLS: Record<string, string[]> = {
  ma: ['sma20', 'sma50', 'sma200', 'ema20'], bb: ['bb_upper', 'bb_mid', 'bb_lower'], kc: ['kc_upper', 'kc_mid', 'kc_lower'],
  ichimoku: ['ichi_tenkan', 'ichi_kijun', 'ichi_span_a', 'ichi_span_b', 'ichi_chikou'], supertrend: ['supertrend', 'supertrend_dir'], vwap: ['vwap'],
}
const PANE_COLS: Record<PaneKey, string[]> = {
  volume: [], rsi: ['rsi'], macd: ['macd', 'macd_signal', 'macd_hist'], adx: ['adx', 'plus_di', 'minus_di'], stoch: ['stoch_k', 'stoch_d'], obv: ['obv'], rs: ['rs'],
}
const LINE_COLORS: Record<string, string> = {
  sma20: '#f59e0b', sma50: '#2563eb', sma200: '#111827', ema20: '#db2777', bb_upper: '#7c3aed', bb_mid: '#a78bfa', bb_lower: '#7c3aed',
  kc_upper: '#0d9488', kc_mid: '#5eead4', kc_lower: '#0d9488', ichi_tenkan: '#2563eb', ichi_kijun: '#dc2626', ichi_span_a: '#16a34a', ichi_span_b: '#ef4444',
  ichi_chikou: '#9ca3af', vwap: '#ea580c', rsi: '#7c3aed', macd: '#2563eb', macd_signal: '#f59e0b', adx: '#111827', plus_di: '#16a34a', minus_di: '#dc2626',
  stoch_k: '#2563eb', stoch_d: '#f59e0b', obv: '#0d9488', rs: '#7c3aed',
}

function fmtTime(tz: string, intraday: boolean) {
  const f = new Intl.DateTimeFormat('en-IN', intraday ? { timeZone: tz, day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false }
    : { timeZone: tz, day: '2-digit', month: 'short', year: '2-digit' })
  return (t: Time) => f.format(new Date((t as number) * 1000))
}

interface Props { symbol: string; interval: Interval; compact?: boolean; tz?: string; syncId?: string }

export default function ChartView({ symbol, interval, compact = false, tz = 'Asia/Kolkata', syncId }: Props) {
  const s = useStore()
  const el = useRef<HTMLDivElement>(null)
  const chartRef = useRef<IChartApi | null>(null)
  const mainRef = useRef<ISeriesApi<SeriesType> | null>(null)
  const primRef = useRef<OverlayPrimitive | null>(null)
  const drawPrimRef = useRef<OverlayPrimitive | null>(null)
  const timesRef = useRef<number[]>([])
  const [hist, setHist] = useState<HistoryResp | null>(null)
  const [ind, setInd] = useState<Record<string, Map<number, number>>>({})
  const [err, setErr] = useState<string | null>(null)
  const [tip, setTip] = useState<{ x: number; y: number; lines: string[] } | null>(null)
  const [tool, setTool] = useState<DrawingType | null>(null)
  const [drawings, setDrawings] = useState<Drawing[]>(() => loadLocal(symbol))
  const [selected, setSelected] = useState<string | null>(null)
  const pending = useRef<[number, number][]>([])
  const palette: Palette = s.dark ? DARK : LIGHT
  const analysis = compact ? null : s.analysis && s.analysis.symbol === symbol ? s.analysis : null
  const panes: PaneKey[] = compact ? ['volume'] : s.panes
  const overlays = compact ? { ...s.overlays, fib: false, patterns: false, divergence: false, plan: false, cone: false, trades: false, structure: false } : s.overlays

  const columns = useMemo(() => {
    const cols = new Set<string>()
    for (const [k, v] of Object.entries(OVERLAY_COLS)) if (overlays[k as keyof typeof overlays]) v.forEach((c) => cols.add(c))
    for (const p of panes) PANE_COLS[p].forEach((c) => cols.add(c))
    return [...cols]
  }, [overlays, panes])

  // ---------------- data ----------------
  useEffect(() => {
    let live = true
    setErr(null)
    api.history(symbol, interval, !s.asTraded).then((h) => live && setHist(h)).catch((e) => live && setErr(String(e)))
    if (!compact) {
      api.drawings(symbol).then((d) => { if (live && d.length) { setDrawings(d as Drawing[]); saveLocal(symbol, d as Drawing[]) } }).catch(() => undefined)
      setDrawings(loadLocal(symbol))
    }
    return () => { live = false }
  }, [symbol, interval, s.asTraded, compact])

  useEffect(() => {
    let live = true
    if (!columns.length) { setInd({}); return }
    api.indicators(symbol, interval, columns, Object.keys(s.params).length ? s.params : undefined).then((r) => {
      if (!live) return
      const m: Record<string, Map<number, number>> = {}
      for (const [k, arr] of Object.entries(r.series)) m[k] = new Map(arr.filter(([, v]) => v !== null) as [number, number][])
      setInd(m)
    }).catch(() => live && setInd({}))
    return () => { live = false }
  }, [symbol, interval, columns.join(','), JSON.stringify(s.params)])

  // ---------------- chart ----------------
  useEffect(() => {
    if (!el.current || !hist) return
    const intraday = ['1m', '5m', '15m', '30m', '1h'].includes(interval)
    const p = palette
    const chart = createChart(el.current, {
      autoSize: true,
      layout: { background: { color: p.bg }, textColor: p.text, attributionLogo: true, fontSize: 11, panes: { separatorColor: p.grid } },
      grid: { vertLines: { color: p.grid }, horzLines: { color: p.grid } },
      crosshair: { mode: CrosshairMode.Normal },
      rightPriceScale: { mode: s.logScale ? PriceScaleMode.Logarithmic : PriceScaleMode.Normal, borderColor: p.grid },
      timeScale: { timeVisible: intraday, borderColor: p.grid, rightOffset: 8, tickMarkFormatter: (t: Time) => fmtTime(tz, intraday)(t) },
      localization: { timeFormatter: fmtTime(tz, intraday) },
    })
    chartRef.current = chart
    const candles: Candle[] = s.chartType === 'heikin' ? heikinAshi(hist.candles) : hist.candles
    const future = futureTimes(candles[candles.length - 1]?.time ?? 0, interval, 70)
    timesRef.current = [...candles.map((c) => c.time), ...future]
    let main: ISeriesApi<SeriesType>
    const up = p.up, down = p.down
    if (s.chartType === 'line') {
      main = chart.addSeries(LineSeries, { color: p.info, lineWidth: 2 })
      main.setData([...candles.map((c) => ({ time: c.time as UTCTimestamp, value: c.close })), ...future.map((t) => ({ time: t as UTCTimestamp }))])
    } else {
      main = s.chartType === 'bars' ? chart.addSeries(BarSeries, { upColor: up, downColor: down })
        : chart.addSeries(CandlestickSeries, { upColor: up, downColor: down, borderUpColor: up, borderDownColor: down, wickUpColor: up, wickDownColor: down })
      main.setData([...candles.map((c) => ({ time: c.time as UTCTimestamp, open: c.open, high: c.high, low: c.low, close: c.close })),
        ...future.map((t) => ({ time: t as UTCTimestamp }))])
    }
    mainRef.current = main
    const line = (col: string, pane = 0, opts: Record<string, unknown> = {}, shift = 0) => {
      const m = ind[col]
      if (!m) return null
      const sr = chart.addSeries(LineSeries, { color: LINE_COLORS[col] ?? p.info, lineWidth: 1, priceLineVisible: false, lastValueVisible: pane > 0, crosshairMarkerVisible: false, ...opts }, pane)
      const times = timesRef.current
      const data: { time: UTCTimestamp; value: number }[] = []
      times.forEach((t, i) => {
        const src = times[i - shift]
        if (src === undefined) return
        const v = m.get(src)
        if (v !== undefined) data.push({ time: t as UTCTimestamp, value: v })
      })
      sr.setData(data)
      return sr
    }
    if (overlays.ma) OVERLAY_COLS.ma.forEach((c) => line(c))
    if (overlays.bb) OVERLAY_COLS.bb.forEach((c) => line(c, 0, { lineStyle: c === 'bb_mid' ? LineStyle.Dotted : LineStyle.Solid }))
    if (overlays.kc) OVERLAY_COLS.kc.forEach((c) => line(c, 0, { lineStyle: c === 'kc_mid' ? LineStyle.Dotted : LineStyle.Solid }))
    if (overlays.ichimoku) {
      line('ichi_tenkan'); line('ichi_kijun'); line('ichi_span_a', 0, {}, 26); line('ichi_span_b', 0, {}, 26); line('ichi_chikou', 0, { lineStyle: LineStyle.Dotted }, -26)
    }
    if (overlays.supertrend && ind.supertrend) line('supertrend', 0, { lineWidth: 2, color: '#0ea5e9' })
    if (overlays.vwap) {
      if (intraday) line('vwap', 0, { lineWidth: 2 })
      const last = hist.candles.slice(-252)
      if (last.length) {
        const hi = last.reduce((a, b) => (b.high > a.high ? b : a)), lo = last.reduce((a, b) => (b.low < a.low ? b : a))
        for (const [anchor, color] of [[hi.time, '#ea580c'], [lo.time, '#0891b2']] as const) {
          const sr = chart.addSeries(LineSeries, { color, lineWidth: 1, lineStyle: LineStyle.Dashed, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false })
          sr.setData(anchoredVwap(hist.candles, anchor).map((q) => ({ time: q.time as UTCTimestamp, value: q.value })))
        }
      }
    }
    // panes
    let pane = 1
    for (const pk of panes) {
      if (pk === 'volume') {
        const v = chart.addSeries(HistogramSeries, { priceFormat: { type: 'volume' }, priceLineVisible: false }, pane)
        v.setData(hist.candles.map((c) => ({ time: c.time as UTCTimestamp, value: c.volume, color: c.close >= c.open ? `${up}88` : `${down}88` })))
      } else if (pk === 'macd') {
        const h = ind.macd_hist
        if (h) {
          const hs = chart.addSeries(HistogramSeries, { priceLineVisible: false, lastValueVisible: false }, pane)
          // only bars inside the candle range: extra history would widen the shared time scale
          const first = candles[0]?.time ?? 0
          hs.setData([...h.entries()].filter(([t]) => t >= first).map(([t, v]) => ({ time: t as UTCTimestamp, value: v, color: v >= 0 ? `${up}99` : `${down}99` })))
        }
        line('macd', pane); line('macd_signal', pane)
      } else {
        for (const c of PANE_COLS[pk]) {
          const sr = line(c, pane, { lineWidth: c === 'adx' ? 2 : 1 })
          if (sr && c === 'rsi') { sr.createPriceLine({ price: 70, color: p.down, lineStyle: LineStyle.Dashed, lineWidth: 1, axisLabelVisible: false, title: '' }); sr.createPriceLine({ price: 30, color: p.up, lineStyle: LineStyle.Dashed, lineWidth: 1, axisLabelVisible: false, title: '' }) }
          if (sr && c === 'stoch_k') { sr.createPriceLine({ price: 80, color: p.down, lineStyle: LineStyle.Dashed, lineWidth: 1, axisLabelVisible: false, title: '' }); sr.createPriceLine({ price: 20, color: p.up, lineStyle: LineStyle.Dashed, lineWidth: 1, axisLabelVisible: false, title: '' }) }
          if (sr && c === 'adx') sr.createPriceLine({ price: 25, color: p.neutral, lineStyle: LineStyle.Dotted, lineWidth: 1, axisLabelVisible: false, title: '' })
        }
      }
      pane++
    }
    // main pane gets ~3× the space of each indicator pane (stretch factors are relative)
    const sizePanes = () => chart.panes().forEach((pn, i) => pn.setStretchFactor(i === 0 ? Math.max(3, panes.length * 2) : 1))
    sizePanes()
    const raf = requestAnimationFrame(sizePanes)
    // overlays + drawings
    const prim = new OverlayPrimitive(() => timesRef.current, 'normal')
    const dprim = new OverlayPrimitive(() => timesRef.current, 'top')
    main.attachPrimitive(prim)
    main.attachPrimitive(dprim)
    primRef.current = prim
    drawPrimRef.current = dprim
    const built = buildShapes(analysis, overlays, hist.candles, p, s.backtest && s.backtest.symbol === symbol ? s.backtest : null)
    prim.setShapes(built.shapes)
    const markers = createSeriesMarkers(main, built.markers)
    // initial range
    const n = hist.candles.length
    chart.timeScale().setVisibleLogicalRange({ from: Math.max(0, n - (compact ? 150 : 240)), to: n + (compact ? 8 : interval === '1d' ? 45 : 15) })

    // crosshair tooltip + sync
    const onMove = (param: MouseEventParams<Time>) => {
      if (!param.time || !param.point) { setTip(null); return }
      const t = param.time as number
      const c = hist.candles.find((k) => k.time === t)
      const lines = c ? [fmtTime(tz, intraday)(param.time), `O ${fmt(c.open)}  H ${fmt(c.high)}  L ${fmt(c.low)}  C ${fmt(c.close)}`, `Vol ${c.volume.toLocaleString('en-IN')}`] : []
      for (const [k, m] of Object.entries(ind)) { const v = m.get(t); if (v !== undefined && k !== 'supertrend_dir') lines.push(`${k} ${fmt(v)}`) }
      setTip(lines.length ? { x: param.point.x, y: param.point.y, lines: lines.slice(0, 14) } : null)
      if (syncId && param.sourceEvent) crosshairBus.emit(syncId, symbol, t)
    }
    chart.subscribeCrosshairMove(onMove)
    const offSync = syncId ? crosshairBus.on(syncId, symbol, (t) => {
      const c = hist.candles.find((k) => k.time >= t)
      if (c) chart.setCrosshairPosition(c.close, c.time as UTCTimestamp, main)
    }) : () => undefined

    return () => { cancelAnimationFrame(raf); offSync(); chart.unsubscribeCrosshairMove(onMove); markers.detach(); chart.remove(); chartRef.current = null; mainRef.current = null }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hist, ind, s.chartType, s.logScale, s.dark, JSON.stringify(overlays), panes.join(','), analysis, s.backtest, compact])

  // ---------------- drawings render + persistence ----------------
  useEffect(() => {
    const dp = drawPrimRef.current
    if (!dp) return
    const sh: Shape[] = drawings.flatMap((d) => drawingShapes(d, '#1d4ed8'))
    dp.selected = selected
    dp.setShapes(sh)
  }, [drawings, selected, hist, ind, analysis, s.chartType, s.dark, s.logScale])

  const persist = (d: Drawing[]) => { setDrawings(d); saveLocal(symbol, d); api.saveDrawings(symbol, d).catch(() => undefined) }

  // ---------------- live candles ----------------
  const live = useStore((st) => st.liveCandle)
  useEffect(() => {
    if (!live || !mainRef.current || live.symbol !== symbol || live.candle.interval !== interval) return
    const c = live.candle
    try {
      if (s.chartType === 'line') mainRef.current.update({ time: c.time as UTCTimestamp, value: c.close })
      else mainRef.current.update({ time: c.time as UTCTimestamp, open: c.open, high: c.high, low: c.low, close: c.close })
    } catch { /* update older than last bar: ignore */ }
  }, [live, symbol, interval, s.chartType])

  // ---------------- interaction ----------------
  const hit = (x: number, y: number): { id: string; drawing: boolean } | null => {
    const dp = drawPrimRef.current, pp = primRef.current
    for (const [prim, isDrawing] of [[dp, true], [pp, false]] as const) {
      if (!prim) continue
      for (const sh of [...prim.shapes].reverse()) {
        if (sh.type === 'segment') {
          const xa = prim.x(sh.a[0]), xb = prim.x(sh.b[0]), ya = prim.y(sh.a[1]), yb = prim.y(sh.b[1])
          if (xa !== null && xb !== null && ya !== null && yb !== null && distToSegment(x, y, xa, ya, xb, yb) < 6) return { id: sh.id, drawing: isDrawing }
        } else if (sh.type === 'hline') {
          const yy = prim.y(sh.price), x0 = sh.t0 !== undefined ? prim.x(sh.t0) ?? 0 : 0
          if (yy !== null && Math.abs(yy - y) < 5 && x >= x0) return { id: sh.id, drawing: isDrawing }
        } else if (sh.type === 'zone' || sh.type === 'box') {
          const [p0, p1] = sh.type === 'zone' ? [sh.p0, sh.p1] : [sh.a[1], sh.b[1]]
          const y0 = prim.y(Math.max(p0, p1)), y1 = prim.y(Math.min(p0, p1))
          const x0 = prim.x(sh.type === 'zone' ? sh.t0 : Math.min(sh.a[0], sh.b[0])) ?? 0
          const x1 = sh.type === 'box' ? prim.x(Math.max(sh.a[0], sh.b[0])) ?? 1e9 : 1e9
          if (y0 !== null && y1 !== null && y >= y0 - 2 && y <= y1 + 2 && x >= x0 && x <= x1) return { id: sh.id, drawing: isDrawing }
        } else if (sh.type === 'polyline') {
          for (let i = 1; i < sh.pts.length; i++) {
            const xa = prim.x(sh.pts[i - 1][0]), xb = prim.x(sh.pts[i][0]), ya = prim.y(sh.pts[i - 1][1]), yb = prim.y(sh.pts[i][1])
            if (xa !== null && xb !== null && ya !== null && yb !== null && distToSegment(x, y, xa, ya, xb, yb) < 6) return { id: sh.id, drawing: isDrawing }
          }
        }
      }
    }
    return null
  }

  const onClick = (e: React.MouseEvent<HTMLDivElement>) => {
    if (compact || dragging.current?.moved) return
    const rect = el.current!.getBoundingClientRect()
    const x = e.clientX - rect.left, y = e.clientY - rect.top
    const prim = primRef.current
    if (!prim) return
    if (tool) {
      const t = prim.timeAt(x), p = prim.priceAt(y)
      if (t === null || p === null) return
      pending.current.push([t, p])
      if (pending.current.length >= pointsNeeded(tool)) {
        persist([...drawings, { id: `d${Date.now()}`, type: tool, points: pending.current }])
        pending.current = []
        setTool(null)
      }
      return
    }
    const h = hit(x, y)
    if (!h) { setSelected(null); return }
    if (h.drawing) { setSelected(drawingIdOf(h.id)); return }
    setSelected(null)
    const ex = buildShapes(analysis, overlays, hist?.candles ?? [], palette).explain[h.id]
    if (ex) s.set({ explain: ex })
  }

  const dragging = useRef<{ id: string; handle: number | 'all'; t: number; p: number; moved: boolean } | null>(null)
  const onDown = (e: React.MouseEvent<HTMLDivElement>) => {
    if (!selected || tool || compact) return
    const rect = el.current!.getBoundingClientRect()
    const x = e.clientX - rect.left, y = e.clientY - rect.top
    const h = hit(x, y)
    if (!h || drawingIdOf(h.id) !== selected) return
    const prim = primRef.current!
    const d = drawings.find((q) => q.id === selected)!
    let handle: number | 'all' = 'all'
    d.points.forEach(([t, p], i) => { const hx = prim.x(t), hy = prim.y(p); if (hx !== null && hy !== null && Math.hypot(hx - x, hy - y) < 8) handle = i })
    dragging.current = { id: selected, handle, t: prim.timeAt(x) ?? 0, p: prim.priceAt(y) ?? 0, moved: false }
    chartRef.current?.applyOptions({ handleScroll: false, handleScale: false })
  }
  const onMoveDrag = (e: React.MouseEvent<HTMLDivElement>) => {
    const dg = dragging.current
    if (!dg) return
    const rect = el.current!.getBoundingClientRect()
    const prim = primRef.current!
    const t = prim.timeAt(e.clientX - rect.left), p = prim.priceAt(e.clientY - rect.top)
    if (t === null || p === null) return
    setDrawings((ds) => ds.map((d) => (d.id === dg.id ? moveDrawing(d, dg.handle, t - dg.t, p - dg.p) : d)))
    dg.t = t; dg.p = p; dg.moved = true
  }
  const onUp = () => {
    if (!dragging.current) return
    const moved = dragging.current.moved
    chartRef.current?.applyOptions({ handleScroll: true, handleScale: true })
    if (moved) persist(drawings)
    setTimeout(() => { dragging.current = null }, 0)
  }
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.key === 'Delete' || e.key === 'Backspace') && selected && !(e.target instanceof HTMLInputElement)) { persist(drawings.filter((d) => d.id !== selected)); setSelected(null) }
      if (e.key === 'Escape') { setTool(null); pending.current = [] }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  })

  return (
    <div className="relative flex h-full min-h-0 flex-col">
      {!compact && (
        <div className="flex flex-wrap items-center gap-1 border-b border-neutral-200 px-2 py-1 text-xs dark:border-neutral-800" data-testid="draw-toolbar">
          <span className="text-neutral-500">Draw:</span>
          {(['trendline', 'hray', 'fib', 'rect', 'measure'] as DrawingType[]).map((t) => (
            <button key={t} onClick={() => { setTool(tool === t ? null : t); pending.current = [] }}
              className={`rounded px-2 py-0.5 ${tool === t ? 'bg-brand-500 text-white' : 'hover:bg-neutral-100 dark:hover:bg-neutral-800'}`}>{t === 'hray' ? 'H-ray' : t === 'rect' ? 'Zone' : t === 'measure' ? 'Measure' : t === 'fib' ? 'Fib' : 'Trendline'}</button>
          ))}
          {selected && <button className="rounded px-2 py-0.5 text-red-600 hover:bg-red-50" onClick={() => { persist(drawings.filter((d) => d.id !== selected)); setSelected(null) }}>Delete selected</button>}
          {tool && <span className="text-brand-500">click {pointsNeeded(tool)} point{pointsNeeded(tool) > 1 ? 's' : ''} on the chart (Esc cancels)</span>}
          <span className="ml-auto text-neutral-500">{hist ? `${hist.source} · ${hist.adjusted ? 'adjusted' : 'as traded'} · as of ${new Date(hist.as_of).toLocaleString()}` : ''}</span>
        </div>
      )}
      {err && <div className="m-2 rounded bg-red-50 p-2 text-xs text-red-700">Chart data unavailable: {err}</div>}
      <div ref={el} className="relative min-h-0 flex-1" data-testid={compact ? 'mini-chart' : 'main-chart'} onClick={onClick} onMouseDown={onDown} onMouseMove={onMoveDrag} onMouseUp={onUp}
        style={{ cursor: tool ? 'crosshair' : undefined }} />
      {tip && !compact && (
        <div className="pointer-events-none absolute left-2 top-10 z-10 rounded border border-neutral-200 bg-white/90 px-2 py-1 font-mono text-[11px] leading-4 text-neutral-800 shadow dark:border-neutral-700 dark:bg-neutral-900/90 dark:text-neutral-200" data-testid="crosshair-tooltip">
          {tip.lines.map((l) => <div key={l}>{l}</div>)}
        </div>
      )}
    </div>
  )
}
