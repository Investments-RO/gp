"""Build synchronized decision windows from separate Dukascopy minute candles."""
import csv
import json
import math
import struct
import sys
from collections import Counter, deque
from datetime import datetime, timezone
from hashlib import md5
from pathlib import Path
from statistics import median

from quotes import NY, SHORT, filename, rows, sessions


RECORD = struct.Struct("<II4d32d")
START = 9 * 60 + 30
STEP = 15
SCALE = 1000
REGIMES = ("unclassified", "down_low", "down_high", "side_low", "side_high", "up_low", "up_high")
VOL_WINDOW = 20
TREND_FACTOR = 0.5 * math.sqrt(STEP)
RAW = (
    "return_15m_bp", "high_vs_open_bp", "low_vs_open_bp", "last_open_vs_open_bp",
    "return_1m_bp", "return_2m_bp", "return_3m_bp", "return_5m_bp", "return_10m_bp",
    "close_spread_bp", "open_spread_bp", "log1p_bid_volume", "log1p_ask_volume",
    "minutes_from_open_over_390", "weekday_mon_minus1_fri_plus1", "minutes_to_close_over_390",
)
ASSISTED = (
    "close_vs_sma5_bp", "close_vs_sma15_bp", "sma5_vs_sma15_bp", "ema5_vs_ema13_bp",
    "close_vs_ema13_bp", "macd5_13_signal4_histogram_bp", "centered_rsi14_simple",
    "centered_stochastic14", "atr14_simple_bp", "close_z15", "return_rms14_bp",
    "signed_efficiency10", "cci14_over_100", "close_vs_volume_weighted_typical15_bp",
    "directional_balance14", "close_vs_linearly_weighted_mean15_bp",
)


def bp(value, base):
    return 10000 * (value - base) / base


def ratio(a, b):
    return a / b if b else 0.0


def features(bid, ask, minute, end, weekday):
    o = bid[0][1]
    close = [x[2] for x in bid]
    low = [x[3] for x in bid]
    high = [x[4] for x in bid]
    c = close[-1]
    vb = sum(x[5] for x in bid)
    va = sum(x[5] for x in ask)
    raw = (
        bp(c, o), bp(max(high), o), bp(min(low), o), bp(bid[-1][1], o),
        *(bp(c, close[-1-k]) for k in (1, 2, 3, 5, 10)),
        bp(ask[-1][2], c), bp(ask[0][1], o), math.log1p(vb), math.log1p(va),
        (minute-START)/390, (weekday-2)/2, (end-minute)/390,
    )
    sma5 = sum(close[-5:])/5
    sma15 = sum(close)/15
    ema5 = ema13 = close[0]
    signal = distance = tr = squared = up = down = 0.0
    for i in range(1, STEP):
        ema5 += (close[i]-ema5)/3
        ema13 += (close[i]-ema13)/7
        signal += 0.4 * (ema5-ema13-signal)
        distance += abs(close[i]-close[i-1])
        tr += max(high[i], close[i-1])-min(low[i], close[i-1])
        squared += bp(close[i], close[i-1])**2
        rise, fall = high[i]-high[i-1], low[i-1]-low[i]
        if rise > max(0, fall):
            up += rise
        elif fall > max(0, rise):
            down += fall
    hi, lo = max(high[1:]), min(low[1:])
    sigma = math.sqrt(sum((x-sma15)**2 for x in close)/15)
    typ = [(h+l+x)/3 for h, l, x in zip(high, low, close)]
    mean = sum(typ)/15
    mad = sum(abs(x-mean) for x in typ)/15
    weighted = sum(x*(b[5]+a[5]) for x, b, a in zip(typ, bid, ask))
    wma = sum(i*x for i, x in enumerate(close, 1))/120
    travel10 = sum(abs(close[i]-close[i-1]) for i in range(5, STEP))
    technical = (
        bp(c, sma5), bp(c, sma15), bp(sma5, sma15), bp(ema5, ema13), bp(c, ema13),
        10000*(ema5-ema13-signal)/c, ratio(c-close[0], distance), ratio(2*c-hi-lo, hi-lo),
        10000*tr/(14*c), ratio(c-sma15, sigma), math.sqrt(squared/14),
        ratio(c-close[4], travel10), ratio(typ[-1]-mean, 1.5*mad),
        bp(c, weighted/(vb+va)) if vb+va else 0.0, ratio(up-down, tr), bp(c, wma),
    )
    return raw + technical


def inspect(b, a, counts):
    for side, row in (("bid", b), ("ask", a)):
        if row[5] == 0:
            counts[side+"_zero_volume"] += 1
    invalid_open = b[1] <= 0 or a[1] <= 0 or a[1] < b[1]
    if invalid_open:
        counts["invalid_open"] += 1
    if a[1] == b[1]:
        counts["locked_open"] += 1
    malformed = any(
        not (0 < low <= min(o, c) <= max(o, c) <= high and math.isfinite(v) and v >= 0)
        for _, o, c, low, high, v in (b, a)
    )
    if malformed:
        counts["malformed"] += 1
    if a[2] < b[2]:
        counts["crossed_close"] += 1
    stale = all(row[5] == 0 and row[3] == row[4] for row in (a, b))
    if stale:
        counts["inactive"] += 1
    return not (invalid_open or malformed or stale or a[2] < b[2]), not invalid_open


def opening_regime(impulse, history):
    threshold = median(history) if len(history) == VOL_WINDOW else None
    row = dict(regime=0, prior_rms_count=len(history), opening_return_bp=None,
               opening_rms_bp=None, trend_band_bp=None, high_vol_threshold_bp=threshold)
    if impulse is None:
        return row
    move, rms = impulse[0], impulse[26]
    band = TREND_FACTOR * rms
    row.update(opening_return_bp=move, opening_rms_bp=rms, trend_band_bp=band)
    if threshold is not None:
        trend = 1 if move < -band else 5 if move > band else 3
        row["regime"] = trend + int(rms > threshold)
    history.append(rms)
    return row


def session(folder, day, split, data, failures, history):
    short = day.isoformat() in SHORT
    end = (13 if short else 16)*60
    utc = datetime(day.year, day.month, day.day, 9, 30, tzinfo=NY).astimezone(timezone.utc)
    start = utc.hour*60 + utc.minute
    size = end-START
    bid, ask = (rows(filename(folder, day, side).read_bytes())[start:start+size]
                for side in ("BID", "ASK"))
    counts = Counter(minutes=size, scheduled=size//STEP-1)
    flags = [inspect(b, a, counts) for b, a in zip(bid, ask)]
    spreads = []
    impulse = None
    date_id = int(day.strftime("%Y%m%d"))
    for i in range(STEP, size, STEP):
        if not all(valid for valid, _ in flags[i-STEP:i]):
            counts["history_gaps"] += 1
            continue
        x = features(bid[i-STEP:i], ask[i-STEP:i], START+i, end, day.weekday())
        if i == STEP:
            impulse = x
        j = min(i+STEP, size-1)
        if not flags[i][1]:
            counts["unavailable_entries"] += 1
            continue
        if not flags[j][1]:
            failures.append(dict(day=date_id, decision=START+i, missing_exit=START+j))
            counts["unavailable_exits"] += 1
            continue
        b, a, nb, na = bid[i][1]/SCALE, ask[i][1]/SCALE, bid[j][1]/SCALE, ask[j][1]/SCALE
        data.extend(RECORD.pack(date_id, START+i, b, a, nb, na, *x))
        spreads.append(bp(a,b))
    counts["decisions"] = len(spreads)
    if not spreads:
        counts["empty_sessions"] += 1
    row = dict(day=date_id, split=split, short=int(short),
               median_spread_bp=round(median(spreads), 6) if spreads else "",
               max_spread_bp=round(max(spreads), 6) if spreads else "")
    row.update(opening_regime(impulse, history))
    return row, counts


def main(folder):
    data = {s: bytearray() for s in "ABC"}
    labels = {s: bytearray() for s in data}
    history = deque(maxlen=VOL_WINDOW)
    counts = {s: Counter() for s in data}
    market, failures = [], []
    for day in sessions():
        s = "A" if day.year <= 2024 else "B" if day.year == 2025 else "C"
        row, metrics = session(folder/"quotes", day, s, data[s], failures, history)
        if metrics["decisions"]:
            labels[s].append(row["regime"])
        counts[s]["sessions"] += 1
        counts[s].update(metrics)
        market.append((row, metrics))
    columns = sorted(set().union(*(set(m) for _, m in market)))
    with (folder/"market.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=[*market[0][0], *columns])
        writer.writeheader()
        for row, metrics in market:
            writer.writerow({**row, **{k: metrics[k] for k in columns}})
    coverage = dict(
        symbol="USATECH.IDX/USD", source="Dukascopy", timezone="America/New_York",
        record=RECORD.format, bytes_per_decision=RECORD.size, price_divisor=SCALE,
        sessions=counts, raw=RAW, additional=ASSISTED, missing_exits=failures,
        regimes=dict(
            labels=REGIMES, format="One unsigned byte per nonempty session in chronological split order.",
            counts={s: {name: buf.count(code) for code, name in enumerate(REGIMES)}
                    for s, buf in labels.items()},
            trend="At 09:45 New York, classify 15-minute bid return against +/-0.5*sqrt(15)*RMS "
                  "of 14 opening M1 returns in bp. Exact boundaries are sideways.",
            volatility="High if today's opening RMS strictly exceeds the median of the previous "
                       "20 valid opening RMS observations, carried across partitions. Missing opening "
                       "windows and the first 20 valid openings are unclassified.",
            thresholds_bp={row["day"]: [row["trend_band_bp"], row["high_vol_threshold_bp"]]
                           for row, _ in market},
            threshold_order=["trend_band_bp", "high_vol_threshold_bp"],
        ),
        warmup="Every feature uses the prior 15 completed M1 candles only. EMA starts at first close. "
               "MACD signal starts at zero. Zero-denominator oscillators and volume-weighted deviations are neutral.",
        execution="Each interval uses separate bid and ask minute opens at the decision and at the "
                  "next boundary or final session minute. Independent side opens need not be simultaneous.",
        data_policy="Crossed or nonpositive opens are unavailable. Flat zero-volume minutes block only future features. "
                    "A single zero-volume side is retained. Locked opens are counted. Unavailable entries "
                    "and invalid feature windows prevent new exposure. A missing required exit stops the build.",
    )
    if not failures:
        coverage["md5"] = {s: md5(buf).hexdigest() for s, buf in data.items()}
        coverage["regimes"]["md5"] = {s: md5(buf).hexdigest() for s, buf in labels.items()}
    (folder/"coverage.json").write_text(json.dumps(coverage, indent=2)+"\n", encoding="utf-8")
    if failures:
        sys.exit(f"{len(failures)} missing required exits. See coverage.json.")
    for s, buf in data.items():
        (folder/f"{s}.bin").write_bytes(buf)
        (folder/f"{s}.reg").write_bytes(labels[s])
        print(s, dict(counts[s]))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
