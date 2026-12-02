"""Workspace service: wires providers, NSE archives, the engine and the store together for the API, the streaming
hub and the MCP server. Every response carries its data source and timestamp."""

from __future__ import annotations

import json
import logging
import threading
import time
from datetime import UTC, date, datetime
from functools import lru_cache
from importlib import resources
from pathlib import Path

import pandas as pd

from engine import backtest as bt
from engine import indicators as ind
from engine.analysis import Analysis, AnalysisInputs, run_analysis
from engine.plan import Plan, SetupStats, build_plan, track

from ..data import calendar as mcal
from ..data.cache import ParquetCache
from ..data.models import History, Instrument, Quote
from ..data.nse import NSEArchives
from ..data.providers.alphavantage import AlphaVantageProvider
from ..data.providers.base import DataProvider, ProviderError
from ..data.providers.budget import Budget
from ..data.providers.kite import KiteProvider
from ..data.providers.twelvedata import TwelveDataProvider
from ..data.providers.upstox import TokenStore, UpstoxProvider
from ..data.providers.yfinance_provider import YFinanceProvider
from ..data.resample import resample_ohlcv
from ..data.resolver import candidates
from ..data.router import DataRouter
from ..settings import Settings, get_settings
from ..store import Store

log = logging.getLogger(__name__)


def _secret(v) -> str | None:
    return v.get_secret_value() if v is not None else None


@lru_cache
def nifty50() -> list[str]:
    seed = json.loads(resources.files("engine").joinpath("data/instruments.json").read_text())
    return [r["nse_symbol"] + ".NS" for r in seed["india"] if r.get("nifty50")]


class Workspace:
    def __init__(self, settings: Settings | None = None, yf: YFinanceProvider | None = None, nse: NSEArchives | None = None,
                 store: Store | None = None, extra_providers: list[DataProvider] | None = None, today: date | None = None):
        self.settings = s = settings or get_settings()
        cache = Path(s.cache_dir)
        self.yf = yf or YFinanceProvider(cache=ParquetCache(cache))
        self.upstox = UpstoxProvider(_secret(s.upstox_api_key), _secret(s.upstox_api_secret), s.upstox_redirect_uri,
                                     TokenStore(cache / "upstox_token.json"), cache)
        self.kite = KiteProvider(_secret(s.kite_api_key), _secret(s.kite_api_secret), TokenStore(cache / "kite_token.json"), cache)
        self.av = AlphaVantageProvider(_secret(s.alphavantage_api_key), Budget("alphavantage", 25, 5, cache / "budget_av.json"))
        self.td = TwelveDataProvider(_secret(s.twelvedata_api_key), Budget("twelvedata", 800, 8, cache / "budget_td.json"))
        providers = extra_providers if extra_providers is not None else [self.upstox, self.kite, self.yf, self.av, self.td]
        self.router = DataRouter(providers)
        self.nse = nse or NSEArchives(cache_dir=cache)
        self.store = store or Store(cache / "ta.sqlite")
        self.today = today
        self._lock = threading.Lock()
        self._analysis_cache: dict[tuple, tuple[float, Analysis, dict]] = {}
        self._bt_cache: dict[tuple, tuple[str, dict]] = {}
        self._universe: tuple[str, dict[str, pd.DataFrame]] | None = None

    # ---------------- basics ----------------
    def resolve(self, q: str) -> Instrument:
        return self.router.resolve(q)

    def search(self, q: str) -> list[dict]:
        out = [i.model_dump() for i in candidates(q, 8)]
        if len(out) < 3:
            seen = {o["symbol"] for o in out}
            for hit in self.yf.search(q):
                if hit.get("symbol") and hit["symbol"] not in seen:
                    out.append({"symbol": hit["symbol"], "name": hit.get("longname") or hit.get("shortname") or hit["symbol"],
                                "exchange": hit.get("exchDisp") or hit.get("exchange")})
        return out[:10]

    def market_status(self, inst: Instrument) -> str:
        return mcal.market_status(inst.calendar)

    def history(self, symbol: str, interval: str = "1d", adjusted: bool = True) -> History:
        return self.router.history(symbol, interval, adjusted=adjusted)

    def quote(self, symbol: str) -> Quote:
        return self.router.quote(symbol)

    def daily(self, symbol: str) -> History:
        """Adjusted daily history for the engine (yfinance first: long, corporate-action adjusted)."""
        try:
            return self.yf.history(symbol, "1d", adjusted=True)
        except ProviderError:
            return self.router.history(symbol, "1d", adjusted=True)

    def _optional_daily(self, symbol: str | None) -> pd.DataFrame | None:
        if not symbol:
            return None
        try:
            return self.daily(symbol).df
        except (ProviderError, LookupError, FileNotFoundError) as e:
            log.info("optional series %s unavailable: %s", symbol, e)
            return None

    def _bulk_universe(self, day: str) -> dict[str, pd.DataFrame] | None:
        """One bulk yfinance download (2 years, adjusted) for all Nifty 50 names, cached on disk for the day. Used only with
        the live yfinance provider; replay providers (tests) fall back to per-symbol history."""
        from ..data.providers.yfinance_provider import default_fetch

        if getattr(self.yf, "_fetch", None) is not default_fetch:
            return None
        path = Path(self.settings.cache_dir) / f"universe_{day}.parquet"
        try:
            wide = None
            if path.exists():
                try:
                    wide = pd.read_parquet(path)
                except Exception:
                    wide = None
            if wide is None:
                import yfinance as yf

                raw = yf.download(nifty50(), period="2y", interval="1d", auto_adjust=True, group_by="ticker", threads=True, progress=False)
                frames = {}
                for sym in nifty50():
                    if sym in raw.columns.get_level_values(0):
                        sub = raw[sym].dropna(how="all")
                        sub.columns = [c.lower() for c in sub.columns]
                        frames[sym] = sub[["open", "high", "low", "close", "volume"]]
                wide = pd.concat(frames, axis=1)
                try:  # the cache is optional (pyarrow is not installed on the hosted web app)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    wide.to_parquet(path)
                except Exception as e:
                    log.info("universe cache not written: %s", e)
            uni = {}
            for sym in wide.columns.get_level_values(0).unique():
                df = wide[sym].dropna()
                if len(df) >= 200:
                    idx = pd.DatetimeIndex(df.index)
                    df.index = idx.tz_localize("Asia/Kolkata").tz_convert("UTC") if idx.tz is None else idx.tz_convert("UTC")
                    uni[sym] = df
            return uni or None
        except Exception as e:
            log.info("bulk universe download failed, falling back to per-symbol: %s", e)
            return None

    def universe(self) -> dict[str, pd.DataFrame]:
        day = str(self.today or date.today())
        if self._universe and self._universe[0] == day:
            return self._universe[1]
        bulk = self._bulk_universe(day)
        if bulk:
            self._universe = (day, bulk)
            return bulk
        uni = {}
        for s in nifty50():
            df = self._optional_daily(s)
            if df is not None and len(df) >= 200:
                uni[s] = df.iloc[-300:]
        self._universe = (day, uni)
        return uni

    def flows(self) -> pd.DataFrame | None:
        f = self.store.flows()
        today = self.today or date.today()
        if f is None or pd.Timestamp(f.index[-1]).date() < today:
            rows = self.nse.fii_dii()
            if rows:
                self.store.add_flows(rows)
                f = self.store.flows()
        return f

    # ---------------- analysis ----------------
    def analysis_inputs(self, symbol: str, params: ind.IndicatorParams | None = None) -> tuple[AnalysisInputs, Instrument]:
        inst = self.resolve(symbol)
        h = self.daily(inst.symbol)
        india = inst.currency == "INR" and inst.kind in ("equity", "index")
        bench_sym = inst.benchmark
        end = self.today or pd.Timestamp(h.df.index[-1]).date()
        sources = {"prices": f"{h.source} @ {h.as_of.isoformat()}" + (" (delayed)" if h.delayed else "")}
        delivery = fo = bands = None
        if india:
            base = inst.nse_symbol or inst.symbol.split(".")[0]
            if inst.kind == "equity":
                delivery = self.nse.delivery_history(base, end)
                bands = self.nse.price_bands(None)
                sources["delivery %"] = f"NSE bhavcopy @ {delivery.index[-1].date()}" if delivery is not None else "unavailable"
                sources["price band"] = "NSE sec_list" if bands is not None else "unavailable"
            latest = self.nse.latest_fo(end)
            fo = latest[0] if latest else None
            sources["F&O"] = f"NSE F&O bhavcopy @ {fo['TradDt'].max().date()}" if fo is not None else "unavailable"
        earnings = self._earnings(inst.symbol)
        flows = self.flows() if india else None
        sources["FII/DII"] = "NSE fiidiiTradeReact (accumulated)" if flows is not None else "unavailable"
        inp = AnalysisInputs(
            symbol=inst.symbol, name=inst.name, exchange=inst.exchange, currency=inst.currency, timezone=inst.timezone, daily=h.df,
            source=h.source, as_of=h.as_of, delayed=h.delayed and not self.upstox.available(),
            benchmark_name=bench_sym, benchmark=self._optional_daily(bench_sym), sector_name=inst.sector_index,
            sector=self._optional_daily(inst.sector_index),
            vix=self._optional_daily("^INDIAVIX" if india else "^VIX"),
            universe=self.universe() if india and inst.exchange in ("NSE", "BSE") else None, flows=flows,
            usdinr=self._optional_daily("USDINR=X") if india else None, brent=self._optional_daily("BZ=F") if india else None,
            delivery=delivery, fo=fo, bands=bands, fno=inst.fno, earnings_dates=earnings, params=params, sources=sources)
        return inp, inst

    def _earnings(self, symbol: str) -> list[pd.Timestamp]:
        path = Path(self.settings.cache_dir) / "earnings" / f"{symbol}.json"
        if path.exists() and time.time() - path.stat().st_mtime < 86400:
            return [pd.Timestamp(x) for x in json.loads(path.read_text())]
        try:
            import yfinance as yf

            e = yf.Ticker(symbol).get_earnings_dates(limit=60)
            dates = [pd.Timestamp(t).isoformat() for t in e.index] if e is not None else []
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(dates))
            return [pd.Timestamp(x) for x in dates]
        except Exception as ex:
            log.info("earnings dates unavailable for %s: %s", symbol, ex)
            return []

    def analyze(self, symbol: str, params: ind.IndicatorParams | None = None, max_age_s: float = 60) -> tuple[Analysis, Instrument]:
        key = (symbol.upper(), params.model_dump_json() if params else "")
        hit = self._analysis_cache.get(key)
        if hit and time.time() - hit[0] < max_age_s:
            return hit[1], hit[2]["instrument"]
        inp, inst = self.analysis_inputs(symbol, params)
        a = run_analysis(inp)
        self._analysis_cache[key] = (time.time(), a, {"instrument": inst, "daily": inp.daily})
        try:
            self.store.save_snapshot(a.symbol, a.score.total, a.score.verdict, {"score": a.score.total, "verdict": a.score.verdict,
                                                                                  "as_of": a.as_of, "price": a.price})
        except Exception as e:  # the store is a convenience; never fail the analysis on it
            log.warning("snapshot not saved: %s", e)
        return a, inst

    def daily_for(self, a: Analysis) -> pd.DataFrame:
        for _t, an, extra in self._analysis_cache.values():
            if an is a:
                return extra["daily"]
        return self.daily(a.symbol).df

    def plan(self, symbol: str, capital: float | None = None, risk_pct: float | None = None, horizon: str | None = None,
             params: ind.IndicatorParams | None = None) -> tuple[Plan, Analysis]:
        a, inst = self.analyze(symbol, params)
        stats = self.setup_stats(a.symbol)
        p = build_plan(a, self.daily_for(a), capital=capital or self.settings.default_capital_inr,
                       risk_pct=risk_pct or self.settings.default_risk_pct, horizon=horizon, setup_stats=stats)
        return p, a

    def tracker(self, symbol: str, plan: Plan, price: float):
        state = self.store.get_plan_state(symbol)
        hist = self.store.score_history(symbol, 2)
        now_s = hist[0][1] if hist else None
        prev_s = hist[1][1] if len(hist) > 1 else None
        return track(plan, state.get("taken", {}), price, now_s, prev_s)

    # ---------------- backtest ----------------
    def backtest(self, symbol: str, years: int = 10, walk: bool = True, horizon: str = "Positional") -> dict:
        inst = self.resolve(symbol)
        key = (inst.symbol, years, walk, horizon)
        day = str(self.today or date.today())
        if key in self._bt_cache and self._bt_cache[key][0] == day:
            return self._bt_cache[key][1]
        d = self.daily(inst.symbol)
        bench = self._optional_daily(inst.benchmark)
        df = d.df[d.df.index >= d.df.index[-1] - pd.DateOffset(years=years + 2)]
        sc = bt.score_series(df, bench)
        params = bt.Params(horizon=horizon)
        res = bt.run_backtest(df, bench, params, years=years, symbol=inst.symbol, exchange="BSE" if inst.exchange == "BSE" else "NSE", score=sc)
        out = {"symbol": inst.symbol, "source": f"{d.source} @ {d.as_of.isoformat()}", "backtest": res.model_dump()}
        if walk:
            out["walk_forward"] = bt.walk_forward(df, bench, params, score=sc).model_dump()
        self._bt_cache[key] = (day, out)
        return out

    def report(self, symbol: str, fmt: str = "docx", include_backtest: bool = True) -> Path:
        from ..report import export

        if fmt not in ("docx", "html"):
            raise ValueError("format must be docx or html")
        p, a = self.plan(symbol)
        bt_out = None
        if include_backtest:
            try:
                bt_out = self.backtest(a.symbol, years=10, walk=False)
            except Exception as e:  # a report without a backtest is still useful
                log.warning("backtest for report failed: %s", e)
        return export(a, p, self.daily_for(a), fmt, Path(self.settings.reports_dir), bt_out)

    def setup_stats(self, symbol: str) -> SetupStats | None:
        for (sym, _y, _w, _h), (_d, out) in self._bt_cache.items():
            if sym == symbol:
                return SetupStats(**out["backtest"]["setup_stats"])
        return None

    # ---------------- chart helpers ----------------
    def indicator_series(self, symbol: str, interval: str, columns: list[str], params: ind.IndicatorParams | None = None) -> dict:
        h = self.history(symbol, interval)
        inst = self.resolve(symbol)
        frame = ind.compute_all(h.df, params, tz=inst.timezone, intraday=interval in ("1m", "5m", "15m", "30m", "1h"))
        if "rs" in columns and inst.benchmark:
            try:
                b = self.history(inst.benchmark, interval).df["close"].reindex(h.df.index, method="ffill")
                frame["rs"] = h.df["close"] / b * 100
            except (ProviderError, LookupError, FileNotFoundError):
                pass
        t = [int(pd.Timestamp(x).timestamp()) for x in frame.index]
        cols = columns or list(frame.columns)
        series = {c: [[ti, None if v != v else round(float(v), 6)] for ti, v in zip(t, frame[c].tolist(), strict=True)]
                  for c in cols if c in frame}
        return {"symbol": inst.symbol, "interval": interval, "source": h.source, "as_of": h.as_of.isoformat(), "series": series}

    def weekly(self, symbol: str) -> pd.DataFrame:
        inst = self.resolve(symbol)
        return resample_ohlcv(self.daily(symbol).df, "1wk", inst.timezone)

    def status(self) -> dict:
        return {"time": datetime.now(UTC).isoformat(),
                "providers": [{"name": p.name, "available": p.available(), "live": p.live} for p in self.router.providers],
                "upstox": self.upstox.tokens.info() | {"configured": bool(self.upstox.api_key)},
                "kite": self.kite.tokens.info() | {"configured": bool(self.kite.api_key)},
                "alphavantage_budget_remaining": self.av.budget.remaining() if self.av.api_key else None,
                "twelvedata_budget_remaining": self.td.budget.remaining() if self.td.api_key else None,
                "markets": {"XNSE": mcal.market_status("XNSE"), "NYSE": mcal.market_status("NYSE")}}
