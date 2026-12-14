#!/usr/bin/env python3
"""A-team indicator scanner and local, read-only trading dashboard."""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import json
import math
import os
import statistics
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
WEB_DIR = ROOT / "web"
OUTPUT_DIR = ROOT / "output"
UNIVERSE_FILE = DATA_DIR / "nikkei225.csv"
POSITIONS_FILE = DATA_DIR / "positions.json"
ENTRY_CANDIDATES_FILE = DATA_DIR / "entry_candidates.json"
ACCOUNT_FILE = DATA_DIR / "account.json"
LOG_DIR = ROOT / "logs"
LOG_FILE = LOG_DIR / "server.log"
MAX_POSITIONS = 10
MAX_POSITION_YEN = 330_000
MAX_PORTFOLIO_YEN = 3_300_000
DEFAULT_CASH = 1_000_000
DEFAULT_MARGIN_LIMIT = 3_300_000
LOT_SIZE = 100
PRICE_MIN = 100
PRICE_MAX = 1_800
MARKET_SYMBOL = "^N225"
YAHOO_CHART = "https://query1.finance.yahoo.com/v8/finance/chart/"
UNIVERSE_CSV_URL = "https://cdn.ja.listbase.org/economy/ja-nikkei225-kosei-meigara_JA.csv"
JST = dt.timezone(dt.timedelta(hours=9))
MYT = dt.timezone(dt.timedelta(hours=8))
ENTRY_TIMING = {
    "tomorrow_open_fallback": "08:00 MYT（09:00 JST）寄り",
    "closing_reprompt": "14:30 MYT（15:30 JST）引け",
    "today_close": "14:30 MYT（15:30 JST）引け",
}
ENTRY_LABELS = {
    "tomorrow_open_fallback": "寄り買い",
    "closing_reprompt": "引け買い再提示",
    "today_close": "引け買い",
}
ENTRY_TYPES = ("today_close", "tomorrow_open_fallback", "closing_reprompt")
PAPER_SEED = (
    {"code": "7186", "name": "横浜フィナンシャルグループ", "shares": 200, "entry_price": 1524.5, "method": "B5", "entry_type": "tomorrow_open_fallback"},
    {"code": "7211", "name": "三菱自動車工業", "shares": 1500, "entry_price": 280.5, "method": "B5", "entry_type": "today_close"},
    {"code": "6753", "name": "シャープ", "shares": 1000, "entry_price": 423.0, "method": "B5", "entry_type": "today_close"},
)


def _log(message: str) -> None:
    """Append a timestamped line to logs/server.log, rotating at 2 MB."""
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        if LOG_FILE.exists() and LOG_FILE.stat().st_size > 2_000_000:
            LOG_FILE.replace(LOG_FILE.with_name("server.log.1"))
        stamp = dt.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %z")
        with LOG_FILE.open("a", encoding="utf-8") as stream:
            stream.write("{} {}\n".format(stamp, message))
    except OSError:
        pass


def _json_request(url: str, timeout: int = 20) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (compatible; ATeamIndicator/1.0)"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _cache_path(ticker: str) -> Path:
    safe = ticker.replace("^", "index-").replace(".", "_")
    return DATA_DIR / "history" / (safe + ".json")


def _bar_date(timestamp: int) -> dt.date:
    return dt.datetime.fromtimestamp(timestamp, dt.timezone.utc).astimezone(JST).date()


def _parse_chart(payload: dict[str, Any], ticker: str) -> list[dict[str, Any]]:
    result = payload.get("chart", {}).get("result")
    if not result:
        error = payload.get("chart", {}).get("error") or {}
        raise RuntimeError("Yahoo Finance chart response is empty for {}: {}".format(ticker, error.get("description", "no data")))
    chart = result[0]
    meta = chart.get("meta") or {}
    quote = chart.get("indicators", {}).get("quote", [{}])[0]
    adjusted = chart.get("indicators", {}).get("adjclose", [{}])
    adjusted_closes = adjusted[0].get("adjclose", []) if adjusted else []
    timestamps = chart.get("timestamp", [])
    # Yahoo publishes the settled price of the latest session in meta while the
    # matching candle still carries close/adjclose = null. Use that price as the
    # close of the session it belongs to.
    settled_price = meta.get("regularMarketPrice")
    settled_date = None
    if meta.get("regularMarketTime") is not None:
        settled_date = _bar_date(int(meta["regularMarketTime"]))
    elif timestamps:
        settled_date = _bar_date(timestamps[-1])
    rows = []
    factor = 1.0
    for index, timestamp in enumerate(timestamps):
        bar_date = _bar_date(timestamp)
        close = (quote.get("close") or [None])[index]
        if close is None and settled_price is not None and bar_date == settled_date:
            close = float(settled_price)
        if close is None:
            continue
        adjclose = adjusted_closes[index] if index < len(adjusted_closes) else None
        if adjclose is None:
            adjclose = close * factor
        factor = (adjclose / close) if close else factor
        open_price = (quote.get("open") or [None])[index]
        high = (quote.get("high") or [None])[index]
        low = (quote.get("low") or [None])[index]
        open_price = close if open_price is None else open_price
        high = close if high is None else high
        low = close if low is None else low
        rows.append({
            "date": bar_date.isoformat(),
            "open": open_price,
            "high": high,
            "low": low,
            "close": close,
            "adjclose": adjclose,
            "adjopen": open_price * factor,
            "adjhigh": high * factor,
            "adjlow": low * factor,
            "volume": (quote.get("volume") or [0] * len(timestamps))[index] or 0,
        })
    if not rows:
        raise RuntimeError("Yahoo Finance returned no usable candles for {}".format(ticker))
    return rows


def fetch_chart(ticker: str, range_: str = "2y", interval: str = "1d") -> list[dict[str, Any]]:
    params = urllib.parse.urlencode({"range": range_, "interval": interval, "events": "div,splits"})
    payload = _json_request(YAHOO_CHART + urllib.parse.quote(ticker, safe="") + "?" + params)
    return _parse_chart(payload, ticker)


def _read_cache(ticker: str, max_age: int = 3600) -> list[dict[str, Any]] | None:
    path = _cache_path(ticker)
    try:
        if time.time() - path.stat().st_mtime < max_age:
            return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return None


def get_history(ticker: str, max_age: int = 3600, force: bool = False) -> list[dict[str, Any]]:
    if not force:
        cached = _read_cache(ticker, max_age)
        if cached:
            return cached
    rows = fetch_chart(ticker)
    path = _cache_path(ticker)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows, separators=(",", ":")), encoding="utf-8")
    return rows


def load_universe() -> list[dict[str, str]]:
    if UNIVERSE_FILE.exists():
        with UNIVERSE_FILE.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        universe = [
            {"code": row["code"].strip().zfill(4), "name": row["name"].strip(), "ticker": row.get("ticker", "").strip() or row["code"].strip().zfill(4) + ".T"}
            for row in rows
            if row.get("code", "").strip() and row.get("name", "").strip()
        ]
        if not universe:
            raise RuntimeError("{} contains no valid constituents".format(UNIVERSE_FILE))
        return universe

    request = urllib.request.Request(UNIVERSE_CSV_URL, headers={"User-Agent": "Mozilla/5.0 (compatible; ATeamIndicator/1.0)"})
    try:
        with urllib.request.urlopen(request, timeout=25) as response:
            source_csv = response.read().decode("utf-8-sig", errors="replace")
    except (urllib.error.URLError, TimeoutError) as error:
        raise RuntimeError(
            "Could not load the Nikkei 225 constituent CSV. Create data/nikkei225.csv "
            "with code,name[,ticker] columns or retry with internet access. {}".format(error)
        ) from error
    reader = csv.DictReader(io.StringIO(source_csv))
    universe = []
    seen_codes = set()
    for row in reader:
        code = str(row.get("Code", "")).strip().upper()
        name = str(row.get("Company", "")).strip()
        if code and name and code not in seen_codes:
            seen_codes.add(code)
            universe.append({"code": code, "name": name, "ticker": code + ".T"})
    if len(universe) < 200:
        raise RuntimeError("Nikkei 225 constituent CSV returned only {} entries; provide data/nikkei225.csv".format(len(universe)))
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with UNIVERSE_FILE.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["code", "name", "ticker"])
        writer.writeheader()
        writer.writerows(universe)
    return universe


def _values(bars: list[dict[str, Any]], field: str = "adjclose") -> list[float]:
    return [float(bar[field]) for bar in bars if bar.get(field) is not None]


def _returns(values: list[float]) -> list[float]:
    return [values[index] / values[index - 1] - 1 for index in range(1, len(values)) if values[index - 1] != 0]


def _pct_change(values: list[float], periods: int) -> float | None:
    if len(values) <= periods or values[-periods - 1] == 0:
        return None
    return values[-1] / values[-periods - 1] - 1


def _quantile(values: list[float], fraction: float) -> float:
    if not values:
        return math.inf
    ordered = sorted(values)
    point = (len(ordered) - 1) * fraction
    lower = int(point)
    upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (point - lower)


def _rolling_midpoint(bars: list[dict[str, Any]], period: int) -> list[float | None]:
    output: list[float | None] = [None] * len(bars)
    for index in range(period - 1, len(bars)):
        window = bars[index - period + 1:index + 1]
        highs = [bar.get("adjhigh") for bar in window]
        lows = [bar.get("adjlow") for bar in window]
        if all(value is not None for value in highs + lows):
            output[index] = (max(highs) + min(lows)) / 2
    return output


def _correlation(left: list[float], right: list[float]) -> float | None:
    count = min(len(left), len(right))
    if count < 2:
        return None
    left, right = left[-count:], right[-count:]
    mean_l, mean_r = statistics.mean(left), statistics.mean(right)
    variance_l = sum((value - mean_l) ** 2 for value in left)
    variance_r = sum((value - mean_r) ** 2 for value in right)
    if variance_l == 0 or variance_r == 0:
        return None
    return sum((a - mean_l) * (b - mean_r) for a, b in zip(left, right)) / math.sqrt(variance_l * variance_r)


def ritual_score(bars: list[dict[str, Any]], window: int = 60) -> float | None:
    """Share of large up days whose next bar closed below its open.

    The window excludes the current bar: returns run from j-60 to j-1, the
    threshold is the 75th percentile of |return| inside that window, and the
    next bar of a large up day may be the current bar j.
    """
    if len(bars) < window + 2:
        return None
    closes = [float(bar["adjclose"]) for bar in bars]
    opens = [float(bar["adjopen"]) for bar in bars]
    last = len(bars) - 1
    returns = [closes[index] / closes[index - 1] - 1 for index in range(last - window, last)]
    threshold = _quantile([abs(value) for value in returns], 0.75)
    big = [index for index, value in enumerate(returns) if value > 0 and abs(value) > threshold]
    if not big:
        return 0.0
    bearish_followups = sum(
        1 for index in big
        if closes[last - window + index + 1] < opens[last - window + index + 1]
    )
    return bearish_followups / len(big)


def _indicator_record(stock: dict[str, str], bars: list[dict[str, Any]], market_bars: list[dict[str, Any]], stress: float) -> dict[str, Any] | None:
    closes = _values(bars)
    if len(closes) < 90 or not bars:
        return None
    price = float(bars[-1]["close"])
    adjusted_price = closes[-1]
    return20 = _pct_change(closes, 20)
    if return20 is None:
        return None
    return1 = _pct_change(closes, 1)

    ritual = ritual_score(bars)
    stock_returns = _returns(closes)[-60:]
    market_returns = _returns(_values(market_bars))[-60:]
    count = min(len(stock_returns), len(market_returns))
    correlation = _correlation(stock_returns[-count:], market_returns[-count:]) if count else None
    residual = None
    if count >= 2:
        variance = sum((value - statistics.mean(market_returns[-count:])) ** 2 for value in market_returns[-count:])
        beta = (
            sum((a - statistics.mean(stock_returns[-count:])) * (b - statistics.mean(market_returns[-count:])) for a, b in zip(stock_returns[-count:], market_returns[-count:])) / variance
            if variance else 0
        )
        residual = sum(a - beta * b for a, b in zip(stock_returns[-count:], market_returns[-count:]))

    intraday_returns = [
        math.log(float(bar["close"]) / float(bar["open"]))
        for bar in bars[-60:]
        if bar.get("open") and bar.get("close") and float(bar["open"]) > 0
    ]
    intraday = sum(intraday_returns) if len(intraday_returns) >= 30 else None

    tenkan = _rolling_midpoint(bars, 9)
    kijun = _rolling_midpoint(bars, 26)
    span_a = [(a + b) / 2 if a is not None and b is not None else None for a, b in zip(tenkan, kijun)]
    span_b = _rolling_midpoint(bars, 52)
    cloud_index = len(bars) - 1 - 26
    cloud_top = max(span_a[cloud_index], span_b[cloud_index]) if cloud_index >= 0 and span_a[cloud_index] is not None and span_b[cloud_index] is not None else None
    kijun_now = kijun[-1]
    kijun_deviation = (adjusted_price / kijun_now - 1) if kijun_now else None
    five_day_down = len(closes) > 5 and closes[-1] < closes[-6]
    cloud_distance = (adjusted_price / cloud_top - 1) if cloud_top else None

    return {
        **stock,
        "price": price,
        "adjusted_price": adjusted_price,
        "return20": return20,
        "return1": return1,
        "ritual": ritual,
        "correlation": correlation,
        "residual_raw": residual,
        "intraday_raw": intraday,
        "stress": stress,
        "cloud_top": cloud_top,
        "kijun": kijun_now,
        "kijun_deviation": kijun_deviation,
        "cloud_distance": cloud_distance,
        "five_day_down": five_day_down,
    }


def _rank_scores(records: list[dict[str, Any]]) -> None:
    available = [record for record in records if record["residual_raw"] is not None and record["intraday_raw"] is not None]
    count = len(available)
    if not count:
        return
    for key in ("residual_raw", "intraday_raw"):
        ordered = sorted(available, key=lambda row: row[key])
        for rank, record in enumerate(ordered, start=1):
            record[key.replace("_raw", "_rank")] = rank / count
    for record in available:
        record["residual_score"] = (record["residual_rank"] + record["intraday_rank"]) / 2


def screen(
    universe: list[dict[str, str]],
    histories: dict[str, list[dict[str, Any]]],
    market_bars: list[dict[str, Any]],
    positions: list[dict[str, Any]] | None = None,
    now: dt.datetime | None = None,
) -> dict[str, Any]:
    positions = positions or []
    current_prices = {symbol: rows[-1]["close"] for symbol, rows in histories.items() if rows}
    eligible_universe = [stock for stock in universe if stock["ticker"] in histories and histories[stock["ticker"]]]
    down_count = sum(1 for stock in eligible_universe if (_pct_change(_values(histories[stock["ticker"]]), 20) or 0) <= -0.10)
    stress = down_count / len(eligible_universe) if eligible_universe else 0.0
    records = [
        record for stock in eligible_universe
        if (record := _indicator_record(stock, histories[stock["ticker"]], market_bars, stress)) is not None
        and PRICE_MIN <= record["price"] <= PRICE_MAX
    ]
    _rank_scores(records)

    methods: dict[str, list[dict[str, Any]]] = {"B5": [], "一目": [], "残差": []}
    for row in records:
        if stress > 0.05 and row["return20"] <= -0.10 and (row["ritual"] or 0) > 0.6 and (row["correlation"] or 0) > 0:
            row["method"] = "B5"
            methods["B5"].append(row)
        elif (
            stress <= 0.05 and row["cloud_top"] and row["cloud_distance"] is not None
            and 0 < row["cloud_distance"] <= 0.10
            and row["kijun_deviation"] is not None and abs(row["kijun_deviation"]) <= 0.02
            and row["five_day_down"] and (row["ritual"] or 0) > 0.6
        ):
            row["method"] = "一目"
            methods["一目"].append(row)
        elif row.get("residual_score") is not None:
            row["method"] = "残差"
            methods["残差"].append(row)

    methods["B5"].sort(key=lambda row: row["correlation"], reverse=True)
    methods["一目"].sort(key=lambda row: row["ritual"] or 0, reverse=True)
    methods["残差"].sort(key=lambda row: row["residual_score"], reverse=True)
    prioritized = methods["B5"] + methods["一目"] + methods["残差"]

    # Screening candidates feed the real book only; paper holdings never consume real slots.
    real_open = [position for position in positions if not position.get("closed_at") and position.get("book", "real") != "paper"]
    held_tickers = {position.get("ticker") for position in real_open}
    holdings_value = sum(
        float(position.get("shares", 0)) * float(current_prices.get(position.get("ticker"), position.get("entry_price", 0)))
        for position in real_open
    )
    remaining = max(0, MAX_PORTFOLIO_YEN - holdings_value)
    slots = max(0, MAX_POSITIONS - len(held_tickers))
    candidates = []
    for row in prioritized:
        if len(candidates) >= slots:
            break
        if row["ticker"] in held_tickers:
            continue
        capital = 165_000 if row["method"] == "残差" and stress > 0.05 else MAX_POSITION_YEN
        budget = min(capital, remaining)
        shares = math.floor(budget / row["price"] / LOT_SIZE) * LOT_SIZE
        if shares < LOT_SIZE:
            continue
        entry_price = row["price"]
        row["shares"] = shares
        row["entry_type"] = "today_close"
        row["entry_label"] = "今日の引け買い候補"
        row["take_profit"] = round(entry_price * 1.08, 2) if row["method"] == "B5" else None
        row["stop_loss"] = round(entry_price * 0.95, 2)
        row["expiry_date"] = _business_day_after((now or dt.datetime.now(JST)).date(), 15).isoformat()
        row["time_stop_date"] = _business_day_after((now or dt.datetime.now(JST)).date(), 10).isoformat() if row["method"] == "残差" else None
        row["capital"] = shares * entry_price
        row["reasons"] = {
            "20日下落率": row["return20"],
            "利確儀式": row["ritual"],
            "60日相関": row["correlation"],
            "残差スコア": row.get("residual_score"),
            "雲距離": row.get("cloud_distance"),
            "基準線乖離": row.get("kijun_deviation"),
        }
        candidates.append(row)
        remaining -= row["capital"]

    # B5 names that miss only the ritual filter are a reference list. They are
    # not fallback candidates: fallbacks come from unconfirmed entry records of
    # the previous business day.
    candidate_tickers = {row["ticker"] for row in candidates}
    condition_misses = [
        row for row in records
        if row["ticker"] not in candidate_tickers
        and row["ticker"] not in held_tickers
        and stress > 0.05
        and row["return20"] <= -0.10
        and (row["correlation"] or 0) > 0
        and (row["ritual"] or 0) <= 0.6
    ]
    for row in condition_misses:
        row["method"] = "B5"
        row["condition_miss"] = True
    condition_misses.sort(key=lambda row: row["correlation"], reverse=True)

    return {
        "as_of": (now or dt.datetime.now(JST)).isoformat(),
        "market_stress": stress,
        "market_stress_count": down_count,
        "universe_count": len(eligible_universe),
        "candidates": candidates,
        "condition_misses": condition_misses[:MAX_POSITIONS],
        "positions": enrich_positions(positions, histories),
        "prices": current_prices,
    }


def _is_trading_day(day: dt.date) -> bool:
    """Weekdays minus the Tokyo year-end / New Year close (12/31–1/3)."""
    if day.weekday() >= 5:
        return False
    if day.month == 12 and day.day == 31:
        return False
    if day.month == 1 and day.day in (1, 2, 3):
        return False
    return True


def _business_day_after(day: dt.date, count: int) -> dt.date:
    result = day
    while count:
        result += dt.timedelta(days=1)
        if _is_trading_day(result):
            count -= 1
    return result


def _business_day_before(day: dt.date, count: int) -> dt.date:
    result = day
    while count:
        result -= dt.timedelta(days=1)
        if _is_trading_day(result):
            count -= 1
    return result


def _record_entry_candidates(
    records: list[dict[str, Any]],
    candidates: list[dict[str, Any]],
    today: str,
) -> list[dict[str, Any]]:
    """Store the day's actual entry candidates once, as unconfirmed."""
    known = {(row.get("date"), row.get("ticker")) for row in records}
    for row in candidates:
        if (today, row["ticker"]) in known:
            continue
        entry_type = row.get("entry_type") or "today_close"
        if entry_type not in ENTRY_TYPES:
            entry_type = "today_close"
        records.append({
            "id": "{}-{}".format(today, row["ticker"]),
            "date": today,
            "ticker": row["ticker"],
            "code": row["code"],
            "name": row["name"],
            "method": row["method"],
            "shares": row["shares"],
            "entry_type": entry_type,
            "entry_price": row["price"],
            "entry_at": None,
            "take_profit": row["take_profit"],
            "stop_loss": row["stop_loss"],
            "expiry_date": row["expiry_date"],
            "status": "unconfirmed",
            "status_updated_at": None,
        })
    return records


def _parse_entry_at(value: Any) -> str:
    """Normalize an entry timestamp to an aware ISO string in JST."""
    if value is None or value == "":
        raise ValueError("Entry datetime is required")
    text = str(value).strip().replace("Z", "+00:00")
    if len(text) == 16 and "T" in text:
        text += ":00"
    try:
        parsed = dt.datetime.fromisoformat(text)
    except ValueError as error:
        raise ValueError("Entry datetime is invalid") from error
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=JST)
    return parsed.astimezone(JST).isoformat()


def _apply_entry_edits(row: dict[str, Any], *, entry_type: Any = None, entry_price: Any = None, entry_at: Any = None) -> dict[str, Any]:
    """Update entry classification / price / time on a candidate or position row."""
    changed = dict(row)
    if entry_type is not None:
        if entry_type not in ENTRY_TYPES:
            raise ValueError("Entry type must be today_close, tomorrow_open_fallback or closing_reprompt")
        changed["entry_type"] = entry_type
    if entry_price is not None:
        price = float(entry_price)
        if price <= 0:
            raise ValueError("Entry price must be positive")
        changed["entry_price"] = price
        method = changed.get("method")
        changed["take_profit"] = round(price * 1.08, 2) if method == "B5" else None
        changed["stop_loss"] = round(price * 0.95, 2)
    if entry_at is not None:
        stamp = _parse_entry_at(entry_at)
        changed["entry_at"] = stamp
        entry_date = dt.date.fromisoformat(stamp[:10])
        changed["expiry_date"] = _business_day_after(entry_date, 15).isoformat()
        if changed.get("method") == "残差":
            changed["time_stop_date"] = _business_day_after(entry_date, 10).isoformat()
        elif "time_stop_date" in changed:
            changed["time_stop_date"] = None
    return changed


def _sync_related_entry_edits(
    records: list[dict[str, Any]],
    positions: list[dict[str, Any]],
    *,
    ticker: str,
    entry_type: Any = None,
    entry_price: Any = None,
    entry_at: Any = None,
    skip_candidate_id: str | None = None,
    skip_position_id: str | None = None,
) -> None:
    """Mirror entry edits onto the other store for the same ticker."""
    for index, row in enumerate(records):
        if row.get("ticker") != ticker or row.get("id") == skip_candidate_id:
            continue
        if row.get("status") == "skipped":
            continue
        records[index] = _apply_entry_edits(row, entry_type=entry_type, entry_price=entry_price, entry_at=entry_at)
    for index, row in enumerate(positions):
        if row.get("ticker") != ticker or row.get("closed_at") or row.get("id") == skip_position_id:
            continue
        positions[index] = _apply_entry_edits(row, entry_type=entry_type, entry_price=entry_price, entry_at=entry_at)


def _fallback_candidates(
    records: list[dict[str, Any]],
    histories: dict[str, list[dict[str, Any]]],
    now: dt.datetime,
) -> list[dict[str, Any]]:
    """Unconfirmed entry candidates of the previous business day.

    The fallback is independent of the current day's signal conditions. Prices
    are recalculated from the previous business day's close.
    """
    previous = _business_day_before(now.date(), 1).isoformat()
    closing = now.astimezone(MYT).hour >= 14
    output = []
    for record in records:
        if record.get("date") != previous or record.get("status") != "unconfirmed":
            continue
        bars = histories.get(record.get("ticker"), [])
        if not bars:
            continue
        previous_close = float(bars[-1]["close"])
        row = dict(record)
        row["previous_close"] = previous_close
        row["price"] = previous_close
        row["take_profit"] = round(previous_close * 1.08, 2) if record.get("method") == "B5" else None
        row["stop_loss"] = round(previous_close * 0.95, 2)
        row["target_date"] = now.date().isoformat()
        row["entry_type"] = "closing_reprompt" if closing else "tomorrow_open_fallback"
        row["entry_label"] = "引け買い再提示候補" if closing else "寄り買い候補（フォールバック）"
        output.append(row)
    output.sort(key=lambda row: (row.get("date", ""), row.get("ticker", "")))
    return output


def _account() -> dict[str, float]:
    """Cash and margin limit used by the buy list."""
    stored = _read_json(ACCOUNT_FILE, {})
    if not isinstance(stored, dict):
        stored = {}
    cash = float(stored.get("cash", DEFAULT_CASH))
    margin_limit = float(stored.get("margin_limit", DEFAULT_MARGIN_LIMIT))
    return {"cash": max(0.0, cash), "margin_limit": max(0.0, margin_limit)}


def _chart_symbols(buy_list: list[dict[str, Any]], positions: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Tickers the chart screen may show: today's buy list, then open holdings.

    Skipped candidates and condition-miss rows are intentionally excluded so the
    chart picker stays limited to actionable names.
    """
    rows: list[dict[str, str]] = []
    seen: set[str] = set()
    for row in buy_list:
        ticker = row.get("ticker")
        if not ticker or ticker in seen:
            continue
        seen.add(ticker)
        rows.append({
            "code": str(row.get("code") or ""),
            "name": str(row.get("name") or ""),
            "ticker": ticker,
            "source": "buy_list",
        })
    for row in positions:
        if row.get("closed_at"):
            continue
        ticker = row.get("ticker")
        if not ticker or ticker in seen:
            continue
        seen.add(ticker)
        rows.append({
            "code": str(row.get("code") or ""),
            "name": str(row.get("name") or ""),
            "ticker": ticker,
            "source": "position",
        })
    return rows


def _book_open_positions(positions: list[dict[str, Any]], book: str) -> list[dict[str, Any]]:
    """Open positions that belong to one book (real or paper)."""
    rows = []
    for row in positions:
        if row.get("closed_at"):
            continue
        row_book = row.get("book", "real")
        if book == "paper":
            if row_book == "paper":
                rows.append(row)
        elif row_book != "paper":
            rows.append(row)
    return rows


def _book_capacity(positions: list[dict[str, Any]], account: dict[str, float], book: str) -> dict[str, Any]:
    """Slot and margin capacity for one book; the other book never affects it."""
    open_rows = _book_open_positions(positions, book)
    holdings_value = sum(
        float(row.get("shares", 0)) * float(row.get("current_price") or row.get("entry_price") or 0)
        for row in open_rows
    )
    margin_limit = float(account["margin_limit"])
    cash = float(account["cash"])
    return {
        "open_count": len(open_rows),
        "held_tickers": {row.get("ticker") for row in open_rows},
        "holdings_value": round(holdings_value, 2),
        "capacity": round(max(0.0, margin_limit - holdings_value), 2),
        "slots": max(0, MAX_POSITIONS - len(open_rows)),
        "cash": cash,
        "margin_limit": margin_limit,
        "leverage": (holdings_value / cash) if cash else None,
    }


def _buy_list(
    fallback: list[dict[str, Any]],
    candidates: list[dict[str, Any]],
    positions: list[dict[str, Any]],
    account: dict[str, float],
    stress: float,
) -> dict[str, Any]:
    """What to buy today for the real book only.

    Fallbacks come first because they are unfilled orders from the previous
    business day. New signals follow in the existing priority order. A row is
    only marked as a buy when a free real slot and the remaining real margin
    both allow it. Paper holdings never reduce the real book.
    """
    real = _book_capacity(positions, account, "real")
    paper = _book_capacity(positions, account, "paper")
    held = real["held_tickers"]
    capacity = float(real["capacity"])
    slots = int(real["slots"])
    rows: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    seen: set[str] = set()
    remaining = capacity
    for source, group in (("fallback", fallback), ("candidate", candidates)):
        for row in group:
            ticker = row.get("ticker")
            if not ticker or ticker in held or ticker in seen:
                continue
            seen.add(ticker)
            price = float(row.get("price") or row.get("previous_close") or row.get("entry_price") or 0)
            if price <= 0:
                continue
            capital = 165_000 if row.get("method") == "残差" and stress > 0.05 else MAX_POSITION_YEN
            shares = math.floor(min(capital, remaining) / price / LOT_SIZE) * LOT_SIZE
            entry_type = row.get("entry_type") or "today_close"
            entry = {
                "ticker": ticker,
                "code": row.get("code"),
                "name": row.get("name"),
                "method": row.get("method"),
                "entry_type": entry_type,
                "entry_label": ENTRY_LABELS.get(entry_type, entry_type),
                "timing": ENTRY_TIMING.get(entry_type, ""),
                "price": price,
                "shares": shares,
                "amount": round(shares * price, 2),
                "take_profit": row.get("take_profit"),
                "stop_loss": row.get("stop_loss"),
                "expiry_date": row.get("expiry_date"),
                "source": source,
            }
            if len(rows) >= slots:
                entry["skip_reason"] = "枠不足で見送り"
                skipped.append(entry)
                continue
            if shares < LOT_SIZE:
                entry["skip_reason"] = "残金不足で見送り"
                skipped.append(entry)
                continue
            rows.append(entry)
            remaining -= entry["amount"]
    total = round(sum(row["amount"] for row in rows), 2)
    real_totals = {
        "open_count": real["open_count"],
        "holdings_value": real["holdings_value"],
        "capacity": real["capacity"],
        "slots": slots,
        "slots_used": len(rows),
        "total_amount": total,
        "total_risk": round(total * 0.05, 2),
        "remaining_after": round(max(0.0, capacity - total), 2),
        "leverage": real["leverage"],
    }
    paper_totals = {
        "open_count": paper["open_count"],
        "holdings_value": paper["holdings_value"],
        "capacity": paper["capacity"],
        "slots": paper["slots"],
        "slots_used": paper["open_count"],
        "remaining_after": paper["capacity"],
        "leverage": paper["leverage"],
    }
    return {
        "rows": rows,
        "skipped": skipped,
        "total_amount": total,
        "total_risk": real_totals["total_risk"],
        "remaining_after": real_totals["remaining_after"],
        "capacity": real["capacity"],
        "holdings_value": real["holdings_value"],
        "slots": slots,
        "slots_used": len(rows),
        "cash": float(account["cash"]),
        "margin_limit": float(account["margin_limit"]),
        "leverage": real["leverage"],
        "real": real_totals,
        "paper": paper_totals,
    }


def _paper_seed_positions(positions: list[dict[str, Any]], now: dt.datetime) -> list[dict[str, Any]]:
    """Register the sample paper book once, without touching real entries."""
    known = {(row.get("ticker"), row.get("book")) for row in positions if not row.get("closed_at")}
    entry_at = now.isoformat()
    for seed in PAPER_SEED:
        ticker = seed["code"] + ".T"
        if (ticker, "paper") in known:
            continue
        price = float(seed["entry_price"])
        positions.append({
            "id": "{}-paper-{}".format(ticker, int(time.time() * 1000)),
            "code": seed["code"],
            "ticker": ticker,
            "name": seed["name"],
            "method": seed["method"],
            "entry_type": seed["entry_type"],
            "book": "paper",
            "entry_at": entry_at,
            "entry_price": price,
            "shares": int(seed["shares"]),
            "take_profit": round(price * 1.08, 2) if seed["method"] == "B5" else None,
            "stop_loss": round(price * 0.95, 2),
            "expiry_date": _business_day_after(now.date(), 15).isoformat(),
            "time_stop_date": _business_day_after(now.date(), 10).isoformat() if seed["method"] == "残差" else None,
        })
    return positions


def enrich_positions(positions: list[dict[str, Any]], histories: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    output = []
    for position in positions:
        row = dict(position)
        row.setdefault("book", "real")
        bars = histories.get(row.get("ticker"), [])
        current = float(bars[-1]["close"]) if bars else float(row.get("entry_price", 0))
        row["current_price"] = current
        row["unrealized_pnl"] = (current - float(row["entry_price"])) * int(row["shares"]) if not row.get("closed_at") else 0
        row["pnl_percent"] = current / float(row["entry_price"]) - 1 if row.get("entry_price") else 0
        entry_date = str(row.get("entry_at", ""))[:10]
        sessions_held = sum(1 for bar in bars if bar.get("date", "") > entry_date) if entry_date else 0
        row["sessions_held"] = sessions_held
        row["sessions_remaining"] = max(0, 15 - sessions_held)
        row["time_stop_due"] = (
            row.get("method") == "残差" and sessions_held >= 10 and row["pnl_percent"] < 0 and not row.get("closed_at")
        )
        row["expiry_due"] = sessions_held >= 15 and not row.get("closed_at")
        row["take_profit_hit"] = bool(row.get("take_profit") and current >= float(row["take_profit"]) and not row.get("closed_at"))
        row["stop_loss_hit"] = bool(row.get("stop_loss") and current <= float(row["stop_loss"]) and not row.get("closed_at"))
        output.append(row)
    return output


def _read_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default
    except json.JSONDecodeError as error:
        raise RuntimeError("Invalid JSON in {}: {}".format(path, error)) from error


def save_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def save_outputs(result: dict[str, Any], directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    save_json(directory / "signals.json", result)
    with (directory / "signals.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        columns = ["code", "name", "method", "entry_type", "price", "shares", "take_profit", "stop_loss", "time_stop_date", "expiry_date", "return20", "ritual", "residual_score", "correlation"]
        writer = csv.DictWriter(stream, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(result["candidates"])


def collect_market_data(force: bool = False) -> tuple[list[dict[str, str]], dict[str, list[dict[str, Any]]], list[dict[str, Any]]]:
    universe = load_universe()
    failures: list[str] = []
    histories: dict[str, list[dict[str, Any]]] = {}
    with ThreadPoolExecutor(max_workers=12) as executor:
        futures = {executor.submit(get_history, stock["ticker"], 3600, force): stock["ticker"] for stock in universe}
        for future in as_completed(futures):
            ticker = futures[future]
            try:
                histories[ticker] = future.result()
            except Exception as error:
                failures.append("{}: {}".format(ticker, error))
    if len(histories) < max(1, int(len(universe) * 0.8)):
        detail = "; ".join(failures[:5])
        raise RuntimeError("Only {}/{} constituent histories loaded; screening stopped. {}".format(len(histories), len(universe), detail))
    market_bars = get_history(MARKET_SYMBOL, 3600, force)
    return universe, histories, market_bars


def update_prices(tickers: list[str]) -> tuple[dict[str, float], str]:
    fetched_at = dt.datetime.now(JST).isoformat()
    output: dict[str, float] = {}
    for ticker in sorted(set(tickers)):
        try:
            bars = fetch_chart(ticker, "1d", "1m")
            output[ticker] = float(bars[-1]["close"])
        except Exception as error:
            raise RuntimeError("Could not update delayed quote for {}: {}".format(ticker, error)) from error
    return output, fetched_at


def dashboard_data(force: bool = False) -> dict[str, Any]:
    """Rebuild the dashboard and record the fetch in logs/server.log."""
    started = time.time()
    _log("data fetch start (force={})".format(force))
    try:
        result = _build_dashboard(force)
    except Exception as error:
        _log("data fetch error: {}".format(error))
        raise
    _log(
        "data fetch done in {:.1f}s: {} candidates, stress {:.2%}".format(
            time.time() - started, len(result["candidates"]), result["market_stress"]
        )
    )
    return result


def _build_dashboard(force: bool = False) -> dict[str, Any]:
    universe, histories, market_bars = collect_market_data(force)
    positions = _read_json(POSITIONS_FILE, [])
    result = screen(universe, histories, market_bars, positions)
    now = dt.datetime.now(JST)
    today = now.date().isoformat()
    entry_records = _read_json(ENTRY_CANDIDATES_FILE, [])
    entry_records = _record_entry_candidates(entry_records, result["candidates"], today)
    save_json(ENTRY_CANDIDATES_FILE, entry_records)
    fallback = _fallback_candidates(entry_records, histories, now)
    fallback_tickers = {row["ticker"] for row in fallback}
    result["fallback_candidates"] = fallback
    result["condition_misses"] = [row for row in result["condition_misses"] if row["ticker"] not in fallback_tickers]
    result["entry_candidates"] = entry_records
    account = _account()
    buy = _buy_list(fallback, result["candidates"], result["positions"], account, result["market_stress"])
    result["account"] = account
    result["buy_list"] = buy["rows"]
    result["buy_skipped"] = buy["skipped"]
    result["buy_totals"] = {
        key: buy[key]
        for key in (
            "total_amount",
            "total_risk",
            "remaining_after",
            "capacity",
            "holdings_value",
            "slots",
            "slots_used",
            "cash",
            "margin_limit",
            "leverage",
            "real",
            "paper",
        )
    }
    result["chart_symbols"] = _chart_symbols(buy["rows"], result["positions"])
    result["universe"] = [{"code": stock["code"], "name": stock["name"], "ticker": stock["ticker"]} for stock in universe]
    result["updated_at"] = dt.datetime.now(JST).isoformat()
    result["price_delay"] = "約15分遅延（Yahoo Finance）"
    result["monthly_pnl"] = _monthly_pnl(positions)
    result["method_pnl"] = _method_pnl(result["positions"])
    result["entry_type_pnl"] = _entry_type_pnl(result["positions"])
    result["summary"] = _summary(result, result["positions"])
    return result


def _monthly_pnl(positions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    month_totals: dict[str, float] = {}
    for row in positions:
        if row.get("closed_at") and row.get("realized_pnl") is not None:
            month = str(row["closed_at"])[:7]
            month_totals[month] = month_totals.get(month, 0) + float(row["realized_pnl"])
    now = dt.datetime.now(JST).date().replace(day=1)
    months = []
    for offset in range(11, -1, -1):
        year, month = now.year, now.month - offset
        while month <= 0:
            year -= 1
            month += 12
        key = "{:04d}-{:02d}".format(year, month)
        months.append({"month": key, "pnl": round(month_totals.get(key, 0), 2)})
    return months


def _method_pnl(positions: list[dict[str, Any]]) -> dict[str, float]:
    output = {"B5": 0.0, "一目": 0.0, "残差": 0.0}
    for row in positions:
        pnl = float(row.get("realized_pnl", 0)) if row.get("closed_at") else float(row.get("unrealized_pnl", 0))
        output[row.get("method", "")] = output.get(row.get("method", ""), 0) + pnl
    return output


def _entry_type_pnl(positions: list[dict[str, Any]]) -> dict[str, dict[str, float | int]]:
    types = ("today_close", "tomorrow_open_fallback", "closing_reprompt")
    output = {key: {"count": 0, "pnl": 0.0} for key in types}
    for row in positions:
        kind = row.get("entry_type")
        if kind in output:
            output[kind]["count"] += 1
            output[kind]["pnl"] += float(row.get("realized_pnl", 0)) if row.get("closed_at") else float(row.get("unrealized_pnl", 0))
    return output


def _summary(result: dict[str, Any], positions: list[dict[str, Any]]) -> dict[str, Any]:
    month = result["monthly_pnl"][-1]["pnl"] if result.get("monthly_pnl") else 0
    closed = [float(row.get("realized_pnl", 0)) for row in positions if row.get("closed_at")]
    open_rows = [row for row in result.get("positions", []) if not row.get("closed_at")]
    real_open = [row for row in open_rows if row.get("book", "real") != "paper"]
    paper_open = [row for row in open_rows if row.get("book") == "paper"]
    unrealized = [float(row.get("unrealized_pnl", 0)) for row in open_rows]

    def _capital(rows: list[dict[str, Any]]) -> float:
        return sum(
            float(row.get("shares", 0)) * float(row.get("current_price", row.get("entry_price", 0)))
            for row in rows
        )

    return {
        "monthly_pnl": month,
        "total_pnl": sum(closed) + sum(unrealized),
        "negative_months": sum(1 for row in result.get("monthly_pnl", []) if row["pnl"] < 0),
        "open_positions": len(real_open),
        "paper_open_positions": len(paper_open),
        "capital_used": _capital(real_open),
        "paper_capital_used": _capital(paper_open),
    }


class AppState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.snapshot: dict[str, Any] | None = None
        self.snapshot_at = 0.0

    def get(self, force: bool = False) -> dict[str, Any]:
        with self.lock:
            if not force and self.snapshot is not None and time.time() - self.snapshot_at < 60:
                return self.snapshot
            self.snapshot = dashboard_data(force)
            self.snapshot_at = time.time()
            return self.snapshot


APP_STATE = AppState()


class Handler(BaseHTTPRequestHandler):
    def _send_json(self, status: int, data: Any) -> None:
        payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def _send_file(self, path: Path) -> None:
        try:
            payload = path.read_bytes()
        except OSError:
            self.send_error(404)
            return
        content_type = "text/html; charset=utf-8" if path.suffix == ".html" else "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/":
            self._send_file(WEB_DIR / "index.html")
        elif parsed.path == "/api/health":
            self._send_json(200, {"status": "ok", "pid": os.getpid(), "port": self.server.server_address[1]})
        elif parsed.path == "/api/data":
            try:
                self._send_json(200, APP_STATE.get())
            except Exception as error:
                self._send_json(503, {"error": str(error)})
        elif parsed.path == "/api/refresh":
            try:
                self._send_json(200, APP_STATE.get(force=True))
            except Exception as error:
                self._send_json(503, {"error": str(error)})
        elif parsed.path == "/api/chart":
            ticker = urllib.parse.parse_qs(parsed.query).get("ticker", [""])[0]
            try:
                if not ticker or not ticker.endswith(".T"):
                    raise ValueError("A valid .T ticker is required")
                bars = get_history(ticker)
                self._send_json(200, {"ticker": ticker, "bars": bars[-250:]})
            except Exception as error:
                self._send_json(400, {"error": str(error)})
        elif parsed.path == "/api/prices":
            try:
                data = APP_STATE.get()
                tickers = [row["ticker"] for row in data.get("buy_list", [])]
                tickers += [row["ticker"] for row in data["candidates"]]
                tickers += [row["ticker"] for row in data["positions"] if not row.get("closed_at")]
                prices, fetched_at = update_prices(tickers)
                self._send_json(200, {"prices": prices, "fetched_at": fetched_at, "delay": "約15分遅延（Yahoo Finance）"})
            except Exception as error:
                self._send_json(503, {"error": str(error)})
        else:
            self.send_error(404)

    def _update_account(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length > 16_384:
                raise ValueError("Request is too large")
            body = json.loads(self.rfile.read(length))
            cash = float(body["cash"])
            margin_limit = float(body["margin_limit"])
            if cash < 0 or margin_limit < 0:
                raise ValueError("Cash and margin limit must not be negative")
            if margin_limit > cash * 10:
                raise ValueError("Margin limit must stay within ten times the cash balance")
            save_json(ACCOUNT_FILE, {"cash": cash, "margin_limit": margin_limit})
            APP_STATE.snapshot = None
            self._send_json(200, {"account": {"cash": cash, "margin_limit": margin_limit}})
        except (ValueError, KeyError, TypeError, json.JSONDecodeError) as error:
            self._send_json(400, {"error": str(error)})

    def _update_entry_candidate(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length > 16_384:
                raise ValueError("Request is too large")
            body = json.loads(self.rfile.read(length))
            action = body.get("action", "status")
            records = _read_json(ENTRY_CANDIDATES_FILE, [])
            positions = _read_json(POSITIONS_FILE, [])
            if action in ("set_entry_type_for_date", "set_entry_type_for_tickers"):
                entry_type = body.get("entry_type")
                if entry_type not in ENTRY_TYPES:
                    raise ValueError("Entry type must be today_close, tomorrow_open_fallback or closing_reprompt")
                tickers: set[str] = set()
                if action == "set_entry_type_for_tickers":
                    raw = body.get("tickers") or []
                    if not isinstance(raw, list) or not raw:
                        raise ValueError("Tickers are required")
                    tickers = {str(item) for item in raw if item}
                else:
                    target_date = str(body.get("date") or "")
                    if not target_date:
                        raise ValueError("Date is required")
                    tickers = {
                        str(row["ticker"])
                        for row in records
                        if row.get("date") == target_date and row.get("status") != "skipped" and row.get("ticker")
                    }
                if not tickers:
                    raise ValueError("No matching entry candidates found")
                matched = 0
                for index, row in enumerate(records):
                    if row.get("ticker") not in tickers or row.get("status") == "skipped":
                        continue
                    if action == "set_entry_type_for_date" and row.get("date") != body.get("date"):
                        continue
                    records[index] = _apply_entry_edits(row, entry_type=entry_type)
                    matched += 1
                for index, row in enumerate(positions):
                    if row.get("ticker") in tickers and not row.get("closed_at"):
                        positions[index] = _apply_entry_edits(row, entry_type=entry_type)
                if matched == 0:
                    raise ValueError("No entry candidates found to update")
                save_json(ENTRY_CANDIDATES_FILE, records)
                save_json(POSITIONS_FILE, positions)
                APP_STATE.snapshot = None
                self._send_json(200, {"entry_candidates": records, "positions": positions, "updated": matched})
                return
            record = next((row for row in records if row.get("id") == body.get("id")), None)
            if not record:
                raise ValueError("Entry candidate was not found")
            if action == "update":
                edited = _apply_entry_edits(
                    record,
                    entry_type=body.get("entry_type", record.get("entry_type") or "today_close"),
                    entry_price=body.get("entry_price", record.get("entry_price")),
                    entry_at=body.get("entry_at", record.get("entry_at")),
                )
                for index, row in enumerate(records):
                    if row.get("id") == record["id"]:
                        records[index] = edited
                        break
                _sync_related_entry_edits(
                    records,
                    positions,
                    ticker=str(edited.get("ticker")),
                    entry_type=edited.get("entry_type"),
                    entry_price=edited.get("entry_price"),
                    entry_at=edited.get("entry_at"),
                    skip_candidate_id=edited.get("id"),
                )
                save_json(ENTRY_CANDIDATES_FILE, records)
                save_json(POSITIONS_FILE, positions)
                APP_STATE.snapshot = None
                self._send_json(200, {"entry_candidates": records, "positions": positions})
                return
            status = body.get("status")
            if status not in ("unconfirmed", "filled", "skipped"):
                raise ValueError("Status must be unconfirmed, filled or skipped")
            record["status"] = status
            record["status_updated_at"] = dt.datetime.now(JST).isoformat()
            save_json(ENTRY_CANDIDATES_FILE, records)
            APP_STATE.snapshot = None
            self._send_json(200, {"entry_candidates": records})
        except (ValueError, KeyError, TypeError, json.JSONDecodeError) as error:
            self._send_json(400, {"error": str(error)})

    def do_POST(self) -> None:
        if self.path == "/api/entry-candidates":
            self._update_entry_candidate()
            return
        if self.path == "/api/account":
            self._update_account()
            return
        if self.path != "/api/positions":
            self.send_error(404)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length > 16_384:
                raise ValueError("Request is too large")
            body = json.loads(self.rfile.read(length))
            positions = _read_json(POSITIONS_FILE, [])
            action = body.get("action", "add")
            if action == "close":
                position = next((row for row in positions if row.get("id") == body.get("id") and not row.get("closed_at")), None)
                if not position:
                    raise ValueError("Open position was not found")
                exit_price = float(body["exit_price"])
                if exit_price <= 0:
                    raise ValueError("Exit price must be positive")
                position["closed_at"] = dt.datetime.now(JST).isoformat()
                position["exit_price"] = exit_price
                position["realized_pnl"] = (exit_price - float(position["entry_price"])) * int(position["shares"])
            elif action == "delete":
                position = next((row for row in positions if row.get("id") == body.get("id")), None)
                if not position:
                    raise ValueError("Position was not found")
                positions.remove(position)
            elif action == "seed_paper":
                positions = _paper_seed_positions(positions, dt.datetime.now(JST))
            elif action == "update":
                position = next((row for row in positions if row.get("id") == body.get("id")), None)
                if not position:
                    raise ValueError("Position was not found")
                if position.get("closed_at"):
                    raise ValueError("Closed positions cannot be edited")
                edited = _apply_entry_edits(
                    position,
                    entry_type=body.get("entry_type", position.get("entry_type")),
                    entry_price=body.get("entry_price", position.get("entry_price")),
                    entry_at=body.get("entry_at", position.get("entry_at")),
                )
                for index, row in enumerate(positions):
                    if row.get("id") == position["id"]:
                        positions[index] = edited
                        break
                records = _read_json(ENTRY_CANDIDATES_FILE, [])
                _sync_related_entry_edits(
                    records,
                    positions,
                    ticker=str(edited.get("ticker")),
                    entry_type=edited.get("entry_type"),
                    entry_price=edited.get("entry_price"),
                    entry_at=edited.get("entry_at"),
                    skip_position_id=edited.get("id"),
                )
                save_json(ENTRY_CANDIDATES_FILE, records)
            elif action == "add":
                code = str(body["code"]).strip().zfill(4)
                ticker = str(body.get("ticker", code + ".T"))
                method = body["method"]
                entry_type = body["entry_type"]
                shares, price = int(body["shares"]), float(body["entry_price"])
                if method not in ("B5", "一目", "残差") or entry_type not in ENTRY_TYPES:
                    raise ValueError("Method or entry type is invalid")
                if shares < LOT_SIZE or shares % LOT_SIZE or price <= 0:
                    raise ValueError("Shares must be a positive multiple of 100 and price must be positive")
                open_positions = [row for row in positions if not row.get("closed_at")]
                if any(row.get("ticker") == ticker for row in open_positions):
                    raise ValueError("This ticker already has an open position")
                if len(open_positions) >= MAX_POSITIONS:
                    raise ValueError("The maximum of 10 open positions has been reached")
                stress = APP_STATE.snapshot.get("market_stress", 0) if APP_STATE.snapshot else 0
                position_limit = 165_000 if method == "残差" and stress > 0.05 else MAX_POSITION_YEN
                if shares * price > position_limit:
                    raise ValueError("Position value exceeds the {} yen per-position limit".format(position_limit))
                if sum(int(row.get("shares", 0)) * float(row.get("entry_price", 0)) for row in open_positions) + shares * price > MAX_PORTFOLIO_YEN:
                    raise ValueError("Open positions would exceed the 3,300,000 yen portfolio limit")
                entry_at = str(body.get("entry_at") or dt.datetime.now(JST).isoformat())
                entry_date = dt.date.fromisoformat(entry_at[:10])
                position = {
                    "id": "{}-{}".format(ticker, int(time.time() * 1000)),
                    "code": code,
                    "ticker": ticker,
                    "name": str(body["name"]).strip(),
                    "method": method,
                    "entry_type": entry_type,
                    "book": "paper" if body.get("book") == "paper" else "real",
                    "entry_at": entry_at,
                    "entry_price": price,
                    "shares": shares,
                    "take_profit": round(price * 1.08, 2) if method == "B5" else None,
                    "stop_loss": round(price * 0.95, 2),
                    "expiry_date": str(body.get("expiry_date") or _business_day_after(entry_date, 15).isoformat()),
                    "time_stop_date": _business_day_after(entry_date, 10).isoformat() if method == "残差" else None,
                }
                positions.append(position)
            else:
                raise ValueError("Action must be add, close, delete, update or seed_paper")
            save_json(POSITIONS_FILE, positions)
            APP_STATE.snapshot = None
            payload: dict[str, Any] = {"positions": positions}
            if action == "update":
                payload["entry_candidates"] = _read_json(ENTRY_CANDIDATES_FILE, [])
            self._send_json(200, payload)
        except (ValueError, KeyError, TypeError, json.JSONDecodeError) as error:
            self._send_json(400, {"error": str(error)})

    def log_message(self, format: str, *args: Any) -> None:
        print("{} - {}".format(self.address_string(), format % args))


def run_server(host: str, port: int) -> None:
    try:
        server = ThreadingHTTPServer((host, port), Handler)
    except OSError as error:
        _log("server bind failed on {}:{}: {}".format(host, port, error))
        raise
    _log("server start http://{}:{}/ pid={}".format(host, port, os.getpid()))
    print("A-team dashboard: http://{}:{}/".format(host, port))
    print("No brokerage connection or order placement is implemented.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping dashboard.")
    finally:
        server.server_close()
        _log("server stop pid={}".format(os.getpid()))


def main() -> None:
    parser = argparse.ArgumentParser(description="Japanese equities A-team indicator scanner")
    parser.add_argument("--serve", action="store_true", help="start the local HTML dashboard")
    parser.add_argument("--host", default="127.0.0.1", help="dashboard bind address (default: localhost only)")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--refresh", action="store_true", help="bypass one-hour daily-history cache")
    parser.add_argument("--output-dir", type=Path, default=OUTPUT_DIR)
    args = parser.parse_args()
    if args.serve:
        run_server(args.host, args.port)
        return
    universe, histories, market_bars = collect_market_data(args.refresh)
    result = screen(universe, histories, market_bars, _read_json(POSITIONS_FILE, []))
    save_outputs(result, args.output_dir)
    print("Saved {} candidates to {}".format(len(result["candidates"]), args.output_dir))


if __name__ == "__main__":
    main()
