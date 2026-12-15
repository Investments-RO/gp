"""Time and search effort required to reach a confirmed first discovery."""
import argparse
import csv
from itertools import combinations
from pathlib import Path

from report import CONFIDENCE, METHODS, TRACKS, number, simultaneous, table, write_csv
import numpy as np


DRAWS = 10_000
SCOPES = ("All conditions", "Down · low volatility", "Down · high volatility",
          "Sideways · low volatility", "Sideways · high volatility",
          "Up · low volatility", "Up · high volatility")
MODES = ("gp", "random")
KEYS = [(t, r, m, mode) for t in TRACKS for r in range(len(SCOPES))
        for mode in MODES for m in METHODS]
INDEX = {key: i for i, key in enumerate(KEYS)}
FIELDS = ("hit", "confirmed", "seconds", "evals", "attempts", "a", "b", "b_stress", "c", "c_stress",
          "inherited", "improvement")


def load(root, budget, seeds):
    shape = (len(TRACKS), len(MODES), len(METHODS), len(SCOPES) - 1, seeds)
    values = {k: np.full(shape, np.nan) for k in FIELDS}
    with (root / "discovery.csv").open(newline="", encoding="utf-8") as file:
        for row in csv.DictReader(file):
            seed, regime = int(row["seed"]), int(row["regime"])
            if row["budget"] != budget or not 0 <= seed < seeds or not 1 <= regime < len(SCOPES):
                raise ValueError("Discovery record outside the specified budget, condition or seed range")
            idx = (TRACKS.index(row["track"]), MODES.index(row["mode"]),
                   METHODS.index(row["method"]), regime - 1, seed)
            if np.isfinite(values["hit"][idx]):
                raise ValueError(f"Duplicate discovery observation {idx}")
            for name in FIELDS:
                values[name][idx] = float(row[name])
            if values["hit"][idx] not in (0, 1) or values["confirmed"][idx] not in (0, 1):
                raise ValueError(f"Invalid decision flag {idx}")
            if values["hit"][idx]:
                if values["inherited"][idx] != int(row["mode"] == "gp"):
                    raise ValueError(f"Invalid discovery origin {idx}")
                if values["evals"][idx] <= 64 * (24 if row["method"] == "MEP" else 1):
                    raise ValueError(f"Discovery during initialization {idx}")
                if values["improvement"][idx] < 0.0025:
                    raise ValueError(f"Insufficient improvement over reference programs {idx}")
    if not all(np.isfinite(v).all() for v in values.values()):
        raise ValueError("Missing or non-finite discovery observation")
    hit = values["hit"] == 1
    seconds, evals, attempts = (values[k] for k in ("seconds", "evals", "attempts"))
    if (values["confirmed"] > values["hit"]).any() or (attempts < hit).any():
        raise ValueError("Confirmation without a validated candidate or missing validation trial")
    if ((seconds[~hit] != -1).any() or (evals[~hit] != -1).any() or
            (seconds[hit] < 0).any() or (evals[hit] < 1).any() or
            (evals % 1).any() or (attempts % 1).any()):
        raise ValueError("Invalid discovery time or evaluation count")
    if budget == "count" and (evals > 2400).any():
        raise ValueError("Discovery exceeds the evaluation allowance")
    return values


def group(track, regime):
    return [INDEX[track, regime, method, "gp"] for method in METHODS]


def control(i):
    track, regime, method, _ = KEYS[i]
    return INDEX[track, regime, method, "random"]


def summarize(values, budget):
    cap = 30 if budget == "time" else 2400
    unit = "cpu_s" if budget == "time" else "outputs"
    records, scores = [], []
    for track, regime, method, mode in KEYS:
        subset = (TRACKS.index(track), MODES.index(mode), METHODS.index(method),
                  slice(regime - 1, regime) if regime else slice(None))
        x = {name: data[subset] for name, data in values.items()}
        hit, confirmed = x["hit"] == 1, x["confirmed"] == 1
        measurement = x["seconds" if budget == "time" else "evals"]
        cost = np.where(confirmed, np.minimum(measurement, cap), cap)
        hit_cost = np.where(hit, np.minimum(measurement, cap), cap)
        reached_b = x["attempts"] > 0
        per_seed = cost.mean(axis=0)
        scores.append(per_seed)
        rec = dict(track=track, budget=budget, regime=regime, condition=SCOPES[regime],
                   method=method, mode=mode, seeds=per_seed.size, opportunities=hit.size,
                   unit=unit, cap=cap, mean_cost=per_seed.mean(), hits=int(hit.sum()),
                   hit_rate=hit.mean(), confirmed=int(confirmed.sum()), confirmed_rate=confirmed.mean(),
                   reached_b=int(reached_b.sum()), reached_b_rate=reached_b.mean(),
                   hit_given_validation=hit.sum() / reached_b.sum() if reached_b.any() else np.nan,
                   confirmed_given_hit=confirmed.sum() / hit.sum() if hit.any() else np.nan,
                   mean_hit_cost=hit_cost.mean(), mean_confirmation_penalty=(cost - hit_cost).mean(),
                   inherited_rate=np.mean(confirmed & (x["inherited"]==1)),
                   failed_confirmation=int(hit.sum() - confirmed.sum()),
                   mean_validation_trials=x["attempts"].mean())
        for event, mask in (("hit", hit), ("confirmed", confirmed)):
            for key in ("seconds", "evals"):
                selected = x[key][mask]
                rec[f"median_{key}_{event}"] = np.median(selected) if selected.size else np.nan
                rec[f"mean_{key}_{event}"] = selected.mean() if selected.size else np.nan
        for key in ("a", "b", "b_stress", "c", "c_stress", "improvement"):
            rec[f"median_{key}_hit"] = np.median(x[key][hit]) if hit.any() else np.nan
        records.append(rec)
    return records, np.array(scores)


def infer(scores, records):
    pairs = []
    for track in TRACKS:
        for regime in range(len(SCOPES)):
            methods = group(track, regime)
            pairs.extend(combinations(methods, 2))
            pairs.extend((i, control(i)) for i in methods)
    rng = np.random.default_rng(358121)
    seeds = scores.shape[1]
    counts = rng.multinomial(seeds, np.full(seeds, 1 / seeds), size=DRAWS)
    centered = scores - scores.mean(axis=1, keepdims=True)
    advantage = -scores.mean(axis=1)
    draws = advantage - (counts @ centered.T) / seeds
    bands = simultaneous(advantage, draws, pairs)
    rows = []
    for i, j in pairs:
        left, right = records[i], records[j]
        gap, lo, hi = bands[i, j]
        rows.append(dict(track=left["track"], budget=left["budget"], regime=left["regime"],
                         condition=left["condition"], unit=left["unit"], method=left["method"],
                         comparison=right["method"], comparison_mode=right["mode"],
                         saved=gap, lower=lo, upper=hi, confidence=CONFIDENCE,
                         draws=DRAWS, contrasts=len(pairs),
                         finding="first" if lo > 0 else "second" if hi < 0 else "unresolved"))
    return bands, rows


def ranking(records, track, regime):
    return sorted(group(track, regime), key=lambda i: records[i]["mean_cost"])


def annotate(records, bands):
    for i, row in enumerate(records):
        order = ranking(records, row["track"], row["regime"])
        gp = row["mode"] == "gp"
        row["faster_than_gp"] = sum(bands[i, j][1] > 0 for j in order if j != i) if gp else ""
        row["saved_vs_random"], row["random_lower"], row["random_upper"] = (
            bands[i, control(i)] if gp else ("", "", ""))


def label(row, key):
    return f"{100 * row[key]:.1f}%" if np.isfinite(row[key]) else "n/a"


def outcome(records, order):
    top = records[order[0]]
    if not any(records[i]["confirmed"] for i in order):
        return "No GP confirmations in C · no discovery leader"
    tied = sum(abs(records[i]["mean_cost"] - top["mean_cost"]) <= 1e-12 for i in order)
    if tied > 1:
        return f"{tied} methods share the lowest cost"
    if top["faster_than_gp"] == len(order) - 1 and top["random_lower"]>0:
        return f"{top['method']} leads all 12 GP rivals and its own random baseline"
    return f"{top['method']} has the lowest observed cost · lead unresolved"


def results_table(records, order, bands, unit, digits, pooled):
    columns = ["GP method", f"Mean cost · {unit}", "Reached B", "A+B hit", "Confirmed", "C given hit",
               "Hit s", "Hit outputs", "Confirmed s", "Confirmed outputs", "Mean hit cost", "C penalty",
               "Random cost", "Ahead of"]
    unique_lead = records[order[0]]["mean_cost"] + 1e-12 < records[order[1]]["mean_cost"]
    if pooled:
        columns.extend(["Lead over row · 97.5%", "GP vs random · 97.5%"])
    rows = []
    for i in order:
        row = records[i]
        cells = [row["method"], number(row["mean_cost"], digits), label(row, "reached_b_rate"),
                 label(row, "hit_rate"), label(row, "confirmed_rate"), label(row, "confirmed_given_hit"),
                 number(row["median_seconds_hit"], 3), number(row["median_evals_hit"], 1),
                 number(row["median_seconds_confirmed"], 3), number(row["median_evals_confirmed"], 1),
                 number(row["mean_hit_cost"], digits), number(row["mean_confirmation_penalty"], digits),
                 number(records[control(i)]["mean_cost"], digits),
                 f"{row['faster_than_gp']} / 12"]
        if pooled:
            for position, pair in enumerate(((order[0], i), (i, control(i)))):
                if position == 0 and not unique_lead:
                    cells.append("n/a")
                    continue
                if pair[0] == pair[1]:
                    cells.append("reference")
                    continue
                _, low, high = bands[pair]
                cells.append(f"[{low:+.{digits}f}, {high:+.{digits}f}]" if np.isfinite(low) else "unresolved")
        rows.append(cells)
    return table(columns, rows)


def matrix(records, order, track, cap, unit):
    head = ["Down · low", "Down · high", "Flat · low", "Flat · high", "Up · low", "Up · high"]
    art = ['<div class="scroll chart" tabindex="0"><svg viewBox="0 0 960 560" role="img" '
           'aria-label="Confirmed discovery rate by opening direction and volatility">']
    for j,title in enumerate(head):
        art.append(f'<text x="{198+120*j}" text-anchor="middle" y="22">{title}</text>')
    for i, index in enumerate(order):
        method=records[index]["method"]
        y=36+i*39
        art.append(f'<text x="0" y="{y+22}">{method}</text>')
        for j in range(6):
            item=records[INDEX[track,j+1,method,"gp"]]
            fraction=item["confirmed_rate"]
            x=140+120*j
            art.append(f'<g><title>{method} · {SCOPES[j+1]} · {item["confirmed"]} of {item["opportunities"]} confirmed · '
                       f'{item["mean_cost"]:.3f} {unit} average charge, cap {cap}</title>'
                       f'<rect fill="#16816f" opacity="{.06+.55*fraction:.3f}" x="{x}" y="{y}" width="116" height="35" rx="5"/>'
                       f'<text x="{x+58}" y="{y+23}" text-anchor="middle">{label(item, "confirmed_rate")}</text></g>')
    return "".join(art) + "</svg></div>"


def render(records, bands, budget, contrasts):
    seeds = records[0]["seeds"]
    opportunities = seeds * (len(SCOPES) - 1)
    timed = budget == "time"
    unit, digits = ("CPU s", 3) if timed else ("outputs", 2)
    cap = "30 CPU seconds" if timed else "2,400 scored outputs"
    criterion = "CPU time" if timed else "scored outputs"
    sections = []
    for track in TRACKS:
        pooled = ranking(records, track, 0)
        panels = []
        for regime in range(1, len(SCOPES)):
            order = ranking(records, track, regime)
            panels.append(f'<details><summary>{SCOPES[regime]} · {outcome(records, order)}</summary>'
                          f'{results_table(records, order, bands, unit, digits, False)}</details>')
        sections.append(f"""
        <h3 id="discovery-{track}">{track.capitalize()} inputs · all six conditions</h3>
        <p class="finding">{outcome(records, pooled)}.</p>
        <h3>How often does the first choice hold up?</h3>
        <p>Percentage confirmed in the final window, out of {seeds} starts per cell. Rows follow the mean search cost ranking.</p>
        {matrix(records, pooled, track, cap, unit)}
        {results_table(records, pooled, bands, unit, digits, True)}
        <h3>By market condition · {track} inputs</h3>
        {''.join(panels)}""")
    return f"""<section id="discovery">
    <small>First discovery / exploratory reanalysis</small>
    <h2>How quickly does evolution produce a <em>qualifying strategy</em>?</h2>
    <p>Each run shares one allowance of {cap} across six combinations of direction and volatility.
    After the first 64 genomes, GP candidates must be previously unseen outputs derived from parents.
    An active operator with its arguments must match a subexpression on at least one parent tape.
    Initialization and fresh restarts cannot qualify. The clock includes both. For MEP the comparison
    uses the strongest of all outputs on each parent in that condition. On A, net return minus maximum drawdown must
    exceed the higher parental score by at least 25 basis points. A matched random control draws
    fresh programs after the same initialization and applies the same novelty and improvement rules
    against two reference programs selected by the same tournaments.</p>
    <p>For each condition we freeze the first candidate passing A (2023 and 2024) and B (2025).
    Only this candidate enters C (2026), even if confirmation fails. Thresholds were fixed before this
    run. Earlier work examined 2026, so this is an exploratory historical reanalysis.</p>
    <h3>Requirements on A, B and C separately</h3>
    {table(["Measure", "Base costs", "Doubled costs"], [
        ["Minimum net return", "2%", "1%"],
        ["Maximum drawdown ceiling", "8%", "8%"],
        ["Minimum daily profit factor", "1.30", "1.10"],
        ["Minimum annualized daily Sharpe", "1.0", "0.5"],
        ["Minimum active sessions", "25% and at least 10", "25% and at least 10"]])}
    <p>An active session requires absolute exposure of at least 10% of equity at least once.
    Daily profit factor divides total positive daily net returns by the absolute sum of negative daily
    returns. A loss-free sample must have positive gains. Each metric uses only sessions in the condition.</p>
    <p>Each session is classified at 09:45 New York time using its opening 15-minute move
    and realized volatility relative to the preceding 20 valid openings. This labels the opening
    market condition, without observing the rest of the session.</p>
    <div class="metrics">
      <div><small>Cost per condition</small><strong>{cap}</strong>maximum charge per run</div>
      <div><small>Paired seeds</small><strong>{seeds}</strong>per method and input track</div>
      <div><small>Conditions</small><strong>6</strong>each carries one sixth of the score</div>
    </div>
    <p><b>Lower mean cost is better.</b> A confirmed first hit costs the {criterion} consumed through
    validation, capped at the allowance. Missing hits and failed confirmations cost the full allowance.
    We average the six charges within each seed, then average the {seeds} seed scores. MEP records
    all 24 outputs in the batch that produced the first hit.</p>
    <p>Reached B, A+B hit and confirmed rates use all {seeds} runs per condition or {opportunities:,}
    run-condition pairs in the combined table. Reached B counts opportunities with a validation trial.
    C given hit measures confirmation among A+B hits. Hit seconds and output counts are medians
    for every first A+B hit, including later failures. Confirmed columns restrict those same search
    measurements to candidates that survived C. Empty subsets display n/a.</p>
    <p>Mean hit cost charges the full allowance only for missing A+B hits. The C penalty is the
    average extra charge caused by failed confirmations. Their sum gives mean cost in {unit}.
    Random cost applies the same charges. “Ahead of” counts GP rivals with a supported difference.</p>
    <nav class="links"><a href="#discovery-raw">Raw inputs</a><a href="#discovery-assisted">Assisted inputs</a>
    <a href="#discovery-evidence">Reading the intervals</a></nav>
    {''.join(sections)}
    <h3 id="discovery-evidence">How certain is the discovery ranking?</h3>
    <p>The first interval measures the cost saved by the lowest-cost GP relative to that row.
    Tied lowest costs leave this comparison undefined.
    The second measures the row’s saving relative to its matched random control. Both use {unit}.
    Positive bounds favor the first method. A band containing zero or lacking measurable
    variation leaves the comparison unresolved.</p>
    <p>Each of {DRAWS:,} bootstrap draws resamples the same seed identifiers across every method,
    control, input track and condition. Simultaneous {CONFIDENCE:.1%} intervals use the maximum
    absolute centered difference scaled by its bootstrap standard deviation across {contrasts:,}
    comparisons in this budget. The six conditions stay together within each seed.
    The seeds measure search variability on one market history. Confirmation describes
    a historical replay and cannot establish future profitability.</p></section>"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workdir", type=Path)
    parser.add_argument("--budget", required=True, choices=("count", "time"))
    parser.add_argument("--seeds", type=int, default=40, choices=(40,))
    args = parser.parse_args()
    root = args.workdir
    records, scores = summarize(load(root, args.budget, args.seeds), args.budget)
    bands, intervals = infer(scores, records)
    annotate(records, bands)
    write_csv(root / "discovery-summary.csv", records)
    write_csv(root / "discovery-intervals.csv", intervals)
    (root / "discovery.html").write_text(render(records, bands, args.budget, len(intervals)), encoding="utf-8")


if __name__ == "__main__":
    main()
