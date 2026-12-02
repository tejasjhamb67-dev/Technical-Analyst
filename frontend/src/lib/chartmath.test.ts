import { anchoredVwap, distToSegment, futureTimes, heikinAshi, timeToLogical, volumeProfile } from './chartmath'

const c = [
  { time: 1, open: 10, high: 12, low: 9, close: 11, volume: 100 },
  { time: 2, open: 11, high: 13, low: 10, close: 12, volume: 200 },
  { time: 3, open: 12, high: 12.5, low: 10, close: 10.5, volume: 300 },
]

test('heikin-ashi', () => {
  const h = heikinAshi(c)
  expect(h[0].close).toBeCloseTo((10 + 12 + 9 + 11) / 4)
  expect(h[1].open).toBeCloseTo((h[0].open + h[0].close) / 2)
  expect(h.every((k) => k.high >= Math.max(k.open, k.close) && k.low <= Math.min(k.open, k.close))).toBe(true)
})

test('volume profile conserves volume', () => {
  const vp = volumeProfile(c, 5)
  expect(vp.reduce((s, b) => s + b.volume, 0)).toBe(600)
})

test('anchored vwap', () => {
  const v = anchoredVwap(c, 2)
  expect(v.length).toBe(2)
  expect(v[0].value).toBeCloseTo((13 + 10 + 12) / 3)
})

test('future times skip weekends for daily bars', () => {
  const fri = Date.UTC(2026, 10, 27) / 1000 // Friday
  const f = futureTimes(fri, '1d', 3)
  expect(f.map((t) => new Date(t * 1000).getUTCDay())).toEqual([1, 2, 3])
})

test('time to logical interpolates and extrapolates', () => {
  const t = [100, 200, 300]
  expect(timeToLogical(t, 150)).toBeCloseTo(0.5)
  expect(timeToLogical(t, 500)).toBeCloseTo(4)
})

test('distance to segment', () => {
  expect(distToSegment(5, 5, 0, 0, 10, 0)).toBeCloseTo(5)
  expect(distToSegment(15, 0, 0, 0, 10, 0)).toBeCloseTo(5)
})
