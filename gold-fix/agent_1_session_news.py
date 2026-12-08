"""
Agent 1: Session Killzone + Macro News Sentinel (gold ke liye)

* Weekend / rollover / killzone check (computer ka asli UTC time)
* calendar.json se high-impact news (NFP, CPI, FOMC, PPI, Fed speeches...) blackout
* Fail closed: calendar missing/purani ho to news blocked
"""
import csv
import json
import os
import time
from datetime import datetime, timezone, timedelta

import gold_config as cfg
import time_utils as tu

HERE = os.path.dirname(os.path.abspath(__file__))


def _hm(s):
    h, m = s.split(":")
    return int(h) * 60 + int(m)


def get_day_of_week_profile(now):
    """
    ICT Weekly Profile & Expansion Templates (uses America/New_York weekday/clock cleanly):
    Mon: Range creation & initial accumulation
    Tue: Judas of the week / weekly high or low formation
    Wed: Mid-week main institutional expansion
    Thu: Trend continuation & major data release
    Fri: Target completion (Morning) / Weekend profit-taking
    """
    u = tu.ensure_utc(now)
    ny = tu.to_ny(u)
    wd = ny.weekday()
    mins = u.hour * 60 + u.minute
    if wd == 0:
        return {"profile": "MONDAY_ACCUMULATION", "desc": "Monday: Initial Weekly Range & Accumulation"}
    elif wd == 1:
        return {"profile": "TUESDAY_JUDAS", "desc": "Tuesday: Weekly High/Low Formation (Judas of the Week)"}
    elif wd == 2:
        return {"profile": "WEDNESDAY_EXPANSION", "desc": "Wednesday: Mid-Week Main Institutional Expansion"}
    elif wd == 3:
        return {"profile": "THURSDAY_CONTINUATION", "desc": "Thursday: Macro Trend Continuation & US Data"}
    elif wd == 4:
        fri_cutoff = _hm(getattr(cfg, "FRIDAY_CUTOFF_UTC", "15:00"))
        if mins >= fri_cutoff:
            return {"profile": "FRIDAY_PROFIT_TAKING", "desc": "Friday Afternoon: Weekend Profit-Taking / Position Unwinding"}
        return {"profile": "FRIDAY_EXPANSION", "desc": "Friday Morning: Weekly Target Completion"}
    return {"profile": "WEEKEND", "desc": "Weekend Market Closed"}


def check_session(now=None):
    now = tu.ensure_utc(now)
    mins = now.hour * 60 + now.minute
    ny_dt = tu.to_ny(now)
    ny_m = ny_dt.hour * 60 + ny_dt.minute
    ny_wd = ny_dt.weekday()
    dual = tu.format_dual_time(now)
    preset = getattr(cfg, "KILLZONE_PRESET", "legacy_desk")
    ict = tu.get_ict_killzones(now, preset=preset)

    # Gold: Fri 17:00 NY close, Sun 18:00 NY broker open (17:00-18:15 NY daily rollover)
    if ny_wd == 5 or (ny_wd == 4 and ny_m >= _hm("17:00")) or (ny_wd == 6 and ny_m < _hm("18:00")):
        return {"blocked": True, "in_killzone": False, "name": "WEEKEND",
                "reason": "Gold market weekend par band hai",
                "ny_time": dual["ny"], "pkt_time": dual["pkt"], "ict_windows": ict}

    # DST-aware daily broker rollover strictly in America/New_York (17:00-18:15 NY):
    # Summer (EDT): 21:00-22:15 UTC (02:00-03:15 PKT) | Winter (EST): 22:00-23:15 UTC (03:00-04:15 PKT)
    ro_start_ny = getattr(cfg, "ROLLOVER_START_NY", "17:00")
    ro_end_ny = getattr(cfg, "ROLLOVER_END_NY", "18:15")
    is_rollover = _hm(ro_start_ny) <= ny_m < _hm(ro_end_ny)
    if (not is_rollover
            and (cfg.ROLLOVER_BLOCK_START_UTC != "21:00" or cfg.ROLLOVER_BLOCK_END_UTC != "22:15")
            and (_hm(cfg.ROLLOVER_BLOCK_START_UTC) <= mins < _hm(cfg.ROLLOVER_BLOCK_END_UTC))):
        is_rollover = True

    if is_rollover:
        return {"blocked": True, "in_killzone": False, "name": "ROLLOVER BREAK",
                "reason": (f"Daily Broker Rollover ({ro_start_ny}-{ro_end_ny} NY | abhi {dual['ny']} / {dual['pkt']}): "
                           "broker spread normal hone tak desk wait karta hai"),
                "ny_time": dual["ny"], "pkt_time": dual["pkt"], "ict_windows": ict}

    zone = ict.get("killzone")
    if not zone and preset == "legacy_desk":
        if _hm(cfg.LONDON_START_UTC) <= mins < _hm(cfg.LONDON_END_UTC):
            zone = "LONDON"
        elif _hm(cfg.NY_START_UTC) <= mins < _hm(cfg.NY_END_UTC):
            zone = "NEW YORK"

    is_asian = bool(ict.get("is_asian"))
    is_pre_london = _hm(getattr(cfg, "LONDON_PRE_MARKET_UTC", "06:30")) <= mins < _hm(cfg.LONDON_START_UTC)
    day_prof = get_day_of_week_profile(now)
    sb = ict.get("silver_bullet")
    sb_note = f" | {sb['label']}" if sb else ""

    if zone:
        return {"blocked": False, "in_killzone": True, "name": zone,
                "reason": f"{zone} killzone active{sb_note} ({day_prof['desc']})",
                "is_asian": False, "is_pre_london": False,
                "day_profile": day_prof["profile"], "day_desc": day_prof["desc"],
                "ny_time": dual["ny"], "pkt_time": dual["pkt"], "ict_windows": ict}
    if is_asian:
        return {"blocked": False, "in_killzone": False, "name": "ASIAN",
                "reason": f"Asian session active (Session-Aware Scalp / Sniper Mode | {day_prof['desc']})",
                "is_asian": True, "is_pre_london": False,
                "day_profile": day_prof["profile"], "day_desc": day_prof["desc"],
                "ny_time": dual["ny"], "pkt_time": dual["pkt"], "ict_windows": ict}
    if cfg.REQUIRE_KILLZONE:
        return {"blocked": True, "in_killzone": False, "name": "OFF-SESSION",
                "reason": f"Killzone ke bahar ({dual['ny']} / {dual['pkt']}). London {cfg.LONDON_START_UTC}-{cfg.LONDON_END_UTC}, "
                          f"NY {cfg.NY_START_UTC}-{cfg.NY_END_UTC}",
                "is_asian": False, "is_pre_london": is_pre_london,
                "day_profile": day_prof["profile"], "day_desc": day_prof["desc"],
                "ny_time": dual["ny"], "pkt_time": dual["pkt"], "ict_windows": ict}
    return {"blocked": False, "in_killzone": False, "name": "OFF-SESSION",
            "reason": f"Killzone ke bahar (allowed{sb_note} | {day_prof['desc']})",
            "is_asian": False, "is_pre_london": is_pre_london,
            "day_profile": day_prof["profile"], "day_desc": day_prof["desc"],
            "ny_time": dual["ny"], "pkt_time": dual["pkt"], "ict_windows": ict}


_LIVE_NEWS_CACHE = None
_LIVE_NEWS_CACHE_TIME = 0
_CACHE_TTL_SEC = 3600 * 2  # 2 hours cache


def fetch_live_news_events():
    """Live ForexFactory JSON feed se is hafte ki high-impact USD news fetch karta hai (cached)."""
    global _LIVE_NEWS_CACHE, _LIVE_NEWS_CACHE_TIME
    now_ts = time.time()
    if _LIVE_NEWS_CACHE is not None and (now_ts - _LIVE_NEWS_CACHE_TIME) < _CACHE_TTL_SEC:
        return _LIVE_NEWS_CACHE
    try:
        import requests
        url = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
        res = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=4).json()
        high_usd = []
        for ev in res:
            if ev.get("country") == "USD" and str(ev.get("impact", "")).lower() == "high":
                # ForexFactory date format: 2026-10-15T08:30:00-04:00
                d_str = ev.get("date", "")
                try:
                    dt = datetime.fromisoformat(d_str).astimezone(timezone.utc)
                    high_usd.append({
                        "time_utc": dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "title": ev.get("title", "High Impact Event"),
                        "impact": "high"
                    })
                except Exception:
                    pass
        if high_usd:
            _LIVE_NEWS_CACHE = high_usd
            _LIVE_NEWS_CACHE_TIME = now_ts
        return _LIVE_NEWS_CACHE
    except Exception:
        return _LIVE_NEWS_CACHE


def _load_events_csv(csv_path):
    """Load optional manual high-impact schedule from events.csv (UTC ISO timestamps)."""
    out = []
    if not csv_path or not os.path.exists(csv_path):
        return out
    try:
        with open(csv_path, "r", encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                imp = str(r.get("impact", "high")).strip().lower()
                if imp != "high":
                    continue
                cur = str(r.get("currency", "USD")).strip().upper()
                if cur and cur != "USD":
                    continue
                ts_raw = (r.get("time_utc") or "").strip()
                if not ts_raw:
                    continue
                out.append({"time_utc": ts_raw, "title": r.get("title", "CSV Event"), "impact": "high"})
    except Exception:
        pass
    return out


def check_news(now=None, path=None):
    """
    calendar.json format:
    {"last_verified": "2026-10-15",
     "events": [{"time_utc": "2026-11-06T13:30:00Z", "title": "US NFP", "impact": "high"}]}
    Also merges editable events.csv (if present) and applies asymmetric blackout
    (default 30 min before / 60 min after event).
    """
    now = tu.ensure_utc(now)
    is_replay_past = abs((datetime.now(timezone.utc) - now).total_seconds()) > 172800

    is_default_path = path is None and cfg.CALENDAR_FILE == "calendar.json"
    path = path or os.path.join(HERE, cfg.CALENDAR_FILE)
    fail = cfg.NEWS_FAIL_CLOSED

    # Only auto-fetch live ForexFactory on real-time default scans (never leak wall-clock cache into historical replay)
    if is_default_path and not is_replay_past:
        needs_fetch = not os.path.exists(path)
        if not needs_fetch:
            try:
                if (time.time() - os.path.getmtime(path)) > 86400:
                    needs_fetch = True
            except Exception:
                pass
        if needs_fetch:
            live_events = fetch_live_news_events()
            if live_events:
                try:
                    with open(path, "w", encoding="utf-8") as f:
                        json.dump({
                            "_note": "Auto-updated from live ForexFactory feed",
                            "last_verified": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                            "events": live_events
                        }, f, indent=2)
                except Exception:
                    pass

    try:
        with open(path, "r", encoding="utf-8") as f:
            cal = json.load(f)
        if not isinstance(cal, dict) or not isinstance(cal.get("events"), list):
            return {"blocked": fail, "reason": "calendar.json format ghalat (dict/events list missing) - fail closed"}
    except Exception as e:
        if getattr(cfg, "NEWS_FALLBACK_RELEASE_WINDOW", False) and tu._in_ny_window(tu.to_ny(now), "08:25", "09:05"):
            return {"blocked": True, "reason": "Calendar missing - US 08:30 NY release window fail-safe block"}
        return {"blocked": fail, "reason": f"calendar.json padh nahi saka ({e}) - fail closed"}
    try:
        lv_str = cal.get("last_verified", "")
        lv = datetime.strptime(lv_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except Exception:
        return {"blocked": fail, "reason": "calendar.json mein last_verified nahi/ghalat - fail closed. "
                                           "Events update karke last_verified date likhein."}
    age = (now - lv).days
    if age > cfg.NEWS_CALENDAR_MAX_AGE_DAYS:
        return {"blocked": fail, "reason": f"calendar.json {age} din purani hai (max {cfg.NEWS_CALENDAR_MAX_AGE_DAYS} din) - fail closed"}

    # Asymmetric window: default 30m before, 60m after (or honor cfg.NEWS_BLACKOUT_MIN override if changed)
    base_blackout = int(getattr(cfg, "NEWS_BLACKOUT_MIN", 30))
    before_min = int(getattr(cfg, "NEWS_BEFORE_MIN", base_blackout)) if base_blackout == 30 else base_blackout
    after_min = int(getattr(cfg, "NEWS_AFTER_MIN", 60)) if base_blackout == 30 else base_blackout
    win_before = timedelta(minutes=before_min)
    win_after = timedelta(minutes=after_min)

    events = list(cal.get("events", []))
    if is_default_path:
        csv_file = os.path.join(HERE, getattr(cfg, "NEWS_EVENTS_CSV", "events.csv"))
        events.extend(_load_events_csv(csv_file))

    for ev in events:
        if str(ev.get("impact", "high")).lower() != "high":
            continue
        try:
            t_raw = str(ev["time_utc"]).strip()
            if t_raw.endswith("Z"):
                t = datetime.strptime(t_raw, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            else:
                t = datetime.fromisoformat(t_raw).astimezone(timezone.utc)
        except Exception:
            return {"blocked": fail, "reason": f"Event ka time ghalat format: {ev} - fail closed"}
        if t - win_before <= now <= t + win_after:
            dual = tu.format_dual_time(t)
            return {"blocked": True,
                    "reason": f"NEWS BLACKOUT: {ev.get('title', 'event')} @ {dual['pkt']} ({dual['ny']}) "
                              f"(-{before_min}m / +{after_min}m)"}
    return {"blocked": False, "reason": f"Agla koi high-impact event blackout window mein nahi (calendar {age} din purani)"}


def run_agent_1(now=None, ignore_time=False, calendar_path=None):
    if ignore_time:
        return {"passed": True, "session": {"blocked": False, "name": "DEMO", "in_killzone": True, "reason": "demo"},
                "macro_news": {"blocked": False, "reason": "demo (news ignore)"}}
    s = check_session(now)
    n = check_news(now, calendar_path)
    return {"passed": not s["blocked"] and not n["blocked"], "session": s, "macro_news": n}
