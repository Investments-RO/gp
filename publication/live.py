"""Read-only event stream for completed genetic searches."""
import argparse
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
from pathlib import Path
import signal
from statistics import median
from threading import Condition, Thread
import time


METHODS = ("Tree GP", "STGP", "LGP", "MEP", "GEP", "CGP", "PDGP", "GE",
           "TAG3P", "PushGP", "GSGP", "Meta-GP", "SMCGP")
TRACKS = ("raw", "assisted")
MODES = ("gp", "random")
BUDGETS = ("time", "count")
SEEDS = 40
JOBS = {
    f"{method}-{track}-{mode}-{seed}.frozen": (TRACKS[track], METHODS[method], MODES[mode], seed)
    for method in range(len(METHODS)) for track in range(len(TRACKS))
    for mode in range(len(MODES)) for seed in range(SEEDS)
}
TOTAL = len(JOBS) * len(BUDGETS)


def progress(path):
    with path.open("rb") as file:
        final = file.readlines()[-1].split(b",")
    seconds, evaluations = float(final[1]), int(final[2])
    if not math.isfinite(seconds) or seconds <= 0 or evaluations < 0:
        raise ValueError("Invalid completed search counters")
    hits = int(final[7])
    if not 0 <= hits <= 6:
        raise ValueError("Invalid qualification count")
    return seconds, evaluations, hits


class Feed:
    def __init__(self, root):
        self.root = root
        self.seen = set()
        self.samples = {}
        self.rows = {}
        for budget in BUDGETS:
            for track in TRACKS:
                for method in METHODS:
                    for mode in MODES:
                        key = budget, track, method, mode
                        self.samples[key] = []
                        self.rows[key] = dict(budget=budget, track=track, method=method, mode=mode,
                                              runs=0, total=SEEDS, median_rate=0., median_seconds=0.,
                                              median_evals=0., hits=0)
        self.recent = deque(maxlen=30)
        self.events = deque(maxlen=512)
        self.condition = Condition()
        self.sequence = 0
        self.state = None

    def status(self):
        done = [(self.root / b / "complete.json").is_file() for b in BUDGETS]
        if all(done):
            return "count", "complete", True
        budget = "count" if done[0] else "time"
        status = self.root / "status.json"
        if status.is_file():
            state = json.loads(status.read_text(encoding="utf-8"))
            if state["budget"] == budget and state["phase"] in ("search", "replay", "inference"):
                return budget, state["phase"], False
        return budget, "search", False

    def newly_completed(self):
        pending = []
        for budget in BUDGETS:
            folder = self.root / budget / "jobs"
            if not folder.is_dir():
                continue
            with os.scandir(folder) as entries:
                for entry in entries:
                    if entry.name not in JOBS or (budget, entry.name) in self.seen:
                        continue
                    if entry.is_file(follow_symlinks=False):
                        stamp = entry.stat(follow_symlinks=False).st_mtime_ns
                        pending.append((stamp, budget, entry.name))
        for stamp, budget, name in sorted(pending):
            path = (self.root / budget / "jobs" / name).with_suffix(".progress")
            try:
                seconds, evaluations, hits = progress(path)
            except (OSError, ValueError, IndexError):
                continue
            track, method, mode, seed = JOBS[name]
            key = budget, track, method, mode
            rate = evaluations / seconds
            sample = self.samples[key]
            sample.append((rate, seconds, evaluations))
            self.rows[key]["hits"] += hits
            self.rows[key].update(runs=len(sample), median_rate=median(x[0] for x in sample),
                                  median_seconds=median(x[1] for x in sample),
                                  median_evals=float(median(x[2] for x in sample)))
            self.recent.appendleft(dict(at=stamp // 1_000_000_000, budget=budget, track=track,
                                        method=method, mode=mode, seed=seed, seconds=seconds,
                                        evals=evaluations, rate=rate, hits=hits))
            self.seen.add((budget, name))
            yield budget

    def snapshot(self, budget, phase, finished):
        updated = int((self.root / budget / "complete.json").stat().st_mtime) if finished else int(time.time())
        return dict(updated=updated, total=TOTAL, completed=len(self.seen),
                    phase=phase, budget=budget, finished=finished,
                    rows=list(self.rows.values()), recent=list(self.recent))

    def publish(self, budget, phase, finished):
        snapshot = self.snapshot(budget, phase, finished)
        data = json.dumps(snapshot, separators=(",", ":"), allow_nan=False).encode("utf-8")
        with self.condition:
            self.state = budget, phase, finished
            self.sequence += 1
            self.events.append((b"event: snapshot\ndata: " + data + b"\n\n", finished))
            self.condition.notify_all()

    def refresh(self):
        state = self.status()
        initial = self.state is None
        for budget in self.newly_completed():
            if not initial:
                self.publish(budget, "search", False)
        if state != self.state:
            self.publish(*state)
        return state[2]

    def poll(self):
        while True:
            time.sleep(1)
            try:
                if self.refresh():
                    return
            except (OSError, ValueError, KeyError) as error:
                print(f"Snapshot polling failed: {error}", flush=True)

    def published(self, *_):
        with self.condition:
            if self.events[-1][0].startswith(b"event: reports"):
                return
            self.sequence += 1
            self.events.append((b"event: reports\ndata: ready\n\n", self.state[2]))
            self.condition.notify_all()

    def stream(self):
        with self.condition:
            cursor = self.sequence - 1
            if self.events[-1][0].startswith(b"event: reports"):
                cursor -= 1
        while True:
            with self.condition:
                ready = self.condition.wait_for(lambda: self.sequence > cursor, timeout=10)
                if ready:
                    cursor = max(cursor, self.sequence - len(self.events))
                    data, finished = self.events[cursor - self.sequence]
                    cursor += 1
            if not ready:
                yield b": keepalive\n\n"
                continue
            yield data
            if finished and data.startswith(b"event: reports"):
                return


class Events(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        if self.path.partition("?")[0] != "/gp-study/events":
            self.send_error(404)
            return
        self.close_connection = True
        self.connection.settimeout(20)
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-transform")
            self.send_header("Access-Control-Allow-Origin", "https://investments-ro.github.io")
            self.send_header("X-Accel-Buffering", "no")
            self.send_header("Connection", "close")
            self.end_headers()
            for packet in self.server.feed.stream():
                self.wfile.write(packet)
                self.wfile.flush()
        except (ConnectionError, TimeoutError):
            return


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workdir", type=Path)
    parser.add_argument("--port", type=int, default=18763)
    args = parser.parse_args()
    feed = Feed(args.workdir.resolve())
    with ThreadingHTTPServer(("127.0.0.1", args.port), Events) as server:
        server.feed = feed
        if not feed.refresh():
            Thread(target=feed.poll, daemon=True).start()
        signal.signal(signal.SIGUSR1, feed.published)
        server.serve_forever()


if __name__ == "__main__":
    main()
