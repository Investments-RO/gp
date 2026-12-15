"""Publish aggregate reports. Raw market inputs stay on the research server."""
import base64
import csv
import lzma
from html import escape
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
OUT = PROJECT / "_site"
FILES = ("report.html", "summary.csv", "intervals.csv", "discovery-summary.csv")
METHODS = (
    ("Tree GP", "Exchange branches of an expression tree."),
    ("STGP", "Keep numerical and logical operations type compatible."),
    ("LGP", "Evolve instructions that update working registers."),
    ("MEP", "Score 24 candidate signals in one chromosome."),
    ("GEP", "Decode a fixed string into a variable expression."),
    ("CGP", "Reuse calculations through a graph of nodes."),
    ("PDGP", "Connect layers using relative addresses."),
    ("GE", "Decode integers through a structured grammar."),
    ("TAG3P", "Insert typed branches while preserving a subtree."),
    ("PushGP", "Execute instructions on several typed stacks."),
    ("GSGP", "Combine the outputs of parent programs."),
    ("Meta-GP", "Inherit and evolve the editing instructions."),
    ("SMCGP", "Let market observations rewire selected graph edges."),
)


def package(root):
    from hashlib import md5
    expected = json.loads((root / "complete.json").read_text())
    for name in FILES:
        if expected[name] != md5((root / name).read_bytes()).hexdigest():
            raise ValueError(f"Publication fingerprint mismatch in {name}")
    data = {name: (root / name).read_text(encoding="utf-8") for name in FILES}
    data["report.html"] = data["report.html"].replace(
        '<a href="results.csv">Seed outcomes</a><a href="daily.csv">Daily returns</a>',
        '<a href="../">Study overview</a><a href="https://github.com/Investments-RO/gp">Source code</a>')
    compact = StringIO()
    columns = ("track","budget","regime","condition","method","mode","seeds","unit","mean_cost",
               "hit_rate","confirmed_rate","inherited_rate","median_seconds_confirmed",
               "median_evals_confirmed","saved_vs_random","random_lower","random_upper","faster_than_gp",
               "opportunities","reached_b","hits","confirmed","mean_hit_cost","median_seconds_hit",
               "median_evals_hit","mean_confirmation_penalty","median_improvement_hit","confirmed_given_hit")
    writer = csv.DictWriter(compact, fieldnames=columns)
    writer.writeheader()
    for row in csv.DictReader(StringIO(data["discovery-summary.csv"])):
        writer.writerow({key: row[key] if key in columns[:9] or not row[key] else format(float(row[key]),".7g")
                         for key in columns})
    data["discovery-summary.csv"] = compact.getvalue()
    data["protocol"] = "strict-evolution"
    for name in ("summary.csv", "intervals.csv"):
        compact = StringIO()
        table = csv.writer(compact)
        for row in csv.reader(StringIO(data[name])):
            table.writerow(format(float(cell), ".8g") if "." in cell and cell[:1] in "-0123456789"
                           else cell for cell in row)
        data[name] = compact.getvalue()
    if root.name == "count":
        from live import Feed
        feed = Feed(root.parent)
        feed.refresh()
        final = feed.snapshot(*feed.state)
        if not final["finished"] or final["completed"] != final["total"]:
            raise ValueError("Incomplete final search archive")
        data["final"] = final
    return base64.b64encode(lzma.compress(json.dumps(data, ensure_ascii=False).encode())).decode()


def leaders():
    source = OUT / "time" / "discovery-summary.csv"
    if not source.exists():
        return ""
    with source.open(encoding="utf-8") as file:
        rows = [r for r in csv.DictReader(file) if r["track"] == "raw"]
    random = {(r["regime"], r["method"]): float(r["mean_cost"]) for r in rows if r["mode"] == "random"}
    overview = []
    pooled = sorted((r for r in rows if r["regime"] == "0" and r["mode"] == "gp"),
                    key=lambda r: float(r["mean_cost"]))
    for r in pooled:
        a = float(r["median_seconds_hit"])
        c = float(r["median_seconds_confirmed"])
        valid = f"{a:.3f} s" if int(r["hits"]) else "n/a"
        verified = f"{c:.3f} s" if int(r["confirmed"]) else "n/a"
        overview.append(f'<tr><th scope="row">{escape(r["method"])}</th>'
                        f'<td>{float(r["mean_cost"]):.3f} s</td><td>{r["hits"]}/{r["opportunities"]}</td>'
                        f'<td>{valid}</td><td>{r["confirmed"]}/{r["opportunities"]}</td>'
                        f'<td>{verified}</td><td>{random["0",r["method"]]:.3f} s</td></tr>')
    lines = []
    for k in range(7):
        group = [r for r in rows if r["regime"] == str(k) and r["mode"] == "gp"]
        if not any(int(r["confirmed"]) for r in group):
            lines.append(f'<tr><th scope="row">{escape(group[0]["condition"])}</th>'
                         '<td colspan="7">No method confirmed a first discovery</td></tr>')
            continue
        lowest = min(float(r["mean_cost"]) for r in group)
        for r in group:
            if float(r["mean_cost"]) - lowest > 1e-12:
                continue
            supported = int(r["faster_than_gp"]) == 12 and float(r["random_lower"]) > 0
            matched = random[r["regime"], r["method"]]
            confirmed = float(r["confirmed_rate"])
            seconds = f'{1000*float(r["median_seconds_confirmed"]):,.2f} ms' if confirmed else "n/a"
            lines.append(f'<tr><th scope="row">{escape(r["condition"])}</th><td>{escape(r["method"])}</td>'
                         f'<td>{lowest:.3f} s</td><td>{matched:.3f} s</td><td>{r["hits"]}/{r["opportunities"]}</td>'
                         f'<td>{r["confirmed"]}/{r["opportunities"]}</td>'
                         f'<td>{seconds}</td><td>{"Supported" if supported else "Unresolved"}</td></tr>')
    return f"""<div class="standings"><h3>How quickly does each method evolve a qualifying strategy?</h3>
    <p>Raw inputs · 30 CPU seconds · 40 paired starts × 6 conditions. A confirmed discovery costs
    the CPU time to find and validate it. A failure costs 30 seconds. Lower mean cost is better.
    Random shows the cost for independent draws from the same representation.</p>
    <div class="sheet" tabindex="0"><table><thead><tr><th>GP method</th><th>Mean cost</th>
    <th>Pass A+B</th><th>Median if passed</th><th>Confirmed</th><th>Median if confirmed</th><th>Random</th>
    </tr></thead><tbody>{''.join(overview)}</tbody></table></div>
    <p class="note">A+B counts new descendants that improved on their parents and passed the 2023 to 2025
    requirements. Confirmed counts those same first choices that passed both cost scenarios again in 2026.
    Medians include successful searches only. Each method uses the same market history.</p></div>
    <div class="standings"><h3>Lowest discovery cost by opening condition</h3>
    <p>These are numerical leaders. Small differences in the ranking can arise by chance.
    The historical period for confirmation had already been examined in an earlier study.</p>
    <div class="sheet" tabindex="0"><table><thead><tr><th>Market open</th><th>GP leader</th>
    <th>Mean cost</th><th>Random</th><th>Pass A+B</th><th>Confirmed</th><th>Median if confirmed</th><th>Lead</th>
    </tr></thead><tbody>{''.join(lines)}</tbody></table></div>
    <p class="note">A supported lead requires a lower cost than all 12 rival generators and the paired random control
    in the simultaneous 97.5% intervals. The median time uses confirmed discoveries only.
    <a href="time/report.html#discovery-raw">Compare all 13 methods ↗</a></p></div>"""


def panel(budget, archive):
    prefix = "GP_"+budget.upper()+"_"
    contents = "".join(os.environ.get(prefix+str(i), "").strip() for i in range(3))
    if not contents:
        return '<span class="pill">Awaiting results</span>', ""
    payload = json.loads(lzma.decompress(base64.b64decode(contents, validate=True)))
    if payload.pop("protocol", None) != "strict-evolution":
        return '<span class="pill">Awaiting strict results</span>', ""
    if budget == "count":
        archive.update(payload.pop("final"))
    if set(payload) != set(FILES):
        raise ValueError("Unexpected report contents")
    groups = list(csv.DictReader(StringIO(payload["summary.csv"])))
    expected = {(track, method, mode) for track in ("raw","assisted")
                for method, _ in METHODS for mode in ("gp","random")}
    if len(groups) != 52 or expected != {(r["track"],r["method"],r["mode"]) for r in groups} or any(
            r["budget"] != budget or int(r["runs"]) != 40 for r in groups):
        raise ValueError("Incomplete search results")
    if len(list(csv.DictReader(StringIO(payload["intervals.csv"])))) != 546:
        raise ValueError("Incomplete inference")
    if len(list(csv.DictReader(StringIO(payload["discovery-summary.csv"])))) != 364:
        raise ValueError("Incomplete discovery comparison")
    folder = OUT / budget
    folder.mkdir(exist_ok=True)
    for name in FILES:
        (folder/name).write_text(payload[name], encoding="utf-8")
    status = '<span class="pill ready">2,080 complete</span>'
    link = f'<a class="button" href="{budget}/report.html#discovery">See results ↗</a>'
    return status, link


def build():
    OUT.mkdir(exist_ok=True)
    shutil.copyfile(PROJECT/"figures/cover.svg", OUT/"cover.svg")
    page = (HERE / "index.html").read_text(encoding="utf-8")
    items = []
    for n,(name, description) in enumerate(METHODS, 1):
        anchor = name.lower().replace(" ", "-")
        items.append(f'<a href="https://github.com/Investments-RO/gp/blob/main/METHODS.md#{n:02d}-{anchor}">'
                     f'<i>{n:02d}</i><b>{escape(name)}</b><span>{escape(description)}</span><i>↗</i></a>')
    page = page.replace("[[methods]]", "".join(items))
    archive = {}
    for budget in ("count", "time"):
        status, link = panel(budget, archive)
        page = page.replace("[["+budget+"_status]]",status).replace("[["+budget+"_link]]",link)
    page = page.replace("[[archive]]", json.dumps(archive or None, separators=(",",":")).replace("<","\\u003c"))
    (OUT / "index.html").write_text(page.replace("[[leaders]]", leaders()), encoding="utf-8")


if __name__ == "__main__":
    if len(sys.argv)==2:
        print(package(Path(sys.argv[1])))
    else:
        build()
