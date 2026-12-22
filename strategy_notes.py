"""Hand-written strategy notes for the hourly SOL paper bot.

The live entry replays hourly bars and decides long, short or flat.
This module spells out the same reasoning in plain, testable pieces:
trend filter first, momentum second, risk cap always. Nothing here
touches the network or real funds; it is paper trading only.
"""
from dataclasses import dataclass


@dataclass
class Bar:
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0


def sma(values, window):
    """Simple moving average of the last `window` values."""
    if window <= 0 or len(values) < window:
        return None
    return sum(values[-window:]) / window


def ema(values, span):
    """Exponential moving average, seeded with the first value."""
    if not values or span <= 0:
        return None
    alpha = 2.0 / (span + 1.0)
    result = values[0]
    for value in values[1:]:
        result = alpha * value + (1.0 - alpha) * result
    return result


def returns(closes):
    """Bar-to-bar simple returns, skipping zero prices."""
    out = []
    for prev, cur in zip(closes, closes[1:]):
        if prev:
            out.append(cur / prev - 1.0)
    return out


def realised_vol(closes, window=24):
    """Standard deviation of recent returns, annualisation-free."""
    rets = returns(closes)[-window:]
    if len(rets) < 2:
        return 0.0
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / (len(rets) - 1)
    return var ** 0.5


def trend_direction(closes):
    """+1 uptrend, -1 downtrend, 0 no clear trend."""
    fast = ema(closes, 12)
    slow = ema(closes, 48)
    if fast is None or slow is None or slow == 0:
        return 0
    gap = (fast - slow) / slow
    if gap > 0.001:
        return 1
    if gap < -0.001:
        return -1
    return 0


def momentum(closes, lookback=6):
    """Fractional move over the lookback window."""
    if len(closes) <= lookback or closes[-lookback - 1] == 0:
        return 0.0
    return closes[-1] / closes[-lookback - 1] - 1.0


def breakout(bars, window=24):
    """+1 on a fresh high, -1 on a fresh low, else 0."""
    if len(bars) <= window:
        return 0
    prior = bars[-window - 1:-1]
    last = bars[-1].close
    if last > max(b.high for b in prior):
        return 1
    if last < min(b.low for b in prior):
        return -1
    return 0


def position_size(equity, vol, cap=0.25):
    """Volatility-scaled fraction of equity, hard-capped."""
    if equity <= 0:
        return 0.0
    if vol <= 0:
        return cap
    scaled = 0.01 / vol
    return max(0.0, min(cap, scaled))


def decide(bars):
    """Combine trend, momentum and breakout into one signal."""
    closes = [b.close for b in bars]
    trend = trend_direction(closes)
    mom = momentum(closes)
    brk = breakout(bars)
    score = trend + brk
    if mom > 0.002:
        score += 1
    elif mom < -0.002:
        score -= 1
    if score >= 2:
        return "long"
    if score <= -2:
        return "short"
    return "flat"


def stop_price(entry, side, vol, multiple=2.0):
    """Volatility stop: below entry for longs, above for shorts."""
    distance = entry * max(vol, 0.002) * multiple
    if side == "long":
        return entry - distance
    if side == "short":
        return entry + distance
    return entry


def take_profit(entry, side, vol, multiple=3.0):
    distance = entry * max(vol, 0.002) * multiple
    if side == "long":
        return entry + distance
    if side == "short":
        return entry - distance
    return entry


def describe(bars):
    """One-line human summary of the current read."""
    closes = [b.close for b in bars]
    vol = realised_vol(closes)
    return (
        f"signal={decide(bars)} trend={trend_direction(closes)} "
        f"mom6={momentum(closes):.4f} vol24={vol:.4f} "
        f"size={position_size(1.0, vol):.3f}"
    )


def sanity_checks():
    """Tiny self-test with synthetic bars; returns True if sane."""
    rising = [Bar(100 + i, 101 + i, 99 + i, 100.5 + i) for i in range(60)]
    falling = [Bar(200 - i, 201 - i, 199 - i, 199.5 - i) for i in range(60)]
    flat = [Bar(100, 100.1, 99.9, 100) for _ in range(60)]
    assert trend_direction([b.close for b in rising]) == 1
    assert trend_direction([b.close for b in falling]) == -1
    assert decide(flat) == "flat"
    assert 0.0 <= position_size(1000, 0.05) <= 0.25
    assert stop_price(100, "long", 0.01) < 100
    assert take_profit(100, "long", 0.01) > 100
    return True


if __name__ == "__main__":
    # Revised after review: sanity gate runs before any paper trade.
    print("sanity", sanity_checks())
