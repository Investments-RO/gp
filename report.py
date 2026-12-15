import argparse
import csv
import os
from datetime import datetime
from html import escape
from itertools import combinations
from pathlib import Path

for key in ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "OMP_NUM_THREADS"):
    os.environ[key] = "1"
import numpy as np


METHODS = (
    "Tree GP", "STGP", "LGP", "MEP", "GEP", "CGP", "PDGP", "GE", "TAG3P",
    "PushGP", "GSGP", "Meta-GP", "SMCGP",
)
BLOCKS = (5, 20)
TRACKS = ("raw", "assisted")
LABELS = {"time": "Fixed CPU time", "count": "Fixed evaluation count"}
CONTROLS = ("Cash", "Hold", "Trend")
CONFIDENCE = 0.975
METRICS = ("a", "b", "c", "dd", "sharpe", "stress", "trades", "evals", "unique", "invalid", "attempts",
           "seconds", "latency_ns", "rss_kb", "complexity", "discovery_s", "admitted")


def configure(budget):
    global BUDGETS, GROUPS, KEYS, INDEX, REFS
    BUDGETS = tuple(LABELS) if budget == "both" else (budget,)
    GROUPS = [(t, b, m, mode) for b in BUDGETS for t in TRACKS for mode in ("gp", "random") for m in METHODS]
    KEYS = GROUPS + [("both", budget, m, "control") for m in CONTROLS]
    INDEX = {key: i for i, key in enumerate(KEYS)}
    REFS = {m: INDEX["both", budget, m, "control"] for m in CONTROLS}
    for m in CONTROLS:
        INDEX["both", "time", m, "control"] = REFS[m]


def load(root, n):
    shapes = (len(GROUPS), n)
    stats = {name: np.full(shapes, np.nan) for name in METRICS}
    with (root / "results.csv").open(newline="", encoding="utf-8") as file:
        for row in csv.DictReader(file):
            i = INDEX[row["track"], row["budget"], row["method"], row["mode"]]
            s = int(row["seed"])
            if not (0 <= s < n) or np.isfinite(stats["admitted"][i, s]):
                raise ValueError(f"Bad or repeated seed {s} in group {KEYS[i]}")
            for name in METRICS:
                stats[name][i, s] = float(row[name])
            if stats["admitted"][i, s] not in (0, 1):
                raise ValueError(f"Invalid admission decision in group {KEYS[i]}")
    admitted = stats["admitted"]
    if not np.isin(admitted, (0, 1)).all():
        raise ValueError("Missing or invalid decisions in results.csv")
    for name in METRICS:
        if name != "sharpe" and not np.isfinite(stats[name]).all():
            raise ValueError(f"Missing or non-finite {name} in results.csv")
    if np.any((admitted == 0) & (stats["c"] != 0)):
        raise ValueError("Rejected programs must be scored as cash")
    days = {}
    with (root / "daily.csv").open(newline="", encoding="utf-8") as file:
        reader = csv.reader(file)
        fields = next(reader)
        positions = [fields.index(name) for name in ("track", "budget", "method", "mode", "seed", "day", "ret")]
        for row in reader:
            track, budget, method, mode, seed, day, value = (row[pos] for pos in positions)
            i, s = INDEX[track, budget, method, mode], int(seed)
            if day not in days:
                datetime.strptime(day, "%Y%m%d")
                days[day] = np.full((len(KEYS), n), np.nan)
            if not (0 <= s < (1 if mode == "control" else n)) or np.isfinite(days[day][i, s]):
                raise ValueError(f"Duplicated or invalid daily row {day} {KEYS[i]} {seed}")
            days[day][i, s] = float(value)
            if not np.isfinite(days[day][i, s]):
                raise ValueError(f"Missing return {day} {KEYS[i]} {seed}")
    dates = sorted(days)
    if len(dates) < 2 * max(BLOCKS):
        raise ValueError("Insufficient C trading days for block inference")
    daily = np.stack([days[day] for day in dates], axis=2)
    daily[len(GROUPS):] = daily[len(GROUPS):, :1, :]
    if not np.isfinite(daily).all() or np.any(daily <= -1):
        raise ValueError("Incomplete coverage or non-positive daily wealth")
    if (daily[:len(GROUPS)][admitted == 0] != 0).any() or daily[len(GROUPS)].any():
        raise ValueError("Cash return must be zero on every day")
    cumulative = np.cumprod(1 + daily, axis=2) - 1
    if not np.allclose(cumulative[:len(GROUPS), :, -1], stats["c"], rtol=0.00005, atol=0.000005):
        raise ValueError("Daily C returns do not reconcile to total C returns")
    labels = [datetime.strptime(day, "%Y%m%d").date().isoformat() for day in dates]
    return stats, labels, daily, cumulative


def contrasts():
    pairs = []
    for b in BUDGETS:
        for t in TRACKS:
            gp = [INDEX[t, b, m, "gp"] for m in METHODS]
            pairs.extend(combinations(gp, 2))
            for i, m in zip(gp, METHODS):
                pairs.append((i, INDEX[t, b, m, "random"]))
                pairs.extend((i, REFS[baseline]) for baseline in CONTROLS)
        pairs.extend((INDEX["assisted", b, m, "gp"], INDEX["raw", b, m, "gp"]) for m in METHODS)
    return pairs


def bootstrap(daily, length, reps):
    groups, seeds, days = daily.shape
    logs = np.ascontiguousarray(np.log1p(daily).reshape(-1, days).T)
    rng = np.random.default_rng(328579 + length)
    draws = np.empty((reps, groups))
    for start in range(0, reps, 128):
        batch = min(reps - start, 128)
        weights = block_counts(rng, days, length, batch)
        totals = (weights @ logs).reshape(batch, groups, seeds)
        samples = rng.integers(seeds, size=(batch, 1, seeds))
        paired = np.take_along_axis(totals, samples, axis=2)
        draws[start:start + batch] = np.median(np.expm1(paired), axis=2, overwrite_input=True)
    return draws


def write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


def block_counts(rng, days, length, batch):
    starts = rng.integers(days, size=(batch, (days + length - 1) // length))
    picks = ((starts[:, :, None] + np.arange(length)) % days).reshape(batch, -1)[:, :days]
    packed = (picks + days * np.arange(batch)[:, None]).ravel()
    return np.bincount(packed, minlength=batch * days).reshape(batch, days).astype(float)


def simultaneous(scores, draws, pairs):
    maximum = np.zeros(len(draws))
    differences = {}
    for i, j in pairs:
        delta = scores[i] - scores[j]
        sample = draws[:, i] - draws[:, j]
        error = sample.std(ddof=1)
        if error > 1e-12:
            maximum = np.maximum(maximum, np.abs(sample - delta) / error)
        differences[i, j] = delta, error
    critical = np.quantile(maximum, CONFIDENCE)
    bands = {}
    for (i, j), (delta, error) in differences.items():
        radius = critical * error if error > 1e-12 else np.nan
        bands[i, j] = (delta, delta - radius, delta + radius)
        bands[j, i] = (-delta, -delta - radius, -delta + radius)
    return bands


def number(x, digits=2):
    return f"{x:,.{digits}f}" if np.isfinite(x) else "n/a"


def pct(x):
    return number(100 * x) + "%" if np.isfinite(x) else "n/a"


def table(headers, rows):
    titles = "".join(f"<th scope='col'>{escape(h)}</th>" for h in headers)
    body = []
    for row in rows:
        cells = []
        for value in row:
            text = escape(str(value))
            if text in ("GP", "Random", "Yes", "No", "Unresolved", "Raw", "Assisted"):
                tone = "quiet" if text in ("Unresolved", "No") else "tag"
                text = f'<span class="{tone}">{text}</span>'
            cells.append(f"<td>{text}</td>")
        body.append("<tr>" + "".join(cells) + "</tr>")
    return f"<div class='scroll data' tabindex='0'><table><thead><tr>{titles}</tr></thead><tbody>{''.join(body)}</tbody></table></div>"


def median(x):
    observed = x[np.isfinite(x)]
    return np.median(observed) if observed.size else np.nan


def summaries(stats, scores):
    result = []
    for i, (track, budget, method, mode) in enumerate(GROUPS):
        x = {name: data[i] for name, data in stats.items()}
        selected = x["admitted"] == 1
        discovery = x["discovery_s"] >= 0
        positive = x["c"] > 0
        p10, p90 = np.quantile(x["c"], [0.1, 0.9])
        hold = scores[REFS["Hold"]]
        result.append(dict(
            track=track, budget=budget, method=method, mode=mode, runs=len(selected),
            admission_rate=selected.mean(), positive_rate=positive.mean(), above_hold_rate=(x["c"] > hold).mean(),
            median_net=scores[i], p10_net=p10, p90_net=p90, worst_net=x["c"].min(),
            median_net_admitted=median(x["c"][selected]), median_dd=median(x["dd"]),
            p90_dd=np.quantile(x["dd"], 0.9), median_sharpe_admitted=median(x["sharpe"][selected]),
            median_stress=median(x["stress"]), positive_stress_rate=(x["stress"] > 0).mean(),
            median_trades=median(x["trades"]), median_a_admitted=median(x["a"][selected]),
            median_b_admitted=median(x["b"][selected]),
            median_b_minus_c_admitted=median((x["b"] - x["c"])[selected]),
            median_complexity_admitted=median(x["complexity"][selected]),
            median_latency_ns_admitted=median(x["latency_ns"][selected]),
            median_rss_mib=median(x["rss_kb"]) / 1024,
            median_evals=median(x["evals"]), median_unique=median(x["unique"]),
            invalid_rate=x["invalid"].sum() / x["attempts"].sum() if x["attempts"].sum() else np.nan,
            cpu_seconds=x["seconds"].sum(), evals_per_second=x["evals"].sum() / x["seconds"].sum()
            if x["seconds"].sum() else np.nan,
            discovery_rate=discovery.mean(), median_discovery_s=median(x["discovery_s"][discovery]),
        ))
    return result


def interval_rows(bands):
    rows = []
    for length, values in bands.items():
        for i, j in contrasts():
            diff, low, high = values[i, j]
            row = dict(block_days=length)
            for label, key in (("left", KEYS[i]), ("right", KEYS[j])):
                for column, value in zip(("track", "budget", "method", "mode"), key):
                    row[label + "_" + column] = value
            row.update(difference=diff, lower_975=low, upper_975=high,
                       verdict="unresolved" if not np.isfinite(low) else
                       "left" if low > 0 else "right" if high < 0 else "unresolved")
            rows.append(row)
    return rows


def distribution(ranking, summary):
    values = [summary[i][key] for i in ranking for key in ("p10_net", "p90_net")]
    lo, hi = min(min(values), 0), max(max(values), 0)
    margin = max(0.001, (hi - lo) * 0.04)
    lo, hi = lo - margin, hi + margin

    def pos(x):
        return 175 + (x - lo) * 620 / (hi - lo)

    bottom = 36 * len(ranking) + 35
    chart = [f'<svg role="img" aria-label="Distribution of returns across repeated searches" viewBox="0 0 960 {bottom + 20}">']
    for level in sorted({lo, hi, 0}):
        x = pos(level)
        chart.append(f'<path d="M{x} 28 V{bottom}" stroke="#b8c2c7"/>')
        if not level or abs(x - pos(0)) > 85:
            chart.append(f'<text x="{x}" y="18" text-anchor="middle">{pct(level)}</text>')
    for place, i in enumerate(ranking):
        row = summary[i]
        a, b, c = [pos(row[k]) for k in ("p10_net", "median_net", "p90_net")]
        y = 55 + place * 36
        color = "#006c68" if row["median_net"] >= 0 else "#bd4f30"
        chart.append(f'<g><title>{row["method"]} · P10 {pct(row["p10_net"])} · P90 {pct(row["p90_net"])}</title>'
                     f'<text x="0" y="{y + 5}">{row["method"]}</text>'
                     f'<path d="M175 {y} H795" stroke="#e0e7e4" stroke-dasharray="3,4"/>'
                     f'<path d="M{a} {y} H{c}" stroke="{color}" stroke-width="7" stroke-linecap="round" opacity=".38"/>'
                     f'<circle fill="{color}" stroke="white" stroke-width="2" cx="{b}" cy="{y}" r="7"/>'
                     f'<text x="950" y="{y + 5}" text-anchor="end">{pct(row["median_net"])}</text></g>')
    return '<div class="scroll chart" tabindex="0">' + "".join(chart) + '</svg></div>'


def equity(indices, cumulative, dates):
    curves = np.median(cumulative[indices], axis=1)
    top, bottom = max(curves.max(), 0), min(curves.min(), 0)
    span = max(top - bottom, 1e-8)

    def y(x):
        return 20 + 195 * (top - x) / span

    lines = ['<svg role="img" aria-label="Pointwise median C cumulative performance" viewBox="0 0 960 260">']
    for value in {0., top, bottom}:
        lines.append(f'<path d="M85 {y(value)} H955" stroke="#d3d9d9"/>')
        if not value or abs(y(value) - y(0)) > 17:
            lines.append(f'<text x="0" y="{y(value)+5}">{pct(value)}</text>')
    legend = []
    for index, serie, color in zip(indices, curves, ("#006c68", "#bd4f30", "#353e59", "#8067b1")):
        _, _, method, mode = KEYS[index]
        name = method + (" · random" if mode == "random" else "")
        legend.append(f'<b style="color:{color}">{name} · {pct(serie[-1])}</b>')
        points = " ".join(f"{85 + 870 * day / len(dates):.2f},{y(v):.2f}" for day, v in enumerate([0, *serie]))
        lines.append(f'<polyline points="{points}" stroke="{color}" stroke-width="2.4" fill="none"/>')
    lines.append(f'<text x="85" y="249">{dates[0]}</text><text x="955" y="249" text-anchor="end">{dates[-1]}</text></svg>')
    return '<div class="scroll chart" tabindex="0">' + "".join(lines) + '</div><div class="legend">' + "".join(legend) + "</div>"


def band_text(band):
    _, low, high = band
    return f"[{100 * low:+.2f}, {100 * high:+.2f}]" if np.isfinite(low) else "unresolved"


def separated(i, j, bands):
    return all(values[i, j][1] > 0 for values in bands.values())


def ranking_for(t, b, scores):
    return sorted((INDEX[t, b, m, "gp"] for m in METHODS), key=lambda i: -scores[i])


def verdict(ranking, bands):
    i = ranking[0]
    track, budget, method, _ = KEYS[i]
    others = [(j, KEYS[j][2]) for j in ranking[1:]]
    others.append((INDEX[track, budget, method, "random"], "its random control"))
    others.extend((REFS[m], m) for m in CONTROLS)
    remaining = [label for j, label in others if not separated(i, j, bands)]
    if not remaining:
        return f"{method} clears every GP rival, its random control and all three fixed references under both block lengths."
    if len(remaining) == len(others):
        return "No unique winner. The top median fails to establish an advantage over any of the comparisons below."
    return (f"No unique winner. The evidence for {method} falls short against " + ", ".join(remaining) +
            ". Uncertainty does not establish equivalence.")


def performance_strip(ranking, summary):
    results = [summary[i] for i in ranking]
    best = [("Most positive runs", "positive_rate", pct), ("Highest stress median", "median_stress", pct),
            ("Fastest search", "evals_per_second", lambda x: number(x, 1) + " / s")]
    items = []
    for label, key, formatter in best:
        observed = [r for r in results if np.isfinite(r[key])]
        if not observed:
            continue
        top = max(r[key] for r in observed)
        names = [r["method"] for r in observed if r[key] == top]
        winner = names[0] if len(names) == 1 else f"{len(names)} methods tied"
        items.append(f'<div><small>{label}</small><strong>{formatter(top)}</strong>{winner}</div>')
    return '<div class="metrics">' + "".join(items) + '</div>'


def section(t, b, scores, summary, bands, cumulative, dates):
    ranking = ranking_for(t, b, scores)
    first = ranking[0]
    row = summary[first]
    best = [summary[i]["method"] for i in ranking if abs(scores[i] - scores[first]) < 1e-12]
    reference = INDEX[t, b, row["method"], "random"]
    hold, trend = REFS["Hold"], REFS["Trend"]
    rivals = [(j, KEYS[j][2]) for j in ranking[1:]] + [(reference, "Matched random")]
    rivals.extend((REFS[m], m) for m in CONTROLS)
    bars = table(
        ["GP method", "Net C", "P10", "P90", "Positive", "Beat hold", "Admitted", "Drawdown", "P90 DD",
         "Sharpe¹", "Stress", "Stress positive", "Trades"],
        [[r["method"], pct(r["median_net"]), pct(r["p10_net"]), pct(r["p90_net"]), pct(r["positive_rate"]),
          pct(r["above_hold_rate"]), pct(r["admission_rate"]), pct(r["median_dd"]), pct(r["p90_dd"]),
          number(r["median_sharpe_admitted"]), pct(r["median_stress"]), pct(r["positive_stress_rate"]),
          number(r["median_trades"], 1)] for r in (summary[i] for i in ranking)])
    controls = []
    for i in ranking:
        r = summary[i]
        j = INDEX[t, b, r["method"], "random"]
        effect = "GP" if separated(i, j, bands) else "Random" if separated(j, i, bands) else "Unresolved"
        controls.append([r["method"], pct(scores[i]), pct(scores[j]), number(100 * (scores[i] - scores[j])),
                         pct(summary[j]["positive_rate"]), *(band_text(bands[k][i, j]) for k in BLOCKS), effect])
    contrasts_table = table(
        ["Alternative", "Net C", "Gap (pp)", "5 days", "20 days", "Lead supported"],
        [[name, pct(scores[j]), number(100 * (scores[first] - scores[j])),
          *(band_text(bands[k][first, j]) for k in BLOCKS),
          "Yes" if separated(first, j, bands) else "No"] for j, name in rivals])
    speed = table(
        ["GP method", "A¹", "B¹", "C¹", "B minus C¹ (pp)", "Evaluations", "Unique", "Invalid", "Eval/s",
         "Discovered", "Discovery (s)", "Decision¹ (ns)", "Size¹", "RSS (MiB)"],
        [[r["method"], pct(r["median_a_admitted"]), pct(r["median_b_admitted"]), pct(r["median_net_admitted"]),
          number(100 * r["median_b_minus_c_admitted"]), number(r["median_evals"], 0),
          number(r["median_unique"], 0), pct(r["invalid_rate"]), number(r["evals_per_second"], 1),
          pct(r["discovery_rate"]), number(r["median_discovery_s"]), number(r["median_latency_ns_admitted"], 1),
          number(r["median_complexity_admitted"], 1), number(r["median_rss_mib"], 1)]
         for r in (summary[i] for i in ranking)])
    headline = best[0] if len(best) == 1 else f"{len(best)} methods tied"
    label = LABELS[b]
    return f"""
    <section id="{t}-{b}">
      <small>{label} / {t.upper()} inputs / highest median</small>
      <h2>{headline} <em>{pct(scores[first])}</em></h2>
      <p class="finding">{verdict(ranking, bands)}</p>
      {performance_strip(ranking, summary)}
      <h3>Distribution of cumulative net return</h3>
      <p>Each dot represents the median of {row['runs']} searches. The line covers the 10th to 90th percentiles across seeds.</p>
      {distribution(ranking, summary)}
      <h3>Performance and risk in C</h3>
      {bars}
      <p>Figures are medians unless a percentile or frequency is shown. Rejected searches preserve cash.
      Positive means strictly above zero. Stress uses the higher trading costs specified in the study.
      ¹ Admitted programs only.</p>
      <h3>{row['method']} in the historical replay</h3>
      {equity([first, reference, hold, trend], cumulative, dates)}
      <p>Pointwise median of cumulative returns. A different seed can supply the median on each date.
      Ties use the first method in the study listing for display.</p>
      <h3>Advantage over random search</h3>
      {table(["GP method", "Net GP", "Net random", "Gap (pp)", "Random positive", "5 days", "20 days", "Supported"], controls)}
      <h3>{row['method']} against alternatives</h3>
      {contrasts_table}
      <p>Gaps and simultaneous {CONFIDENCE:.1%} confidence intervals are in percentage points. A supported lead requires both lower bounds above zero.</p>
      <h3>Development outcomes and computational cost</h3>
      {speed}
      <p>¹ Conditional on admission. The B minus C gap uses cumulative returns over different date spans, so it is descriptive.
      Discovery time excludes searches that never meet the discovery rule. Eval/s divides total evaluations by total CPU seconds.
      Invalid is the fraction of construction attempts rejected.</p>
    </section>"""


def assisted_effects(budget, bands, scores):
    rows = []
    for m in METHODS:
        i, j = INDEX["assisted", budget, m, "gp"], INDEX["raw", budget, m, "gp"]
        decision = "Assisted" if separated(i, j, bands) else "Raw" if separated(j, i, bands) else "Unresolved"
        rows.append([m, pct(scores[j]), pct(scores[i]), number(100 * (scores[i] - scores[j])),
                     *(band_text(bands[k][i, j]) for k in BLOCKS), decision])
    return table(["GP method", "Raw", "Assisted", "Gap (pp)", "5 days", "20 days", "Supported"], rows)


STYLE = """
*{box-sizing:border-box}html{scroll-padding-top:18px}
body{margin:0;background:#eef2f0;color:#142d34;font:16px/1.65 system-ui,sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1260px;margin:auto;padding:20px}header,section{padding:clamp(20px,4vw,52px);border-radius:20px;margin:20px 0}
header{background:radial-gradient(ellipse at 98% 0%,#1d5553,transparent 65%),#0a2733;color:#f6faf8;position:relative;overflow:hidden}
header p{color:#d7e5df}header small{color:#9de8cc}header .metrics{background:#ffffff08;border:1px solid #ffffff24}
header .metrics strong{color:#f6faf8}header .metrics div+div{border-color:#ffffff21}
small{font-size:.73rem;letter-spacing:.12em;text-transform:uppercase;font-weight:750;color:#006c68}
h1,h2{letter-spacing:-.045em;line-height:1.1;margin:.35em 0;overflow-wrap:anywhere}
h1{font-size:clamp(36px,5.3vw,72px);max-width:22ch}h2{font-size:clamp(25px,4vw,46px)}
h3{margin:2em 0 .55em;font-size:1.35rem;letter-spacing:-.02em}p{color:#455c62;max-width:88ch}
em{color:#00786b;font-style:normal}nav,.legend{display:flex;flex-wrap:wrap;gap:10px}
a{color:inherit;text-underline-offset:4px}section{background:white;border:1px solid #dfe6e2;box-shadow:0 6px 20px #163f3e04}
nav a{font-size:.87rem;border:1px solid #eefef831;border-radius:20px;text-decoration:none;padding:6px 14px}
nav a:hover,nav a:focus-visible{background:#e5fff6;color:#102e36}.links a{background:#f0f6f5;border-color:#ddebe7}
.finding{background:#edf5f2;padding:20px;border-left:4px solid #00857d;color:#123e40;max-width:none;border-radius:0 10px 10px 0}
.metrics{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));border-radius:14px;background:#f4f7f6;margin:24px 0}
header .metrics{grid-template-columns:repeat(4,minmax(0,1fr))}
.metrics div{padding:18px 22px;font-size:.88rem}.metrics div+div{border-left:1px solid #dee7e1}
.metrics strong{display:block;font-size:clamp(1.35rem,2.4vw,2rem);line-height:1.35;letter-spacing:-.035em;color:#103d42}
.scroll{overflow:auto;max-width:100%;border-radius:12px;border:1px solid #dfe8e4;margin-top:12px}
.chart{padding:18px}.legend{gap:20px;font-size:.85rem;justify-content:center;margin-top:14px}
.legend b:before{content:"";display:inline-block;width:10px;height:10px;border-radius:50%;background:currentColor;margin-right:7px}
svg{display:block;width:100%;min-width:650px}svg text{font:15px system-ui;fill:#253d48}svg g:hover text{font-weight:bold}
table{border-collapse:separate;border-spacing:0;min-width:100%;font-size:.87rem}
th,td{text-align:right;white-space:nowrap;border-bottom:1px solid #e6edec;padding:10px 12px}
th{color:#455c62;background:#f4f7f6}td{background:#fff}tr:hover td{background:#edf5f2}
th:first-child,td:first-child{position:sticky;left:0;text-align:left;font-weight:bold;border-right:1px solid #e4eae7}
tbody tr:last-child td{border-bottom:0}.tag,.quiet{font-size:.78rem;padding:3px 8px;border-radius:20px;font-weight:650}
.tag{color:#095949;background:#d9f3e8}.quiet{background:#eff1f4;color:#51636e}
@media(max-width:760px){main{padding:9px}header,section{margin:10px 0;border-radius:14px}
.metrics,header .metrics{grid-template-columns:repeat(2,minmax(0,1fr))}
.metrics div{padding:12px}.metrics div+div{border-left:0}.metrics small{font-size:.66rem}.chart{padding:8px}}
@media(max-width:420px){.metrics,header .metrics{grid-template-columns:1fr}}
@media print{main{padding:0}section{break-before:page;border:0;padding:0}.scroll{overflow:visible}
table{font-size:7pt}td,th{padding:3px}nav{display:none}svg{min-width:0}body{background:white}}
"""


def report(market, dates, scores, summary, bands, cumulative, draws):
    runs = summary[0]["runs"]
    sections, links, highlights = [], [], []
    for b in BUDGETS:
        for t in TRACKS:
            ranking = ranking_for(t, b, scores)
            leader = ranking[0]
            tied = [summary[i]["method"] for i in ranking if abs(scores[i] - scores[leader]) < 1e-12]
            n = sum(separated(i, INDEX[t, b, KEYS[i][2], "random"], bands) for i in ranking)
            best = ", ".join(tied) if len(tied) <= 3 else f"{len(tied)} methods tied"
            highlights.append([t.capitalize(), b.capitalize(), best, pct(scores[leader]), f"{n} / {len(METHODS)}"])
            links.append(f'<a href="#{t}-{b}">{t.capitalize()} · {b}</a>')
            sections.append(section(t, b, scores, summary, bands, cumulative, dates))
    control_rows = [[name, pct(scores[REFS[name]])] for name in CONTROLS]
    primary = ranking_for("raw", BUDGETS[0], scores)
    name = escape(market)
    title = " + ".join(LABELS[b] for b in BUDGETS)
    effects = "".join(f"<h3>{LABELS[b]}</h3>" + assisted_effects(b, bands, scores) for b in BUDGETS)
    hours = sum(r["cpu_seconds"] for r in summary) / 3600
    description = []
    if "count" in BUDGETS:
        cap = summary[next(i for i, key in enumerate(GROUPS) if key[1] == "count")]["median_evals"]
        description.append(f"The count comparison fixes the search allowance at {cap:,.0f} candidate outputs per run. Each scored MEP output counts separately.")
    if "time" in BUDGETS:
        description.append("The time comparison gives every search 30 process CPU seconds and includes the computational cost of generating and evaluating candidates.")
    return f"""<!doctype html>
    <html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
    <title>{name} | {title} | Genetic strategy discovery</title><style>{STYLE}</style></head>
    <body><main>
      <header>
        <small>{name} / {title}</small>
        <h1>Genetic search for trading strategies</h1>
        <p>Historical simulation on {name}. The final evaluation spans {dates[0]} to {dates[-1]}.
        All returns reflect simulated trades under the study's execution and cost assumptions.</p>
        <div class="metrics">
          <div><small>GP methods</small><strong>{len(METHODS)}</strong>plus random controls</div>
          <div><small>Searches</small><strong>{len(summary) * runs:,}</strong>{runs} paired seeds</div>
          <div><small>CPU hours</small><strong>{number(hours)}</strong>search time</div>
          <div><small>Final window</small><strong>{len(dates)}</strong>trading days</div>
        </div>
        <nav>{' '.join(links)}<a href="#inputs">Input effects</a><a href="#inference">Inference</a></nav>
      </header>
      <section>
        <small>Raw inputs / {LABELS[BUDGETS[0]]}</small>
        <h2>Highest median after costs <em>{pct(scores[primary[0]])}</em></h2>
        <p class="finding">{verdict(primary, bands)}</p>
        {table(["Inputs", "Budget", "Highest median", "Net C", "Methods beating random"], highlights)}
        <p>Each row ranks methods by the median return of the strategies they selected before the final
        evaluation window C. The last column counts supported advantages over matched random search.</p>
        <p>{' '.join(description)}</p>
        <div class="metrics">
          <div><small>A / 2023 to 2024</small><strong>Search</strong>Generate and score programs on historical prices.</div>
          <div><small>B / 2025</small><strong>Selection</strong>Choose at most one program per run.</div>
          <div><small>C / 2026</small><strong>Replay</strong>Measure the frozen choices after modeled costs.</div>
        </div>
        <h3>Fixed references</h3>{table(["Reference", "Net C"], control_rows)}
        <p>Cash stays flat. Hold is a fully funded price reference from the first ask to the last bid, with
        modeled dealing costs and overnight exposure, excluding carry and dividends. Trend holds a long position
        after a positive 15-minute move and stays flat otherwise. A negative return represents a simulated loss,
        including when the method ranks first.</p>
      </section>
      {''.join(sections)}
      <section id="inputs"><small>Input effects</small><h2>Do indicators help?</h2>
        <p>Raw programs receive 16 features including price changes, spread, volume and session timing.
        Assisted programs also receive 16 technical features derived from the same observation window.</p>
        <p>Assisted minus raw median net return for the same method. The paired comparisons retain common market days and seed identifiers.</p>
        {effects}
      </section>
      <section id="inference"><small>Methods and limitations</small><h2>Reading the evidence</h2>
        <p>The historical replay uses Dukascopy minute bid and ask candles with decisions every 15 minutes.
        The simulation models execution at minute boundaries and charges half the quoted spread plus a
        0.35 basis point allowance per side on traded value. Positions close within the session. Intraminute
        prices and executable liquidity remain unknown.</p>
        <p>Search takes place on A. The selection rule uses B before the final replay on C.
        Every seed contributes to the primary score. A rejected search earns the cash return.
        Scores use cumulative returns over the common C window, without annualization.</p>
        <p>Each of {draws:,} paired bootstrap draws resamples seed indices with replacement and circular
        blocks of consecutive trading days, using identical picks for every search and reference. Daily returns
        compound within each seed before taking the median. Seed replication measures sensitivity to search
        randomness. All runs share a single market history.</p>
        <p>The two planned budget comparisons each receive half of the 5% family error allowance.
        Within each budget and block length, simultaneous {CONFIDENCE:.1%} bands use the {100 * CONFIDENCE:g}th
        percentile of the maximum absolute centered bootstrap difference divided by its bootstrap standard deviation
        across {len(contrasts()) // len(BUDGETS)} contrasts.
        They cover all GP pairs within a ranking, each method versus its random control and the three fixed
        references, plus assisted versus raw GP. A directional finding must survive both 5-day and 20-day
        blocks. Degenerate uncertainty estimates remain unresolved.</p>
        <p>Inference is conditional on the fitted programs and the observed market period. Blocks resample simulated
        daily returns. They do not reconstruct order placement on a new price path.
        The interval exercise does not remove prior exposure to historical prices, guarantee future profit
        or establish that a positive difference is economically material. A separate forward period is required
        to confirm a deployment decision.</p>
        <nav class="links"><a href="summary.csv">Group statistics</a><a href="intervals.csv">All comparisons</a>
        <a href="results.csv">Seed outcomes</a><a href="daily.csv">Daily returns</a></nav>
      </section>
    </main></body></html>"""


def main():
    parser = argparse.ArgumentParser(description="Summarize a completed GP study with paired block inference.")
    parser.add_argument("workdir", type=Path)
    parser.add_argument("--draws", type=int, default=10_000)
    parser.add_argument("--seeds", type=int, default=100)
    parser.add_argument("--market", default="US100")
    parser.add_argument("--budget", choices=("time", "count", "both"), default="both")
    args = parser.parse_args()
    if args.draws < 2 or args.seeds < 1:
        parser.error("Provide at least two draws and one seed.")
    root = args.workdir
    configure(args.budget)
    stats, dates, daily, cumulative = load(root, args.seeds)
    scores = np.median(cumulative[:, :, -1], axis=1)
    summary = summaries(stats, scores)
    bands = {}
    for length in BLOCKS:
        sample = bootstrap(daily, length, args.draws)
        bands[length] = {}
        for b in BUDGETS:
            pairs = [(i, j) for i, j in contrasts() if KEYS[i][1] == b]
            bands[length].update(simultaneous(scores, sample, pairs))
    html = report(args.market, dates, scores, summary, bands, cumulative, args.draws)
    write_csv(root / "summary.csv", summary)
    write_csv(root / "intervals.csv", interval_rows(bands))
    (root / "report.html").write_text(html, encoding="utf-8")


if __name__ == "__main__":
    main()
