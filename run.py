"""Launch paired discovery runs and score one complete budget at a time."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import argparse
import csv
import fcntl
import gzip
from hashlib import md5
import json
from pathlib import Path
import platform
import subprocess
import sys
import time

import features
import quotes

ROOT = Path(__file__).resolve().parent
ENGINE = ROOT / "gp-study"
METHODS = ("Tree GP", "STGP", "LGP", "MEP", "GEP", "CGP", "PDGP", "GE",
           "TAG3P", "PushGP", "GSGP", "Meta-GP", "SMCGP")
SOURCES = ("gp.h", "market.h", "study.c", "trees.c", "graphs.c", "market.c",
           "quotes.py", "features.py", "run.py", "report.py", "discovery.py")
MARKET = "Dukascopy USATECH.IDX/USD · 15-minute decisions"


def digest(path):
    h = md5()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def write(path, text):
    tmp = path.with_suffix(".pending")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


@contextmanager
def lock(root):
    root.mkdir(exist_ok=True, parents=True)
    with (root / "runner.lock").open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def prepare(root):
    folder = root / "quotes"
    if not (folder / "MD5SUMS").is_file():
        quotes.main(folder)
    names = {quotes.filename(folder, day, side).name
             for day in quotes.sessions() for side in ("BID", "ASK")}
    for line in (folder / "MD5SUMS").read_text().splitlines():
        ident, name = line.split()
        names.remove(name)
        if digest(folder / name) != ident:
            sys.exit("Quote changed: "+name)
    if names:
        sys.exit("Incomplete market release")
    features.main(root)
    setup = {
        "sources": {name: digest(ROOT / name) for name in SOURCES},
        "binary": digest(ENGINE), "data": digest(folder / "MD5SUMS"),
        "splits": {s: digest(root / (s+".bin")) for s in "ABC"},
        "regimes": {s: digest(root / (s+".reg")) for s in "ABC"},
        "arch": platform.machine(), "python": platform.python_version(),
        "cpu": next(line.split(":", 1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
                    if line.startswith("model name")),
        "compiler": subprocess.check_output(["gcc", "--version"], text=True).splitlines()[0],
        "seeds": 100, "runs_per_budget": 5200, "evaluations": 2400, "cpu_seconds": 30,
    }
    manifest = root / "manifest.json"
    if manifest.exists() and json.loads(manifest.read_text()) != setup:
        sys.exit("Refusing to mix different protocols, binaries or market inputs")
    write(manifest, json.dumps(setup, indent=2)+"\n")


def grid():
    for seed in range(100):
        for i in range(52):
            slot = (i*17 + seed*23) % 52
            yield slot % 13, slot//26, slot//13 % 2, seed


def code(key):
    return "-".join(map(str, key))


def combine(target, jobs, suffix):
    with gzip.open(target / (suffix+".csv.gz"), "wt", encoding="utf-8", newline="") as output:
        out = csv.writer(output)
        header = False
        for key in jobs:
            method, track, mode, seed = key
            with (target / "jobs" / (code(key)+"."+suffix)).open() as f:
                rows = csv.reader(f)
                fields = next(rows)
                if not header:
                    out.writerow(["track","method","mode","seed",*fields])
                    header = True
                for row in rows:
                    out.writerow([("raw","assisted")[track],METHODS[method],("gp","random")[mode],seed,*row])


def release(root, budget, workers):
    target = root / budget
    directory = target / "jobs"
    directory.mkdir(exist_ok=True, parents=True)
    complete = target / "complete.json"
    if complete.exists():
        return
    jobs = list(grid())
    if len(set(jobs)) != 5200:
        raise ValueError("Unbalanced experiment")
    def path(key):
        return directory / (code(key)+".frozen")

    def search(key):
        if not path(key).exists():
            args = [ENGINE, "search", *map(str,key), str(int(budget=="time")), directory / code(key)]
            subprocess.run(args, cwd=root, check=True)

    def update(n, phase):
        write(root / "status.json", json.dumps(dict(budget=budget, phase=phase, completed=n,
                                                    total=len(jobs), updated=int(time.time())))+"\n")
        print(budget, phase, n, "/", len(jobs), flush=True)

    remaining = [key for key in jobs if not path(key).is_file()]
    finished = len(jobs) - len(remaining)
    update(finished, "search")
    with ThreadPoolExecutor(workers) as pool:
        for _ in pool.map(search, remaining):
            finished += 1
            if finished % 52 == 0 or budget=="time":
                update(finished, "search")
    seals = [f"{digest(path(k))}  jobs/{path(k).name}\n" for k in jobs]
    write(target / "selections.md5", "".join(seals))
    update(finished, "replay")
    subprocess.run([ENGINE, "score", budget], cwd=root, check=True, text=True,
                   input="".join(f"jobs/{path(k).name}\n" for k in jobs))
    for suffix in ("progress", "selection"):
        combine(target, jobs, suffix)
    update(finished, "inference")
    subprocess.run([sys.executable, "-B", ROOT/"discovery.py", target, "--budget", budget],
                   cwd=root, check=True)
    subprocess.run([sys.executable, "-B", ROOT/"report.py", target, "--market", MARKET, "--budget", budget],
                   cwd=root, check=True)
    artifacts = ("discovery.csv","discovery-summary.csv","discovery-intervals.csv",
                 "results.csv", "daily.csv", "programs.csv", "report.html", "intervals.csv",
                 "summary.csv", "progress.csv.gz", "selection.csv.gz", "selections.md5")
    write(complete, json.dumps({name: digest(target/name) for name in artifacts}, indent=2)+"\n")
    update(finished, "complete")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workdir", type=Path)
    parser.add_argument("--workers", type=int, required=True)
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("Provide a positive number of CPU workers.")
    root = args.workdir.resolve()
    with lock(root):
        prepare(root)
        for budget in ("count", "time"):
            release(root, budget, args.workers)


if __name__ == "__main__":
    main()
