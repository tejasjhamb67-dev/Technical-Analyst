// Playwright smoke test + screenshots against the fixture server.
// Usage: node tests/e2e/smoke.mjs [baseUrl] [outDir] [symbols...]
import { createRequire } from 'module'
// resolve playwright from frontend/node_modules (CI) or the global install (cloud sandbox)
let chromium
try { ({ chromium } = createRequire(new URL('../../frontend/package.json', import.meta.url))('playwright')) } catch { ({ chromium } = createRequire(import.meta.url)('playwright')) }

const base = process.argv[2] ?? 'http://127.0.0.1:8765'
const out = process.argv[3] ?? 'docs/screenshots'
const symbols = process.argv.slice(4).length ? process.argv.slice(4) : ['RELIANCE.NS']
const execPath = process.env.CHROME_PATH && !process.env.PW_BUNDLED ? process.env.CHROME_PATH : undefined

const browser = await chromium.launch(execPath ? { executablePath: execPath, args: ['--no-sandbox'] } : {})
const errors = []
let failed = false
for (const sym of symbols) {
  const page = await browser.newPage({ viewport: { width: 1600, height: 960 }, deviceScaleFactor: 2 })
  page.on('console', (m) => { if (m.type() === 'error' && !/WebSocket|ws:\/\//.test(m.text())) errors.push(`${sym}: ${m.text()}`) })
  page.on('pageerror', (e) => errors.push(`${sym}: ${e.message}`))
  const t0 = Date.now()
  await page.goto(`${base}/?symbol=${encodeURIComponent(sym)}`)
  await page.waitForSelector('[data-testid=main-chart] canvas', { timeout: 30000 })
  const chartMs = Date.now() - t0
  await page.waitForSelector('[data-testid=tab-verdict]', { timeout: 60000 })
  await page.waitForTimeout(1500)
  const safe = sym.replace(/[^A-Za-z0-9]/g, '_')
  await page.screenshot({ path: `${out}/${safe}_workspace.png` })
  for (const tab of ['plan', 'context', 'levels', 'patterns']) {
    await page.click(`[data-testid=tab-btn-${tab}]`)
    await page.waitForSelector(`[data-testid=tab-${tab}]`)
    await page.waitForTimeout(300)
    if (sym === symbols[0]) await page.screenshot({ path: `${out}/${safe}_${tab}.png` })
  }
  console.log(`${sym}: chart in ${chartMs} ms`)
  if (chartMs > 10000) { failed = true; errors.push(`${sym}: chart took ${chartMs} ms (> 10 s cold limit)`) }
  await page.close()
}
await browser.close()
if (errors.length) { console.error('Console errors:\n' + errors.join('\n')); failed = true }
process.exit(failed ? 1 : 0)
