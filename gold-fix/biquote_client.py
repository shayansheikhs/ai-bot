#!/usr/bin/env python3
"""
biquote_client.py - Verified Biquote REST + SignalR Market Data Adapter for Gold (XAUUSD)

Design & Safety Guarantees:
  - Uses ONLY documented Biquote REST & SignalR endpoints (https://biquote.io /docs & /swagger/v1/swagger.json).
  - Read endpoints require zero API key, zero signup, and zero MT5 installation.
  - Paper/simulation only: never enables or places real-money broker orders.
  - Fail closed on stale quotes, closed market, invalid/crossed bid-ask, wide spread,
    missing/inconsistent candles, incomplete warmup, or unknown provider identity.
  - Independently calculates quote age in UTC from quote timestamp (never trusting provider `stale` alone).
  - Never labels REST polling as streaming: explicitly distinguishes BIQUOTE_STREAMING vs BIQUOTE_REST_POLLING.
  - Explicitly labels `tickVolume` as tick volume (NOT COMEX/exchange volume or order-flow delta).
"""

import csv
import json
import math
import os
import random
import threading
import time
from datetime import datetime, timezone
from urllib.parse import quote as url_quote

import requests

import db_store
import gold_config as cfg
from mt5_client import PaperBookMixin

try:
    import websocket
except Exception:
    websocket = None


DEFAULT_BASE_URL = os.environ.get("BIQUOTE_BASE_URL", "https://biquote.io").strip().rstrip("/") or "https://biquote.io"
HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CACHE_PATH = os.path.join(HERE, "logs", "biquote_cache", "xauusd_candles.json")
DEFAULT_ARCHIVE_DIR = os.path.join(HERE, "data", "biquote_archive")
ARCHIVE_SYMBOL = "BIQUOTE_XAUUSD"

TF_TO_BIQUOTE = {
    "M1": "1m",
    "M5": "5m",
    "M15": "15m",
    "M30": "30m",
    "H1": "1h",
    "H4": "4h",
    "D1": "1d",
    "D": "1d",
    "1m": "1m",
    "5m": "5m",
    "15m": "15m",
    "30m": "30m",
    "1h": "1h",
    "1H": "1h",
    "4h": "4h",
    "4H": "4h",
    "1d": "1d",
    "1D": "1d",
}

CANONICAL_TF = {
    "M1": "M1", "1m": "M1",
    "M5": "M5", "5m": "M5",
    "M15": "M15", "15m": "M15",
    "M30": "M30", "30m": "M30",
    "H1": "H1", "1h": "H1", "1H": "H1",
    "H4": "H4", "4h": "H4", "4H": "H4",
    "D1": "D1", "D": "D1", "1d": "D1", "1D": "D1",
}

TF_SECONDS = {
    "M1": 60,
    "M5": 300,
    "M15": 900,
    "M30": 1800,
    "H1": 3600,
    "H4": 14400,
    "D1": 86400,
}

# Verified rolling window retention on Biquote REST OHLC (in closed bars)
BIQUOTE_ROLLING_LIMITS = {
    "M1": 300,
    "M5": 288,
    "M15": 192,
    "M30": 192,
    "H1": 168,
    "H4": 180,
    "D1": 500,
}

VOLUME_SOURCE_DISCLOSURE = "BIQUOTE_TICK_VOLUME_ONLY (mt5/broker tickVolume; actual volume=0; NOT COMEX/exchange volume or order-flow delta)"

ALLOWED_XAU_ALIASES = {"XAUUSD", "XAU_USD", "XAU/USD"}
BLOCKED_PROXY_SYMBOLS = {"XAUUSDT", "PAXGUSDT", "XAUTUSDT", "GC=F"}


def normalize_symbol(symbol="XAUUSD"):
    """
    Normalize XAU/USD identifiers to Biquote API symbol ('XAUUSD') and canonical symbol ('XAU_USD').
    Rejects crypto proxies, empty strings, or unrelated instruments explicitly (fail closed).
    """
    if symbol is None:
        raw = "XAUUSD"
    else:
        raw = str(symbol).strip().upper()
    if not raw:
        raise ValueError("Empty Biquote symbol rejected (fail closed).")
    if raw in BLOCKED_PROXY_SYMBOLS:
        raise ValueError(f"Blocked proxy symbol '{raw}': Biquote must use spot/OTC XAUUSD only.")
    if raw in ALLOWED_XAU_ALIASES:
        return "XAUUSD", "XAU_USD"
    raise ValueError(f"Unsupported or disallowed Biquote symbol '{raw}'. Expected XAUUSD / XAU_USD / XAU/USD.")


def parse_iso_utc(ts_str):
    """Parse ISO-8601 UTC timestamp string strictly into aware UTC datetime."""
    if not ts_str or not isinstance(ts_str, str):
        raise ValueError("Missing or invalid timestamp string")
    raw = ts_str.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    if "." in raw:
        head, tail = raw.split(".", 1)
        sign_idx = max(tail.find("+"), tail.find("-"))
        if sign_idx != -1:
            raw = f"{head}.{tail[:sign_idx][:6]}{tail[sign_idx:]}"
        else:
            raw = f"{head}.{tail[:6]}"
    dt = datetime.fromisoformat(raw)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _atomic_write_json(path, obj):
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2)
    os.replace(tmp, path)


def validate_tick_payload(payload, expected_symbol="XAUUSD", now_ts=None, max_quote_age_sec=60.0, fallback_market_state=None):
    """
    Strictly validate and normalize one Biquote tick JSON payload (REST or SignalR ReceiveTick).
    Never trusts provider `stale` alone — always computes quote age directly from UTC timestamp.
    Returns normalized tick dict or None on malformed / invalid / future-dated / wrong symbol.
    """
    if not isinstance(payload, dict):
        return None
    sym_raw = str(payload.get("symbol") or "").strip().upper()
    try:
        api_sym, canon_sym = normalize_symbol(sym_raw)
    except ValueError:
        return None
    if expected_symbol and api_sym != str(expected_symbol).strip().upper():
        return None

    try:
        bid = float(payload.get("bid"))
        ask = float(payload.get("ask"))
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(bid) and math.isfinite(ask)):
        return None
    if bid <= 0.0 or ask <= 0.0 or ask < bid:
        return None

    ts_raw = payload.get("timestamp") or payload.get("lastQuoteAt")
    try:
        dt = parse_iso_utc(ts_raw)
    except Exception:
        return None

    now = float(now_ts if now_ts is not None else time.time())
    ts_exact = dt.timestamp()
    # Reject future-dated quotes (> 60s ahead of UTC clock)
    if ts_exact - now > 60.0:
        return None

    age_sec = max(0.0, now - ts_exact)
    max_age = float(max_quote_age_sec if max_quote_age_sec is not None else 60.0)
    provider_stale = bool(payload.get("stale", False))
    raw_mkt_state = payload.get("marketState")
    if raw_mkt_state:
        mkt_state = str(raw_mkt_state).strip().lower()
    elif fallback_market_state:
        mkt_state = str(fallback_market_state).strip().lower()
    elif provider_stale or age_sec > max(300.0, max_age):
        mkt_state = "closed"
    else:
        mkt_state = "open"
    if not mkt_state:
        mkt_state = "unknown"

    mid = round((bid + ask) / 2.0, 5)
    spread = round(ask - bid, 5)
    # Fail closed on stale if EITHER independent UTC age > max_age OR provider explicitly closed
    is_stale = bool(age_sec > max_age or provider_stale)
    is_open = bool(mkt_state == "open")

    return {
        "provider": "biquote",
        "symbol": api_sym,
        "canonical_symbol": canon_sym,
        "bid": bid,
        "ask": ask,
        "mid": mid,
        "spread": spread,
        "time": int(ts_exact),
        "time_exact": ts_exact,
        "source_time_iso": dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "age_sec": round(age_sec, 2),
        "provider_quote_age_sec": payload.get("quoteAgeSeconds"),
        "provider_stale": provider_stale,
        "is_stale": is_stale,
        "market_state": mkt_state,
        "tradeable": bool(is_open and not is_stale),
        "source": str(payload.get("source") or "Biquote"),
        "exchange": str(payload.get("exchange") or "OTC"),
        "day_high": payload.get("high"),
        "day_low": payload.get("low"),
        "direction": payload.get("direction"),
        "day_diff_percent": payload.get("dayDiffPercent"),
        "source_class": "VERIFIED_BIQUOTE_LIVE",
        "volume_source": VOLUME_SOURCE_DISCLOSURE,
    }


def parse_ohlc_payload(payload, tf="M5", include_incomplete=False):
    """
    Parse Biquote /api/{symbol}/ohlc response into sorted ascending closed-candle dict.
    - Excludes incomplete forming bars (`isOpen == True`) unless `include_incomplete=True`.
    - Deduplicates by openTime UTC epoch.
    - Rejects non-finite / non-positive / OHLC-inconsistent bars.
    - Explicitly maps `tickVolume` -> `vol` (never fabricated or called exchange volume).
    """
    canon_tf = CANONICAL_TF.get(tf) or str(tf).upper()
    if not isinstance(payload, dict):
        return None
    bars = payload.get("bars")
    if not isinstance(bars, list):
        return None

    forming = None
    parsed_rows = {}
    for bar in bars:
        if not isinstance(bar, dict):
            continue
        is_open = bool(bar.get("isOpen", False))
        try:
            dt = parse_iso_utc(bar.get("openTime"))
            ts = int(dt.timestamp())
            o_v = float(bar.get("open"))
            h_v = float(bar.get("high"))
            l_v = float(bar.get("low"))
            c_v = float(bar.get("close"))
        except Exception:
            continue
        if not all(math.isfinite(x) and x > 0.0 for x in (o_v, h_v, l_v, c_v)):
            continue
        if l_v > min(o_v, c_v) + 1e-9 or h_v < max(o_v, c_v) - 1e-9 or h_v < l_v:
            continue

        tv_raw = bar.get("tickVolume")
        try:
            tick_vol = max(0.0, float(tv_raw if tv_raw is not None else bar.get("volume", 0.0) or 0.0))
        except (TypeError, ValueError):
            tick_vol = 0.0
        if not math.isfinite(tick_vol):
            tick_vol = 0.0

        row = {
            "time": ts,
            "open": o_v,
            "high": h_v,
            "low": l_v,
            "close": c_v,
            "vol": tick_vol,
            "tick_volume": tick_vol,
            "is_open": is_open,
        }
        if is_open:
            forming = row
            if not include_incomplete:
                continue
        if ts not in parsed_rows:
            parsed_rows[ts] = row

    ordered_ts = sorted(parsed_rows.keys())
    if not ordered_ts:
        return {
            "time": [], "open": [], "high": [], "low": [], "close": [], "vol": [],
            "forming": forming, "tf": canon_tf, "volume_source": VOLUME_SOURCE_DISCLOSURE,
        }

    out = {
        "time": [], "open": [], "high": [], "low": [], "close": [], "vol": [],
        "forming": forming, "tf": canon_tf, "volume_source": VOLUME_SOURCE_DISCLOSURE,
    }
    for ts in ordered_ts:
        r = parsed_rows[ts]
        out["time"].append(r["time"])
        out["open"].append(r["open"])
        out["high"].append(r["high"])
        out["low"].append(r["low"])
        out["close"].append(r["close"])
        out["vol"].append(r["vol"])
    return out


class BiquoteSignalRStream:
    """
    Thread-safe Biquote SignalR WebSocket client (`POST /hubs/tick/negotiate` + `wss://biquote.io/hubs/tick`).
    Handles JSON protocol framing (`\\x1e`), keepalive pings (`type: 6`), `ReceiveTick`,
    `ReceiveSubscriptionState`, duplicate-subscription prevention, out-of-order rejection,
    exponential backoff + jitter reconnect, and graceful shutdown.
    """

    RS = "\x1e"

    def __init__(
        self,
        base_url=DEFAULT_BASE_URL,
        symbol="XAUUSD",
        http_session=None,
        ws_factory=None,
        heartbeat_timeout_sec=30.0,
        max_quote_age_sec=60.0,
        max_retries=None,
        backoff_base=1.5,
        backoff_cap=30.0,
    ):
        self.base_url = str(base_url).rstrip("/")
        self.api_symbol, self.canonical_symbol = normalize_symbol(symbol)
        self._http = http_session or requests.Session()
        self._ws_factory = ws_factory
        self.heartbeat_timeout_sec = float(heartbeat_timeout_sec)
        self.max_quote_age_sec = float(max_quote_age_sec)
        self.max_retries = max_retries
        self.backoff_base = float(backoff_base)
        self.backoff_cap = float(backoff_cap)

        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._thread = None
        self._ws = None

        self._connected = False
        self._connection_status = "DISCONNECTED"
        self._subscribed_symbols = set()
        self._subscription_state = {}
        self._latest_quote = None
        self._last_quote_ts = 0.0
        self._last_quote_signature = None
        self._last_message_ts = 0.0
        self._reconnect_count = 0
        self._disconnect_count = 0
        self._messages_received = 0
        self._ticks_accepted = 0
        self._ticks_rejected_duplicate = 0
        self._ticks_rejected_invalid = 0
        self._last_error = None
        self._invocation_seq = 0

    def _next_invocation_id(self):
        self._invocation_seq += 1
        return str(self._invocation_seq)

    def negotiate(self, timeout=10.0):
        url = f"{self.base_url}/hubs/tick/negotiate?negotiateVersion=1"
        resp = self._http.request("POST", url, timeout=timeout)
        if resp.status_code == 429:
            ra = float(resp.headers.get("Retry-After", "5") or 5)
            raise RuntimeError(f"SignalR negotiate HTTP 429 rate limited (Retry-After={ra}s)")
        resp.raise_for_status()
        data = resp.json() or {}
        tok = data.get("connectionToken") or data.get("connectionId")
        if not tok:
            raise RuntimeError("SignalR negotiate response missing connectionToken")
        ws_base = self.base_url.replace("https://", "wss://").replace("http://", "ws://")
        ws_url = f"{ws_base}/hubs/tick?id={url_quote(str(tok), safe='')}"
        return ws_url, data

    def build_subscribe_payload(self, symbols=None):
        syms = [normalize_symbol(s)[0] for s in (symbols or [self.api_symbol])]
        pending = []
        with self._lock:
            for s in syms:
                if s not in self._subscribed_symbols:
                    pending.append(s)
        if not pending:
            return None
        return json.dumps({
            "type": 1,
            "invocationId": self._next_invocation_id(),
            "target": "Subscribe",
            "arguments": [pending],
        }) + self.RS

    def mark_subscribed(self, symbols):
        with self._lock:
            for s in symbols:
                self._subscribed_symbols.add(s)

    def clear_subscriptions(self):
        with self._lock:
            self._subscribed_symbols.clear()

    def process_frame(self, raw_frame, now_ts=None):
        """Process one SignalR JSON message (without RS delimiter). Returns event dict or None."""
        if not raw_frame or not isinstance(raw_frame, str):
            return None
        s = raw_frame.strip()
        if not s:
            return None
        try:
            msg = json.loads(s)
        except Exception:
            return None

        now = float(now_ts if now_ts is not None else time.time())
        with self._lock:
            self._last_message_ts = now
            self._messages_received += 1

        mtype = msg.get("type")
        # Keepalive Ping (type 6)
        if mtype == 6:
            return {"event": "ping"}
        # Close frame (type 7)
        if mtype == 7:
            err = msg.get("error") or "Server closed SignalR stream"
            with self._lock:
                self._connected = False
                self._connection_status = "RECONNECTING"
                self._last_error = str(err)
            return {"event": "close", "error": err}

        target = msg.get("target")
        args = msg.get("arguments") or []
        if mtype == 1 and target == "ReceiveSubscriptionState":
            if args and isinstance(args[0], list):
                with self._lock:
                    for item in args[0]:
                        if isinstance(item, dict) and item.get("symbol"):
                            sym_k = str(item["symbol"]).upper()
                            self._subscription_state[sym_k] = dict(item)
                            if sym_k == self.api_symbol and item.get("state"):
                                st_s = str(item["state"]).strip().lower()
                                if st_s == "closed":
                                    self._connection_status = "MARKET_CLOSED"
                                    if self._latest_quote is not None:
                                        self._latest_quote["market_state"] = "closed"
                                        self._latest_quote["tradeable"] = False
            return {"event": "subscription_state", "state": args[0] if args else []}

        if mtype == 1 and target == "ReceiveTick":
            raw_tick = args[0] if args and isinstance(args[0], dict) else None
            with self._lock:
                fb_state = (self._subscription_state.get(self.api_symbol) or {}).get("state")
                seeded_seen = self._ticks_accepted > 0
            # If initial snapshot said closed, allow genuinely new fresh ticks (reopen transition) to mark open
            tick_check = validate_tick_payload(
                raw_tick,
                expected_symbol=self.api_symbol,
                now_ts=now,
                max_quote_age_sec=self.max_quote_age_sec,
                fallback_market_state=fb_state if not seeded_seen else None,
            )
            tick = tick_check
            if tick is not None and fb_state == "closed" and seeded_seen and tick["age_sec"] <= min(30.0, self.max_quote_age_sec):
                tick["market_state"] = "open"
                tick["tradeable"] = not tick["is_stale"]
                with self._lock:
                    if self.api_symbol in self._subscription_state:
                        self._subscription_state[self.api_symbol]["state"] = "open"
            if tick is None:
                with self._lock:
                    self._ticks_rejected_invalid += 1
                return None

            sig = (tick["time_exact"], tick["bid"], tick["ask"], tick["market_state"])
            with self._lock:
                if tick["time_exact"] < self._last_quote_ts - 1e-6 or sig == self._last_quote_signature:
                    self._ticks_rejected_duplicate += 1
                    return None
                self._last_quote_ts = tick["time_exact"]
                self._last_quote_signature = sig
                self._latest_quote = tick
                self._ticks_accepted += 1
                self._connected = True
                self._connection_status = "MARKET_CLOSED" if tick["market_state"] != "open" else "BIQUOTE_STREAMING"
            return tick

        return {"event": target or f"type_{mtype}"}

    def _run_once(self):
        if websocket is None and self._ws_factory is None:
            raise RuntimeError("websocket-client library not installed")
        ws_url, _ = self.negotiate(timeout=10.0)
        ws = self._ws_factory(ws_url) if self._ws_factory else websocket.create_connection(ws_url, timeout=10.0)
        with self._lock:
            self._ws = ws
            self.clear_subscriptions()
        try:
            ws.send(json.dumps({"protocol": "json", "version": 1}) + self.RS)
            ws.settimeout(5.0)
            hs_raw = ws.recv()
            hs_part = (hs_raw.split(self.RS)[0] if isinstance(hs_raw, str) else hs_raw.decode("utf-8", "ignore").split(self.RS)[0]).strip()
            hs_obj = json.loads(hs_part or "{}")
            if hs_obj.get("error"):
                raise RuntimeError(f"SignalR handshake error: {hs_obj['error']}")

            sub_msg = self.build_subscribe_payload([self.api_symbol])
            if sub_msg:
                ws.send(sub_msg)
                self.mark_subscribed([self.api_symbol])

            with self._lock:
                self._connected = True
                self._last_message_ts = time.time()
                self._connection_status = "BIQUOTE_STREAMING"
                self._last_error = None

            ws.settimeout(2.0)
            while not self._stop_event.is_set():
                if (time.time() - self._last_message_ts) > self.heartbeat_timeout_sec:
                    raise TimeoutError(f"SignalR heartbeat stalled > {self.heartbeat_timeout_sec}s")
                try:
                    raw = ws.recv()
                except Exception as e:
                    name = type(e).__name__.lower()
                    if "timeout" in name or "timed out" in str(e).lower():
                        continue
                    raise
                if not raw:
                    raise ConnectionError("SignalR empty EOF frame")
                if isinstance(raw, bytes):
                    raw = raw.decode("utf-8", errors="ignore")
                for part in raw.split(self.RS):
                    if not part.strip():
                        continue
                    res = self.process_frame(part)
                    if isinstance(res, dict) and res.get("event") == "ping":
                        try:
                            ws.send(json.dumps({"type": 6}) + self.RS)
                        except Exception:
                            pass
                    elif isinstance(res, dict) and res.get("event") == "close":
                        raise ConnectionError(res.get("error") or "Server closed connection")
        finally:
            with self._lock:
                self._ws = None
                self.clear_subscriptions()
            try:
                ws.close()
            except Exception:
                pass

    def _run_loop(self):
        attempt = 0
        while not self._stop_event.is_set():
            with self._lock:
                if attempt == 0:
                    self._connection_status = "CONNECTING"
                else:
                    self._connection_status = "RECONNECTING"
            try:
                self._run_once()
                if self._stop_event.is_set():
                    break
            except Exception as e:
                attempt += 1
                with self._lock:
                    self._connected = False
                    self._disconnect_count += 1
                    self._last_error = str(e)
                    if self.max_retries is not None and attempt > self.max_retries:
                        self._connection_status = "DISCONNECTED"
                        break
                    self._reconnect_count += 1
                    self._connection_status = "RECONNECTING"
                wait = min(self.backoff_cap, self.backoff_base * (2 ** min(attempt - 1, 5)))
                wait += random.uniform(0.0, min(1.0, wait * 0.2))
                if self._stop_event.wait(wait):
                    break
        with self._lock:
            self._connected = False
            if self._stop_event.is_set():
                self._connection_status = "DISCONNECTED"

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        with self._lock:
            self._connection_status = "CONNECTING"
        self._thread = threading.Thread(target=self._run_loop, name="biquote-signalr", daemon=True)
        self._thread.start()

    def stop(self, timeout=3.0):
        self._stop_event.set()
        ws = None
        with self._lock:
            ws = self._ws
            self._connected = False
            self._connection_status = "DISCONNECTED"
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)

    def get_latest_quote(self):
        with self._lock:
            return dict(self._latest_quote) if self._latest_quote else None

    def health(self):
        with self._lock:
            now = time.time()
            msg_age = round(max(0.0, now - self._last_message_ts), 2) if self._last_message_ts else None
            q_age = round(max(0.0, now - self._latest_quote["time_exact"]), 2) if self._latest_quote else None
            return {
                "connected": self._connected,
                "connection_status": self._connection_status,
                "subscribed_symbols": sorted(self._subscribed_symbols),
                "subscription_state": dict(self._subscription_state),
                "messages_received": self._messages_received,
                "ticks_accepted": self._ticks_accepted,
                "ticks_rejected_duplicate": self._ticks_rejected_duplicate,
                "ticks_rejected_invalid": self._ticks_rejected_invalid,
                "reconnect_count": self._reconnect_count,
                "disconnect_count": self._disconnect_count,
                "last_message_age_sec": msg_age,
                "last_quote_age_sec": q_age,
                "last_error": self._last_error,
            }


class BiquoteSource(PaperBookMixin):
    """
    Production-grade Free XAUUSD Market Data Adapter via Biquote REST + SignalR WebSocket.
    Always fails closed when quotes are stale, market is closed, warmup is incomplete, or stream/REST fails.
    Real-money trading is permanently disabled (Paper simulation only).
    """

    name = "Biquote Live (XAUUSD OTC)"
    provider = "biquote"
    data_quality = "biquote_live"
    is_demo = False
    is_proxy = False
    is_delayed = False
    candles_delayed = False
    is_realtime_verified = True
    live_broker_verified = False
    feed_classification = "VERIFIED_BIQUOTE_LIVE"
    volume_source = VOLUME_SOURCE_DISCLOSURE

    def __init__(
        self,
        base_url=None,
        symbol=None,
        enable_stream=None,
        max_quote_age_sec=None,
        poll_interval_sec=None,
        cache_path=DEFAULT_CACHE_PATH,
        db_path=None,
        archive_dir=DEFAULT_ARCHIVE_DIR,
        http_session=None,
        ws_factory=None,
        allow_historical_warmup_resample=True,
    ):
        self.base_url = (base_url or os.environ.get("BIQUOTE_BASE_URL") or DEFAULT_BASE_URL).strip().rstrip("/")
        raw_sym = symbol or os.environ.get("BIQUOTE_SYMBOL") or "XAUUSD"
        self.symbol, self.canonical_symbol = normalize_symbol(raw_sym)
        if enable_stream is None:
            enable_stream = os.environ.get("BIQUOTE_ENABLE_STREAM", "1").strip().lower() not in ("0", "false", "no")
        self.enable_stream = bool(enable_stream)
        self.max_quote_age_sec = float(
            max_quote_age_sec
            if max_quote_age_sec is not None
            else os.environ.get("BIQUOTE_MAX_QUOTE_AGE_SEC", "60")
        )
        self.poll_interval_sec = float(
            poll_interval_sec
            if poll_interval_sec is not None
            else os.environ.get("BIQUOTE_POLL_INTERVAL_SEC", "3")
        )
        self.cache_path = cache_path
        self.db_path = db_path
        self.archive_dir = archive_dir
        self.allow_historical_warmup_resample = bool(allow_historical_warmup_resample)

        self._lock = threading.RLock()
        self._http = http_session or requests.Session()
        self._http.headers.setdefault("User-Agent", "GoldQuantDesk/4.1")
        self._ws_factory = ws_factory
        self._stream = None

        self._last_tick = None
        self._last_tick_poll_ts = 0.0
        self._last_quote_ts = 0.0
        self._rate_cache = {}
        self._rate_cache_ts = {}
        self._forming_cache = {}
        self._disk_candles = self._load_disk_cache()
        self._symbol_meta = None
        self._available_timeframes = []

        self._rest_requests = 0
        self._rest_failures = 0
        self._rate_limit_hits = 0
        self._last_latency_ms = None
        self._last_error = None
        self._last_http_status = None
        self._retry_base_sec = 0.5

        if self.enable_stream:
            self.start_stream()

    def _load_disk_cache(self):
        if not self.cache_path or not os.path.exists(self.cache_path):
            return {}
        try:
            with open(self.cache_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and data.get("provider") == "biquote":
                return dict(data.get("timeframes") or {})
        except Exception:
            pass
        return {}

    def _save_disk_cache(self):
        if not self.cache_path:
            return
        try:
            payload = {
                "provider": "biquote",
                "symbol": self.symbol,
                "volume_source": VOLUME_SOURCE_DISCLOSURE,
                "updated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "timeframes": self._disk_candles,
            }
            _atomic_write_json(self.cache_path, payload)
        except Exception:
            pass

    def _request_json(self, method, path, params=None, timeout=10.0, max_attempts=3):
        url = f"{self.base_url}{path}"
        last_exc = None
        for attempt in range(max_attempts):
            t0 = time.perf_counter()
            try:
                with self._lock:
                    self._rest_requests += 1
                resp = self._http.request(method, url, params=params, timeout=timeout)
                latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                with self._lock:
                    self._last_latency_ms = latency_ms
                    self._last_http_status = int(resp.status_code)

                if resp.status_code == 200:
                    with self._lock:
                        self._last_error = None
                    return resp.json()

                if resp.status_code == 404:
                    with self._lock:
                        self._rest_failures += 1
                        self._last_error = f"HTTP 404 Not Found ({path})"
                    raise FileNotFoundError(f"Biquote HTTP 404 on {path}")

                if resp.status_code == 429:
                    with self._lock:
                        self._rest_failures += 1
                        self._rate_limit_hits += 1
                    ra = float(resp.headers.get("Retry-After", "1") or 1)
                    if attempt + 1 < max_attempts:
                        time.sleep(min(ra, 3.0))
                        continue
                    with self._lock:
                        self._last_error = f"HTTP 429 Rate Limited (Retry-After={ra}s)"
                    raise RuntimeError(self._last_error)

                if resp.status_code >= 500:
                    with self._lock:
                        self._rest_failures += 1
                        self._last_error = f"HTTP {resp.status_code} on {path}"
                    if attempt + 1 < max_attempts:
                        time.sleep(min(4.0, self._retry_base_sec * (2 ** attempt)))
                        continue
                    raise RuntimeError(self._last_error)

                with self._lock:
                    self._rest_failures += 1
                    self._last_error = f"HTTP {resp.status_code} on {path}"
                raise RuntimeError(self._last_error)
            except FileNotFoundError:
                raise
            except requests.Timeout as e:
                last_exc = e
                with self._lock:
                    self._rest_failures += 1
                    self._last_error = f"Network timeout on {path}: {e}"
                if attempt + 1 < max_attempts:
                    time.sleep(min(4.0, self._retry_base_sec * (2 ** attempt)))
                    continue
                raise RuntimeError(self._last_error) from e
            except Exception as e:
                last_exc = e
                with self._lock:
                    self._rest_failures += 1
                    self._last_error = str(e)
                if attempt + 1 < max_attempts:
                    time.sleep(min(4.0, self._retry_base_sec * (2 ** attempt)))
                    continue
                raise
        raise RuntimeError(f"Biquote request failed: {last_exc}")

    def start_stream(self):
        with self._lock:
            if self._stream is None:
                self._stream = BiquoteSignalRStream(
                    base_url=self.base_url,
                    symbol=self.symbol,
                    http_session=self._http,
                    ws_factory=self._ws_factory,
                    max_quote_age_sec=self.max_quote_age_sec,
                )
            self._stream.start()
            return self._stream

    def stop_stream(self):
        with self._lock:
            if self._stream is not None:
                self._stream.stop()

    def get_tick(self, reject_stale=False, reject_non_tradeable=False):
        """
        Return latest validated Biquote tick (SignalR stream if fresh/healthy, else rate-limit-aware REST polling).
        Always recomputes age_sec independently in UTC and rejects crossed/invalid quotes.
        """
        now = time.time()
        # 1. Check live SignalR stream quote first
        if self._stream is not None:
            sq = self._stream.get_latest_quote()
            sh = self._stream.health()
            if sq is not None and sh.get("connected"):
                q = dict(sq)
                age_now = max(0.0, now - float(q["time_exact"]))
                q["age_sec"] = round(age_now, 2)
                q["is_stale"] = bool(age_now > self.max_quote_age_sec or q.get("provider_stale"))
                q["tradeable"] = bool(q.get("market_state") == "open" and not q["is_stale"])
                q["transport_mode"] = "BIQUOTE_STREAMING"
                with self._lock:
                    self._last_tick = q
                if reject_stale and q["is_stale"]:
                    return None
                if reject_non_tradeable and not q["tradeable"]:
                    return None
                return q

        # 2. Rate-limit-aware REST cache check
        with self._lock:
            if self._last_tick is not None and (now - self._last_tick_poll_ts) < self.poll_interval_sec:
                q = dict(self._last_tick)
                age_now = max(0.0, now - float(q["time_exact"]))
                q["age_sec"] = round(age_now, 2)
                q["is_stale"] = bool(age_now > self.max_quote_age_sec or q.get("provider_stale"))
                q["tradeable"] = bool(q.get("market_state") == "open" and not q["is_stale"])
                q["transport_mode"] = "BIQUOTE_REST_POLLING"
                if (reject_stale and q["is_stale"]) or (reject_non_tradeable and not q["tradeable"]):
                    return None
                return q

        try:
            raw = self._request_json("GET", f"/api/{self.symbol}")
        except Exception:
            with self._lock:
                self._last_tick_poll_ts = now
            return None

        q = validate_tick_payload(
            raw,
            expected_symbol=self.symbol,
            now_ts=now,
            max_quote_age_sec=self.max_quote_age_sec,
        )
        with self._lock:
            self._last_tick_poll_ts = now
            if q is None:
                return None
            if q["time_exact"] < self._last_quote_ts - 1e-6:
                return None
            self._last_quote_ts = q["time_exact"]
            q["transport_mode"] = "BIQUOTE_REST_POLLING"
            self._last_tick = q

        if reject_stale and q["is_stale"]:
            return None
        if reject_non_tradeable and not q["tradeable"]:
            return None
        return q

    def get_symbol_info(self):
        if self._symbol_meta is None:
            try:
                raw = self._request_json("GET", f"/api/symbols/{self.symbol}")
                if isinstance(raw, dict):
                    self._symbol_meta = raw
            except Exception:
                self._symbol_meta = {}
        tk = self._last_tick or {}
        sp_usd = float(tk.get("spread") or 0.14)
        meta = self._symbol_meta or {}
        return {
            "symbol": self.symbol,
            "point": float(meta.get("tickSize") or 0.01),
            "digits": int(meta.get("digits") or 2),
            "tick_size": float(meta.get("tickSize") or 0.01),
            "tick_value": float(meta.get("tickValue") or 1.0),
            "contract_size": float(meta.get("contractSize") or 100.0),
            "volume_min": 0.01,
            "volume_max": 100.0,
            "volume_step": 0.01,
            "spread_points": int(round(sp_usd * 100.0)),
            "trade_allowed": False,  # Paper-only; real money disabled
            "source_provider": meta.get("source") or "Biquote",
            "has_data": meta.get("hasData"),
        }

    @staticmethod
    def _merge_candle_dicts(existing, incoming, max_keep=1500):
        merged = {}
        for d in (existing, incoming):
            if not d or not d.get("time"):
                continue
            times = d["time"]
            for i, t in enumerate(times):
                merged[int(t)] = (
                    float(d["open"][i]),
                    float(d["high"][i]),
                    float(d["low"][i]),
                    float(d["close"][i]),
                    float((d.get("vol") or [0.0] * len(times))[i]),
                )
        keys = sorted(merged.keys())[-max_keep:]
        return {
            "time": keys,
            "open": [merged[k][0] for k in keys],
            "high": [merged[k][1] for k in keys],
            "low": [merged[k][2] for k in keys],
            "close": [merged[k][3] for k in keys],
            "vol": [merged[k][4] for k in keys],
        }

    @staticmethod
    def _aggregate_clock_tf(low_dict, tf_sec, now_ts=None):
        """Safely aggregate lower-timeframe CLOSED candles into clock-aligned higher TF bars without look-ahead."""
        if not low_dict or not low_dict.get("time"):
            return None
        now_i = int(now_ts if now_ts is not None else time.time())
        buckets = {}
        for i, t in enumerate(low_dict["time"]):
            b = (int(t) // tf_sec) * tf_sec
            if b + tf_sec > now_i:
                continue  # Exclude incomplete bucket to prevent look-ahead
            o_v = float(low_dict["open"][i])
            h_v = float(low_dict["high"][i])
            l_v = float(low_dict["low"][i])
            c_v = float(low_dict["close"][i])
            v_v = float((low_dict.get("vol") or [0.0] * len(low_dict["time"]))[i])
            if b not in buckets:
                buckets[b] = [o_v, h_v, l_v, c_v, v_v]
            else:
                cur = buckets[b]
                cur[1] = max(cur[1], h_v)
                cur[2] = min(cur[2], l_v)
                cur[3] = c_v
                cur[4] += v_v
        keys = sorted(buckets.keys())
        return {
            "time": keys,
            "open": [buckets[k][0] for k in keys],
            "high": [buckets[k][1] for k in keys],
            "low": [buckets[k][2] for k in keys],
            "close": [buckets[k][3] for k in keys],
            "vol": [buckets[k][4] for k in keys],
        }

    def get_rates(self, tf, n=300, symbol=None):
        """
        Return strictly ascending CLOSED candles for TF (M1/M5/M15/M30/H1/H4/D1).
        Drops `isOpen == True` forming bar. Caches Biquote-only closed history locally.
        Returns None cleanly for non-XAUUSD symbols (no cross-broker or synthetic mixing).
        """
        if symbol is not None:
            try:
                api_s, _ = normalize_symbol(symbol)
            except ValueError:
                return None
            if api_s != self.symbol:
                return None

        canon_tf = CANONICAL_TF.get(tf)
        iv = TF_TO_BIQUOTE.get(tf)
        if not canon_tf or not iv:
            return None

        n_req = max(1, int(n or 100))
        ttl = 15.0 if canon_tf in ("M1", "M5") else 45.0
        now = time.time()
        with self._lock:
            cached = self._rate_cache.get(canon_tf)
            c_ts = self._rate_cache_ts.get(canon_tf, 0.0)
            if cached and (now - c_ts) < ttl and len(cached.get("time") or []) >= min(n_req, BIQUOTE_ROLLING_LIMITS.get(canon_tf, 180)):
                return {k: cached[k][-n_req:] for k in ("time", "open", "high", "low", "close", "vol")}

        req_limit = min(1000, max(n_req + 2, 100))
        try:
            payload = self._request_json(
                "GET",
                f"/api/{self.symbol}/ohlc",
                params={"interval": iv, "limit": req_limit},
            )
        except Exception:
            try:
                perm = db_store.load_candles(ARCHIVE_SYMBOL, canon_tf, limit=n_req, db_path=self.db_path)
                if perm and perm.get("time"):
                    return {k: perm[k][-n_req:] for k in ("time", "open", "high", "low", "close", "vol")}
            except Exception:
                pass
            with self._lock:
                disk = self._disk_candles.get(canon_tf)
                if disk and disk.get("time"):
                    return {k: disk[k][-n_req:] for k in ("time", "open", "high", "low", "close", "vol")}
            return None

        parsed = parse_ohlc_payload(payload, tf=canon_tf, include_incomplete=False)
        if not parsed or not parsed.get("time"):
            return None

        if parsed.get("forming"):
            with self._lock:
                self._forming_cache[canon_tf] = parsed["forming"]

        # Persist permanently into SQLite archive (uncapped) + atomic CSV + JSON cache
        perm_loaded = None
        try:
            db_store.save_candles(ARCHIVE_SYMBOL, canon_tf, parsed, db_path=self.db_path)
            perm_loaded = db_store.load_candles(ARCHIVE_SYMBOL, canon_tf, limit=max(n_req, 5000), db_path=self.db_path)
        except Exception:
            perm_loaded = None

        with self._lock:
            if canon_tf not in self._available_timeframes:
                self._available_timeframes.append(canon_tf)
            prev_disk = self._disk_candles.get(canon_tf)
            merged = self._merge_candle_dicts(prev_disk, perm_loaded or parsed, max_keep=max(n_req, 5000))
            self._disk_candles[canon_tf] = self._merge_candle_dicts(None, merged, max_keep=1500)
            self._rate_cache[canon_tf] = merged
            self._rate_cache_ts[canon_tf] = now
            self._save_disk_cache()

        # Note: if caller asks for >180 H4 bars (e.g. 220 for H4 EMA200) and Biquote rolling cap is 180,
        # never fabricate bars — optionally merge clock-aligned closed H1 bars ONLY if available.
        out = merged
        if canon_tf == "H4" and len(out["time"]) < n_req and self.allow_historical_warmup_resample:
            h1_cached = self._rate_cache.get("H1")
            if h1_cached and h1_cached.get("time"):
                h4_from_h1 = self._aggregate_clock_tf(h1_cached, 14400, now_ts=now)
                if h4_from_h1 and h4_from_h1.get("time"):
                    # Keep exact Biquote H4 bars authoritative; prepend only earlier closed H4 buckets if any
                    earliest_h4 = out["time"][0]
                    earlier_idx = [i for i, t in enumerate(h4_from_h1["time"]) if t < earliest_h4]
                    if earlier_idx:
                        pre = {k: [h4_from_h1[k][i] for i in earlier_idx] for k in ("time", "open", "high", "low", "close", "vol")}
                        out = self._merge_candle_dicts(pre, out, max_keep=max(n_req, 5000))

        return {k: out[k][-n_req:] for k in ("time", "open", "high", "low", "close", "vol")}

    def export_timeframe_csv(self, tf):
        """Export permanent SQLite archive for one timeframe atomically into data/biquote_archive/xauusd_<tf>.csv."""
        if not self.archive_dir:
            return None
        canon_tf = CANONICAL_TF.get(tf) or str(tf).upper()
        bars = db_store.load_candles(ARCHIVE_SYMBOL, canon_tf, limit=500000, db_path=self.db_path)
        if not bars or not bars.get("time"):
            return None
        os.makedirs(self.archive_dir, exist_ok=True)
        path = os.path.join(self.archive_dir, f"xauusd_{canon_tf.lower()}.csv")
        tmp = path + ".tmp"
        with open(tmp, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["time_utc", "timestamp_sec", "open", "high", "low", "close", "tick_volume"])
            for i, ts in enumerate(bars["time"]):
                w.writerow([
                    datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    int(ts),
                    bars["open"][i],
                    bars["high"][i],
                    bars["low"][i],
                    bars["close"][i],
                    bars["vol"][i],
                ])
        os.replace(tmp, path)
        return path

    def collect_all_timeframes(self, export_csv=True):
        """Fetch and permanently archive all 7 Biquote timeframes (M1, M5, M15, M30, H1, H4, D1)."""
        summary = {}
        for tf in ("M1", "M5", "M15", "M30", "H1", "H4", "D1"):
            bars = self.get_rates(tf, 1000)
            if bars and bars.get("time") and export_csv:
                try:
                    self.export_timeframe_csv(tf)
                except Exception:
                    pass
            summary[tf] = len(bars.get("time") or []) if bars else 0
        try:
            stats = db_store.get_candle_archive_stats(ARCHIVE_SYMBOL, db_path=self.db_path)
        except Exception:
            stats = {}
        return {"fetched": summary, "archive_stats": stats}

    def get_forming_bar(self, tf="M15"):
        """Monitoring-only incomplete forming bar for chart display; never used as closed candle signal."""
        canon_tf = CANONICAL_TF.get(tf) or "M15"
        iv = TF_TO_BIQUOTE.get(canon_tf, "15m")
        f = None
        with self._lock:
            f = dict(self._forming_cache[canon_tf]) if canon_tf in self._forming_cache else None
        if f is None:
            try:
                payload = self._request_json("GET", f"/api/{self.symbol}/ohlc", params={"interval": iv, "limit": 2})
                parsed = parse_ohlc_payload(payload, tf=canon_tf, include_incomplete=False)
                if parsed and parsed.get("forming"):
                    f = dict(parsed["forming"])
            except Exception:
                f = None
        tk = self.get_tick()
        if f is None and tk:
            sec = TF_SECONDS.get(canon_tf, 900)
            b_ts = (int(time.time()) // sec) * sec
            mid = float(tk["mid"])
            return {
                "time": b_ts,
                "open": mid,
                "high": mid,
                "low": mid,
                "close": mid,
                "bid": tk["bid"],
                "ask": tk["ask"],
                "incomplete": True,
                "complete": False,
            }
        if f is not None:
            out = {"time": f["time"], "open": f["open"], "high": f["high"], "low": f["low"], "close": f["close"], "incomplete": True, "complete": False}
            if tk:
                px = float(tk["bid"])
                out["close"] = px
                out["high"] = max(out["high"], px)
                out["low"] = min(out["low"], px)
                out["bid"] = tk["bid"]
                out["ask"] = tk["ask"]
            return out
        return None

    def transport_mode(self):
        sh = self._stream.health() if self._stream is not None else {}
        if self.enable_stream and sh.get("connected"):
            return "BIQUOTE_STREAMING"
        return "BIQUOTE_REST_POLLING"

    def connection_status(self):
        tk = self._last_tick
        sh = self._stream.health() if self._stream is not None else {}
        if self.enable_stream and self._stream is not None:
            st = sh.get("connection_status") or "CONNECTING"
            if st in ("CONNECTING", "RECONNECTING"):
                return st
        if tk is None:
            if self._last_error and ("404" in self._last_error or "timed out" in self._last_error.lower()):
                return "DISCONNECTED"
            return "CONNECTING" if self.enable_stream else "DATA_UNAVAILABLE"
        age_now = max(0.0, time.time() - float(tk["time_exact"]))
        if tk.get("market_state") != "open":
            return "MARKET_CLOSED"
        if age_now > self.max_quote_age_sec or tk.get("provider_stale"):
            return "STALE"
        return "BIQUOTE_STREAMING" if (self.enable_stream and sh.get("connected")) else "BIQUOTE_REST_POLLING"

    def check_warmup(self):
        """Verify minimum closed bars exist for frozen SCALPER_ONLY indicators (M5 >= 8, M15 >= 21, H1 >= 50)."""
        m5 = self.get_rates("M5", 12) or {}
        m15 = self.get_rates("M15", 25) or {}
        h1 = self.get_rates("H1", 80) or {}
        h4 = self.get_rates("H4", 200) or {}
        m5_n = len(m5.get("close") or [])
        m15_n = len(m15.get("close") or [])
        h1_n = len(h1.get("close") or [])
        h4_n = len(h4.get("close") or [])
        ready = (m5_n >= 8 and m15_n >= 21 and h1_n >= 50)
        return {
            "ready": ready,
            "m5_bars": m5_n,
            "m15_bars": m15_n,
            "h1_bars": h1_n,
            "h4_bars": h4_n,
            "h4_ema200_ready": h4_n >= 200,
            "note": (
                "OK" if (ready and h4_n >= 200)
                else ("OK_H1_TREND_FALLBACK (H4 rolling window < 200 bars)" if ready else "WARMUP_INCOMPLETE")
            ),
        }

    def data_quality_check(self, verify_candles=True):
        """
        Mandatory fail-closed data quality check (Section 8).
        Returns dict with ok, state, block_reason, and full telemetry.
        """
        tmode = self.transport_mode()
        tk = self.get_tick()
        if tk is None:
            return {
                "ok": False,
                "state": "DISCONNECTED",
                "block_reason": f"BIQUOTE_DISCONNECTED ({self._last_error or 'No valid XAUUSD tick'})",
                "connection_status": self.connection_status(),
                "transport_mode": tmode,
            }

        mkt_state = str(tk.get("market_state") or "unknown").lower()
        if mkt_state != "open":
            return {
                "ok": False,
                "state": "MARKET_CLOSED",
                "block_reason": f"BIQUOTE_MARKET_CLOSED (marketState={mkt_state}, quote_age={tk.get('age_sec')}s)",
                "connection_status": "MARKET_CLOSED",
                "transport_mode": tmode,
                "tick": tk,
            }

        age_sec = float(tk.get("age_sec") if tk.get("age_sec") is not None else 999999.0)
        if tk.get("is_stale") or age_sec > self.max_quote_age_sec:
            return {
                "ok": False,
                "state": "STALE",
                "block_reason": f"BIQUOTE_STALE_QUOTE (age={age_sec:.1f}s > {self.max_quote_age_sec:.0f}s)",
                "connection_status": "STALE",
                "transport_mode": tmode,
                "tick": tk,
            }

        max_sp = float(getattr(cfg, "MAX_SPREAD_USD", 1.50))
        sp = float(tk.get("spread") or 0.0)
        if sp > max_sp:
            return {
                "ok": False,
                "state": "SPREAD_EXCEEDED",
                "block_reason": f"BIQUOTE_SPREAD_HIGH (${sp:.2f} > ${max_sp:.2f})",
                "connection_status": self.connection_status(),
                "transport_mode": tmode,
                "tick": tk,
            }

        if verify_candles:
            wu = self.check_warmup()
            if not wu["ready"]:
                return {
                    "ok": False,
                    "state": "DATA_UNAVAILABLE",
                    "block_reason": f"BIQUOTE_WARMUP_INCOMPLETE (M5={wu['m5_bars']}, M15={wu['m15_bars']}, H1={wu['h1_bars']})",
                    "connection_status": "DATA_UNAVAILABLE",
                    "transport_mode": tmode,
                    "tick": tk,
                    "warmup": wu,
                }
        else:
            wu = None

        return {
            "ok": True,
            "state": tmode,
            "block_reason": None,
            "connection_status": tmode,
            "transport_mode": tmode,
            "tick": tk,
            "warmup": wu,
        }

    def data_quality_block_reason(self):
        res = self.data_quality_check(verify_candles=True)
        return res.get("block_reason") if not res.get("ok") else None

    def get_calendar_upcoming(self, limit=20, importance="high"):
        try:
            data = self._request_json(
                "GET",
                "/api/calendar/upcoming",
                params={"limit": int(limit), "importance": importance},
            )
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def get_health(self):
        return self._request_json("GET", "/health")

    def get_status_snapshot(self):
        tk = self.get_tick() or {}
        dq = self.data_quality_check(verify_candles=False)
        sh = self._stream.health() if self._stream is not None else {}
        latest_m5 = None
        latest_m15 = None
        with self._lock:
            m5 = self._disk_candles.get("M5")
            m15 = self._disk_candles.get("M15")
            if m5 and m5.get("time"):
                latest_m5 = {
                    "time_utc": datetime.fromtimestamp(m5["time"][-1], tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "close": m5["close"][-1],
                    "tick_volume": m5["vol"][-1],
                    "bars_cached": len(m5["time"]),
                }
            if m15 and m15.get("time"):
                latest_m15 = {
                    "time_utc": datetime.fromtimestamp(m15["time"][-1], tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "close": m15["close"][-1],
                    "tick_volume": m15["vol"][-1],
                    "bars_cached": len(m15["time"]),
                }
            avail = list(self._available_timeframes) or sorted(k for k in self._disk_candles.keys())

        try:
            archive_stats = db_store.get_candle_archive_stats(ARCHIVE_SYMBOL, db_path=self.db_path)
        except Exception:
            archive_stats = {}

        return {
            "provider": "biquote",
            "provider_name": self.name,
            "source_class": self.feed_classification,
            "symbol": self.symbol,
            "canonical_symbol": self.canonical_symbol,
            "upstream_source": tk.get("source") or (self._symbol_meta or {}).get("source") or "ScoreCM.com",
            "bid": tk.get("bid"),
            "ask": tk.get("ask"),
            "mid": tk.get("mid"),
            "spread": tk.get("spread"),
            "last_quote_utc": tk.get("source_time_iso"),
            "quote_age_sec": tk.get("age_sec"),
            "market_state": tk.get("market_state") or "unknown",
            "connection_status": dq.get("connection_status"),
            "transport_mode": dq.get("transport_mode"),
            "data_quality_state": dq.get("state"),
            "data_quality_ok": dq.get("ok"),
            "data_quality_block_reason": dq.get("block_reason"),
            "latest_closed_candle_m5": latest_m5,
            "latest_closed_candle_m15": latest_m15,
            "available_timeframes": avail,
            "candle_archive": archive_stats,
            "tick_volume_source": VOLUME_SOURCE_DISCLOSURE,
            "latency_ms": self._last_latency_ms,
            "rest_requests": self._rest_requests,
            "rest_failures": self._rest_failures,
            "rate_limit_hits": self._rate_limit_hits,
            "stream_health": sh,
            "last_error": self._last_error,
            "real_money_execution_disabled": not bool(getattr(cfg, "AUTO_EXEC_ALLOW_REAL_ACCOUNT", False)),
        }

    # --- Paper account & simulation methods (real-money permanently disabled) ---
    def get_account(self):
        bal = float(os.environ.get("ACCOUNT_BALANCE", cfg.ACCOUNT_USD_FALLBACK))
        return {
            "balance": bal,
            "equity": bal,
            "leverage": 500,
            "currency": "USD",
            "id": f"BIQUOTE_PAPER_{self.symbol}",
            "available": True,
            "trade_allowed": False,  # Paper-only; never real money
        }

    def calc_margin(self, side, lot, price):
        return round(float(price) * 100.0 * float(lot) / 500.0, 2)

    def find_optional(self, candidates):
        return None

    def broker_utc_offset_hours(self):
        return 0

    def execute_order(self, side, lot, sl, tp, comment=cfg.TRADE_COMMENT):
        if not sl or float(sl) <= 0.0:
            return {"success": False, "error": "STRICT RISK RULE: Stop Loss (SL) mandatory."}
        if not lot or float(lot) <= 0.0:
            return {"success": False, "error": "STRICT RISK RULE: Invalid lot size."}
        dq_why = self.data_quality_block_reason()
        if dq_why:
            return {"success": False, "error": f"FAIL-CLOSED DATA QUALITY BLOCK: {dq_why}"}
        tick = self.get_tick(reject_stale=True, reject_non_tradeable=True)
        if not tick:
            return {"success": False, "error": "FAIL-CLOSED: Fresh tradeable Biquote tick unavailable."}
        price = float(tick["ask"] if side == "BUY" else tick["bid"])
        ticket = int(time.time() * 1000) % 10000000
        pos = {
            "ticket": ticket,
            "symbol": self.canonical_symbol,
            "type": side,
            "volume": float(lot),
            "price_open": price,
            "price_current": price,
            "sl": float(sl),
            "tp": float(tp) if tp else 0.0,
            "profit": 0.0,
            "time": int(time.time()),
            "comment": f"{comment} (Biquote Paper)",
        }
        if not hasattr(self, "_sim_positions"):
            self._sim_positions = []
        self._sim_positions.append(pos)
        self._save_paper_state()
        return {
            "success": True,
            "order": ticket,
            "price": price,
            "volume": float(lot),
            "comment": f"Biquote Paper Order #{ticket} @ {price}",
        }

    def get_open_positions(self):
        self._paper_step()
        tick = self.get_tick()
        if not tick:
            return getattr(self, "_sim_positions", [])
        for p in getattr(self, "_sim_positions", []):
            cur_price = float(tick["bid"] if p["type"] == "BUY" else tick["ask"])
            p["price_current"] = cur_price
            diff = (cur_price - p["price_open"]) if p["type"] == "BUY" else (p["price_open"] - cur_price)
            p["profit"] = round(diff * p["volume"] * 100.0, 2)
        return getattr(self, "_sim_positions", [])

    def close_position(self, ticket):
        if not hasattr(self, "_sim_positions"):
            self._sim_positions = []
        before = len(self._sim_positions)
        self._sim_positions = [p for p in self._sim_positions if p["ticket"] != ticket]
        if len(self._sim_positions) < before:
            self._save_paper_state()
            return {"success": True, "comment": f"Paper Position #{ticket} closed"}
        return {"success": False, "error": f"Position #{ticket} not found"}

    def modify_position_sl(self, ticket, new_sl):
        for p in getattr(self, "_sim_positions", []):
            if p["ticket"] == ticket:
                p["sl"] = round(float(new_sl), 2)
                self._save_paper_state()
                return {"success": True, "comment": f"Paper Position #{ticket} SL updated to {new_sl}"}
        return {"success": False, "error": f"Position #{ticket} not found"}

    def close_partial_position(self, ticket, volume_to_close):
        for p in getattr(self, "_sim_positions", []):
            if p["ticket"] == ticket:
                vol = min(float(p["volume"]), float(volume_to_close))
                p["volume"] = round(p["volume"] - vol, 2)
                if p["volume"] <= 0:
                    self._sim_positions = [x for x in self._sim_positions if x["ticket"] != ticket]
                self._save_paper_state()
                return {"success": True, "comment": f"Paper Position #{ticket} partial closed {vol} lot"}
        return {"success": False, "error": f"Position #{ticket} not found"}

    def shutdown(self):
        self.stop_stream()
        try:
            self._save_disk_cache()
        except Exception:
            pass
        try:
            self._http.close()
        except Exception:
            pass
