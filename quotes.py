"""Download both sides of USATECH.IDX/USD one minute candles, UTC."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from hashlib import md5
import lzma
from pathlib import Path
import struct
import sys
import time
from urllib.request import urlopen
from urllib.error import HTTPError
from threading import Lock
from zoneinfo import ZoneInfo

CLOSED = frozenset("""
2023-01-02 2023-01-16 2023-02-20 2023-04-07 2023-05-29 2023-06-19 2023-07-04 2023-09-04 2023-11-23 2023-12-25
2024-01-01 2024-01-15 2024-02-19 2024-03-29 2024-05-27 2024-06-19 2024-07-04 2024-09-02 2024-11-28 2024-12-25
2025-01-01 2025-01-09 2025-01-20 2025-02-17 2025-04-18 2025-05-26 2025-06-19 2025-07-04 2025-09-01 2025-11-27 2025-12-25
2026-01-01 2026-01-19 2026-02-16 2026-04-03 2026-05-25 2026-06-19 2026-07-03 2026-09-07 2026-11-26
""".split())
SHORT = frozenset("""
2023-07-03 2023-11-24 2024-07-03 2024-11-29 2024-12-24
2025-07-03 2025-11-28 2025-12-24 2026-11-27
""".split())
NY = ZoneInfo("America/New_York")
START, END = date(2023, 1, 3), date(2026, 12, 14)
ROW = struct.Struct(">5If")
ROOT = "https://www.dukascopy.com/datafeed/USATECHIDXUSD"
lock = Lock()
next_fetch = 0.


def request(url):
    global next_fetch
    with lock:
        time.sleep(max(0., next_fetch - time.monotonic()))
        next_fetch = time.monotonic() + 1.25
    try:
        with urlopen(url, timeout=30) as stream:
            return stream.read()
    except HTTPError as exc:
        if exc.code == 429:
            seconds = exc.headers.get("Retry-After", "")
            pause = max(120, int(seconds) if seconds.isdecimal() else 0)
            with lock:
                next_fetch = max(next_fetch, time.monotonic()+pause)
            print(f"Rate limit, waiting {pause}s", flush=True)
        raise


def sessions():
    for i in range((END - START).days + 1):
        day = START + timedelta(days=i)
        if day.weekday() < 5 and day.isoformat() not in CLOSED:
            yield day


def rows(content):
    data = lzma.decompress(content)
    if len(data) != 1440 * ROW.size:
        raise ValueError(f"Unexpected UTC minutes: {len(data) / ROW.size}")
    result = list(ROW.iter_unpack(data))
    if any(t != i * 60 for i, (t, *_) in enumerate(result)):
        raise ValueError("Unordered timestamps")
    return result


def filename(folder, day, side):
    return folder / f"{day}-{side}.bi5"


def fetch(args):
    folder, day, side = args
    target = filename(folder, day, side)
    url = f"{ROOT}/{day.year}/{day.month-1:02}/{day.day:02}/{side}_candles_min_1.bi5"
    for attempt in range(5):
        try:
            if target.exists():
                content = target.read_bytes()
            else:
                content = request(url)
            rows(content)
            if not target.exists():
                tmp = target.with_suffix(".part")
                tmp.write_bytes(content)
                tmp.replace(target)
            return f"{md5(content).hexdigest()}  {target.name}"
        except (OSError, EOFError, ValueError, lzma.LZMAError) as error:
            if attempt == 4 or target.exists():
                print(url, error, flush=True)
                return None
            time.sleep(2**attempt)


def main(folder):
    folder.mkdir(parents=True, exist_ok=True)
    jobs = [(folder, day, side) for day in sessions() for side in ("BID", "ASK")]
    with ThreadPoolExecutor(3) as pool:
        items = list(pool.map(fetch, jobs))
    if None in items:
        sys.exit(f"Missing {items.count(None)} sides. No study started.")
    tmp = folder / "MD5SUMS.pending"
    tmp.write_text("\n".join(items)+"\n")
    tmp.replace(folder / "MD5SUMS")
    print(f"{len(items)} sides acquired through {END}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
