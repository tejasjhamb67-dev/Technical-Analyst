/* Live Technicals: Markets home (sector navigator) and stock page. Vanilla JS, no build step.
   Routing: "/" is the Markets home, "/?s=SYMBOL" the stock page. Every API call goes through "/?api=NAME" because the host
   rewrites all paths to one function. Analysis numbers come from the engine unchanged; this file only formats them. */
(() => {
"use strict";

const POLL_MS = 30000, QUOTES_TTL_MS = 60000;
const $ = (sel, root = document) => root.querySelector(sel);
const app = $("#app");
const U = JSON.parse($("#universe").textContent);
const BY_SYM = new Map(U.stocks.map((x) => [x.s, x]));
const store = {
  get(k, d) { try { const v = localStorage.getItem(k); return v === null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* private mode */ } },
};
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const api = (name, params = {}) => fetch(`/?${new URLSearchParams({ api: name, ...params })}`);

// ---------------------------------------------------------------- formatting (Indian conventions)
const nf = {};
const num = (v, d = 2, loc = "en-IN") => {
  if (v === null || v === undefined || Number.isNaN(+v)) return "—";
  const k = `${loc}${d}`;
  nf[k] ??= new Intl.NumberFormat(loc, { minimumFractionDigits: d, maximumFractionDigits: d });
  return nf[k].format(+v);
};
let CUR = "INR";
const sym = () => (CUR === "INR" ? "₹" : CUR === "USD" ? "$" : "");
const loc = () => (CUR === "INR" ? "en-IN" : "en-US");
const px = (v, d = 2) => (v === null || v === undefined ? "—" : `${sym()}${num(v, d, loc())}`);
const signed = (v, d = 2, suffix = "") => (v === null || v === undefined || Number.isNaN(+v) ? "—" : `${+v > 0 ? "+" : +v < 0 ? "−" : ""}${num(Math.abs(+v), d, loc())}${suffix}`);
const pct = (v, d = 2) => signed(v, d, "%");
const dir = (v) => (v === null || v === undefined || +v === 0 ? "" : +v > 0 ? "up" : "down");
/** Large amounts: lakh / crore for INR, K/M/B otherwise. */
function compact(v, money = true) {
  if (v === null || v === undefined || Number.isNaN(+v)) return "—";
  const a = Math.abs(+v), s = +v < 0 ? "−" : "", p = money ? sym() : "";
  if (CUR === "INR") {
    if (a >= 1e7) return `${s}${p}${num(a / 1e7, 2)} Cr`;
    if (a >= 1e5) return `${s}${p}${num(a / 1e5, 2)} L`;
    return `${s}${p}${num(a, 0)}`;
  }
  if (a >= 1e9) return `${s}${p}${num(a / 1e9, 2, "en-US")}B`;
  if (a >= 1e6) return `${s}${p}${num(a / 1e6, 2, "en-US")}M`;
  if (a >= 1e3) return `${s}${p}${num(a / 1e3, 1, "en-US")}K`;
  return `${s}${p}${num(a, 0, "en-US")}`;
}
const IST = "Asia/Kolkata";
const fmtT = new Intl.DateTimeFormat("en-IN", { timeZone: IST, hour: "2-digit", minute: "2-digit", hour12: false });
const fmtD = new Intl.DateTimeFormat("en-IN", { timeZone: IST, day: "2-digit", month: "short", year: "numeric" });
const fmtDT = new Intl.DateTimeFormat("en-IN", { timeZone: IST, day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", hour12: false });
const toDate = (v) => (v instanceof Date ? v : new Date(v));
const istTime = (v) => (v ? `${fmtT.format(toDate(v))} IST` : "—");
const istDate = (v) => (v ? fmtD.format(toDate(v)) : "—");
const istDT = (v) => (v ? `${fmtDT.format(toDate(v))} IST` : "—");
/** Plain dates (YYYY-MM-DD from the engine) are shown as given, never shifted through a time zone. */
const plainDate = (s) => {
  if (!s) return "—";
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(s));
  if (!m) return esc(s);
  return `${m[3]} ${["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][+m[2] - 1]} ${m[1]}`;
};
const SOURCE_NAMES = { yfinance: "Yahoo", upstox: "Upstox", kite: "Kite", alphavantage: "Alpha Vantage", twelvedata: "Twelve Data" };
const srcName = (s) => SOURCE_NAMES[s] || s || "unknown";
const srcLine = (source, at, delayed, extra = "") => `${esc(srcName(source))} · ${istDT(at)}${delayed ? ", delayed" : ""}${extra ? ` · ${extra}` : ""}`;

// ---------------------------------------------------------------- market status pill (header)
function nseFallbackStatus(now = new Date()) {
  const p = Object.fromEntries(new Intl.DateTimeFormat("en-GB", { timeZone: IST, weekday: "short", hour: "2-digit", minute: "2-digit", hour12: false })
    .formatToParts(now).map((x) => [x.type, x.value]));
  const mins = +p.hour * 60 + +p.minute;
  return !["Sat", "Sun"].includes(p.weekday) && mins >= 555 && mins < 930 ? "open" : "closed";
}
const market = { status: null, checked: 0 };
function paintMarket() {
  const st = market.status ?? nseFallbackStatus();
  $("#mktDot").className = `dot ${st === "open" ? "open" : ""}`;
  $("#mktText").innerHTML = `NSE ${st === "open" ? "Open" : "Closed"} <span class="long">· ${istTime(new Date())}</span>`;
  $("#mkt").title = `NSE session ${st} · ${market.checked ? `exchange calendar checked ${istTime(market.checked)}` : "estimated from IST trading hours"}`;
}
async function refreshMarket() {
  try {
    const r = await api("market");
    if (r.ok) { const b = await r.json(); market.status = b.XNSE; market.checked = Date.now(); }
  } catch { /* keep the estimate */ }
  paintMarket();
}

// ---------------------------------------------------------------- routing
const page = { cleanup: null };
function navigate(url, replace = false) {
  if (replace) history.replaceState(null, "", url); else history.pushState(null, "", url);
  route();
}
function route() {
  page.cleanup?.(); page.cleanup = null;
  const s = new URLSearchParams(location.search).get("s");
  $("#navMarkets").setAttribute("aria-current", s ? "false" : "page");
  if (s) stockPage(s.trim()); else marketsHome();
  window.scrollTo(0, 0);
}
window.addEventListener("popstate", route);
document.addEventListener("click", (e) => {
  const a = e.target.closest("a[data-nav]");
  if (a && !e.metaKey && !e.ctrlKey && !e.shiftKey && e.button === 0) { e.preventDefault(); navigate(a.getAttribute("href")); }
});
const stockUrl = (s) => `/?s=${encodeURIComponent(s)}`;
const goStock = (s) => { remember(s); navigate(stockUrl(s)); };

// ---------------------------------------------------------------- command palette (Ctrl/Cmd+K)
const recent = () => store.get("lt.recent", []);
function remember(s) { store.set("lt.recent", [s, ...recent().filter((x) => x !== s)].slice(0, 6)); }
function fuzzy(q, text) {  // subsequence match; returns a score (higher is better) or -1
  let ti = 0, score = 0, run = 0;
  for (const ch of q) {
    const i = text.indexOf(ch, ti);
    if (i < 0) return -1;
    run = i === ti ? run + 1 : 0;
    score += 1 + run * 2 - Math.min(i - ti, 5) * 0.2;
    ti = i + 1;
  }
  return score;
}
function search(qRaw) {
  const q = qRaw.trim().toUpperCase();
  if (!q) return [];
  const out = [];
  for (const x of U.stocks) {
    const s = x.s, n = x.n.toUpperCase();
    let sc = -1;
    if (s === q) sc = 1000;
    else if (s.startsWith(q)) sc = 800 - s.length;
    else if (n.startsWith(q)) sc = 700 - n.length / 10;
    else if (n.split(/[\s.&-]+/).some((w) => w.startsWith(q))) sc = 600 - n.length / 10;
    else if (s.includes(q)) sc = 500;
    else if (n.includes(q)) sc = 400;
    else { const f = Math.max(fuzzy(q, s), fuzzy(q, n) * 0.8); if (f > q.length * 1.2) sc = 100 + f; }
    if (sc >= 0) out.push([sc, x]);
  }
  return out.sort((a, b) => b[0] - a[0]).slice(0, 8).map((r) => r[1]);
}
function highlight(text, q) {
  const i = text.toUpperCase().indexOf(q.trim().toUpperCase());
  if (!q.trim() || i < 0) return esc(text);
  return `${esc(text.slice(0, i))}<mark>${esc(text.slice(i, i + q.trim().length))}</mark>${esc(text.slice(i + q.trim().length))}`;
}
const pal = { items: [], sel: 0 };
function renderPalette() {
  const q = $("#pq").value, rows = [];
  let items;
  if (!q.trim()) {
    items = recent().map((s) => BY_SYM.get(s) || { s, n: "Ticker", sec: "" });
    if (items.length) rows.push(`<li class="grp" role="presentation">Recent</li>`);
    else rows.push(`<li class="grp" role="presentation">Type a symbol or company name, e.g. HDFC Bank, TCS, INFY</li>`);
  } else {
    items = search(q);
    const raw = q.trim().toUpperCase();
    if (!BY_SYM.has(raw) && /^[\w^.&-]{1,20}$/.test(raw)) items.push({ s: raw, n: `Open “${raw}” as typed (BSE code, US or Yahoo ticker)`, sec: "", raw: true });
    if (!items.length) rows.push(`<li class="grp" role="presentation">No match in the Nifty Total Market universe</li>`);
  }
  pal.items = items; pal.sel = Math.min(pal.sel, Math.max(0, items.length - 1));
  rows.push(...items.map((x, i) => `<li role="option" id="po${i}" data-i="${i}" aria-selected="${i === pal.sel}"><span class="s">${x.raw ? esc(x.s) : highlight(x.s, q)}</span><span class="n">${x.raw ? esc(x.n) : highlight(x.n, q)}</span><span class="meta">${esc(x.sec || "")}</span></li>`));
  $("#plist").innerHTML = rows.join("");
  $("#pq").setAttribute("aria-activedescendant", items.length ? `po${pal.sel}` : "");
}
function openPalette() {
  $("#overlay").classList.remove("hidden");
  $("#pq").value = ""; pal.sel = 0; renderPalette();
  requestAnimationFrame(() => $("#pq").focus());
}
function closePalette() { $("#overlay").classList.add("hidden"); }
function choose(i) { const x = pal.items[i]; if (!x) return; closePalette(); goStock(x.s); }
$("#openSearch").addEventListener("click", openPalette);
$("#overlay").addEventListener("mousedown", (e) => { if (e.target.id === "overlay") closePalette(); });
$("#plist").addEventListener("click", (e) => { const li = e.target.closest("li[data-i]"); if (li) choose(+li.dataset.i); });
$("#plist").addEventListener("mousemove", (e) => {
  const li = e.target.closest("li[data-i]");
  if (li && +li.dataset.i !== pal.sel) { pal.sel = +li.dataset.i; renderPalette(); }
});
$("#pq").addEventListener("input", () => { pal.sel = 0; renderPalette(); });
$("#pq").addEventListener("keydown", (e) => {
  if (e.key === "ArrowDown") { e.preventDefault(); pal.sel = Math.min(pal.sel + 1, pal.items.length - 1); renderPalette(); $(`#po${pal.sel}`)?.scrollIntoView({ block: "nearest" }); }
  else if (e.key === "ArrowUp") { e.preventDefault(); pal.sel = Math.max(pal.sel - 1, 0); renderPalette(); $(`#po${pal.sel}`)?.scrollIntoView({ block: "nearest" }); }
  else if (e.key === "Enter") { e.preventDefault(); choose(pal.sel); }
  else if (e.key === "Escape") { e.preventDefault(); closePalette(); }
});
const isMac = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);
$("#kbdHint").textContent = isMac ? "⌘K" : "Ctrl K";
document.addEventListener("keydown", (e) => {
  const typing = /INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName || "");
  if ((e.key === "k" || e.key === "K") && (e.metaKey || e.ctrlKey)) { e.preventDefault(); $("#overlay").classList.contains("hidden") ? openPalette() : closePalette(); }
  else if (e.key === "/" && !typing) { e.preventDefault(); openPalette(); }
  else if (e.key === "Escape" && !$("#overlay").classList.contains("hidden")) closePalette();
});

// ---------------------------------------------------------------- Markets home
const home = { open: new Set(store.get("lt.openSectors", [])), quotes: new Map(), filter: "", sort: store.get("lt.sort", { key: "n", dir: 1 }) };
const chevron = `<svg class="chev" width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><path d="M4 2.5 7.5 6 4 9.5" fill="none" stroke="currentColor" stroke-width="1.5"/></svg>`;
function marketsHome() {
  CUR = "INR";
  document.title = "Markets · Live Technicals";
  app.innerHTML = `<div class="wrap">
    <div class="pagehead"><div><h1>Markets</h1>
      <div class="sub">${num(U.count, 0)} stocks of the ${esc(U.index)} index in ${U.sectors.length} sectors. Open a sector for prices; open a stock for the full analysis.</div></div></div>
    <div class="toolbar">
      <input class="input" id="flt" type="search" placeholder="Filter by company or symbol" aria-label="Filter stocks" value="${esc(home.filter)}">
      <button class="btn" id="expandAll" type="button">Expand all</button><button class="btn" id="collapseAll" type="button">Collapse all</button>
      <span class="meta">Constituents and industry: ${esc(U.source.replace(/\s*\(https?:[^)]*\)/, ""))}, built ${istDate(U.built_at)}</span>
    </div>
    <div class="sectors" id="sectors"></div>
    <p class="disclaimer">Prices are Yahoo Finance daily bars (delayed about 15 minutes during the session). Analysis only; nothing here is investment advice and this product cannot place orders.</p>
  </div>`;
  drawSectors();
  const flt = $("#flt");
  flt.addEventListener("input", () => { home.filter = flt.value; drawSectors(); });
  $("#expandAll").addEventListener("click", () => { U.sectors.forEach((s) => home.open.add(s)); saveOpen(); drawSectors(); });
  $("#collapseAll").addEventListener("click", () => { home.open.clear(); saveOpen(); drawSectors(); });
  $("#sectors").addEventListener("click", onSectorClick);
  $("#sectors").addEventListener("keydown", (e) => { if (e.key === "Enter" && e.target.closest("tr.link")) onSectorClick(e); });
  const t = setInterval(() => { if (!document.hidden) openSectors().forEach((s) => loadQuotes(s, true)); }, QUOTES_TTL_MS);
  page.cleanup = () => clearInterval(t);
}
const saveOpen = () => store.set("lt.openSectors", [...home.open]);
function matches(x) {
  const q = home.filter.trim().toUpperCase();
  return !q || x.s.includes(q) || x.n.toUpperCase().includes(q);
}
function openSectors() {
  const filtered = home.filter.trim() ? U.sectors.filter((s) => U.stocks.some((x) => x.sec === s && matches(x))) : [];
  return filtered.length && filtered.length <= 6 ? filtered : U.sectors.filter((s) => home.open.has(s));
}
function drawSectors() {
  const filtering = !!home.filter.trim(), openList = new Set(openSectors()), html = [];
  for (const sec of U.sectors) {
    const all = U.stocks.filter((x) => x.sec === sec), rows = all.filter(matches);
    if (filtering && !rows.length) continue;
    const open = openList.has(sec), q = home.quotes.get(sec);
    html.push(`<div class="sector" data-sec="${esc(sec)}" data-open="${open}">
      <button type="button" aria-expanded="${open}" data-toggle="${esc(sec)}">${chevron}<span class="name">${esc(sec)}</span>
        <span class="count">${filtering ? `${rows.length} of ${all.length}` : `${all.length} stocks`}</span>
        <span class="avg ${q ? dir(sectorAvg(q.data)) : ""}" title="Average one-day change across constituents with a price">${q ? pct(sectorAvg(q.data)) : ""}</span>
        <span class="breadth">${q ? breadthBar(q.data) : ""}</span></button>
      ${open ? `<div class="panel">${sectorTable(sec, rows)}</div>` : ""}</div>`);
  }
  $("#sectors").innerHTML = html.join("") || `<div class="empty">No stock matches “${esc(home.filter)}”. Press <kbd>${isMac ? "⌘K" : "Ctrl K"}</kbd> to open any ticker.</div>`;
  openList.forEach((s) => loadQuotes(s));
}
function sectorAvg(d) {
  const v = Object.values(d.quotes).map((x) => x.change_pct).filter((x) => x !== null && x !== undefined);
  return v.length ? v.reduce((a, b) => a + b, 0) / v.length : null;
}
function breadthBar(d) {
  const v = Object.values(d.quotes).map((x) => x.change_pct).filter((x) => x !== null && x !== undefined);
  const up = v.filter((x) => x > 0).length, dn = v.filter((x) => x < 0).length;
  return `<span title="${up} advancing, ${dn} declining">${up}&#8239;/&#8239;${dn}</span><span class="bar" aria-hidden="true"><i style="width:${v.length ? (up / v.length) * 100 : 0}%"></i></span>`;
}
const COLS = [["n", "Company", ""], ["s", "Symbol", ""], ["price", "Last (₹)", "n"], ["chg", "Change", "n"], ["change_pct", "Chg %", "n"], ["volume", "Volume", "n col-vol"]];
function sectorTable(sec, rows) {
  const q = home.quotes.get(sec), d = q?.data, { key, dir: sd } = home.sort;
  const val = (x, k) => {
    const r = d?.quotes[x.s];
    if (k === "n" || k === "s") return x[k];
    if (!r) return null;
    return k === "chg" ? (r.prev_close ? r.price - r.prev_close : null) : r[k];
  };
  const sorted = [...rows].sort((a, b) => {
    const va = val(a, key), vb = val(b, key);
    if (va === null) return 1; if (vb === null) return -1;
    return (typeof va === "string" ? va.localeCompare(vb) : va - vb) * sd;
  });
  const head = COLS.map(([k, label, cls]) => `<th class="sort ${cls}" data-sort="${k}" ${k === key ? `aria-sort="${sd > 0 ? "ascending" : "descending"}"` : ""} scope="col">${label}</th>`).join("");
  const body = sorted.map((x) => {
    const r = d?.quotes[x.s], loading = !d;
    const cell = (v) => (loading ? `<span class="skel" style="width:56px"></span>` : v);
    const chg = r && r.prev_close ? r.price - r.prev_close : null;
    return `<tr class="link" tabindex="0" data-sym="${esc(x.s)}"><td>${esc(x.n)}</td><td><a class="sym" href="${stockUrl(x.s)}" data-nav>${esc(x.s)}</a></td>
      <td class="n">${cell(r ? num(r.price) : "—")}</td><td class="n ${dir(chg)}">${cell(r ? signed(chg) : "—")}</td>
      <td class="n ${dir(r?.change_pct)}">${cell(r ? pct(r.change_pct) : "—")}</td><td class="n col-vol">${cell(r ? compact(r.volume, false) : "—")}</td></tr>`;
  }).join("");
  const foot = q?.error ? `<span class="down">Prices unavailable: ${esc(q.error)}</span>`
    : d ? `${srcLine(d.source, d.as_of, d.delayed)} · last daily bar ${plainDate(Object.values(d.quotes)[0]?.bar_date)}${d.missing?.length ? ` · no price for ${esc(d.missing.join(", "))}` : ""}`
      : "Loading prices…";
  return `<div class="tablewrap"><table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div><div class="foot meta">${foot}</div>`;
}
async function loadQuotes(sec, force = false) {
  const have = home.quotes.get(sec);
  if (have?.pending || (!force && have && Date.now() - have.at < QUOTES_TTL_MS)) return;
  home.quotes.set(sec, { ...(have || {}), pending: true });
  const symbols = U.stocks.filter((x) => x.sec === sec).map((x) => x.s);
  try {
    const parts = [];
    for (let i = 0; i < symbols.length; i += 150) parts.push(symbols.slice(i, i + 150));
    const res = await Promise.all(parts.map(async (p) => { const r = await api("quotes", { symbols: p.join(",") }); const b = await r.json(); if (!r.ok) throw new Error(b.error || r.status); return b; }));
    const data = { ...res[0], quotes: Object.assign({}, ...res.map((r) => r.quotes)), missing: res.flatMap((r) => r.missing) };
    home.quotes.set(sec, { data, at: Date.now() });
  } catch (e) {
    home.quotes.set(sec, { ...(have || {}), error: String(e.message || e), at: Date.now() });
  }
  if ($("#sectors")) redrawSector(sec);
}
function redrawSector(sec) {
  const el = [...document.querySelectorAll(".sector")].find((n) => n.dataset.sec === sec);
  if (!el) return;
  const q = home.quotes.get(sec), rows = U.stocks.filter((x) => x.sec === sec && matches(x));
  const avg = q?.data ? sectorAvg(q.data) : null;
  const a = $(".avg", el); a.className = `avg ${dir(avg)}`; a.textContent = q?.data ? pct(avg) : "";
  $(".breadth", el).innerHTML = q?.data ? breadthBar(q.data) : "";
  const panel = $(".panel", el); if (panel) panel.innerHTML = sectorTable(sec, rows);
}
function onSectorClick(e) {
  const tg = e.target.closest("[data-toggle]");
  if (tg) {
    const sec = tg.dataset.toggle, el = tg.parentElement, open = el.dataset.open !== "true";
    if (open) home.open.add(sec); else home.open.delete(sec);
    saveOpen();
    if (home.filter.trim()) { home.filter = ""; $("#flt").value = ""; }
    drawSectors();
    return;
  }
  const th = e.target.closest("th[data-sort]");
  if (th) {
    const k = th.dataset.sort;
    home.sort = { key: k, dir: home.sort.key === k ? -home.sort.dir : (k === "n" || k === "s" ? 1 : -1) };
    store.set("lt.sort", home.sort);
    openSectors().forEach(redrawSector);
    return;
  }
  if (e.target.closest("a")) return;
  const tr = e.target.closest("tr[data-sym]");
  if (tr) goStock(tr.dataset.sym);
}

// ---------------------------------------------------------------- stock page
const INTERVALS = [["5m", "5m"], ["15m", "15m"], ["1h", "1H"], ["1d", "1D"], ["1wk", "1W"]];
const st = { sym: null, interval: store.get("lt.interval2", "1d"), timer: null, seq: 0, chart: null, series: null, vol: null, lines: [], fitted: "", last: null };
function apiSymbol(s) { const u = s.toUpperCase(); return BY_SYM.has(u) ? `${u}.NS` : s; }
function stockPage(s) {
  const u = s.toUpperCase(), meta = BY_SYM.get(u.replace(/\.NS$/, ""));
  st.sym = s; st.last = null; st.fitted = "";
  CUR = "INR";
  document.title = `${meta ? meta.s : u} · Live Technicals`;
  const crumb = meta ? `<a href="/" data-nav>Markets</a><span>/</span><a href="/" data-nav data-sector="${esc(meta.sec)}">${esc(meta.sec)}</a><span>/</span><span>${esc(meta.s)}</span>`
    : `<a href="/" data-nav>Markets</a><span>/</span><span>${esc(u)}</span>`;
  app.innerHTML = `
  <div class="wrap"><nav class="crumbs" aria-label="Breadcrumb">${crumb}</nav>
    <div class="quotehead" id="qh">
      <div><h1 id="nm">${esc(meta ? meta.n : u)}</h1><div class="ids"><span class="tag navy">${esc(meta ? meta.s : u)}</span><span class="tag" id="exch">${meta ? "NSE" : "—"}</span>${meta ? `<span class="tag">${esc(meta.sec)}</span>` : ""}</div></div>
      <div><div><span class="px" id="px"><span class="skel" style="width:140px;height:24px"></span></span><span class="pxchg" id="pxchg"></span></div><div class="meta" id="pxsrc">Loading quote…</div></div>
      <div class="right"><dl class="kv" id="kv"></dl></div>
    </div>
    <div id="note"></div>
  </div>
  <nav class="subnav" aria-label="Sections"><div class="wrap" id="subnav">
    ${[["overview", "Overview"], ["score", "Score"], ["levels", "Levels"], ["scenarios", "Scenarios"], ["patterns", "Patterns & signals"], ["context", "Context"], ["sources", "Sources"]]
      .map(([id, l], i) => `<a href="#${id}" data-sec="${id}" aria-current="${i === 0}">${l}</a>`).join("")}
  </div></nav>
  <div class="wrap">
    <section id="overview" class="grid">
      <div class="card"><header><h2>Price</h2>
          <div class="chartbar"><div class="seg" id="tf" role="group" aria-label="Interval">${INTERVALS.map(([k, l]) => `<button type="button" data-t="${k}" aria-pressed="${k === st.interval}">${l}</button>`).join("")}</div>
          <div class="legend" id="legend"></div></div>
          <span class="meta" id="chartsrc"></span></header>
        <div id="chart" role="img" aria-label="Price chart with support, resistance and plan levels"></div></div>
      <div class="stack"><div class="card" id="verdictC"><header><h2>Verdict</h2><span class="meta"></span></header><div class="body">${skelLines(4)}</div></div>
        <div class="card" id="planC"><header><h2>Plan</h2><span class="meta"></span></header><div class="body">${skelLines(4)}</div></div></div>
    </section>
    <section id="score" class="card" style="margin-top:16px"><header><h2>Score breakdown</h2><span class="meta"></span></header><div class="body flush">${skelLines(6, true)}</div></section>
    <div class="grid2">
      <section id="levels" class="card"><header><h2>Levels</h2><span class="meta"></span></header><div class="body flush">${skelLines(6, true)}</div></section>
      <section id="scenarios" class="card"><header><h2>Scenarios</h2><span class="meta"></span></header><div class="body flush">${skelLines(3, true)}</div></section>
    </div>
    <div class="grid2">
      <section id="patterns" class="card"><header><h2>Patterns &amp; signals</h2><span class="meta"></span></header><div class="body flush">${skelLines(4, true)}</div></section>
      <section id="context" class="card"><header><h2>Context</h2><span class="meta"></span></header><div class="body">${skelLines(6)}</div></section>
    </div>
    <section id="sources" class="card" style="margin-top:16px"><header><h2>Sources</h2><span class="meta">Every figure on this page traces to one of these</span></header><div class="body">${skelLines(3)}</div></section>
    <p class="disclaimer">Analysis only. A rule-based reading of public price and exchange data; not investment advice. This product never places, modifies or cancels orders.</p>
  </div>`;
  $("#tf").addEventListener("click", (e) => {
    const b = e.target.closest("[data-t]"); if (!b) return;
    st.interval = b.dataset.t; store.set("lt.interval2", st.interval);
    [...$("#tf").children].forEach((x) => x.setAttribute("aria-pressed", x === b));
    st.fitted = ""; load();
  });
  app.querySelectorAll("a[data-sector]").forEach((a) => a.addEventListener("click", () => { home.open.add(a.dataset.sector); saveOpen(); }));
  $("#subnav").addEventListener("click", (e) => {
    const a = e.target.closest("a[data-sec]"); if (!a) return;
    e.preventDefault(); document.getElementById(a.dataset.sec)?.scrollIntoView({ behavior: "smooth", block: "start" });
  });
  const io = new IntersectionObserver((ents) => {
    const vis = ents.filter((x) => x.isIntersecting).sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top)[0];
    if (vis) [...$("#subnav").children].forEach((a) => a.setAttribute("aria-current", a.dataset.sec === vis.target.id));
  }, { rootMargin: "-120px 0px -60% 0px" });
  ["overview", "score", "levels", "scenarios", "patterns", "context", "sources"].forEach((id) => io.observe(document.getElementById(id)));
  makeChart();
  load();
  st.timer = setInterval(() => { if (!document.hidden) load(); }, POLL_MS);
  const vis = () => { if (!document.hidden) load(); };
  document.addEventListener("visibilitychange", vis);
  page.cleanup = () => { clearInterval(st.timer); io.disconnect(); document.removeEventListener("visibilitychange", vis); st.chart?.remove(); st.chart = null; st.lines = []; };
}
function skelLines(n, table = false) {
  const w = [72, 54, 88, 63, 80, 46, 70];
  return Array.from({ length: n }, (_, i) => `<div style="padding:${table ? "10px 16px" : "6px 0"};${table && i ? "border-top:1px solid var(--line)" : ""}"><span class="skel" style="width:${w[i % w.length]}%"></span></div>`).join("");
}
async function load() {
  const my = ++st.seq, interval = st.interval;
  try {
    const r = await api("snapshot", { symbol: apiSymbol(st.sym), interval, bars: ["1d", "1wk"].includes(interval) ? 250 : 180 });
    const body = await r.json();
    if (my !== st.seq) return;
    if (!r.ok) { note(`<b>Could not load “${esc(st.sym)}”.</b> ${esc(body.error || r.status)}. Try the exact ticker, e.g. RELIANCE, 500325 (BSE) or AAPL.`); return; }
    note(""); render(body);
  } catch (e) {
    if (my === st.seq) note(`<b>The server did not answer.</b> ${esc(e.message || e)}. ${st.last ? "Showing the last data received; " : ""}retrying in 30 seconds.`);
  }
}
function note(html) { const n = $("#note"); if (n) n.innerHTML = html ? `<div class="notice" role="status">${html}</div>` : ""; }
function setCard(id, meta, body) {
  const c = document.getElementById(id); if (!c) return;
  $("header .meta", c).innerHTML = meta;
  $(".body", c).innerHTML = body;
}

function render(s) {
  st.last = s;
  CUR = s.currency || "INR";
  const a = s.analysis, q = s.quote, meta = BY_SYM.get(String(s.symbol).replace(/\.NS$/, ""));
  document.title = `${meta ? meta.s : s.symbol} ${q ? num(q.price, 2, loc()) : ""} · Live Technicals`;
  $("#nm").textContent = s.name || s.symbol;
  $("#exch").textContent = s.exchange || "—";
  // quote header
  const price = q?.price ?? a?.price, prev = q?.prev_close ?? a?.prev_close;
  const ch = q?.change ?? (price !== undefined && prev ? price - prev : null), chp = q?.change_pct ?? a?.change_pct;
  $("#px").textContent = px(price);
  $("#pxchg").className = `pxchg ${dir(ch)}`;
  $("#pxchg").textContent = ch === null || ch === undefined ? "" : `${signed(ch)} (${pct(chp)})`;
  const mk = s.market === "open" ? "Market open" : "Market closed";
  $("#pxsrc").innerHTML = q ? `${srcLine(q.source, q.time, q.delayed)} · ${mk} · refreshed ${istTime(s.generated_at)}, every 30 s`
    : `Quote unavailable (${esc(s.errors?.quote || "no data")}) · refreshed ${istTime(s.generated_at)}`;
  $("#kv").innerHTML = q ? [["Open", px(q.open)], ["High", px(q.high)], ["Low", px(q.low)], ["Prev close", px(q.prev_close)],
    ["Volume", compact(q.volume, false)], ["ATR (14d)", a ? px(a.atr) : "—"], ["Score", a ? signed(a.score.total, 1) : "—"], ["Next results", a?.next_results_date ? plainDate(a.next_results_date) : "—"]]
    .map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("") : "";
  // chart
  const cs = s.candles_source;
  $("#chartsrc").innerHTML = cs ? `${srcLine(cs.source, cs.as_of, cs.delayed)} · ${cs.adjusted ? "adjusted" : "as traded"}` : esc(s.errors?.candles || "");
  if (s.candles?.length) drawChart(s);
  if (!a) {
    const msg = `<p class="muted">Analysis unavailable: ${esc(s.errors?.analysis || "unknown error")}</p>`;
    ["verdictC", "planC", "score", "levels", "scenarios", "patterns", "context", "sources"].forEach((id) => setCard(id, "", msg));
    return;
  }
  const engMeta = `Engine · daily bars to ${istDate(a.bar_time)} · ${esc(srcName(a.source))}${a.delayed ? ", delayed" : ""}`;
  renderVerdict(a, engMeta); renderPlan(a, engMeta); renderScore(a, engMeta); renderLevels(a, price, engMeta);
  renderScenarios(a, engMeta); renderPatterns(a, engMeta); renderContext(a); renderSources(s, a);
}
const verdictTone = (t) => (t >= 20 ? "up" : t <= -20 ? "down" : "");
function renderVerdict(a, m) {
  const sc = a.score, pos = Math.max(0, Math.min(100, (sc.total + 100) / 2));
  const ticks = [-100, -50, 0, 50, 100].map((v) => `<span class="tick" style="left:${(v + 100) / 2}%"></span><span class="lab" style="left:${(v + 100) / 2}%">${v > 0 ? "+" : ""}${v}</span>`).join("");
  setCard("verdictC", m, `<div class="verdict"><div class="score ${verdictTone(sc.total)}">${signed(sc.total, 1)}</div>
      <div><div class="label">${esc(sc.verdict)}</div><div style="margin-top:4px"><span class="tag ${sc.confidence === "Low" ? "warn" : sc.confidence === "High" ? "navy" : ""}">${esc(sc.confidence)} confidence</span></div></div></div>
    <div class="scale" role="img" aria-label="Composite score ${num(sc.total, 1)} on a scale from −100 to +100"><span class="track"></span>${ticks}<span class="marker" style="left:${pos}%"></span></div>
    <div class="meta" style="display:flex;justify-content:space-between;margin-top:14px"><span>Bearish</span><span>Neutral band −20 to +20</span><span>Bullish</span></div>
    <ul class="evidence">${sc.top_evidence.map((e) => `<li>${esc(e)}</li>`).join("")}</ul>
    ${sc.confidence_reasons?.length ? `<div class="meta" style="margin-top:12px">Confidence: ${esc(sc.confidence_reasons.join("; "))}</div>` : ""}`);
}
function renderPlan(a, m) {
  const p = a.plan || {};
  const head = `<div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"><span class="tag ${p.status === "trade" ? "bull" : "warn"}">${p.status === "trade" ? "Trade setup" : "No trade"}</span><span class="muted">${esc(p.horizon || "")} horizon</span></div>
    ${p.bias ? `<div class="meta" style="margin-top:6px">Bias: ${esc(p.bias)}</div>` : ""}`;
  if (p.status !== "trade") {
    setCard("planC", m, `${head}<ul class="reasons">${(p.no_trade_reasons || []).map((r) => `<li>${esc(r)}</li>`).join("")}</ul>
      <div class="meta" style="margin-top:12px">Cash equity is analysed long-only. Entries, stop and targets appear here when the setup qualifies.</div>`);
    return;
  }
  const rows = (p.entries || []).map((e) => `<tr><td><b>${esc(e.name)}</b><div class="meta">${esc(e.condition)}${e.order_type ? ` · ${esc(e.order_type)}` : ""}</div></td>
      <td class="n">${num(e.weight * 100, 0)}%</td><td class="n">${num(e.zone_low)}–${num(e.zone_high)}</td><td class="n">${num(e.quantity, 0)}</td></tr>`).join("");
  const exits = (p.exits || []).map((x) => `<tr><td>${esc(x.name)}<div class="meta">${esc(x.rule || "")}</div></td><td class="n">${x.weight != null ? `${num(x.weight * 100, 0)}%` : ""}</td><td class="n up">${num(x.price)}</td><td></td></tr>`).join("");
  const sz = p.sizing;
  setCard("planC", m, `${head}<div class="tablewrap" style="margin:12px -16px 0"><table><thead><tr><th>Tranche</th><th class="n">Wt</th><th class="n">Zone (${sym()})</th><th class="n">Qty</th></tr></thead>
    <tbody>${rows}<tr><td>Stop</td><td></td><td class="n down">${num(p.stop)}</td><td></td></tr>${exits}</tbody></table></div>
    <dl class="dl" style="margin-top:8px"><dt>Reward : risk (T1)</dt><dd class="num">${p.reward_risk_t1 != null ? `${num(p.reward_risk_t1, 2)} : 1` : "—"}</dd>
      ${sz ? `<dt>Position</dt><dd class="num">${num(sz.shares, 0)} sh · ${compact(sz.deployed)} (${num(sz.deployed_pct, 1)}% of capital)</dd><dt>Capital at risk</dt><dd class="num">${compact(sz.risk_amount)}</dd>` : ""}
      ${p.time_stop ? `<dt>Time stop</dt><dd>${esc(p.time_stop)}</dd>` : ""}${p.thesis_stop ? `<dt>Thesis stop</dt><dd>${esc(p.thesis_stop)}</dd>` : ""}</dl>
    ${(p.notes || []).length ? `<div class="meta" style="margin-top:8px">${esc(p.notes.join(" · "))}</div>` : ""}`);
}
function renderScore(a, m) {
  const sc = a.score, maxAbs = Math.max(10, ...sc.components.map((c) => Math.abs(c.contribution)));
  const rows = sc.components.map((c) => {
    const w = (Math.abs(c.contribution) / maxAbs) * 50;
    const bar = `<span class="contrib" aria-hidden="true"><i style="${c.contribution >= 0 ? `left:50%;width:${w}%;background:var(--up)` : `right:50%;width:${w}%;background:var(--down)`}"></i></span>`;
    return `<tr><td><b>${esc(c.name)}</b><div class="meta">${esc(c.explain)}${c.available === false ? " · data unavailable" : ""}</div></td>
      <td class="n">${num(c.weight, 0)}</td><td class="n">${signed(c.sub_score, 2)}</td><td class="n">${bar}</td><td class="n ${dir(c.contribution)}"><b>${signed(c.contribution, 1)}</b></td></tr>`;
  }).join("");
  setCard("score", m, `<div class="tablewrap"><table><thead><tr><th scope="col">Component</th><th class="n" scope="col">Weight</th><th class="n" scope="col">Sub-score (−1…+1)</th><th class="n" scope="col">Contribution</th><th class="n" scope="col">Points</th></tr></thead>
    <tbody>${rows}<tr class="price"><td>Composite score</td><td class="n">${num(sc.components.reduce((t, c) => t + c.weight, 0), 0)}</td><td></td><td></td><td class="n">${signed(sc.total, 1)}</td></tr></tbody></table></div>`);
}
function renderLevels(a, price, m) {
  const R = [...(a.levels.resistance || [])], S = a.levels.support || [];
  const row = (z, k) => `<tr><td><b>${k}</b></td><td class="n">${num(z.low)}–${num(z.high)}</td><td class="n ${dir(z.distance_pct)}">${pct(z.distance_pct)}</td>
    <td class="n">${num(z.distance_atr, 2)}</td><td class="n">${num(z.score, 1)}</td><td><div class="meta" style="margin:0">${esc(z.tools.slice(0, 3).join(" · "))}${z.tools.length > 3 ? ` +${z.tools.length - 3}` : ""}</div></td></tr>`;
  const body = [...R.map((z, i) => [z, `R${i + 1}`]).reverse().map(([z, k]) => row(z, k)),
    `<tr class="price"><td>Last</td><td class="n">${num(price)}</td><td class="n">0.00%</td><td></td><td></td><td></td></tr>`,
    ...S.map((z, i) => row(z, `S${i + 1}`))].join("");
  setCard("levels", m, `<div class="tablewrap"><table><thead><tr><th scope="col">Level</th><th class="n" scope="col">Zone (${sym()})</th><th class="n" scope="col">Distance</th><th class="n" scope="col">ATRs</th><th class="n" scope="col">Strength</th><th scope="col">Confluence</th></tr></thead><tbody>${body}</tbody></table></div>`);
}
function renderScenarios(a, m) {
  const sc = a.plan?.scenarios || [];
  const tone = (n) => (/bull/i.test(n) ? "bull" : /bear/i.test(n) ? "bear" : "");
  setCard("scenarios", m, sc.length ? `<div class="tablewrap"><table><thead><tr><th scope="col">Scenario</th><th scope="col">Trigger</th><th class="n" scope="col">Targets (${sym()})</th><th class="n" scope="col">Odds</th></tr></thead><tbody>
    ${sc.map((x) => `<tr><td><span class="tag ${tone(x.name)}">${esc(x.name)}</span></td><td>${esc(x.trigger)}${x.trigger_level != null ? `<div class="meta">Level ${num(x.trigger_level)}</div>` : ""}</td>
      <td class="n">${x.targets.map((t) => num(t)).join("<br>")}</td><td class="n">${x.probability != null ? `${num(x.probability * 100, 0)}%<div class="meta">n = ${num(x.sample_size, 0)}</div>` : `<span class="meta">not estimated</span>`}</td></tr>`).join("")}</tbody></table></div>`
    : `<div class="empty">No scenarios for this setup.</div>`);
}
function renderPatterns(a, m) {
  const tone = (d) => (/bull/i.test(d) ? "bull" : /bear/i.test(d) ? "bear" : "");
  const pats = a.patterns.length ? `<table><thead><tr><th scope="col">Chart pattern</th><th class="n" scope="col">Breakout</th><th class="n" scope="col">Target</th><th class="n" scope="col">Invalid</th></tr></thead><tbody>
    ${a.patterns.map((x) => `<tr><td><b style="text-transform:capitalize">${esc(x.name)}</b> <span class="tag ${tone(x.direction)}">${esc(x.direction)}</span>
      <div class="meta">${esc(x.status)}${x.volume_confirmed ? " · volume confirmed" : ""}${x.bulkowski_avg_move_pct != null ? ` · Bulkowski avg move ${num(x.bulkowski_avg_move_pct, 0)}%, failure ${num(x.bulkowski_failure_pct, 0)}%` : ""}</div></td>
      <td class="n">${num(x.breakout)}</td><td class="n">${num(x.target)}</td><td class="n">${num(x.invalidation)}</td></tr>`).join("")}</tbody></table>`
    : `<div class="empty">No active chart patterns.</div>`;
  const sig = [...a.candle_signals.map((c) => ({ d: c.date, n: c.name, k: "Candle", dir: c.direction, x: `${c.at ? `at ${c.at}` : ""}${c.confirmed ? " · confirmed" : " · unconfirmed"}` })),
    ...a.divergences.map((v) => ({ d: v.date, n: v.kind, k: "Divergence", dir: v.kind, x: v.indicator }))].sort((p, q) => (p.d < q.d ? 1 : -1));
  const sigs = sig.length ? `<table><thead><tr><th scope="col">Date</th><th scope="col">Signal</th><th scope="col">Detail</th></tr></thead><tbody>
    ${sig.map((x) => `<tr><td class="num" style="text-align:left">${plainDate(x.d)}</td><td><span class="tag ${tone(x.dir)}">${esc(x.k)}</span> <span style="text-transform:capitalize">${esc(x.n)}</span></td><td class="meta" style="margin:0">${esc(x.x)}</td></tr>`).join("")}</tbody></table>` : "";
  setCard("patterns", m, `<div class="tablewrap">${pats}${sigs}</div>`);
}
function renderContext(a) {
  const rg = a.regime, rs = a.relative_strength, ind = a.india, rows = [];
  const add = (k, v) => v && rows.push(`<dt>${k}</dt><dd>${v}</dd>`);
  add("Daily structure", esc(a.structure?.daily));
  add("Weekly structure", esc(a.structure?.weekly));
  if (rg) {
    add("Market regime", `<span class="tag ${/bull/i.test(rg.label) ? "bull" : /bear/i.test(rg.label) ? "bear" : ""}">${esc(rg.label)}</span><div class="meta">${esc(rg.reasons.join("; "))}</div>`);
    if (rg.vix != null) add("India VIX", `<span class="num">${num(rg.vix)}</span> <span class="meta">· ${num(rg.vix_pct_1y, 0)}th percentile of 1y</span>`);
    const f = rg.flows;
    if (f) add("FII / DII net", [["FII 5d", f.fii_net_5d], ["FII 20d", f.fii_net_20d], ["DII 5d", f.dii_net_5d], ["DII 20d", f.dii_net_20d]]
      .map(([k, v]) => `${k} <span class="num ${dir(v)}">${v == null ? "—" : `${signed(v, 0)} Cr`}</span>`).join(" · ") + `<div class="meta">${num(f.days, 0)} day${f.days === 1 ? "" : "s"} of NSE flow history accumulated so far; windows need more data</div>`);
    add("USD/INR · Brent", `${esc(rg.usdinr || "—")} · ${esc(rg.brent || "—")}`);
  }
  const rsr = (v) => v && `${esc(v.against)}: <span class="tag ${/leading|improving/.test(v.rrg_quadrant) ? "bull" : /lagging/.test(v.rrg_quadrant) ? "bear" : ""}">${esc(v.rrg_quadrant)}</span>
    <div class="meta">3m ${pct(v.relative_pct?.["3m"], 1)} · 6m ${pct(v.relative_pct?.["6m"], 1)} · 12m ${pct(v.relative_pct?.["12m"], 1)} · Mansfield ${signed(v.mansfield)} · RS at ${num(v.rs_52w_position_pct, 0)}% of 52w range</div>`;
  if (rs) {
    add("Relative strength", rsr(rs.benchmark));
    add("vs sector", rsr(rs.sector));
    if (rs.universe_quintile) add("Universe rank", `Quintile ${rs.universe_quintile} of 5 <span class="meta">· among ${rs.universe_size} Nifty 50 names</span>`);
  }
  if (ind?.delivery) add("Delivery", `<span class="num">${num(ind.delivery.latest_pct, 1)}%</span> <span class="meta">· 5d ${num(ind.delivery.avg_5d, 1)}% · 20d ${num(ind.delivery.avg_20d, 1)}% · ${esc(ind.delivery.trend)} · NSE bhavcopy ${plainDate(ind.delivery.as_of)}</span>`);
  if (ind?.fno) { const f = ind.fno; add("F&O positioning", `${esc(f.quadrant)} <span class="meta">· OI ${pct(f.oi_change_pct)} · PCR ${num(f.pcr_oi)} · max call OI ${num(f.max_call_oi_strike, 0)} · max put OI ${num(f.max_put_oi_strike, 0)} · NSE F&O ${plainDate(f.as_of)}</span>`); }
  if (ind?.price_band) add("Price band", esc(ind.price_band.category) + (ind.price_band.near_circuit ? ` <span class="tag warn">near circuit</span>` : ""));
  add("Next results", a.next_results_date ? plainDate(a.next_results_date) : "");
  if (a.warnings?.length) add("Warnings", `<span class="tag warn">check</span> ${esc(a.warnings.join("; "))}`);
  if (ind?.unavailable?.length) add("Unavailable", `<span class="meta">${esc(ind.unavailable.join("; "))}</span>`);
  setCard("context", `Engine · ${istDT(a.as_of)}`, rows.length ? `<dl class="dl">${rows.join("")}</dl>` : `<div class="empty">No context data.</div>`);
}
function renderSources(s, a) {
  const rows = Object.entries(a.sources || {}).map(([k, v]) => `<dt style="text-transform:capitalize">${esc(k)}</dt><dd class="mono">${esc(String(v).replace(/(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})[\d:.]*\+00:00/g, (_, d, t) => istDT(`${d}T${t}:00Z`)))}</dd>`);
  if (s.quote) rows.unshift(`<dt>Quote</dt><dd class="mono">${esc(srcName(s.quote.source))} · last trade ${istDT(s.quote.time)}${s.quote.delayed ? " · delayed" : ""}</dd>`);
  setCard("sources", `Snapshot generated ${istDT(s.generated_at)}`, `<dl class="dl">${rows.join("")}</dl>`);
}

// ---------------------------------------------------------------- chart
function makeChart() {
  if (!window.LightweightCharts || st.chart) return;
  const L = window.LightweightCharts, el = $("#chart");
  st.chart = L.createChart(el, {
    autoSize: true,
    layout: { background: { color: "#ffffff" }, textColor: "#4a5263", fontSize: 11, fontFamily: "Inter, system-ui, sans-serif", attributionLogo: true },
    grid: { vertLines: { color: "#f1f3f6" }, horzLines: { color: "#f1f3f6" } },
    rightPriceScale: { borderColor: "#e5e8ee" }, timeScale: { borderColor: "#e5e8ee", rightOffset: 4 },
    crosshair: { mode: 0, vertLine: { color: "#9aa1ae", labelBackgroundColor: "#0a2540" }, horzLine: { color: "#9aa1ae", labelBackgroundColor: "#0a2540" } },
    localization: { priceFormatter: (p) => num(p, 2, loc()) },
  });
  st.series = st.chart.addSeries(L.CandlestickSeries, { upColor: "#0f9d58", downColor: "#d93025", borderVisible: false, wickUpColor: "#0f9d58", wickDownColor: "#d93025" });
  st.vol = st.chart.addSeries(L.HistogramSeries, { priceFormat: { type: "volume" }, priceScaleId: "", lastValueVisible: false, priceLineVisible: false });
  st.vol.priceScale().applyOptions({ scaleMargins: { top: 0.84, bottom: 0 } });
}
function drawChart(s) {
  makeChart();
  if (!st.chart) { $("#chart").innerHTML = `<div class="empty">Chart library did not load.</div>`; return; }
  const intraday = !["1d", "1wk", "1mo"].includes(s.interval);
  const f = new Intl.DateTimeFormat("en-IN", intraday ? { timeZone: s.timezone || IST, day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", hour12: false } : { timeZone: s.timezone || IST, day: "2-digit", month: "short", year: "numeric" });
  st.chart.applyOptions({ timeScale: { timeVisible: intraday }, localization: { timeFormatter: (t) => f.format(new Date(t * 1000)), priceFormatter: (p) => num(p, 2, loc()) } });
  st.series.setData(s.candles.map(([t, o, h, l, c]) => ({ time: t, open: o, high: h, low: l, close: c })));
  st.vol.setData(s.candles.map(([t, o, , , c, v]) => ({ time: t, value: v, color: c >= o ? "rgba(15,157,88,.28)" : "rgba(217,48,37,.28)" })));
  st.lines.forEach((pl) => st.series.removePriceLine(pl)); st.lines = [];
  const a = s.analysis, legend = [];
  const add = (price, color, title, style = 2) => { if (price) st.lines.push(st.series.createPriceLine({ price, color, lineWidth: 1, lineStyle: style, axisLabelVisible: true, title })); };
  if (a) {
    (a.levels?.resistance || []).slice(0, 2).forEach((z, i) => add((z.low + z.high) / 2, "#d93025", `R${i + 1}`));
    (a.levels?.support || []).slice(0, 2).forEach((z, i) => add((z.low + z.high) / 2, "#0f9d58", `S${i + 1}`));
    legend.push(`<span><i style="border-color:#d93025;border-top-style:dashed"></i>Resistance</span>`, `<span><i style="border-color:#0f9d58;border-top-style:dashed"></i>Support</span>`);
    const p = a.plan || {};
    if (p.status === "trade") {
      add(p.stop, "#d93025", "Stop", 0); (p.entries || []).forEach((e) => add(e.zone_low, "#1f6feb", e.name, 0)); (p.exits || []).slice(0, 2).forEach((x) => add(x.price, "#0f9d58", x.name, 0));
      legend.push(`<span><i style="border-color:#1f6feb"></i>Entries</span>`, `<span><i style="border-color:#d93025"></i>Stop</span>`, `<span><i style="border-color:#0f9d58"></i>Targets</span>`);
    }
  }
  $("#legend").innerHTML = legend.join("");
  const key = s.symbol + s.interval;
  if (st.fitted !== key) { st.chart.timeScale().fitContent(); st.fitted = key; }
}

// ---------------------------------------------------------------- boot
paintMarket(); refreshMarket();
setInterval(paintMarket, 30000);
setInterval(() => { if (!document.hidden) refreshMarket(); }, 300000);
// legacy links: /?symbol=X and /TCS-style paths open the stock page
const params = new URLSearchParams(location.search), pathSym = location.pathname.replace(/^\/+|\/+$/g, "");
if (!params.get("s") && params.get("symbol")) navigate(stockUrl(params.get("symbol")), true);
else if (!params.get("s") && pathSym && /^[\w^.&-]{1,20}$/.test(pathSym) && !pathSym.startsWith("api")) navigate(stockUrl(pathSym), true);
else route();
})();
