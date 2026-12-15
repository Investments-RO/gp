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
               "median_evals_confirmed","saved_vs_random","random_lower","random_upper")
    writer = csv.DictWriter(compact, fieldnames=columns)
    writer.writeheader()
    for row in csv.DictReader(StringIO(data["discovery-summary.csv"])):
        writer.writerow({key: row[key] if key in columns[:8] or not row[key] else format(float(row[key]),".7g")
                         for key in columns})
    data["discovery-summary.csv"] = compact.getvalue()
    return base64.b64encode(lzma.compress(json.dumps(data, ensure_ascii=False).encode())).decode()


def panel(budget):
    prefix = "GP_"+budget.upper()+"_"
    contents = "".join(os.environ.get(prefix+str(i), "").strip() for i in range(3))
    if not contents:
        return '<span class="pill">Awaiting results</span>', ""
    payload = json.loads(lzma.decompress(base64.b64decode(contents, validate=True)))
    if set(payload) != set(FILES):
        raise ValueError("Unexpected report contents")
    groups = list(csv.DictReader(StringIO(payload["summary.csv"])))
    expected = {(track, method, mode) for track in ("raw","assisted")
                for method, _ in METHODS for mode in ("gp","random")}
    if len(groups) != 52 or expected != {(r["track"],r["method"],r["mode"]) for r in groups} or any(
            r["budget"] != budget or int(r["runs"]) != 100 for r in groups):
        raise ValueError("Incomplete search results")
    if len(list(csv.DictReader(StringIO(payload["intervals.csv"])))) != 546:
        raise ValueError("Incomplete inference")
    if len(list(csv.DictReader(StringIO(payload["discovery-summary.csv"])))) != 364:
        raise ValueError("Incomplete discovery comparison")
    folder = OUT / budget
    folder.mkdir(exist_ok=True)
    for name in FILES:
        (folder/name).write_text(payload[name], encoding="utf-8")
    status = '<span class="pill ready">5,200 complete</span>'
    link = f'<a class="button" href="{budget}/report.html">See results ↗</a>'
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
    for budget in ("count", "time"):
        status, link = panel(budget)
        page = page.replace("[["+budget+"_status]]",status).replace("[["+budget+"_link]]",link)
    (OUT / "index.html").write_text(page, encoding="utf-8")


if __name__ == "__main__":
    if len(sys.argv)==2:
        print(package(Path(sys.argv[1])))
    else:
        build()
