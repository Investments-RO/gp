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
           "seconds", "latency_ns", "rss_kb", "complexity", "discovery_s", "admitted",
           "wall_s", "search_kb", "bar_steps", "nodes")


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
    for name in ("wall_s", "seconds", "attempts", "evals", "bar_steps", "nodes"):
        if (stats[name] <= 0).any():
            raise ValueError(f"Non-positive execution measurement for {name}")
    if (stats["unique"] > stats["evals"]).any() or (stats["invalid"] > stats["attempts"]).any():
        raise ValueError("Invalid execution counters")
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
        seconds = x["seconds"]
        rates = dict(cpu_s=seconds, wall_s=x["wall_s"], evals_s=x["evals"] / seconds,
                     wall_evals_s=x["evals"] / x["wall_s"], distinct_s=x["unique"] / seconds,
                     distinct_ratio=x["unique"] / x["evals"], invalid_fraction=x["invalid"] / x["attempts"],
                     search_mib=x["search_kb"] / 1024, steps_s=x["bar_steps"] / seconds,
                     nodes_s=x["nodes"] / seconds, nodes_per_step=x["nodes"] / x["bar_steps"])
        for name, measurements in rates.items():
            low, middle, high = np.quantile(measurements, [0.1, 0.5, 0.9])
            result[-1].update({f"median_{name}": middle, f"p10_{name}": low, f"p90_{name}": high})
        result[-1].update(total_evals=x["evals"].sum(), total_nodes=x["nodes"].sum(),
                          total_bar_steps=x["bar_steps"].sum(), total_invalid=x["invalid"].sum(),
                          total_attempts=x["attempts"].sum(), total_wall_s=x["wall_s"].sum())
    return result


def speed_bands(stats, summary, reps):
    measurements = np.array([stats["evals"][i] / stats["seconds"][i] if key[1] == "time"
                             else -stats["seconds"][i] for i, key in enumerate(GROUPS)])
    scores = np.median(measurements, axis=1)
    rng = np.random.default_rng(705091)
    groups, seeds = measurements.shape
    samples = np.empty((reps, groups))
    for start in range(0, reps, 128):
        batch = min(reps - start, 128)
        indices = rng.integers(seeds, size=(batch, seeds))
        samples[start:start + batch] = np.median(measurements[:, indices], axis=2, overwrite_input=True).T
    bounds = {}
    for budget in BUDGETS:
        pairs = []
        for track in TRACKS:
            gp = [INDEX[track, budget, m, "gp"] for m in METHODS]
            pairs.extend(combinations(gp, 2))
            pairs.extend((i, INDEX[track, budget, m, "random"]) for i, m in zip(gp, METHODS))
        bounds.update(simultaneous(scores, samples, pairs))
    for i, (track, budget, method, mode) in enumerate(GROUPS):
        j = INDEX[track, budget, method, "random" if mode == "gp" else "gp"]
        delta, low, high = bounds[i, j]
        rivals = [INDEX[track, budget, m, "gp"] for m in METHODS if m != method]
        summary[i].update(speed_unit="outputs_per_cpu_s" if budget == "time" else "cpu_s_saved",
                          speed_advantage_vs_match=delta, speed_lower_975=low, speed_upper_975=high,
                          faster_than_gp=sum(bounds[i, k][1] > 0 for k in rivals) if mode == "gp" else "")
    return scores, bounds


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


def speed_chart(ranking, summary, metric, unit):
    rows = [summary[i] for i in ranking]
    top = max(max(row["p90_" + metric] for row in rows), 1e-10)
    factor = 640 / top
    height = 37 * len(rows) + 52
    chart = [f'<svg role="img" aria-label="{unit} across paired searches" viewBox="0 0 980 {height}">']
    for fraction in (0, 0.25, 0.5, 0.75, 1):
        x = 170 + 640 * fraction
        chart.append(f'<path d="M{x} 31 V{height - 6}" stroke="#e1e9e9"/>'
                     f'<text x="{x}" y="19" text-anchor="middle">{number(top * fraction, 2)}</text>')
    for pos, row in enumerate(rows):
        low, center, high = [row[k + "_" + metric] for k in ("p10", "median", "p90")]
        a, b, c = (170 + v * factor for v in (low, center, high))
        y = 52 + pos * 37
        color = "#006c68" if metric == "evals_s" else "#315995"
        chart.append(f'<g><title>{row["method"]} · P10 {low:,.3f} · Median {center:,.3f} · P90 {high:,.3f}</title>'
                     f'<text x="0" y="{y+5}">{pos+1:02}　{row["method"]}</text>'
                     f'<rect x="170" y="{y-9}" width="{b-170}" height="18" rx="4" fill="{color}" opacity=".21"/>'
                     f'<path d="M{a} {y} H{c} M{a} {y-5} v10 M{c} {y-5} v10" stroke="{color}" stroke-width="2"/>'
                     f'<circle fill="{color}" stroke="white" stroke-width="2" cx="{b}" cy="{y}" r="6"/>'
                     f'<text x="975" y="{y+5}" text-anchor="end">{center:,.3f}</text></g>')
    return '<div class="scroll chart" tabindex="0">' + "".join(chart) + '</svg></div>'


def comparison_rows(pairs, summary, bounds):
    rows = []
    for i, j in pairs:
        left, right = summary[i], summary[j]
        gap, low, high = bounds[i, j]
        alternative = "Random" if right["mode"] == "random" else right["method"]
        supported = left["method"] if low > 0 else alternative if high < 0 else "Unresolved"
        rows.append([left["method"], alternative, number(gap, 4), number(low, 4), number(high, 4), supported])
    return table(["First", "Second", "Advantage", "Lower 97.5%", "Upper 97.5%", "Faster"], rows)


def execution_section(track, budget, ranking, summary, bounds):
    first = ranking[0]
    leader = summary[first]
    rows = [summary[i] for i in ranking]
    peers = [r["method"] for i, r in zip(ranking[1:], rows[1:]) if not bounds[first, i][1] > 0]
    statement = ("The lead remains uncertain against " + ", ".join(peers) + ".") if peers else (
        "The measured lead clears all twelve other GP methods at the simultaneous confidence threshold.")
    timed = budget == "time"
    metric = "evals_s" if timed else "cpu_s"
    units = "outputs per CPU second" if timed else "CPU seconds per run"
    direction = "Higher is faster." if timed else "Lower is faster."
    scale = "additional outputs per CPU second" if timed else "CPU seconds saved per search"
    ceiling = max(rows, key=lambda x: x["median_distinct_s"])
    floor = min(rows, key=lambda x: x["median_search_mib"])
    wall = max(rows, key=lambda x: x["median_wall_evals_s"])
    main_table = table(
        ["Method", "CPU s", "P10", "P90", "Outputs/CPU s", "P10", "P90", "Elapsed s", "Outputs/wall s", "Distinct/CPU s"],
        [[r["method"], *(number(r[k], 3) for k in ("median_cpu_s", "p10_cpu_s", "p90_cpu_s",
          "median_evals_s", "p10_evals_s", "p90_evals_s", "median_wall_s", "median_wall_evals_s",
          "median_distinct_s"))] for r in rows])
    quality = table(
        ["Method", "Outputs", "Distinct", "Distinct share", "Invalid attempts", "Invalid rate", "RAM MiB", "P10", "P90"],
        [[r["method"], number(r["median_evals"], 1), number(r["median_unique"], 1), pct(r["median_distinct_ratio"]),
          number(r["total_invalid"], 0), pct(r["invalid_rate"]), number(r["median_search_mib"]),
          number(r["p10_search_mib"]), number(r["p90_search_mib"])] for r in rows])
    efficiency = table(
        ["Method", "Bar steps / CPU s", "Node instructions / CPU s", "Nodes per step", "Bar steps", "Node instructions"],
        [[r["method"], number(r["median_steps_s"], 0), number(r["median_nodes_s"], 0),
          number(r["median_nodes_per_step"], 2), number(r["total_bar_steps"], 0), number(r["total_nodes"], 0)] for r in rows])
    controls = [(i, INDEX[track, budget, KEYS[i][2], "random"]) for i in ranking]
    return f"""
    <section id="{track}-{budget}">
      <small>{LABELS[budget]} / {track} inputs / all searches</small>
      <h2>{leader['method']} <em>{leader['median_' + metric]:,.3f}</em></h2>
      <p class="finding">Fastest observed median in {units}. {statement}</p>
      <div class="metrics">
        <div><small>Distinct / CPU s</small><strong>{ceiling['median_distinct_s']:,.1f}</strong>{ceiling['method']}</div>
        <div><small>Outputs / wall s</small><strong>{wall['median_wall_evals_s']:,.1f}</strong>{wall['method']}</div>
        <div><small>Lowest search RAM</small><strong>{floor['median_search_mib']:,.2f} MiB</strong>{floor['method']}</div>
      </div>
      <h3>{units.capitalize().replace('cpu', 'CPU')}</h3>
      <p>{direction} Bars end at each method's median. Whiskers cover the 10th to 90th percentiles across seeds.</p>
      {speed_chart(ranking, summary, metric, units)}
      <h3>Search time and throughput</h3>{main_table}
      <p>Each row takes medians across all seeds. CPU time measures processor work. Elapsed time also includes waits
      and scheduling delays on the shared machine. P10 and P90 show variation across searches.</p>
      <h3>Diversity, construction errors and memory</h3>{quality}
      <p>Distinct counts use program fingerprints within each run. Programs with different fingerprints may still behave alike.
      Invalid counts are totals across seeds. The denominator is all construction attempts, including rejections.
      RAM summarizes the measured search memory in MiB.</p>
      <h3>Work performed</h3>{efficiency}
      <p>One bar step is one scored output on one observation.
      Node counts measure the program instructions evaluated during search. MEP shares the work of a chromosome across
      its outputs. The two rightmost columns sum all runs.</p>
      <h3>Paired speed comparisons</h3>
      <p>A positive advantage favors the first method, measured in {scale}. The interval adjusts for all
      GP pairs and comparisons with matched random generators on both input tracks.</p>
      <details open><summary>Each GP method versus its random generator</summary>
      {comparison_rows(controls, summary, bounds)}</details>
      <details open><summary>Fastest median against twelve rivals</summary>
      {comparison_rows(((first, j) for j in ranking[1:]), summary, bounds)}</details>
      <details><summary>Remaining 66 GP pairs</summary>{comparison_rows(combinations(ranking[1:], 2), summary, bounds)}</details>
    </section>"""


def economics(t, b, ranking, scores, summary, bands):
    rows = []
    for i in ranking:
        r = summary[i]
        j = INDEX[t, b, r["method"], "random"]
        rows.append([r["method"], pct(r["admission_rate"]), pct(r["median_net"]), pct(scores[j]), pct(r["positive_rate"]),
                     pct(r["median_dd"]), pct(r["median_stress"]), number(r["median_latency_ns_admitted"], 1),
                     *(band_text(bands[k][i, j]) for k in BLOCKS)])
    return (f'<details><summary>{LABELS[b]} · {t.capitalize()} inputs</summary>' +
            table(["Method", "Admitted", "Net C", "Random C", "Positive", "Drawdown", "Stress", "Decision ns", "5 days", "20 days"], rows) +
            '</details>')


def band_text(band):
    _, low, high = band
    return f"[{100 * low:+.2f}, {100 * high:+.2f}]" if np.isfinite(low) else "unresolved"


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
details{margin:12px 0;padding:14px 18px;background:#f5f8f7;border-radius:12px}
summary{cursor:pointer;color:#11554f;font-weight:650}summary:hover{text-decoration:underline}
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


def report(market, dates, scores, summary, bands, speed, bounds, draws, discovery_panel):
    runs = summary[0]["runs"]
    sections, links, highlights, diagnostics = [], [], [], []
    for b in BUDGETS:
        for t in TRACKS:
            ranking = sorted((INDEX[t, b, m, "gp"] for m in METHODS), key=lambda i: -speed[i])
            leader = ranking[0]
            row = summary[leader]
            highlights.append([t.capitalize(), b.capitalize(), row["method"], number(row["median_cpu_s"], 3),
                               number(row["median_evals_s"], 2), number(row["median_distinct_s"], 2),
                               f"{row['faster_than_gp']} / {len(METHODS)-1}"])
            links.append(f'<a href="#{t}-{b}">{t.capitalize()} · {b}</a>')
            sections.append(execution_section(t, b, ranking, summary, bounds))
            diagnostics.append(economics(t, b, ranking, scores, summary, bands))
    control_rows = [[m, pct(scores[REFS[m]])] for m in CONTROLS]
    name = escape(market)
    title = " + ".join(LABELS[b] for b in BUDGETS)
    hours = sum(r["cpu_seconds"] for r in summary) / 3600
    description = []
    if "count" in BUDGETS:
        cap = summary[next(i for i, key in enumerate(GROUPS) if key[1] == "count")]["median_evals"]
        description.append(f"The count comparison fixes the search allowance at {cap:,.0f} candidate outputs per run. Each scored MEP output counts separately.")
    if "time" in BUDGETS:
        description.append("The time comparison gives every search 30 process CPU seconds and includes the computational cost of generating and evaluating candidates.")
    return f"""<!doctype html>
    <html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
    <title>{name} | {title} | Genetic search benchmark</title><style>{STYLE}</style></head>
    <body><main>
      <header>
        <small>{name} / {title}</small>
        <h1>Genetic search for trading strategies</h1>
        <p>Exploratory historical reanalysis on {name}. The final evaluation spans {dates[0]} to {dates[-1]}.
        Earlier research examined the 2026 prices. The stricter thresholds were fixed before this repeat.
        All returns reflect simulated trades under the study's execution and cost assumptions.</p>
        <div class="metrics">
          <div><small>GP methods</small><strong>{len(METHODS)}</strong>plus random controls</div>
          <div><small>Searches</small><strong>{len(summary) * runs:,}</strong>{runs} paired seeds</div>
          <div><small>CPU hours</small><strong>{number(hours)}</strong>search time</div>
          <div><small>Final window</small><strong>{len(dates)}</strong>trading days</div>
        </div>
        <nav>{'<a href="#discovery">Discovery</a>' if discovery_panel else ''}{' '.join(links)}
        <a href="#execution">Execution</a><a href="#replay">Replay</a></nav>
      </header>
      {discovery_panel}
      <section id="execution">
        <small>Secondary analysis / search performance</small>
        <h2>How much work fits in the budget?</h2>
        <p>Raw programs receive 16 features including price changes, spread, tick counts and session timing.
        Assisted programs also receive 16 technical features derived from the same observation window.</p>
        <p>{' '.join(description)}</p>
        {table(["Inputs", "Budget", "Fastest GP", "CPU s", "Outputs/CPU s", "Distinct/CPU s", "Faster than"], highlights)}
        <p>Each row identifies the fastest median search. Time includes the first-hit checks on B.
        The final column counts rivals with a supported speed
        difference. These measurements include all searches on 2023 and 2024 data, including runs that find
        no qualifying strategy. CPU time and memory are specific to this implementation and workload.</p>
        <h3>Uncertainty in execution speed</h3>
        <p>For each of {draws:,} paired bootstrap draws, all methods and random controls share the same resampled
        seed indices. The statistic is a difference of medians. At fixed time, the first method's advantage is
        its additional outputs per CPU second. At fixed count, the advantage is CPU seconds saved.</p>
        <p>We use the {100 * CONFIDENCE:g}th percentile of the maximum absolute centered difference scaled by its
        bootstrap standard deviation. Within each budget this covers 182 comparisons, comprising 78 GP pairs and
        13 matched random controls on each of two input tracks. This splits a 5% family error allowance across two
        budgets. A band crossing zero or a degenerate standard error leaves the difference unresolved.</p>
      </section>
      {''.join(sections)}
      <section id="replay">
        <small>Secondary diagnostics / historical simulation</small>
        <h2>What happened during replay?</h2>
        <p>The tables retain the execution ranking. These are whole-market finalists selected separately from
        the six first-hit selections. Whole-market selection applies the base-cost thresholds on A and B only.
        C is a simulated replay from {dates[0]} to {dates[-1]}. Rejected searches preserve cash.
        Net C, drawdown and stress refer to medians. Decision time in nanoseconds applies to admitted programs only.
        The final columns give simultaneous intervals for GP minus random return in percentage points.</p>
        {''.join(diagnostics)}
        <h3>Fixed references</h3>{table(["Reference", "Net C"], control_rows)}
        <p>Cash stays flat. Hold is a fully funded price reference from the first estimated ask to the last bid, with
        modeled dealing costs and overnight exposure, excluding carry and dividends. Trend holds a long position
        after a positive 15-minute move and stays flat otherwise.</p>
        <p>The Pepperstone NAS100 history contains one-minute bid bars. At each execution boundary,
        the simulation estimates the ask by adding the previous completed minute's spread to the bid.
        Tick counts supply the volume inputs. Decisions occur every 15 minutes. The simulation models execution
        at minute boundaries and charges half the estimated spread plus a 0.35 basis point allowance per side on traded value.
        GP positions close within the session. Intraminute
        prices and executable liquidity remain unknown.</p>
        <p>The separate return analysis uses {draws:,} bootstrap draws of paired seed indices and circular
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
        or establish that a positive difference is economically material.</p>
        <nav class="links"><a href="discovery-summary.csv">Discovery by regime</a><a href="summary.csv">Group statistics</a><a href="intervals.csv">Return comparisons</a>
        <a href="results.csv">Seed outcomes</a><a href="daily.csv">Daily returns</a></nav>
      </section>
    </main></body></html>"""


def main():
    parser = argparse.ArgumentParser(description="Summarize a completed GP study with paired block inference.")
    parser.add_argument("workdir", type=Path)
    parser.add_argument("--draws", type=int, default=10_000)
    parser.add_argument("--seeds", type=int, default=40, choices=(40,))
    parser.add_argument("--market", default="Pepperstone NAS100 · 15-minute decisions")
    parser.add_argument("--budget", choices=("time", "count", "both"), default="both")
    args = parser.parse_args()
    if args.draws < 2:
        parser.error("Provide at least two draws.")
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
    speed, bounds = speed_bands(stats, summary, args.draws)
    fragment = root / "discovery.html"
    discovery_panel = fragment.read_text(encoding="utf-8") if fragment.is_file() else ""
    html = report(args.market, dates, scores, summary, bands, speed, bounds, args.draws, discovery_panel)
    write_csv(root / "summary.csv", summary)
    write_csv(root / "intervals.csv", interval_rows(bands))
    (root / "report.html").write_text(html, encoding="utf-8")


if __name__ == "__main__":
    main()
