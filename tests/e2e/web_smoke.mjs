// Playwright smoke test + screenshots for the hosted web app (api/index.py + web/), fully offline:
// API calls are answered from tests/fixtures/web, the chart library from frontend/node_modules, fonts are skipped.
// Usage: node tests/e2e/web_smoke.mjs [baseUrl] [outDir]
import { createRequire } from 'module'
import { readFileSync } from 'fs'

let chromium
try { ({ chromium } = createRequire(new URL('../../frontend/package.json', import.meta.url))('playwright')) } catch { ({ chromium } = createRequire(import.meta.url)('playwright')) }

const base = process.argv[2] ?? 'http://127.0.0.1:8766'
const out = process.argv[3] ?? 'docs/screenshots'
const root = new URL('../../', import.meta.url)
const fx = (p) => readFileSync(new URL(`tests/fixtures/web/${p}`, root), 'utf8')
const snapshot = JSON.parse(fx('snapshot_RELIANCE.json'))
const quotes = JSON.parse(fx('quotes.json'))
let lwc
for (const p of ['frontend/node_modules/lightweight-charts/dist/lightweight-charts.standalone.production.js']) {
  try { lwc = readFileSync(new URL(p, root), 'utf8') } catch {}
}
const execPath = process.env.CHROME_PATH && !process.env.PW_BUNDLED ? process.env.CHROME_PATH : undefined
const browser = await chromium.launch(execPath ? { executablePath: execPath, args: ['--no-sandbox'] } : {})
const errors = []

async function newPage(opts) {
  const page = await browser.newPage(opts)
  page.on('pageerror', (e) => errors.push(e.message))
  page.on('console', (m) => { if (m.type() === 'error' && !/fonts|ERR_FAILED|Failed to load resource/.test(m.text())) errors.push(m.text()) })
  await page.route(/fonts\.(googleapis|gstatic)\.com/, (r) => r.abort())
  await page.route(/unpkg\.com\/lightweight-charts/, (r) => (lwc ? r.fulfill({ contentType: 'application/javascript', body: lwc }) : r.continue()))
  await page.route(/\/\?api=/, (r) => {
    const u = new URL(r.request().url()), api = u.searchParams.get('api')
    if (api === 'market') return r.fulfill({ json: { XNSE: 'closed', as_of: snapshot.generated_at, source: 'fixture' } })
    if (api === 'snapshot') return r.fulfill({ json: { ...snapshot, interval: u.searchParams.get('interval') || '1d' } })
    if (api === 'quotes') {
      const want = (u.searchParams.get('symbols') || '').split(',')
      const all = Object.values(quotes)
      const q = Object.fromEntries(want.map((s) => [s, all.find((x) => x.quotes[s])?.quotes[s]]).filter(([, v]) => v))
      return r.fulfill({ json: { ...all[0], quotes: q, missing: want.filter((s) => !q[s]) } })
    }
    return r.continue()
  })
  return page
}
const shot = (page, name, full = false) => page.screenshot({ path: `${out}/${name}.png`, fullPage: full })

// desktop: markets home with two sectors open
const desk = { viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 }
let page = await newPage(desk)
await page.addInitScript(() => localStorage.setItem('lt.openSectors', JSON.stringify(['Banks – Private', 'IT & Tech'])))
await page.goto(`${base}/`)
await page.waitForSelector('.sector[data-open=true] tbody tr td.n:not(:has(.skel))', { timeout: 20000 })
const sectorCount = await page.locator('.sector').count()
if (sectorCount < 20) errors.push(`expected >= 20 sectors, got ${sectorCount}`)
if (await page.locator('header #sym, .strip').count()) errors.push('old ticker strip still present')
await shot(page, 'web_markets_home')

// command palette
await page.keyboard.press('Control+k')
await page.fill('#pq', 'hdfc')
await page.waitForSelector('#plist li[aria-selected=true]')
const first = await page.locator('#plist li[data-i]').first().innerText()
if (!/HDFC/i.test(first)) errors.push(`palette first hit not HDFC: ${first}`)
await shot(page, 'web_command_palette')
await page.keyboard.press('Escape')

// stock page via palette
await page.keyboard.press('Control+k')
await page.fill('#pq', 'reliance')
await page.keyboard.press('Enter')
await page.waitForURL(/\?s=RELIANCE/)
await page.waitForSelector('#chart canvas', { timeout: 20000 })
await page.waitForSelector('#verdictC .verdict')
await page.waitForTimeout(600)
const scoreText = await page.locator('#verdictC .score').innerText()
if (!scoreText.includes(snapshot.analysis.score.total.toFixed(1))) errors.push(`score shown ${scoreText} != ${snapshot.analysis.score.total}`)
const pxText = await page.locator('#px').innerText()
if (!pxText.startsWith('₹1,349.10')) errors.push(`price shown ${pxText}`)
await shot(page, 'web_stock_overview')
await shot(page, 'web_stock_full', true)
await page.close()

// phone
page = await newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true })
await page.goto(`${base}/?s=RELIANCE`)
await page.waitForSelector('#verdictC .verdict', { timeout: 20000 })
const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
if (overflow > 1) errors.push(`horizontal overflow on phone: ${overflow}px`)
await shot(page, 'web_stock_phone')
await page.goto(`${base}/`)
await page.waitForSelector('.sector')
await shot(page, 'web_markets_phone')

await browser.close()
if (errors.length) { console.error('FAIL\n' + errors.join('\n')); process.exit(1) }
console.log('web smoke ok')
