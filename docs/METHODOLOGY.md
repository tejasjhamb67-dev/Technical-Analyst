# Methodology

This document describes exactly what the engine computes (SPEC Sections 4–7), with the formulas as implemented. Where a choice was needed beyond the SPEC, it is logged in `DECISIONS.md`. Code references are given as `module:function`.

Notation: Oₜ, Hₜ, Lₜ, Cₜ, Vₜ are the open, high, low, close and volume of bar t. SMAₙ is a simple moving average. EMAₙ uses α = 2/(n+1) and is seeded at the first value. Wilder RMAₙ is seeded with the SMA of the first n values, then follows xₜ = xₜ₋₁ + (vₜ − xₜ₋₁)/n.

Analysis runs on **corporate-action-adjusted daily bars** and on **weekly bars resampled from them**: exchange-local weeks, each labelled with its first trading day.

---

## 1. Indicators (`engine/indicators.py`)

All parameters are editable (`IndicatorParams`). Each indicator was cross-checked against the `ta` library within 1e-6 after a 300-bar warm-up; see DECISIONS for the three places where `ta` deviates from the standard.

### Trend

| Indicator | Formula |
|---|---|
| MACD(12,26,9) | MACD = EMA₁₂(C) − EMA₂₆(C); signal = EMA₉(MACD); histogram = MACD − signal |
| ADX/DMI(14) | +DM = ΔH if ΔH > −ΔL and ΔH > 0, else 0; −DM mirrors it. TR = max(H−L, \|H−Cₜ₋₁\|, \|L−Cₜ₋₁\|). ±DI = 100·RMA(±DM)/RMA(TR); DX = 100·\|+DI − −DI\|/(+DI + −DI); ADX = RMA₁₄(DX) |
| Parabolic SAR (0.02/0.2) | SARₜ = SARₜ₋₁ + AF·(EP − SARₜ₋₁). AF steps by 0.02 per new extreme point (EP), up to 0.2. The SAR never moves inside the prior two bars' range. On a reversal, SAR resets to the EP |
| Ichimoku (9,26,52) | Tenkan/Kijun/Span B = (HHₙ + LLₙ)/2 for n = 9/26/52; Span A = (Tenkan + Kijun)/2. The spans are plotted 26 bars ahead and the chikou 26 bars back |
| Supertrend(10,3) | Bands = (H+L)/2 ± 3·ATR₁₀ with ratcheting final bands. Direction flips when the close crosses the active band |
| Aroon(25) | Up = 100·(25 − bars since the 26-bar high)/25; Down mirrors it with the low |

### Momentum

| Indicator | Formula |
|---|---|
| RSI(14) | 100 − 100/(1 + RMA(gains)/RMA(losses)) |
| Stochastic(14,3,3) | fast %K = 100·(C − LL₁₄)/(HH₁₄ − LL₁₄); %K = SMA₃(fast %K); %D = SMA₃(%K) |
| Stoch RSI(14,3,3) | (RSI − min₁₄ RSI)/(max₁₄ RSI − min₁₄ RSI), then smoothed with SMA₃ twice |
| ROC(12) | 100·(Cₜ/Cₜ₋₁₂ − 1) |
| 12-1 month momentum | 100·(Cₜ₋₂₁/Cₜ₋₂₅₂ − 1) |
| CCI(20) | (TP − SMA₂₀ TP)/(0.015·MAD₂₀), where TP = (H+L+C)/3 |
| Williams %R(14) | −100·(HH₁₄ − C)/(HH₁₄ − LL₁₄) |

### Volatility

| Indicator | Formula |
|---|---|
| ATR(14) | RMA₁₄(TR) |
| Bollinger(20,2) | SMA₂₀ ± 2σ (population σ); %B = (C − lower)/(upper − lower); BandWidth = (upper − lower)/middle |
| Keltner(20, 2×ATR) | EMA₂₀ ± 2·ATR₁₀ |
| Donchian(20/55) | Highest high and lowest low over n bars |
| Historical volatility (20/60) | 100·σ(ln Cₜ/Cₜ₋₁)·√252, using the sample σ |

### Volume

| Indicator | Formula |
|---|---|
| OBV | Cumulative sum of sign(ΔC)·V (0 when the close is unchanged) |
| A/D line | Cumulative sum of CLV·V, where CLV = ((C−L) − (H−C))/(H−L) |
| CMF(20) | Σ₂₀(CLV·V)/Σ₂₀V |
| MFI(14) | 100 − 100/(1 + positive flow/negative flow), with flow = TP·V signed by ΔTP |
| Session VWAP | Σ(TP·V)/ΣV, reset each exchange day. Uses TP until the session has volume |
| Anchored VWAP | The same sum, starting from the anchor bar |
| Volume ratio | V/SMA₅₀(V), using the prior 50 bars |

---

## 2. Market structure (`engine/structure.py`)

**ATR ZigZag.** This is a state machine on highs and lows. While tracking a swing high, a new high replaces the candidate. Once a low falls k·ATR₁₄ (ATR measured at the candidate bar) below the candidate, the swing high is confirmed at that bar (`confirmed_index`) and the machine starts tracking a low. Lows mirror this. Defaults: k = 2.5 on daily bars, 2.0 on weekly, and 1.5 for pattern detection. Because each swing is confirmed only once the reversal threshold is crossed, there is no look-ahead.

**Fractals (N = 3).** Bar i is a pivot high if Hᵢ is above the 3 bars before it and not below the 3 bars after it. Pivot lows mirror this.

**Trend.** Compare the last two swing highs and the last two swing lows:
- HH and HL → uptrend;
- LH and LL → downtrend;
- otherwise → range.

Differences within 0.25·ATR count as equal, which gives a range.

**Dominant swing (the Fibonacci anchor).** The largest absolute leg among the legs ending in the last 250 bars, including the live leg from the last confirmed swing to the latest extreme.

---

## 3. Levels (`engine/levels.py`)

**Candidates:**
- daily swings (last 20) and weekly swings (last 12);
- volume-profile nodes over 6 and 12 months: HVN = local maxima at or above the 70th percentile of bin volume, LVN = local minima at or below the 30th;
- SMA 20/50/100/200 and EMA 20/50;
- anchored VWAPs from the 52-week high, the 52-week low, earnings dates and the start of the dominant swing;
- the previous month's classic pivots: P = (H+L+C)/3, R1 = 2P−L, S1 = 2P−H, R2 = P+(H−L), S2 = P−(H−L), R3 = H+2(P−L), S3 = L−2(H−P);
- unfilled gap edges;
- round numbers on a 1-2-5 step;
- the 52-week high and low, and the all-time high;
- Fibonacci levels;
- pattern targets.

**Weight of each candidate** = tool weight × timeframe multiplier × touch bonus, where:
- tool weights: swing 2, ATH 2, SMA200/52-week/HVN 1.5, SMA/AVWAP/gap/Fib(38.2/50/61.8/161.8) 1, EMA/pivot 0.75, round number/LVN/minor Fib 0.5;
- timeframe multiplier: weekly 1.5, daily 1;
- touch bonus = 1 + 0.15·min(touches, 8), where a touch is a separate approach within 0.25·ATR.

**Clustering.** Sort the candidates by price. A candidate joins the current cluster while it is within 0.5·ATR₁₄ of the cluster's lowest member; otherwise it starts a new cluster. The zone is [min, max] of the members, padded to at least 0.1·ATR wide. The zone's score is the sum of its members' weights. A zone is support if its midpoint is below the last close, otherwise resistance. Output: the top 3 zones of each kind, with their contributing tools, distance in % and in ATRs.

**Trendlines** (`engine/trendlines.py`). Every pair of the last 15 pivots is tried. A candidate needs ≥3 pivots within 0.25·ATR of the line and at most 1 close through the line between its anchors. Lines are ranked by touches − 2·violations, and up to 2 are kept per side. A line is **broken** at the first close beyond it by more than 0.25·ATR after its last touch. **Regression channel:** an OLS fit of the last 100 closes ± 2σ of the residuals.

**Fibonacci** (`engine/fibonacci.py`). For a dominant leg from start S to end E:
- retracement r = E − r·(E − S), for r ∈ {23.6, 38.2, 50, 61.8, 78.6}%;
- extension x = S + x·(E − S), for x ∈ {127.2, 161.8, 200, 261.8}%;
- AB=CD: D = C + k·(B − A), for k ∈ {1, 1.272, 1.618};
- a level is marked as confluence when another level's zone lies within 0.5·ATR of it.

**Candles** (`engine/candles.py`). Let body = \|C−O\|, range = H−L, and upper and lower shadows as usual. A "long body" is at least the 10-bar average body.
- **Doji:** body ≤ 10% of the range. It is a dragonfly, gravestone or long-legged doji according to its shadows.
- **Hammer / hanging man:** lower shadow ≥ 2·body and upper shadow ≤ 15% of the range.
- **Inverted hammer / shooting star:** the mirror image.
- **Two-bar and three-bar patterns:** engulfing, piercing and dark cloud (with midpoint tests), harami (the second body ≤ 50% of the first and inside it), tweezers (highs or lows within 0.1%), morning and evening star (a small middle body ≤ 30% of the first, then a close beyond the first bar's midpoint), three soldiers/crows, and marubozu (body ≥ 95% of the range).
- **Trend context:** the prior close is below (above) its SMA10 and below (above) the close 5 bars earlier.
- **Reporting:** a signal is reported only within 0.5·ATR of a top zone. It is *confirmed* when the next close is beyond the signal bar's close in the signal's direction.

**Divergence** (`engine/divergence.py`). For consecutive fractal lows (or highs) 5–60 bars apart within the last 120 bars:

| Price | Indicator | Divergence |
|---|---|---|
| Lower low | Higher low | Regular bullish |
| Higher low | Lower low | Hidden bullish |
| Higher high | Lower high | Regular bearish |
| Lower high | Higher high | Hidden bearish |

The indicators checked are RSI, the MACD histogram and OBV.

---

## 4. Chart patterns (`engine/patterns.py`)

Patterns are detected on 1.5×ATR ZigZag swings. The tolerances are listed in DECISIONS (Milestone 5), for example: tops within 3%; H&S shoulders within 5% with the head ≥ 0.5·ATR beyond them; boundary lines fitted within 0.5·ATR; flag poles ≥ 4·ATR; the O'Neil cup-with-handle rules.

**Lifecycle** (shared by all patterns):
- **forming:** the pattern is complete but price has not broken out.
- **confirmed:** a close beyond the breakout line. It is *volume-confirmed* when that bar's volume ≥ 1.5× the prior 50-bar average.
- **target hit.**
- **failed:** price closed through the invalidation level before breaking out, or (Bulkowski) moved less than 5% beyond the breakout before closing back through it.

**Targets.** A measured move (pattern height added to the breakout); for wedges and bump-and-run, a return toward the pattern start; for flags and pennants, the pole length.

**Reliability.** Each pattern carries Bulkowski's average move and failure rate from `engine/data/bulkowski.json`. These are approximate values and should be verified. Ranks are computed within the table for each breakout direction.

---

## 5. Context modules

**Relative strength** (`engine/relative_strength.py`):
- Ratio line R = C_stock/C_benchmark, aligned by date.
- Relative return over n days = (1 + r_stock)/(1 + r_bench) − 1, for n = 63/126/252.
- Mansfield = 100·(R/SMA₂₅₂ R − 1).
- New high/low = R at its 252-day extreme.
- RRG (open approximation): on the weekly R, s = EMA₁₀(R); RS-Ratio = 100 + z₁₄(s); RS-Momentum = 100 + z₁₄(ΔRS-Ratio). Quadrants are split at 100/100.
- Universe percentile and quintile of the 126-day relative return among the Nifty 50 constituents.

**Regime** (`engine/regime.py`):
- benchmark close vs SMA₂₀₀; the slope is the 20-session % change of SMA₂₀₀ (±0.25% counts as flat);
- VIX level and its percentile over 1 year and over all history;
- breadth = % of constituents above their SMA₅₀ and SMA₂₀₀;
- FII/DII 5- and 20-day net sums;
- USD/INR and Brent: close vs SMA₅₀ and the 20-day change (±1% counts as flat).

The label is **risk-on** when the index is above a rising SMA₂₀₀ with breadth > 60%, **risk-off** when it is below a falling SMA₂₀₀ with breadth < 30%, and **neutral** otherwise.

**India** (`engine/india.py`):
- **Delivery:** the last 20 sessions' DELIV_PER from the NSE bhavcopy. The trend is rising if the 5-day average > 1.05× the 20-day average and the slope > 0, and falling for the mirror condition.
- **Price band:** limits = reference close × (1 ± band%), where the band comes from `sec_list` and the reference is NSE's as-traded previous close. "Near circuit" means within 1% of a limit. F&O stocks have no fixed band.
- **OI quadrant:** from the near-month future's price change and the change in total futures OI:

  | Price | OI | Quadrant |
  |---|---|---|
  | ↑ | ↑ | Long build-up |
  | ↓ | ↑ | Short build-up |
  | ↑ | ↓ | Short covering |
  | ↓ | ↓ | Long unwinding |

- **PCR** = put OI / call OI for the nearest expiry, plus the strikes with the highest call and put OI.

**Seasonality** (`engine/seasonality.py`):
- Month-of-year statistics on completed exchange-local months: mean, median and hit rate (% of positive months). At least 10 years counts as sufficient.
- Results reaction: from the close before the announcement to the close of the first session that could react to it (same day if announced before the close, next day if after), plus the 5-session drift before and after.

---

## 6. Composite score (`engine/score.py`)

Each component produces a graded sub-score sᵢ ∈ [−1, 1], using `lerp(x, lo, hi) = clip(−1 + 2(x − lo)/(hi − lo), −1, 1)`. The total is Σ wᵢ·sᵢ, in [−100, 100], with weights from `config/scoring.yaml`.

| Component (weight) | Sub-score |
|---|---|
| Primary trend, weekly (25) | 0.4·structure (+1 HH/HL, −1 LH/LL, 0 range) + 0.3·lerp(close vs 40-week MA %, −10, 10) + 0.3·lerp(10-week slope of the MA %, −5, 5) |
| Intermediate trend, daily (20) | 0.6·[sign(C−SMA20) + sign(SMA20−SMA50) + sign(SMA50−SMA200)]/3 + 0.4·sign(+DI − −DI)·clip((ADX−15)/10, 0, 1) |
| Momentum (15) | Mean of three parts. RSI regime: when the 20-bar RSI range holds ≥ 40, 0.5 + (RSI−50)/30 capped at 1; when it holds ≤ 60, the mirror; otherwise 0.5·lerp(RSI, 30, 70). MACD part: 0.5·sign(MACD) + 0.5·sign(histogram change over 3 bars). ROC part: lerp(12-1 ROC, −20, 20) |
| Relative strength (15) | Mean of: RS new high (+1) or new low (−1), else lerp(RS 52-week position, 0, 100); (quintile − 3)/2; lerp(Mansfield, −10, 10) |
| Volume / accumulation (10) | Mean of: OBV (+1 rising with price, +0.5 rising while price falls, −1 falling while price rises, −0.5 falling with price); lerp(CMF, −0.1, 0.1); delivery trend (+1 rising, −0.5 falling) |
| Pattern & level (10) | clip of: +1 for a confirmed bullish pattern (+0.3 if only forming) − the same for bearish, + 0.7·strength when within 1 ATR of the strongest support − 0.7·strength at resistance, where strength = clip(zone score/15, 0.3, 1) |
| Market regime (5) | Mean of: index vs SMA₂₀₀ (+1 above and rising, +0.5 above, −0.5 below, −1 below and falling) and lerp(breadth, 30, 60) |

**Verdict bands:**

| Score | Verdict |
|---|---|
| ≥ +60 | Strong bullish |
| +20 to +59 | Bullish |
| −19 to +19 | Neutral/range |
| −59 to −20 | Bearish |
| ≤ −60 | Strong bearish |

**Confidence.** Start at High if the weekly and daily sub-scores have the same sign (|s| ≥ 0.2) *and* at least 3 families align with the total's sign. Start at Medium if only one of those holds, and Low if neither. Then drop one grade for each of:
- ADX < 20;
- weekly and daily conflict;
- results or a major event inside the holding window;
- data degraded or delayed.

A component without data scores 0 and is flagged as unavailable.

---

## 7. Investment plan (`engine/plan.py`)

The plan is long only: Indian cash equity cannot be held short overnight. A score below +20 gives **no trade**, with the reasons and the level that would change the verdict.

**Inputs.** Capital (default ₹10,00,000), risk r (0.25–2%, default 1%), horizon (inferred: Long-term if the weekly sub-score ≥ 0.5, the daily ≥ 0.3 and the score ≥ 60; Positional if both > 0.2; else Swing), and maximum portfolio heat (6%).

**Entries** (40/30/30):
- **T1:** a confirmed bullish candle at support within 1 ATR (a limit order). Otherwise a breakout: a close above the trigger on ≥1.5× volume. The trigger is a forming bullish pattern's breakout level, or else the nearest resistance within 3 ATR. The order is a stop-limit / GTT buy-stop.
- **T2:** a pullback or throwback zone, from the highest of (the first support below T1, Fib 50% of an up leg, T1 − 1.5 ATR) up to the breakout level. Limit/GTT.
- **T3:** a close above the post-entry swing high with the score still ≥ +20. The current estimate is max(T1 + 1.5 ATR, last swing high). Stop-limit/GTT.
- Never average down below the stop.

**Stop.** stop = min(structural, volatility, lowest entry − 0.1 ATR), where:
- structural = the low of the strongest support zone below the entries − {0.25, 0.35, 0.5}·ATR;
- volatility = T1 − {2, 2.5, 3}·ATR, for Swing, Positional and Long-term respectively.

**R:R gate.** (first resistance low − T1)/(T1 − stop) must be ≥ 2, otherwise the result is "no trade".

**Size:**
- N = ⌊(capital·r)/Σ wᵢ(entryᵢ − stop)⌋. Each tranche quantity is ⌊N·wᵢ⌋, so the total risk is ≤ capital·r.
- N is also capped at ⌊capital/highest entry⌋, so there is no leverage.
- Gap-risk size = ⌊(capital·r)/((avg entry − stop) + stop·g₉₅)⌋, where g₉₅ is the 95th percentile of adverse overnight gaps over 750 sessions.

**Exits:**
- **Target 1 (33%):** the first resistance zone if it is ≥ 1.5R away, else 2R. Afterwards the stop moves to breakeven.
- **Target 2 (33%):** whichever bullish pattern target or Fib 161.8% extension is closest to a resistance zone.
- **Runner (34%):**
  - Positional: Chandelier exit, HH₂₂ − 3·ATR₂₂;
  - Swing: the higher of the 20-day low and Supertrend;
  - Long-term: a weekly close below the 40-week MA.
- **Time stop:** no 1R of progress within 10, 40 or 120 sessions.
- **Thesis stop:** score < 0 or a confirmed bearish pattern.

**Scenarios.**
- Bull: trigger = T1, targets = T1 and T2 targets.
- Base: the range between the nearest support and resistance.
- Bear: trigger = the stop, targets = the supports below it.
- Probabilities: P(bull) = backtest hit rate (Target 1 reached), P(bear) = backtest stop rate, P(base) = the remainder. The sample size is shown. Under 30 trades, sector peers are pooled in.

**Volatility cone.** 1σₙ = price·σ_daily·√n, with σ_daily the 60-day standard deviation of log returns, for n = 5, 20 and 60. Both the ±1σ and ±2σ ranges are shown.

**Calendar.** The next results date, the F&O monthly expiry (from the F&O bhavcopy, else the last Tuesday of the month) and the Nifty semi-annual rebalancing, each flagged when it falls inside the horizon.

**Live tracker.** For tranches marked as taken it reports P&L, the distance to the stop and targets, and the next rule. It raises alerts when price enters an entry zone, a target or stop is hit, or the score changes verdict band.

---

## 8. Backtest (`engine/backtest.py`)

**Signals.** At bar t's close, the score is the indicator-computable composite (Section 6 without the pattern/level component). The entry signal is score ≥ 20 (a parameter), Cₜ > the highest high of the prior N bars, and Vₜ ≥ 1.5× the 50-bar average.

**Fills:**
- T1 is a market order at Oₜ₊₁.
- T2 is a limit at the breakout level.
- T3 is a market order after a close above the post-entry high with the score ≥ 20.
- The stop and targets are resting orders, filled at their level, or at the open if price gaps through.
- Slippage of 0.05% worsens every fill.

**Exits.** Target 1 at 2R (sell 33%, stop to breakeven), Target 2 at 3.5R (sell half of the remainder), the trailing runner, a time stop, and a thesis stop (score < 0).

**Costs per order** (`config/costs.yaml`):
- STT 0.1% on both sides;
- exchange charges: NSE 0.00297%, BSE 0.00375%;
- SEBI fee ₹10/crore;
- stamp duty 0.015% on buys;
- GST 18% on (brokerage + exchange charges + SEBI fee);
- brokerage configurable (₹0 by default).

**Metrics:**
- CAGR = (E_end/E_start)^(1/years) − 1;
- maximum drawdown of the daily marked-to-market equity;
- Sharpe = mean/σ of daily returns × √252;
- Sortino uses the σ of negative returns only;
- win rate, average win and loss, expectancy = mean R-multiple (net P&L / initial risk);
- profit factor = gross profit / gross loss;
- exposure = % of bars in the market;
- trade count, average holding period, total costs.

**Walk-forward.** Rolling windows of 3 years in-sample followed by 1 year out-of-sample, stepped by 1 year. In each window, the in-sample expectancy is maximised over the grid {entry score 20/30/40} × {breakout 20/55} × {stop 2/2.5/3 ATR}, and the next year is traded with the chosen parameters only. The **overfitting warning** fires when combinations × windows > out-of-sample trades/2.
