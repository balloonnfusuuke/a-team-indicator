import datetime as dt
import tempfile
import unittest
from pathlib import Path

import a_team


# The follow-up request expected these five names from the 2026-12-14 close.
REQUESTED_2026_12_14 = {"7186", "7211", "6753", "4005", "3697"}
# Live Yahoo Finance data puts four of them in the signal list. 7186 misses the
# B5 ritual filter (0.50) and stays only as an unconfirmed entry record.
VERIFIED_2026_12_14 = {"4005", "7211", "6753", "3697", "9009", "3402", "3092", "4751", "7951", "8766"}
RITUAL_2026_12_14 = {"7186": 0.50, "7211": 0.80, "6753": 0.6667, "4005": 0.6667, "3697": 0.4545}


def _market_fixture():
    returns = [0.002] * 80 + [-0.006] * 20
    for index in (10, 17):
        returns[40 + index] = 0.05
        returns[40 + index + 1] = -0.06
    dates = []
    day = dt.date(2026, 12, 14)
    while len(dates) < len(returns) + 1:
        if day.weekday() < 5:
            dates.append(day.isoformat())
        day -= dt.timedelta(days=1)
    dates.reverse()
    close = 1_000.0
    bars = [{"date": dates[0], "open": close, "high": close, "low": close, "close": close, "adjclose": close,
             "adjopen": close, "adjhigh": close, "adjlow": close, "volume": 1000}]
    for index, change in enumerate(returns):
        open_price = close
        close *= 1 + change
        bars.append({"date": dates[index + 1], "open": open_price, "high": max(open_price, close) * 1.001,
                     "low": min(open_price, close) * 0.999, "close": close, "adjclose": close,
                     "adjopen": open_price, "adjhigh": max(open_price, close) * 1.001,
                     "adjlow": min(open_price, close) * 0.999, "volume": 1000})
    return bars


def _entry_record(code, date, status="unconfirmed", method="B5", shares=100):
    return {
        "id": "{}-{}.T".format(date, code),
        "date": date,
        "ticker": code + ".T",
        "code": code,
        "name": "test " + code,
        "method": method,
        "shares": shares,
        "entry_price": 100.0,
        "take_profit": 108.0,
        "stop_loss": 95.0,
        "expiry_date": "2027-01-04",
        "status": status,
        "status_updated_at": None,
    }


def _buy_row(code, price, method="B5", entry_type="today_close"):
    return {
        "ticker": code + ".T",
        "code": code,
        "name": "test " + code,
        "method": method,
        "entry_type": entry_type,
        "price": price,
        "take_profit": round(price * 1.08, 2) if method == "B5" else None,
        "stop_loss": round(price * 0.95, 2),
        "expiry_date": "2027-01-05",
    }


class IndicatorTests(unittest.TestCase):
    def test_ritual_counts_large_up_days_followed_by_a_bearish_bar(self):
        bars = _market_fixture()
        self.assertEqual(a_team.ritual_score(bars), 1.0)

    def test_ritual_uses_candle_color_not_close_to_close_direction(self):
        bars = []
        for index in range(62):
            close = 100.0
            open_price = 100.0
            if index == 10:
                close = 110.0
            elif index == 11:
                open_price, close = 120.0, 115.0
            elif index > 11:
                open_price = close = 115.0
            bars.append({"open": open_price, "close": close, "adjopen": open_price, "adjclose": close})
        self.assertEqual(a_team.ritual_score(bars), 0.5)

    def test_ritual_window_excludes_the_current_bar(self):
        bars = []
        for index in range(62):
            close = 100.0
            open_price = 100.0
            if index == 1:
                close = 110.0
            elif index == 2:
                open_price, close = 110.0, 105.0
            elif index > 2:
                open_price = close = 105.0
            bars.append({"open": open_price, "close": close, "adjopen": open_price, "adjclose": close})
        self.assertEqual(a_team.ritual_score(bars), 1.0)

    def test_chart_uses_regular_market_price_when_the_settled_close_is_null(self):
        payload = {
            "chart": {
                "result": [{
                    "meta": {"regularMarketPrice": 1524.5, "regularMarketTime": 1797229800},
                    "timestamp": [1796860800, 1796947200, 1797206400],
                    "indicators": {
                        "quote": [{
                            "open": [1700.0, 1716.5, 1509.5],
                            "high": [1710.0, 1720.0, 1536.5],
                            "low": [1690.0, 1700.0, 1500.5],
                            "close": [1700.0, None, None],
                            "volume": [1000, 1000, 3607400],
                        }],
                        "adjclose": [{"adjclose": [850.0, None, None]}],
                    },
                }]
            }
        }
        rows = a_team._parse_chart(payload, "7186.T")
        self.assertEqual([row["date"] for row in rows], ["2026-12-10", "2026-12-14"])
        self.assertEqual(rows[-1]["close"], 1524.5)
        self.assertEqual(rows[-1]["adjclose"], 762.25)
        self.assertEqual(rows[-1]["adjopen"], 754.75)

    def test_b5_candidates_are_prioritized_and_lot_sized(self):
        bars = _market_fixture()
        codes = ["7186", "7211", "6753", "4005", "3697"]
        universe = [{"code": code, "name": "test " + code, "ticker": code + ".T"} for code in codes]
        histories = {stock["ticker"]: bars for stock in universe}
        result = a_team.screen(
            universe,
            histories,
            bars,
            now=dt.datetime(2026, 12, 14, 15, 0, tzinfo=a_team.JST),
        )
        self.assertEqual({row["code"] for row in result["candidates"]}, REQUESTED_2026_12_14)
        self.assertTrue(all(row["method"] == "B5" for row in result["candidates"]))
        self.assertTrue(all(row["shares"] % 100 == 0 for row in result["candidates"]))
        self.assertTrue(all(row["take_profit"] == round(row["price"] * 1.08, 2) for row in result["candidates"]))

    def test_residual_position_time_stop_uses_trading_sessions_and_open_pnl(self):
        bars = _market_fixture()
        entry_date = bars[-11]["date"]
        position = {
            "ticker": "3697.T",
            "method": "残差",
            "entry_type": "today_close",
            "entry_at": entry_date + "T15:00:00+09:00",
            "entry_price": bars[-1]["close"] * 1.01,
            "shares": 100,
            "stop_loss": bars[-1]["close"] * 1.01 * 0.95,
            "closed_at": None,
        }
        enriched = a_team.enrich_positions([position], {"3697.T": bars})[0]
        self.assertEqual(enriched["sessions_held"], 10)
        self.assertTrue(enriched["time_stop_due"])
        self.assertEqual(a_team._method_pnl([enriched])["残差"], enriched["unrealized_pnl"])

    def test_entry_candidates_are_recorded_once_per_day(self):
        candidates = [{
            "ticker": "7186.T", "code": "7186", "name": "test", "method": "B5", "shares": 200,
            "price": 1524.5, "take_profit": 1646.46, "stop_loss": 1448.27, "expiry_date": "2027-01-04",
        }]
        records = a_team._record_entry_candidates([], candidates, "2026-12-14")
        records = a_team._record_entry_candidates(records, candidates, "2026-12-14")
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["status"], "unconfirmed")
        self.assertEqual(records[0]["shares"], 200)
        self.assertEqual(records[0]["entry_price"], 1524.5)

    def test_fallback_uses_previous_business_day_unconfirmed_records(self):
        bars = _market_fixture()
        histories = {"7186.T": bars}
        records = [
            _entry_record("7186", "2026-12-14", shares=200),
            _entry_record("7211", "2026-12-14", status="filled"),
            _entry_record("6753", "2026-12-14", status="skipped"),
            _entry_record("4005", "2026-12-11"),
        ]
        morning = dt.datetime(2026, 12, 15, 8, 0, tzinfo=a_team.JST)
        fallback = a_team._fallback_candidates(records, histories, morning)
        self.assertEqual([row["code"] for row in fallback], ["7186"])
        self.assertEqual(fallback[0]["entry_type"], "tomorrow_open_fallback")
        self.assertEqual(fallback[0]["target_date"], "2026-12-15")
        self.assertEqual(fallback[0]["take_profit"], round(bars[-1]["close"] * 1.08, 2))
        self.assertEqual(fallback[0]["stop_loss"], round(bars[-1]["close"] * 0.95, 2))

        closing = dt.datetime(2026, 12, 15, 15, 30, tzinfo=a_team.JST)
        self.assertEqual(a_team._fallback_candidates(records, histories, closing)[0]["entry_type"], "closing_reprompt")

    def test_buy_list_puts_the_fallback_first_and_sizes_each_row(self):
        fallback = [_buy_row("7186", 1524.5, entry_type="tomorrow_open_fallback")]
        candidates = [_buy_row("4005", 460.6), _buy_row("7211", 280.5), _buy_row("3697", 1125.5, method="残差")]
        result = a_team._buy_list(fallback, candidates, [], {"cash": 1_000_000, "margin_limit": 3_300_000}, 0.12)
        self.assertEqual([row["code"] for row in result["rows"]], ["7186", "4005", "7211", "3697"])
        first = result["rows"][0]
        self.assertEqual(first["entry_type"], "tomorrow_open_fallback")
        self.assertEqual(first["timing"], "08:00 MYT（09:00 JST）寄り")
        self.assertEqual(first["shares"], 200)
        self.assertEqual(first["amount"], 304_900.0)
        self.assertEqual(result["rows"][1]["timing"], "14:30 MYT（15:30 JST）引け")
        self.assertEqual(result["rows"][1]["shares"], 700)
        self.assertEqual(result["rows"][3]["shares"], 100)
        self.assertEqual(result["total_amount"], sum(row["amount"] for row in result["rows"]))
        self.assertEqual(result["total_risk"], round(result["total_amount"] * 0.05, 2))
        self.assertEqual(result["remaining_after"], round(3_300_000 - result["total_amount"], 2))
        self.assertEqual(result["skipped"], [])

    def test_buy_list_skips_candidates_beyond_the_free_slots(self):
        candidates = [_buy_row(code, 400.0) for code in ("4005", "7211", "6753")]
        held = [
            {"ticker": "{}.T".format(1000 + index), "shares": 100, "entry_price": 400.0, "current_price": 400.0, "closed_at": None, "book": "real"}
            for index in range(9)
        ]
        result = a_team._buy_list([], candidates, held, {"cash": 1_000_000, "margin_limit": 3_300_000}, 0.12)
        self.assertEqual(result["slots"], 1)
        self.assertEqual(result["real"]["slots"], 1)
        self.assertEqual([row["code"] for row in result["rows"]], ["4005"])
        self.assertEqual([row["skip_reason"] for row in result["skipped"]], ["枠不足で見送り", "枠不足で見送り"])

    def test_buy_list_marks_cash_shortfall(self):
        candidates = [_buy_row("4005", 400.0), _buy_row("7211", 400.0), _buy_row("6753", 400.0)]
        result = a_team._buy_list([], candidates, [], {"cash": 1_000_000, "margin_limit": 500_000}, 0.12)
        self.assertEqual([row["code"] for row in result["rows"]], ["4005", "7211"])
        self.assertEqual(result["rows"][1]["shares"], 400)
        self.assertEqual([row["skip_reason"] for row in result["skipped"]], ["残金不足で見送り"])
        self.assertEqual(result["remaining_after"], 20_000.0)

    def test_paper_holdings_do_not_reduce_real_buy_slots(self):
        candidates = [_buy_row(code, 400.0) for code in ("4005", "7211", "6753", "3697", "9009", "3402", "3092", "4751", "7951", "8766")]
        paper = [
            {"ticker": "8306.T", "code": "8306", "shares": 100, "entry_price": 1000.0, "current_price": 1000.0, "closed_at": None, "book": "paper"},
            {"ticker": "7186.T", "code": "7186", "shares": 200, "entry_price": 1524.5, "current_price": 1524.5, "closed_at": None, "book": "paper"},
            {"ticker": "7211.T", "code": "7211", "shares": 1500, "entry_price": 280.5, "current_price": 280.5, "closed_at": None, "book": "paper"},
        ]
        result = a_team._buy_list([], candidates, paper, {"cash": 1_000_000, "margin_limit": 3_300_000}, 0.12)
        self.assertEqual(result["slots"], 10)
        self.assertEqual(result["real"]["open_count"], 0)
        self.assertEqual(result["real"]["holdings_value"], 0.0)
        self.assertEqual(result["real"]["capacity"], 3_300_000.0)
        self.assertEqual(len(result["rows"]), 10)
        self.assertEqual(result["rows"][-1]["code"], "8766")
        self.assertEqual(result["paper"]["open_count"], 3)
        self.assertEqual(result["paper"]["slots"], 7)
        self.assertEqual(result["paper"]["holdings_value"], round(1000 * 100 + 1524.5 * 200 + 280.5 * 1500, 2))
        self.assertEqual(result["paper"]["capacity"], round(3_300_000 - result["paper"]["holdings_value"], 2))
        # Paper may hold 7211, but the real buy list can still include 7211.
        self.assertIn("7211", [row["code"] for row in result["rows"]])

    def test_account_defaults_to_one_million_and_three_point_three_million(self):
        original = a_team.ACCOUNT_FILE
        with tempfile.TemporaryDirectory() as directory:
            a_team.ACCOUNT_FILE = Path(directory) / "account.json"
            try:
                self.assertEqual(a_team._account(), {"cash": 1_000_000.0, "margin_limit": 3_300_000.0})
            finally:
                a_team.ACCOUNT_FILE = original

    def test_entry_edits_recalculate_levels_and_sync_to_positions(self):
        candidate = _entry_record("4005", "2026-12-15", shares=700)
        candidate["entry_type"] = "today_close"
        candidate["entry_price"] = 460.6
        position = {
            "id": "4005.T-1",
            "ticker": "4005.T",
            "code": "4005",
            "name": "test 4005",
            "method": "B5",
            "entry_type": "today_close",
            "entry_at": "2026-12-15T15:30:00+09:00",
            "entry_price": 460.6,
            "shares": 700,
            "take_profit": 497.45,
            "stop_loss": 437.57,
            "closed_at": None,
        }
        other = {
            "id": "7211.T-1",
            "ticker": "7211.T",
            "code": "7211",
            "name": "test 7211",
            "method": "B5",
            "entry_type": "today_close",
            "entry_at": "2026-12-15T15:30:00+09:00",
            "entry_price": 280.5,
            "shares": 1100,
            "closed_at": None,
        }
        edited = a_team._apply_entry_edits(
            candidate,
            entry_type="tomorrow_open_fallback",
            entry_price=455.0,
            entry_at="2026-12-15T09:00:00+09:00",
        )
        self.assertEqual(edited["entry_type"], "tomorrow_open_fallback")
        self.assertEqual(edited["entry_price"], 455.0)
        self.assertEqual(edited["take_profit"], round(455.0 * 1.08, 2))
        self.assertEqual(edited["stop_loss"], round(455.0 * 0.95, 2))
        self.assertTrue(edited["entry_at"].startswith("2026-12-15T09:00:00"))
        self.assertEqual(edited["expiry_date"], "2027-01-07")
        self.assertEqual(a_team._business_day_after(dt.date(2026, 12, 15), 15).isoformat(), "2027-01-07")
        self.assertEqual(a_team._business_day_after(dt.date(2026, 12, 15), 10).isoformat(), "2026-12-29")

        records = [candidate]
        positions = [position, other]
        records[0] = edited
        a_team._sync_related_entry_edits(
            records,
            positions,
            ticker="4005.T",
            entry_type=edited["entry_type"],
            entry_price=edited["entry_price"],
            entry_at=edited["entry_at"],
            skip_candidate_id=edited["id"],
        )
        self.assertEqual(positions[0]["entry_type"], "tomorrow_open_fallback")
        self.assertEqual(positions[0]["entry_price"], 455.0)
        self.assertEqual(positions[0]["take_profit"], round(455.0 * 1.08, 2))
        self.assertEqual(positions[1]["entry_type"], "today_close")
        self.assertEqual(positions[1]["entry_price"], 280.5)

        pnl = a_team._entry_type_pnl(positions)
        self.assertEqual(pnl["tomorrow_open_fallback"]["count"], 1)
        self.assertEqual(pnl["today_close"]["count"], 1)

    def test_buy_list_tickers_can_all_switch_to_open_entry(self):
        records = [
            _entry_record("7186", "2026-12-14"),
            *[_entry_record(code, "2026-12-15") for code in ("4005", "7211", "6753", "3697", "9009", "3402", "3092", "4751", "7951")],
        ]
        for row in records:
            row["entry_type"] = "today_close" if row["date"] == "2026-12-15" else "tomorrow_open_fallback"
        tickers = [row["ticker"] for row in records]
        for index, row in enumerate(records):
            if row["ticker"] in tickers:
                records[index] = a_team._apply_entry_edits(row, entry_type="tomorrow_open_fallback")
        self.assertEqual(len(records), 10)
        self.assertTrue(all(row["entry_type"] == "tomorrow_open_fallback" for row in records))
        self.assertEqual({row["ticker"] for row in records}, {code + ".T" for code in ("7186", "4005", "7211", "6753", "3697", "9009", "3402", "3092", "4751", "7951")})

    def test_chart_symbols_are_buy_list_plus_open_positions_only(self):
        buy_list = [
            {"ticker": "4005.T", "code": "4005", "name": "住友化学"},
            {"ticker": "7211.T", "code": "7211", "name": "三菱自動車工業"},
        ]
        positions = [
            {"ticker": "7186.T", "code": "7186", "name": "横浜FG", "closed_at": None},
            {"ticker": "4005.T", "code": "4005", "name": "住友化学", "closed_at": None},
            {"ticker": "6753.T", "code": "6753", "name": "シャープ", "closed_at": "2026-12-14T15:00:00+09:00"},
        ]
        skipped = [{"ticker": "8766.T", "code": "8766", "name": "見送り"}]
        misses = [{"ticker": "5706.T", "code": "5706", "name": "条件未達"}]
        symbols = a_team._chart_symbols(buy_list, positions)
        self.assertEqual(
            [(row["ticker"], row["source"]) for row in symbols],
            [("4005.T", "buy_list"), ("7211.T", "buy_list"), ("7186.T", "position")],
        )
        chart_tickers = {row["ticker"] for row in symbols}
        self.assertNotIn("8766.T", chart_tickers)
        self.assertNotIn("5706.T", chart_tickers)
        self.assertNotIn(skipped[0]["ticker"], chart_tickers)
        self.assertNotIn(misses[0]["ticker"], chart_tickers)
        self.assertLessEqual(len(symbols), 10 + sum(1 for row in positions if not row.get("closed_at")))

    def test_paper_positions_are_separate_from_real(self):
        now = dt.datetime(2026, 12, 15, 8, 0, tzinfo=a_team.JST)
        positions = a_team._paper_seed_positions([], now)
        self.assertEqual([row["code"] for row in positions], ["7186", "7211", "6753"])
        self.assertTrue(all(row["book"] == "paper" for row in positions))
        self.assertEqual([row["shares"] for row in positions], [200, 1500, 1000])
        self.assertEqual(len(a_team._paper_seed_positions(positions, now)), 3)
        enriched = a_team.enrich_positions(positions, {})
        self.assertEqual({row["book"] for row in enriched}, {"paper"})
        real = a_team.enrich_positions([{"ticker": "4005.T", "shares": 100, "entry_price": 460.6, "closed_at": None}], {})
        self.assertEqual(real[0]["book"], "real")

    def test_live_2026_12_14_candidate_regression(self):
        """Live regression for the 2026-12-14 close.

        The ritual window excludes the current bar: returns run from j-60 to
        j-1, the threshold is the 75th percentile of |return| inside that
        window, and the current bar may be the next bar of a large up day.
        7186 misses the B5 ritual filter (0.50) and stays only as an
        unconfirmed entry record, so it is re-presented as the 2026-12-15 open
        fallback instead of a new signal.
        """
        universe, histories, market = a_team.collect_market_data(force=True)
        self.assertEqual(len(histories), len(universe), "every constituent history must load for a stable screen")
        result = a_team.screen(universe, histories, market, now=dt.datetime(2026, 12, 14, 15, 0, tzinfo=a_team.JST))

        last_dates = {ticker: rows[-1]["date"] for ticker, rows in histories.items() if rows}
        stale = sorted(code for code in REQUESTED_2026_12_14 if last_dates.get(code + ".T") != "2026-12-14")
        self.assertEqual(stale, [], "Yahoo Finance did not settle the 2026-12-14 close for {}".format(", ".join(stale)))

        codes = {row["code"] for row in result["candidates"]}
        self.assertEqual(codes, VERIFIED_2026_12_14)
        methods = {row["code"]: row["method"] for row in result["candidates"]}
        self.assertEqual(methods["7211"], "B5")
        self.assertEqual(methods["6753"], "B5")
        self.assertEqual(methods["4005"], "B5")
        self.assertEqual(methods["3697"], "残差")

        by_code = {stock["code"]: stock for stock in universe}
        for code, expected in RITUAL_2026_12_14.items():
            record = a_team._indicator_record(by_code[code], histories[code + ".T"], market, result["market_stress"])
            self.assertAlmostEqual(record["ritual"], expected, places=4)

        self.assertNotIn("7186", codes)
        records = a_team._read_json(a_team.ENTRY_CANDIDATES_FILE, [])
        fallback = a_team._fallback_candidates(records, histories, dt.datetime(2026, 12, 15, 8, 0, tzinfo=a_team.JST))
        fallback_codes = {row["code"] for row in fallback}
        self.assertIn("7186", fallback_codes)
        self.assertFalse(fallback_codes & codes)
        row = next(row for row in fallback if row["code"] == "7186")
        self.assertEqual(row["method"], "B5")
        self.assertEqual(row["shares"], 200)
        self.assertEqual(row["entry_type"], "tomorrow_open_fallback")
        self.assertEqual(row["target_date"], "2026-12-15")
        self.assertEqual(row["take_profit"], round(1524.5 * 1.08, 2))
        self.assertEqual(row["stop_loss"], round(1524.5 * 0.95, 2))

        buy = a_team._buy_list(fallback, result["candidates"], [], {"cash": 1_000_000, "margin_limit": 3_300_000}, result["market_stress"])
        self.assertEqual(buy["rows"][0]["code"], "7186")
        self.assertEqual(buy["rows"][0]["entry_type"], "tomorrow_open_fallback")
        self.assertEqual(buy["rows"][0]["timing"], "08:00 MYT（09:00 JST）寄り")
        self.assertEqual(buy["rows"][0]["shares"], 200)
        self.assertEqual(buy["rows"][0]["amount"], 304_900.0)
        self.assertEqual(len(buy["rows"]), 10)
        self.assertEqual(
            [row["code"] for row in buy["rows"]],
            ["7186", "4005", "7211", "6753", "3697", "9009", "3402", "3092", "4751", "7951"],
        )
        self.assertEqual([row["shares"] for row in buy["rows"]], [200, 700, 1100, 700, 100, 100, 100, 100, 100, 100])
        self.assertAlmostEqual(buy["total_amount"], 2_027_220, delta=1)
        self.assertEqual(len(buy["skipped"]), 1)
        self.assertEqual(buy["skipped"][0]["code"], "8766")
        self.assertEqual(buy["skipped"][0]["skip_reason"], "枠不足で見送り")
        paper = a_team._paper_seed_positions([], dt.datetime(2026, 12, 15, 8, 0, tzinfo=a_team.JST))
        buy_with_paper = a_team._buy_list(fallback, result["candidates"], paper, {"cash": 1_000_000, "margin_limit": 3_300_000}, result["market_stress"])
        self.assertEqual(len(buy_with_paper["rows"]), 10)
        self.assertEqual(buy_with_paper["real"]["open_count"], 0)
        self.assertEqual(buy_with_paper["paper"]["open_count"], 3)
        self.assertEqual(a_team._business_day_after(dt.date(2026, 12, 15), 15).isoformat(), "2027-01-07")
        self.assertEqual(a_team._business_day_after(dt.date(2026, 12, 15), 10).isoformat(), "2026-12-29")

        fallback_tickers = {row["ticker"] for row in fallback}
        condition_misses = [row for row in result["condition_misses"] if row["ticker"] not in fallback_tickers]
        self.assertNotIn("7186", {row["code"] for row in condition_misses})


if __name__ == "__main__":
    unittest.main()
