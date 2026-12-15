"""Pepperstone NAS100 M1 bid bars with spread in index points."""
import csv
from datetime import date, timedelta
from zoneinfo import ZoneInfo
import math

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
START, END = date(2023, 1, 3), date(2026, 12, 11)
def sessions():
    for i in range((END - START).days + 1):
        day = START + timedelta(days=i)
        if day.weekday() < 5 and day.isoformat() not in CLOSED:
            yield day


def read_market(path):
    data = {}
    last = -1
    spread = 0.
    with path.open(newline="") as stream:
        reader = csv.reader(stream)
        if next(reader) != "timestamp,open,high,low,close,ticks,spread".split(","):
            raise ValueError("Unexpected NAS100 fields")
        for record in reader:
            t = int(record[0])
            o, h, l, c, volume, observed = map(float,record[1:])
            if (t <= last or t%60 or not 0 < l <= min(o,c) <= max(o,c) <= h
                    or volume < 0 or observed < 0 or not all(map(math.isfinite,(o,h,l,c,volume,observed)))):
                raise ValueError(f"Invalid M1 record at {t}")
            last = t
            prior = spread
            if observed > 0:
                spread = observed
            if prior > 0:
                data[t] = (t,o,c,l,h,volume,prior,spread)
    return data
