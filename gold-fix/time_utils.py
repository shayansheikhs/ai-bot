"""
time_utils.py - Single source of truth for UTC, America/New_York (DST-aware), and Asia/Karachi times.
All internal timestamps are UTC; ICT windows & trading-day boundaries use ZoneInfo("America/New_York").
"""
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo

TZ_UTC = timezone.utc
TZ_NY = ZoneInfo("America/New_York")
TZ_LON = ZoneInfo("Europe/London")
TZ_PKT = ZoneInfo("Asia/Karachi")


def ensure_utc(dt=None):
    """Return a timezone-aware UTC datetime."""
    if dt is None:
        return datetime.now(TZ_UTC)
    if isinstance(dt, (int, float)):
        return datetime.fromtimestamp(float(dt), tz=TZ_UTC)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=TZ_UTC)
    return dt.astimezone(TZ_UTC)


def to_ny(dt=None):
    return ensure_utc(dt).astimezone(TZ_NY)


def to_lon(dt=None):
    return ensure_utc(dt).astimezone(TZ_LON)


def to_pkt(dt=None):
    return ensure_utc(dt).astimezone(TZ_PKT)


def format_dual_time(dt=None):
    """Return concise PKT + NY formatted clock strings."""
    u = ensure_utc(dt)
    pkt = u.astimezone(TZ_PKT)
    ny = u.astimezone(TZ_NY)
    return {
        "utc": u.strftime("%Y-%m-%d %H:%M:%S UTC"),
        "pkt": pkt.strftime("%Y-%m-%d %H:%M PKT"),
        "ny": ny.strftime("%Y-%m-%d %H:%M NY"),
    }


def hm_to_minutes(hhmm: str) -> int:
    h, m = map(int, str(hhmm).strip().split(":"))
    return h * 60 + m


def _in_ny_window(ny_dt: datetime, start_hhmm: str, end_hhmm: str) -> bool:
    cur = ny_dt.hour * 60 + ny_dt.minute
    s = hm_to_minutes(start_hhmm)
    e = hm_to_minutes(end_hhmm)
    if s <= e:
        return s <= cur < e
    return cur >= s or cur < e


def is_weekend_market_closed(dt=None, friday_close_ny="17:00", sunday_open_ny="17:00") -> bool:
    """Market close check in America/New_York (default Fri 17:00 NY to Sun 17:00 NY)."""
    ny = to_ny(dt)
    wd = ny.weekday()  # Mon=0 .. Sun=6
    mins = ny.hour * 60 + ny.minute
    if wd == 5:
        return True
    if wd == 4 and mins >= hm_to_minutes(friday_close_ny):
        return True
    if wd == 6 and mins < hm_to_minutes(sunday_open_ny):
        return True
    return False


def get_silver_bullet_window(dt=None):
    """
    ICT Silver Bullet 1-hour windows in America/New_York:
    - London Open: 03:00 - 04:00 NY
    - NY AM:       10:00 - 11:00 NY
    - NY PM:       14:00 - 15:00 NY
    Returns dict {name, label, start_ny, end_ny} or None.
    """
    ny = to_ny(dt)
    windows = [
        ("SB_LONDON", "London Silver Bullet (03:00-04:00 NY)", "03:00", "04:00"),
        ("SB_NY_AM", "NY AM Silver Bullet (10:00-11:00 NY)", "10:00", "11:00"),
        ("SB_NY_PM", "NY PM Silver Bullet (14:00-15:00 NY)", "14:00", "15:00"),
    ]
    for code, label, s, e in windows:
        if _in_ny_window(ny, s, e):
            return {"name": code, "label": label, "start_ny": s, "end_ny": e, "ny_time": ny.strftime("%H:%M")}
    return None


def get_ict_killzones(dt=None, preset="legacy_desk"):
    """
    DST-aware ICT sessions & killzones computed via ZoneInfo('America/New_York').
    Supports presets:
      - 'ict_ny': Asian 20:00-00:00 NY, London 02:00-05:00 NY, NY AM 07:00-10:00 NY, NY PM 13:30-16:00 NY
      - 'ny_am_0830_1100': Asian 20:00-00:00 NY, London 02:00-05:00 NY, NY AM 08:30-11:00 NY, NY PM 13:30-16:00 NY
      - 'legacy_desk': 08:00-11:30 Europe/London & 08:00-11:30 America/New_York
    """
    u = ensure_utc(dt)
    ny = u.astimezone(TZ_NY)
    lon = u.astimezone(TZ_LON)
    sb = get_silver_bullet_window(u)

    if preset == "ict_ny":
        active_kz = None
        if _in_ny_window(ny, "02:00", "05:00"):
            active_kz = "LONDON"
        elif _in_ny_window(ny, "07:00", "10:00"):
            active_kz = "NEW YORK AM"
        elif _in_ny_window(ny, "10:00", "12:00"):
            active_kz = "LONDON CLOSE"
        elif _in_ny_window(ny, "13:30", "16:00"):
            active_kz = "NEW YORK PM"
        is_asian = _in_ny_window(ny, "20:00", "00:00")
    elif preset == "ny_am_0830_1100":
        active_kz = None
        if _in_ny_window(ny, "02:00", "05:00"):
            active_kz = "LONDON"
        elif _in_ny_window(ny, "08:30", "11:00"):
            active_kz = "NEW YORK AM (08:30-11:00)"
        elif _in_ny_window(ny, "13:30", "16:00"):
            active_kz = "NEW YORK PM"
        is_asian = _in_ny_window(ny, "20:00", "00:00")
    else:
        active_kz = None
        if _in_ny_window(lon, "08:00", "11:30"):
            active_kz = "LONDON"
        elif _in_ny_window(ny, "08:00", "11:30"):
            active_kz = "NEW YORK"
        is_asian = _in_ny_window(u, "00:00", "06:00")

    return {
        "killzone": active_kz,
        "in_killzone": active_kz is not None,
        "is_asian": is_asian,
        "silver_bullet": sb,
        "in_silver_bullet": sb is not None,
        "in_london_ict": _in_ny_window(ny, "02:00", "05:00"),
        "in_ny_am_ict": _in_ny_window(ny, "07:00", "11:00"),
        "in_ny_am_0830_1100": _in_ny_window(ny, "08:30", "11:00"),
        "in_ny_lunch": _in_ny_window(ny, "12:00", "13:30"),
        "in_ny_pm_ict": _in_ny_window(ny, "13:30", "16:00"),
        "in_london_close": _in_ny_window(ny, "10:00", "12:00"),
        "in_judas_london": _in_ny_window(ny, "02:00", "04:30") or _in_ny_window(lon, "08:00", "10:30"),
        "in_judas_ny": _in_ny_window(ny, "07:00", "09:30"),
        "ny_hhmm": ny.strftime("%H:%M"),
        "lon_hhmm": lon.strftime("%H:%M"),
        "pkt_hhmm": u.astimezone(TZ_PKT).strftime("%H:%M"),
    }


def trading_day_key(ts_or_dt, boundary="18:00_ny"):
    """
    Map a timestamp to its trading day date object.
    - '18:00_ny': trading day rolls at 18:00 America/New_York (default ICT/OANDA convention).
      Bars from Sunday 18:00 NY belong to Monday's trading day!
    - '00:00_utc': calendar UTC date.
    """
    u = ensure_utc(ts_or_dt)
    if boundary == "00:00_utc":
        return u.date()
    ny = u.astimezone(TZ_NY)
    d = ny.date()
    if ny.hour >= 18:
        d = d + timedelta(days=1)
    # Sunday 18:00+ NY maps to Monday already via +1 day; keep weekday semantic clean
    return d


def trading_day_start_utc(dt=None, boundary="18:00_ny") -> datetime:
    """UTC timestamp where the current trading day started."""
    u = ensure_utc(dt)
    if boundary == "00:00_utc":
        return datetime(u.year, u.month, u.day, 0, 0, tzinfo=TZ_UTC)
    ny = u.astimezone(TZ_NY)
    base_date = ny.date() if ny.hour >= 18 else (ny.date() - timedelta(days=1))
    ny_start = datetime(base_date.year, base_date.month, base_date.day, 18, 0, tzinfo=TZ_NY)
    return ny_start.astimezone(TZ_UTC)


def ny_open_utc_ts(dt=None, hour=0, minute=0) -> int:
    """UTC epoch seconds for a given America/New_York clock open (e.g. 00:00 NY or 08:30 NY)."""
    ny = to_ny(dt)
    open_ny = datetime(ny.year, ny.month, ny.day, hour, minute, tzinfo=TZ_NY)
    return int(open_ny.astimezone(TZ_UTC).timestamp())


def week_key_ny(ts_or_dt):
    """ISO (year, week) using NY trading day so Sunday 18:00 NY opens the new week."""
    td = trading_day_key(ts_or_dt, boundary="18:00_ny")
    y, w, _ = td.isocalendar()
    return (y, w)
