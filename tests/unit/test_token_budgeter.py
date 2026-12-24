import json
import random
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest

from foundation.domain.errors import InvalidInput
from foundation.domain.files import json_object, text_lines
from products.token_budgeter.domain.advice import Advice, Suggestion, describe, verify
from products.token_budgeter.domain.analysis import Day, analyse, cache_options
from products.token_budgeter.domain.forecast import forecast
from products.token_budgeter.domain.prices import Price, cost
from products.token_budgeter.domain.sample import sample_log
from products.token_budgeter.domain.usage import MAX_CALLS, Call, parse_usage
from products.token_budgeter.module import load_prices

START = datetime(2026, 12, 1, 9, tzinfo=UTC)
PRICES = load_prices()[1]
ROW = {"ts": "2026-12-01", "model": "m", "input_tokens": 5, "output_tokens": 1}


def call(minute: int = 0, model: str = "claude-opus-5-6", tokens: int = 1_000_000, out: int = 0, **more: Any) -> Call:
    return Call(START + timedelta(minutes=minute), more.pop("feature", "f"), model, tokens, out, **more)


def days(*costs: int) -> list[Day]:
    return [Day(day=date(2026, 12, 1) + timedelta(i), cost=Decimal(c)) for i, c in enumerate(costs)]


def test_cost_uses_each_rate() -> None:
    dollars, _ = cost(call(out=100_000, cache_read=1_000_000, cache_write=1_000_000), PRICES)
    assert dollars == Decimal("11.2")


def test_unknown_prices_are_never_zero() -> None:
    assert cost(call(model="mystery"), PRICES)[0] is None
    assert cost(call(model="m", tokens=10, cache_read=5), {"m": Price(input=1, output=5)})[0] is None
    assert cost(call(model="claude-haiku-5-5", tokens=100_000), PRICES)[0] == Decimal("0.01")
    assert "above 100,000" in cost(call(model="claude-haiku-5-5", tokens=100_001), PRICES)[1]
    result = analyse([call(model="mystery"), call()], PRICES, [])
    assert (result.features[0].unpriced, result.features[0].cost, result.unpriced[0].calls) == (1, 4, 1)


def test_cache_replay_respects_the_five_minutes() -> None:
    calls = [call(m, tokens=12_000, prefix_id="p", prefix_tokens=10_000) for m in (0, 4, 8, 30)]
    option = cache_options(calls, PRICES)[0]
    assert (option.calls, option.hits) == (4, 2)  # Each read starts the five minutes again.
    assert option.saving == Decimal("0.056")


def test_a_cache_can_cost_more_or_be_unknown() -> None:
    sparse = [call(m, prefix_id="p", prefix_tokens=5000) for m in (0, 60)]
    saving = cache_options(sparse, PRICES)[0].saving
    assert saving is not None and saving < 0
    blank = [call(m, "m", 5000, prefix_id="p", prefix_tokens=4000) for m in (0, 1)]
    assert cache_options(blank, {"m": Price(input=1, output=5)})[0].saving is None
    short = [call(m, "m", 5000, prefix_id="p", prefix_tokens=100) for m in (0, 1)]
    price = Price(input=4, output=20, cache_read="0.2", cache_write_5m_multiplier="1.25", min_cacheable_tokens=4096)
    assert cache_options(short, {"m": price})[0].saving == 0


def test_forecast_picks_the_trend_and_the_day_the_budget_ends() -> None:
    result = forecast(days(*range(10, 24)), 7, Decimal(50))
    assert (result.method, result.total) == ("linear trend", sum(range(24, 31)))
    assert result.exhausted_on == date(2026, 12, 17)  # 24 + 25 = 49 is fine, the third day is not.
    flat = forecast(days(*[5] * 14), 10)
    assert flat.total == flat.low == 50 and flat.exhausted_on is None
    assert forecast(days(*[0] * 14), 10).backtest_error is None


def test_forecast_needs_a_week_and_days_without_calls_cost_nothing() -> None:
    history = analyse([call(), call(60 * 24 * 2)], PRICES, []).days
    assert [d.cost for d in history] == [4, 0, 4]
    with pytest.raises(InvalidInput, match="at least 7"):
        forecast(history, 30)
    assert forecast(days(*range(7)), 30).backtest_error is None


def test_the_sample_gives_the_known_report() -> None:
    calls, rejected = parse_usage(sample_log(), "a.jsonl")
    result = analyse(calls, PRICES, rejected)
    assert (result.calls, round(result.known_cost, 2), rejected) == (5687, Decimal("94.21"), [])
    top = result.features[0]
    assert (top.name, top.calls, round(top.cost, 2)) == ("support-chat", 1635, Decimal("58.29"))
    assert [(c.hits, c.saving and round(c.saving, 4)) for c in result.caching[:3]] == [
        (643, Decimal("8.9987")), (324, Decimal("0.6678")), (1604, Decimal("0.1035"))
    ]
    f = forecast(result.days, 30, Decimal(60))
    assert (f.method, round(f.total, 2), round(f.low, 2), round(f.high, 2)) == (
        "weekday pattern", Decimal("109.25"), Decimal("99.00"), Decimal("119.50")
    )
    assert f.exhausted_on == date(2027, 1, 6)


def test_bad_rows_are_reported_and_left_out() -> None:
    text = """ts,feature,model,input_tokens,output_tokens
2026-12-01T00:00:00Z,,m,5,1
nope,a,m,5,1
2026-12-01,a,m,-5,1
2026-12-01,a,,5,1
2026-12-01,a"""
    calls, rejected = parse_usage(text, "u.CSV")
    assert calls[0].feature == "(untagged)" and len(rejected) == 4
    assert "row 2: ts is not" in rejected[0] and "model is missing" in rejected[2]
    bad: list[dict[str, Any]] = [
        {"model": None}, {"input_tokens": 1.5}, {"input_tokens": True}, {"output_tokens": None},
        {"ts": "0001-01-01T00:00:00+23:00"}, {"feature": "x" * 201}, {"input_tokens": 10**12},
        {"prefix_id": "p", "prefix_tokens": 6},
    ]
    lines = [json.dumps(ROW | change) for change in bad] + ["[]", "{", '{"ts": NaN}', "[" * 100_000, json.dumps(ROW)]
    calls, rejected = parse_usage("\n".join(lines), "u.jsonl")
    assert len(calls) == 1 and len(rejected) == 12, rejected


def test_logs_without_an_end_are_refused() -> None:
    with pytest.raises(InvalidInput, match="empty"):
        parse_usage(" \n", "a.jsonl")
    with pytest.raises(InvalidInput, match="800 days"):
        parse_usage("\n".join(json.dumps(ROW | {"ts": ts}) for ts in ("0002-01-01", "9998-01-01")), "a.jsonl")
    with pytest.raises(InvalidInput, match="more than"):
        parse_usage("{}\n" * (MAX_CALLS + 1), "a.jsonl")
    with pytest.raises(InvalidInput, match="different features"):
        analyse([call(feature=str(i)) for i in range(501)], PRICES, [])


def test_advice_with_invented_numbers_or_features_is_rejected() -> None:
    report = describe(analyse([call(prefix_id="p", prefix_tokens=9000), call(60)], PRICES, []))
    assert "costs extra $0.0090" in report
    good = Suggestion(feature="f", action="Try the 5-minute cache", why="It costs $8.00")
    wrong = Suggestion(feature="f", action="Cut spend by 73%", why="x")
    ghost = Suggestion(feature="ghost", action="Remove it", why="x")
    checked = verify(Advice(suggestions=[good, wrong, ghost]), report, {"f"})
    assert checked.verified == [good]
    assert "73" in checked.rejected[0].reason and "ghost" in checked.rejected[1].reason


def test_json_lines() -> None:
    assert [n for n, _ in text_lines('{"a": "x\u2028y"}\n\n{}')] == [1, 3]
    assert json_object('{"a": "\\u00e9"}') == {"a": "é"}
    for line in ('{"a": "\\u0000"}', '{"a": "\\ud800"}', '{"a": Infinity}', "3"):
        with pytest.raises(ValueError):
            json_object(line)


def test_counts_of_seconds_or_milliseconds_are_not_read_as_dates() -> None:
    """Python reads 1796110100000 (1 December 2026) as a day in the year 1796."""
    for name, text in (("a.jsonl", json.dumps(ROW | {"ts": 1796110100000})),
                       ("a.csv", "ts,model,input_tokens,output_tokens\n1796110100000,m,1,1")):
        with pytest.raises(InvalidInput, match="ts is a number"):
            parse_usage(text, name)
    assert parse_usage(json.dumps(ROW | {"ts": "20261201"}), "a.jsonl")[0][0].ts == datetime(2026, 12, 1, tzinfo=UTC)


@pytest.mark.parametrize("history", [10, 28, 60])
@pytest.mark.parametrize("weekend,growth", [(1.0, 0.0), (0.5, 0.0), (0.5, 0.01)], ids=["flat", "weekly", "growing"])
def test_how_often_the_range_holds(history: int, weekend: float, growth: float) -> None:
    """Invented spend with 10% noise on each day. Run with -s to see the shares that the documentation gives."""
    rng, inside, above, misses = random.Random(1), 0, 0, []
    for _ in range(300):
        levels = (20 * (1 + growth) ** i * (weekend if i % 7 > 4 else 1) for i in range(history + 30))
        spend = [Day(day=date(2026, 1, 1) + timedelta(i), cost=round(Decimal(level * rng.gauss(1, 0.1)), 2))
                 for i, level in enumerate(levels)]
        result, real = forecast(spend[:history], 30), sum((d.cost for d in spend[history:]), Decimal(0))
        inside += result.low <= real <= result.high
        above += real > result.high
        misses.append(abs(result.total - real) / real)
    print(f"\n{history} days: inside {inside / 300:.0%}, above {above / 300:.0%}, "
          f"median miss {sorted(misses)[150]:.0%}")
    if growth == 0 and weekend == 1:
        assert inside >= 0.7 * 300
