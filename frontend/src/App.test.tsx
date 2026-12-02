import { render, screen } from '@testing-library/react'
import App from './App'

beforeAll(() => {
  // jsdom has no WebSocket server / fetch backend: stub both
  ;(globalThis as any).fetch = () => Promise.reject(new Error('offline'))
  ;(globalThis as any).WebSocket = class { readyState = 0; send() {} close() {} }
  ;(globalThis as any).ResizeObserver = class { observe() {} unobserve() {} disconnect() {} }
  window.matchMedia = window.matchMedia || ((() => ({ matches: false, addListener() {}, removeListener() {} })) as any)
})

test('renders workspace shell', () => {
  render(<App />)
  expect(screen.getByText('Technical Analysis')).toBeTruthy()
  expect(screen.getByTestId('symbol-search')).toBeTruthy()
  expect(screen.getByTestId('right-panel')).toBeTruthy()
  expect(screen.getByText('Verdict')).toBeTruthy()
})
