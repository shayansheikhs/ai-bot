"""Replay ke liye historical news calendar: FOMC (official dates, 18:00/19:00 UTC) + NFP (approx: pehla Friday 8:30 ET).
CPI shamil NAHI (exact dates yahan verify nahi kiye). Output: research/hist_calendar.json"""
import json, os
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
ET = ZoneInfo("America/New_York")
FOMC = ["2024-11-07","2024-12-18","2025-01-29","2025-03-19","2025-05-07","2025-06-18","2025-07-30","2025-09-17",
        "2025-10-29","2025-12-10","2026-01-28","2026-03-18","2026-04-29","2026-06-17","2026-07-29","2026-09-16","2026-10-28"]
ev = []
def utc(d, hh, mm): return datetime(d.year, d.month, d.day, hh, mm, tzinfo=ET).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
for s in FOMC:
    d = date.fromisoformat(s); ev.append({"time_utc": utc(d, 14, 0), "title": "FOMC", "impact": "high"})
for y in (2024, 2025, 2026):
    for m in range(1, 13):
        d = date(y, m, 1)
        while d.weekday() != 4: d += timedelta(days=1)
        ev.append({"time_utc": utc(d, 8, 30), "title": "NFP (approx first Friday)", "impact": "high"})
out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hist_calendar.json")
json.dump({"last_verified": "2099-01-01", "events": ev}, open(out, "w"), indent=1)
print(out, len(ev))
