#!/usr/bin/env python3
"""Hourly SOL/USDC Paper Trading Challenge (Dec 21): deterministic paper-money hourly-bars bot (bars-replay/v1).

Strategy (slow basket trend filter): equal-weight basket of the whole 7-asset universe (so it tracks buy-and-hold in a rally), EMA6/18 trend exits, 9% stop, 8% trailing stop after +5%, +30% take-profit, trend-confirmed re-entries every 3h
Long only, no leverage, no network, no clock/random: identical bars give
identical orders. Orders decided on a bar fill at the next open, so buys
cap slippage at 250bps and sells at 400bps and a refused
exit is simply re-sent while its condition still holds. A trade-count
guard rotates half of the weakest holding late in the window if filled
trades are still under the 8-trade guardrail.
"""
import os, sys, math
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

FAST = 6; SLOW = 18; LOOK = 18
STOP = 0.09; TRAIL = 0.08; TAKE = 0.3
CHECK = 3; COOLDOWN = 4; EXPOSURE = 0.96
TOPK = 0; REBAL = 0; TREND_EXIT = True
VOL_CAP = 0; BUY_BPS = 250; SELL_BPS = 400

hist = {}; ema_f = {}; ema_s = {}; peak = {}; cool_until = {}
filled = 0; started = False; initial_queue = []; pending_want = []

def _ema(prev, x, span):
    return x if prev is None else prev + (2.0 / (span + 1)) * (x - prev)

def score(sym):
    h = hist.get(sym, [])
    if len(h) < 2:
        return 0.0
    mom = h[-1] / h[max(0, len(h) - 1 - LOOK)] - 1.0
    trend = ema_f[sym] / ema_s[sym] - 1.0 if ema_s.get(sym) else 0.0
    return mom + 2.0 * trend

def vol(sym):
    h = hist.get(sym, [])[-13:]
    if len(h) < 4:
        return 0.0
    rets = [h[i] / h[i - 1] - 1.0 for i in range(1, len(h))]
    m = sum(rets) / len(rets)
    return math.sqrt(sum((r - m) ** 2 for r in rets) / len(rets))

def on_batch(state, batch):
    global filled, started, initial_queue, pending_want
    for bar in batch.get("bars", []):
        sym = bar["symbol"]; c = float(bar["c"])
        hist.setdefault(sym, []).append(c)
        ema_f[sym] = _ema(ema_f.get(sym), c, FAST)
        ema_s[sym] = _ema(ema_s.get(sym), c, SLOW)
    filled += sum(1 for f in batch.get("fills", []) if f.get("status") == "filled")
    if state.warming_up:
        return []
    age = state.seq - state.warmup_bars
    caps = state.hello["caps"]; fees = state.hello["fees"]
    universe = [s["symbol"] for s in state.hello["symbols"]]
    max_orders = caps["max_orders_per_bar"]
    slots = min(caps["max_open_positions"], TOPK if TOPK else len(universe), len(universe))

    # ---- exits first -------------------------------------------------
    sells = []; selling = set()
    for sym in universe:
        held = state.positions.get(sym)
        if held is None or held.cost <= 0:
            continue
        ratio = state.value(sym, held.qty) / held.cost
        peak[sym] = max(peak.get(sym, ratio), ratio)
        trend_bad = (TREND_EXIT and len(hist.get(sym, [])) >= SLOW + 2
                     and ema_f[sym] < ema_s[sym] * 0.998
                     and hist[sym][-1] < ema_s[sym])
        if (ratio <= 1.0 - STOP or ratio >= 1.0 + TAKE
                or (peak[sym] >= 1.05 and ratio <= peak[sym] * (1.0 - TRAIL))
                or trend_bad):
            sells.append({"side": "sell", "symbol": sym, "qty": held.qty,
                           "max_slippage_bps": SELL_BPS})
            selling.add(sym); cool_until[sym] = age + COOLDOWN; peak.pop(sym, None)
    # top-k rotation: drop holdings that fell out of the target set
    want = None
    if TOPK and started and age > 0 and age % REBAL == 0:
        ranked = sorted((s for s in universe if state.close(s) is not None),
                        key=lambda s: (-score(s), s))
        want = [s for s in ranked[:TOPK] if score(s) > -0.005]
        for sym in universe:
            held = state.positions.get(sym)
            if held is not None and sym not in want and sym not in selling:
                sells.append({"side": "sell", "symbol": sym, "qty": held.qty,
                               "max_slippage_bps": SELL_BPS})
                selling.add(sym); cool_until[sym] = age + 1
        pending_want = want  # buys next bar, funded by the sells
    # trade-count guardrail: >=8 filled trades, checked late in window
    if age >= 50 and filled + len(sells) < 10 and state.positions:
        cands = [s for s in universe if s in state.positions and s not in selling]
        if cands:
            weak = min(cands, key=lambda s: state.value(s, state.positions[s].qty)
                       / max(1, state.positions[s].cost))
            qty = state.positions[weak].qty // 2
            if qty > 0:
                sells.append({"side": "sell", "symbol": weak, "qty": qty,
                               "max_slippage_bps": SELL_BPS})
                selling.add(weak); cool_until[weak] = age + 2
    sells = sells[:max_orders]

    # ---- entries ------------------------------------------------------
    buys = []
    if not started:
        started = True
        priced = [s for s in universe if state.close(s) is not None]
        if state.warmup_bars >= SLOW and priced:
            ok = [s for s in priced if ema_f[s] >= ema_s[s] * 0.995]
            initial_queue = ok if len(ok) >= 3 else sorted(priced, key=lambda s: (-score(s), s))[:3]
        else:
            initial_queue = priced
        initial_queue.sort(key=lambda s: (-score(s), s))
        cands = list(initial_queue)
    elif initial_queue:
        cands = [s for s in initial_queue if s not in state.positions and s not in selling]
    elif pending_want:
        cands = [s for s in pending_want if s not in state.positions and s not in selling]
        pending_want = []
    elif age % CHECK == 0 or (not state.positions and age % 2 == 0):
        cands = []
        for sym in universe:
            if sym in state.positions or sym in selling or state.close(sym) is None:
                continue
            if age < cool_until.get(sym, 0):
                continue
            if VOL_CAP and vol(sym) > VOL_CAP:
                continue
            up = ema_f[sym] > ema_s[sym] and hist[sym][-1] > ema_s[sym] * 0.999
            if up and score(sym) > 0:
                cands.append(sym)
        cands.sort(key=lambda s: (-score(s), s))
    else:
        cands = []
    room = slots - len(state.positions)
    cash = state.cash
    target = int(state.equity * EXPOSURE) // max(1, slots)
    for sym in cands:
        if room <= 0 or len(sells) + len(buys) >= max_orders:
            break
        amt = min(target, state.weight_room(sym), cash)
        if amt < int(fees["min_notional_quote_units"]) or amt <= 0:
            continue
        buys.append({"side": "buy", "symbol": sym, "notional_quote_units": amt,
                      "max_slippage_bps": BUY_BPS})
        cash -= amt; room -= 1
        if sym in initial_queue:
            initial_queue.remove(sym)
    return sells + buys

if __name__ == "__main__":
    # Revised 2026-12-22: strategy notes added alongside the bot.
    makefun_bars.run(on_batch)
