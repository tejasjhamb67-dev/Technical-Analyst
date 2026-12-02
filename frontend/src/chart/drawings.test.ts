import { drawingIdOf, drawingShapes, moveDrawing, type Drawing } from './drawings'

const fib: Drawing = { id: 'd1', type: 'fib', points: [[100, 10], [200, 20]] }

test('fib drawing levels', () => {
  const s = drawingShapes(fib, '#000')
  expect(s.length).toBe(9)
  const l618 = s.find((x) => x.id === 'd1:0.618')!
  expect(l618.type === 'segment' && l618.a[1]).toBeCloseTo(20 - 0.618 * 10)
  expect(drawingIdOf('d1:0.618')).toBe('d1')
})

test('measured move projects the same distance', () => {
  const s = drawingShapes({ id: 'm', type: 'measure', points: [[0, 100], [10, 110]] }, '#000')
  const proj = s[1]
  expect(proj.type === 'segment' && proj.b).toEqual([20, 120])
})

test('move drawing handle or whole', () => {
  expect(moveDrawing(fib, 1, 5, 1).points).toEqual([[100, 10], [205, 21]])
  expect(moveDrawing(fib, 'all', 1, 1).points).toEqual([[101, 11], [201, 21]])
})
