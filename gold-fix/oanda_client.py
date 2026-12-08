"""
oanda_client.py - Production OANDA v20 Practice REST + Streaming Data Source for XAU_USD

Features:
  - Secure env/.env credential loading with strict practice-only enforcement (enforce_practice=True default)
  - Secret redaction in all error strings and logs (never exposes OANDA_TOKEN)
  - Automatic account discovery via GET /v3/accounts (auto-select if 1 account, explicit error if >1)
  - Full timeframe candles (M1, M5, M15, M30, H1, H4, D1, W1) using completed candles (complete=true)
    plus explicit forming candle helper clearly marked incomplete/monitoring-only
  - OandaPricingStream: threaded OANDA streaming pricing + heartbeat monitor, automatic reconnect
    with exponential backoff + jitter, HTTP 429/5xx handling, duplicate & out-of-order rejection
  - Strict fail-closed quote validation: rejects missing, unparseable, future-dated, non-finite,
    or crossed/invalid bid-ask quotes (never fabricates system clock age=0)
  - Fail-closed account validation: returns available=False, trade_allowed=False when summary fails
  - Dynamic broker instrument metadata & verified position sizing (unit-to-lot + currency conversion)
"""
import json
import math
import os
import random
import threading
import time
from datetime import datetime, timezone

import requests

import alerts_telegram
import db_store
import gold_config as cfg

TF_TO_OANDA = {
    "M1": "M1",
    "M5": "M5",
    "M15": "M15",
    "M30": "M30",
    "H1": "H1",
    "H4": "H4",
    "D1": "D",
    "D": "D",
    "W1": "W",
    "W": "W",
}
TF_SECONDS = {
    "M1": 60,
    "M5": 300,
    "M15": 900,
    "M30": 1800,
    "H1": 3600,
    "H4": 14400,
    "D1": 86400,
    "D": 86400,
    "W1": 604800,
    "W": 604800,
}

REST_PRACTICE_URL = "https://api-fxpractice.oanda.com"
STREAM_PRACTICE_URL = "https://stream-fxpractice.oanda.com"


class OandaConfigError(RuntimeError):
    pass


def _redact_secret(text, secret=None):
    s = str(text or "")
    tok = str(secret or "")
    if tok and len(tok) >= 4:
        s = s.replace(tok, "***REDACTED***")
    return s


def _parse_iso_utc(ts_str):
    if not ts_str or not isinstance(ts_str, str):
        raise ValueError("Missing timestamp string")
    raw = ts_str.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    # OANDA nanosecond precision -> truncate sub-microsecond digits if > 6 fractional digits
    if "." in raw:
        head, tail = raw.split(".", 1)
        sign_idx = max(tail.find("+"), tail.find("-"))
        if sign_idx != -1:
            frac = tail[:sign_idx][:6]
            tz = tail[sign_idx:]
            raw = f"{head}.{frac}{tz}"
        else:
            raw = f"{head}.{tail[:6]}"
    dt = datetime.fromisoformat(raw)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def discover_accounts(token, session=None, base_url=REST_PRACTICE_URL, timeout=10):
    """Discover eligible OANDA practice accounts via GET /v3/accounts."""
    if not token:
        raise OandaConfigError("OANDA_TOKEN set nahi hai.")
    sess = session or requests.Session()
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    try:
        resp = sess.request("GET", f"{base_url}/v3/accounts", headers=headers, timeout=timeout)
        if resp.status_code == 401:
            raise OandaConfigError("OANDA 401 Unauthorized: token invalid ya expired hai.")
        resp.raise_for_status()
        payload = resp.json() or {}
        return [str(a.get("id")) for a in (payload.get("accounts") or []) if a.get("id")]
    except OandaConfigError:
        raise
    except Exception as e:
        raise OandaConfigError(f"OANDA account discovery failed: {_redact_secret(e, token)}") from None


class OandaPricingStream:
    """
    Thread-safe OANDA v20 Practice Streaming Pricing Client with:
      - HEARTBEAT timeout detection
      - Automatic exponential backoff + jitter reconnect
      - HTTP 429 / 5xx handling
      - Duplicate & out-of-order quote filtering
      - Graceful stop_stream()
    """

    def __init__(
        self,
        token,
        account_id,
        instrument="XAU_USD",
        stream_url=STREAM_PRACTICE_URL,
        session=None,
        heartbeat_timeout_sec=15.0,
        max_retries=None,
    ):
        self.token = token
        self.account_id = account_id
        self.instrument = instrument
        self.stream_url = stream_url
        self._session = session or requests.Session()
        self.heartbeat_timeout_sec = float(heartbeat_timeout_sec)
        self.max_retries = max_retries
        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._thread = None

        self._latest_quote = None
        self._last_quote_ts = 0.0
        self._last_heartbeat_ts = 0.0
        self._connected = False
        self._reconnect_attempts = 0
        self._disconnect_count = 0
        self._last_error = None
        self._quotes_accepted = 0
        self._quotes_rejected = 0

    def process_stream_line(self, line, now_ts=None):
        """Parse one NDJSON line (PRICE or HEARTBEAT); strictly validates timestamps and bid/ask."""
        if not line:
            return None
        if isinstance(line, bytes):
            line = line.decode("utf-8", errors="ignore")
        line = line.strip()
        if not line:
            return None
        try:
            msg = json.loads(line)
        except Exception:
            return None
        now = float(now_ts if now_ts is not None else time.time())
        mtype = str(msg.get("type") or "").upper()
        if mtype == "HEARTBEAT":
            with self._lock:
                self._last_heartbeat_ts = now
                self._connected = True
            return {"type": "HEARTBEAT", "time": now}
        if mtype == "PRICE" or ("bids" in msg and "asks" in msg):
            q = OandaV20Source.validate_price_payload(msg, now_ts=now, instrument=self.instrument)
            with self._lock:
                if q is None:
                    self._quotes_rejected += 1
                    return None
                if q["time_exact"] < self._last_quote_ts - 1e-6:
                    self._quotes_rejected += 1
                    return None
                if (
                    self._latest_quote is not None
                    and abs(q["time_exact"] - self._last_quote_ts) < 1e-6
                    and q["bid"] == self._latest_quote["bid"]
                    and q["ask"] == self._latest_quote["ask"]
                ):
                    return None  # Duplicate quote suppressed cleanly
                self._last_quote_ts = q["time_exact"]
                self._latest_quote = q
                self._last_heartbeat_ts = now
                self._connected = True
                self._quotes_accepted += 1
                return q
        return None

    def get_latest_quote(self):
        with self._lock:
            return dict(self._latest_quote) if self._latest_quote else None

    def health(self, now_ts=None):
        now = float(now_ts if now_ts is not None else time.time())
        with self._lock:
            hb_age = round(now - self._last_heartbeat_ts, 2) if self._last_heartbeat_ts > 0 else None
            hb_stale = bool(hb_age is not None and hb_age > self.heartbeat_timeout_sec)
            return {
                "connected": bool(self._connected and not hb_stale),
                "heartbeat_age_sec": hb_age,
                "heartbeat_timeout_sec": self.heartbeat_timeout_sec,
                "heartbeat_stale": hb_stale,
                "reconnect_attempts": self._reconnect_attempts,
                "disconnect_count": self._disconnect_count,
                "quotes_accepted": self._quotes_accepted,
                "quotes_rejected": self._quotes_rejected,
                "last_error": self._last_error,
            }

    def run_loop(self):
        attempt = 0
        url = f"{self.stream_url}/v3/accounts/{self.account_id}/pricing/stream"
        headers = {"Authorization": f"Bearer {self.token}"}
        params = {"instruments": self.instrument}
        while not self._stop_event.is_set():
            try:
                with self._session.get(url, headers=headers, params=params, stream=True, timeout=20) as resp:
                    if resp.status_code == 401:
                        with self._lock:
                            self._last_error = "OANDA Stream 401 Unauthorized"
                            self._connected = False
                        break
                    if resp.status_code in (429, 500, 502, 503, 504):
                        raise RuntimeError(f"OANDA Stream HTTP {resp.status_code}")
                    resp.raise_for_status()
                    with self._lock:
                        self._connected = True
                        self._last_heartbeat_ts = time.time()
                        self._last_error = None
                    attempt = 0
                    for raw_line in resp.iter_lines():
                        if self._stop_event.is_set():
                            break
                        self.process_stream_line(raw_line)
                        if self._last_heartbeat_ts > 0 and (time.time() - self._last_heartbeat_ts) > self.heartbeat_timeout_sec:
                            raise TimeoutError("Stream heartbeat timeout")
            except Exception as e:
                with self._lock:
                    self._connected = False
                    self._disconnect_count += 1
                    self._reconnect_attempts += 1
                    self._last_error = _redact_secret(e, self.token)
                attempt += 1
                if self.max_retries is not None and attempt > self.max_retries:
                    break
                delay = min(60.0, 1.5 * (2 ** min(attempt - 1, 5))) + random.uniform(0.0, 0.5)
                self._stop_event.wait(delay)

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self.run_loop, name="oanda-pricing-stream", daemon=True)
        self._thread.start()

    def stop(self, timeout=3.0):
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)
        with self._lock:
            self._connected = False


class OandaV20Source:
    name = "OANDA v20 Practice (XAU_USD)"
    is_demo = True
    is_delayed = False
    candles_delayed = False
    is_realtime_verified = True
    live_broker_verified = False
    feed_classification = "PAPER"
    source_class = "VERIFIED_OANDA_PRACTICE"
    is_proxy = False
    data_quality = "oanda_v20"

    def __init__(
        self,
        token=None,
        account_id=None,
        env=None,
        instrument=None,
        session=None,
        enforce_practice=True,
        enable_stream=False,
    ):
        self.token = (token if token is not None else os.environ.get("OANDA_TOKEN", "")).strip()
        self.env = (env or os.environ.get("OANDA_ENV") or getattr(cfg, "OANDA_ENV", "practice")).strip().lower()
        if enforce_practice and self.env != "practice":
            raise OandaConfigError(
                f"Practice-only enforcement active: OANDA_ENV='{self.env}' rejected (sirf 'practice' allowed)."
            )
        if not self.token:
            raise OandaConfigError("OANDA_TOKEN .env ya environment variables mein set nahi hai.")

        self.instrument = instrument or getattr(cfg, "OANDA_INSTRUMENT", "XAU_USD")
        self.symbol = self.instrument
        self.base_url = REST_PRACTICE_URL
        self.is_demo = (self.env != "live")
        self.live_broker_verified = False
        self.feed_classification = "PAPER"
        self.source_class = "VERIFIED_OANDA_PRACTICE"
        self._http = session or requests.Session()
        self._instrument_meta = None
        self._account_currency = "USD"
        self._consecutive_failures = 0
        self._last_latency_ms = None
        self._error_count = 0
        self._last_account_error = None
        self._last_quote_ts = 0.0
        self._last_quote_tuple = None
        self._stream = None

        raw_acct = (account_id if account_id is not None else os.environ.get("OANDA_ACCOUNT_ID", "")).strip()
        if not raw_acct:
            discovered = discover_accounts(self.token, session=self._http, base_url=self.base_url)
            if len(discovered) == 1:
                raw_acct = discovered[0]
            elif len(discovered) > 1:
                raise OandaConfigError(
                    f"Multiple OANDA practice accounts found ({', '.join(discovered)}). "
                    "Set explicit OANDA_ACCOUNT_ID in .env."
                )
            else:
                raise OandaConfigError("No active OANDA practice accounts returned by /v3/accounts.")
        self.account_id = raw_acct

        self.fetch_instrument_details()
        if enable_stream:
            self.start_stream()

    def _request(self, method, path, params=None):
        url = f"{self.base_url}{path}"
        headers = {"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"}
        last_err = None
        for attempt in range(3):
            t0 = time.time()
            try:
                resp = self._http.request(method, url, headers=headers, params=params, timeout=10)
                self._last_latency_ms = round((time.time() - t0) * 1000.0, 1)
                if resp.status_code == 401:
                    raise OandaConfigError("OANDA 401 Unauthorized: token invalid ya expired hai.")
                if resp.status_code in (429, 500, 502, 503, 504):
                    delay = 0.4 * (2 ** attempt) + random.uniform(0.0, 0.25)
                    time.sleep(min(delay, 3.0))
                    last_err = RuntimeError(f"OANDA HTTP {resp.status_code}")
                    continue
                resp.raise_for_status()
                self._consecutive_failures = 0
                return resp.json()
            except OandaConfigError:
                self._error_count += 1
                raise
            except Exception as e:
                last_err = e
                self._error_count += 1
                time.sleep(0.3 * (2 ** attempt))
        self._consecutive_failures += 1
        redacted = _redact_secret(last_err, self.token)
        if self._consecutive_failures >= 3:
            alerts_telegram.send_alert(f"OANDA data failure x{self._consecutive_failures}: {redacted}")
        raise RuntimeError(f"OANDA request failed: {redacted}")

    def fetch_instrument_details(self):
        data = self._request(
            "GET",
            f"/v3/accounts/{self.account_id}/instruments",
            params={"instruments": self.instrument},
        )
        insts = data.get("instruments") or []
        if not insts:
            raise OandaConfigError(f"Instrument {self.instrument} OANDA practice account par available nahi hai.")
        ins = insts[0]
        pip_loc = int(ins.get("pipLocation", -2))
        prec = int(ins.get("displayPrecision", 2))
        min_size = float(ins.get("minimumTradeSize", 1))
        units_prec = int(ins.get("tradeUnitsPrecision", 0))
        max_units = float(ins.get("maximumOrderUnits", 10000))
        margin_rate = float(ins.get("marginRate", 0.05) or 0.05)
        self._instrument_meta = {
            "instrument": self.instrument,
            "pip_location": pip_loc,
            "digits": prec,
            "point": 10.0 ** pip_loc,
            "tick_size": 10.0 ** (-prec),
            "tick_value": 10.0 ** (-prec) * 100.0,  # 100 oz per standard lot
            "units_per_lot": 100.0,
            "volume_min": max(0.01, min_size / 100.0),
            "volume_step": 0.01,
            "volume_max": max(1.0, max_units / 100.0),
            "minimum_trade_size": min_size,
            "maximum_order_units": max_units,
            "trade_units_precision": units_prec,
            "margin_rate": margin_rate,
            "trade_allowed": True,
        }
        return self._instrument_meta

    def get_symbol_info(self):
        return dict(self._instrument_meta) if self._instrument_meta else self.fetch_instrument_details()

    def get_account(self):
        """Strict fail-closed OANDA account summary reader (never fabricates fallback balance)."""
        try:
            data = self._request("GET", f"/v3/accounts/{self.account_id}/summary")
            acct = data.get("account") or {}
            bal = acct.get("balance")
            if bal is None:
                raise ValueError("Account summary missing balance")
            bal_f = float(bal)
            eq_f = float(acct.get("NAV", bal_f))
            margin_rate = float(acct.get("marginRate", (self._instrument_meta or {}).get("margin_rate", 0.05)) or 0.05)
            lev = max(1, int(round(1.0 / margin_rate)))
            currency = str(acct.get("currency") or "USD").upper()
            self._account_currency = currency
            self._last_account_error = None
            return {
                "available": True,
                "is_demo_account": True,
                "currency": currency,
                "balance": bal_f,
                "equity": eq_f,
                "margin_free": float(acct.get("marginAvailable", eq_f)),
                "margin_rate": margin_rate,
                "leverage": lev,
                "trade_allowed": True,
                "error": None,
            }
        except Exception as e:
            err = _redact_secret(e, self.token)
            self._last_account_error = err
            return {
                "available": False,
                "is_demo_account": True,
                "currency": None,
                "balance": None,
                "equity": None,
                "margin_free": None,
                "margin_rate": None,
                "leverage": None,
                "trade_allowed": False,
                "error": err,
            }

    @staticmethod
    def validate_price_payload(p, now_ts=None, instrument="XAU_USD"):
        """Strictly parse OANDA pricing payload; returns None on invalid/missing/future/crossed quote."""
        if not isinstance(p, dict):
            return None
        bids = p.get("bids") or []
        asks = p.get("asks") or []
        if not bids or not asks:
            return None
        try:
            bid = float(bids[0]["price"])
            ask = float(asks[0]["price"])
        except Exception:
            return None
        if not (math.isfinite(bid) and math.isfinite(ask)) or bid <= 0 or ask <= 0 or ask <= bid:
            return None
        t_str = p.get("time")
        try:
            dt = _parse_iso_utc(t_str)
        except Exception:
            return None
        now = float(now_ts if now_ts is not None else time.time())
        ts_exact = dt.timestamp()
        if ts_exact > now + 5.0:
            return None  # Reject future-dated source timestamps
        age = max(0.0, now - ts_exact)
        max_age = float(getattr(cfg, "MAX_TICK_AGE_SEC", 180))
        return {
            "symbol": instrument,
            "bid": bid,
            "ask": ask,
            "spread": round(ask - bid, 4),
            "time": int(ts_exact),
            "time_exact": ts_exact,
            "source_time_iso": dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "age_sec": round(age, 2),
            "is_stale": bool(age > max_age),
            "tradeable": bool(p.get("tradeable", True)),
            "source_class": "VERIFIED_OANDA_PRACTICE",
        }

    def get_tick(self, reject_stale=False, reject_non_tradeable=False):
        """
        Return latest validated quote (from active stream if healthy, else REST /pricing).
        Rejects missing, unparseable, future-dated, out-of-order, or invalid bid/ask quotes.
        """
        if self._stream is not None:
            sq = self._stream.get_latest_quote()
            sh = self._stream.health()
            if sq is not None and not sh.get("heartbeat_stale"):
                age_now = max(0.0, time.time() - float(sq["time_exact"]))
                sq["age_sec"] = round(age_now, 2)
                sq["is_stale"] = bool(age_now > float(getattr(cfg, "MAX_TICK_AGE_SEC", 180)))
                if (reject_stale and sq["is_stale"]) or (reject_non_tradeable and not sq["tradeable"]):
                    return None
                return sq

        data = self._request("GET", f"/v3/accounts/{self.account_id}/pricing", params={"instruments": self.instrument})
        prices = data.get("prices") or []
        if not prices:
            return None
        q = self.validate_price_payload(prices[0], instrument=self.instrument)
        if q is None:
            return None
        if q["time_exact"] < self._last_quote_ts - 1e-6:
            return None  # Reject out-of-order timestamp
        self._last_quote_ts = q["time_exact"]
        self._last_quote_tuple = (q["time_exact"], q["bid"], q["ask"])
        if reject_stale and q["is_stale"]:
            return None
        if reject_non_tradeable and not q["tradeable"]:
            return None
        return q

    def calculate_position_size(self, risk_usd, sl_distance, price, conversion_rate=1.0):
        """Broker-verified XAU_USD position sizing using fetched OANDA instrument metadata."""
        info = self.get_symbol_info()
        acct = self.get_account()
        if not acct.get("available") or not acct.get("trade_allowed"):
            return {"valid": False, "units": 0, "lots": 0.0, "risk_usd": None, "reason": acct.get("error") or "Account unavailable"}
        if sl_distance is None or sl_distance <= 0 or conversion_rate <= 0:
            return {"valid": False, "units": 0, "lots": 0.0, "risk_usd": None, "reason": "Invalid SL distance or FX conversion rate"}

        risk_per_unit = float(sl_distance) * float(conversion_rate)
        raw_units = float(risk_usd) / risk_per_unit
        prec = int(info.get("trade_units_precision", 0) or 0)
        factor = 10 ** prec
        units = math.floor(raw_units * factor) / float(factor)
        if prec == 0:
            units = int(units)

        min_u = float(info.get("minimum_trade_size", 1.0))
        max_u = float(info.get("maximum_order_units", 10000.0))
        if units < min_u:
            min_risk = round(min_u * risk_per_unit, 2)
            return {
                "valid": False,
                "units": 0,
                "lots": 0.0,
                "risk_usd": min_risk,
                "reason": f"Minimum trade size ({min_u} units) risk ${min_risk:.2f} exceeds permitted risk ${float(risk_usd):.2f}",
            }
        units = min(units, max_u)
        cap_lot = getattr(cfg, "MAX_LOT_CAP", None)
        if cap_lot is not None and float(cap_lot) > 0:
            units = min(units, float(cap_lot) * float(info.get("units_per_lot", 100.0)))
            if prec == 0:
                units = int(units)
        actual_risk = round(float(units) * risk_per_unit, 2)
        lots = round(float(units) / float(info.get("units_per_lot", 100.0)), 4)
        margin_req = round(float(units) * float(price) * float(info.get("margin_rate", 0.05)) / max(float(conversion_rate), 1e-6), 2)
        return {
            "valid": True,
            "units": units,
            "lots": lots,
            "risk_usd": actual_risk,
            "margin_required": margin_req,
            "currency": acct.get("currency", "USD"),
            "reason": "Position size OK",
        }

    def start_stream(self):
        if self._stream is None:
            self._stream = OandaPricingStream(
                self.token,
                self.account_id,
                instrument=self.instrument,
                session=self._http,
            )
        self._stream.start()
        return self._stream

    def stop_stream(self):
        if self._stream is not None:
            self._stream.stop()

    def stream_health(self):
        if self._stream is None:
            return {"connected": False, "mode": "REST_POLLING", "latency_ms": self._last_latency_ms, "error_count": self._error_count}
        h = self._stream.health()
        h["mode"] = "STREAMING"
        h["latency_ms"] = self._last_latency_ms
        h["error_count"] = self._error_count
        return h

    @staticmethod
    def _parse_oanda_candles(candles_m, candles_ba=None, include_incomplete=False):
        ba_by_time = {c.get("time"): c for c in (candles_ba or [])}
        out = {"time": [], "open": [], "high": [], "low": [], "close": [], "vol": [], "spread": []}
        seen = set()
        for c in candles_m:
            is_comp = bool(c.get("complete", False))
            if not include_incomplete and not is_comp:
                continue
            ts_str = c.get("time", "")
            try:
                ts = int(_parse_iso_utc(ts_str).timestamp())
            except Exception:
                continue
            if ts in seen:
                continue
            seen.add(ts)
            mid = c.get("mid") or {}
            if not all(k in mid for k in ("o", "h", "l", "c")):
                continue
            try:
                o_v, h_v, l_v, c_v = float(mid["o"]), float(mid["h"]), float(mid["l"]), float(mid["c"])
            except Exception:
                continue
            if not all(math.isfinite(x) and x > 0 for x in (o_v, h_v, l_v, c_v)):
                continue
            sp = None
            ba = ba_by_time.get(ts_str)
            if ba and ba.get("ask") and ba.get("bid"):
                sp = round(float(ba["ask"]["c"]) - float(ba["bid"]["c"]), 4)
            out["time"].append(ts)
            out["open"].append(o_v)
            out["high"].append(h_v)
            out["low"].append(l_v)
            out["close"].append(c_v)
            out["vol"].append(float(c.get("volume", 0.0)))
            out["spread"].append(sp)
        return out

    def get_forming_candle(self, tf="M15"):
        """Explicit monitoring-only incomplete candle; strictly separated from confirmed closed candles."""
        gran = TF_TO_OANDA.get(tf)
        if not gran:
            return None
        try:
            m_data = self._request("GET", f"/v3/instruments/{self.instrument}/candles", params={"granularity": gran, "price": "M", "count": 2})
            for c in reversed(m_data.get("candles") or []):
                if not c.get("complete", False):
                    mid = c.get("mid") or {}
                    return {
                        "complete": False,
                        "is_forming": True,
                        "tf": tf,
                        "time": int(_parse_iso_utc(c["time"]).timestamp()),
                        "open": float(mid["o"]),
                        "high": float(mid["h"]),
                        "low": float(mid["l"]),
                        "close": float(mid["c"]),
                        "vol": float(c.get("volume", 0.0)),
                    }
        except Exception:
            return None
        return None

    def get_rates(self, tf, n=300, symbol=None):
        if symbol and symbol not in (self.instrument, "XAUUSD", "XAU_USD"):
            return None
        gran = TF_TO_OANDA.get(tf)
        if not gran:
            return None
        cached = db_store.load_candles(self.instrument, tf, limit=max(n, 500))
        params = {"granularity": gran, "price": "M"}
        if cached and cached.get("time"):
            last_t = cached["time"][-1]
            if (time.time() - last_t) < TF_SECONDS.get(tf, 900) and len(cached["time"]) >= n:
                return {k: cached[k][-n:] for k in cached}
            params["from"] = datetime.fromtimestamp(last_t + 1, tz=timezone.utc).isoformat().replace("+00:00", "Z")
        else:
            params["count"] = min(5000, max(int(n), 300))

        m_data = self._request("GET", f"/v3/instruments/{self.instrument}/candles", params=params)
        ba_params = dict(params, price="BA")
        try:
            ba_data = self._request("GET", f"/v3/instruments/{self.instrument}/candles", params=ba_params)
        except Exception:
            ba_data = {"candles": []}

        parsed = self._parse_oanda_candles(m_data.get("candles") or [], ba_data.get("candles") or [])
        if parsed["time"]:
            db_store.save_candles(self.instrument, tf, parsed)
            merged = db_store.load_candles(self.instrument, tf, limit=max(n, 500))
            if merged and merged.get("time"):
                return {k: merged[k][-n:] for k in merged}
        if cached and cached.get("time"):
            return {k: cached[k][-n:] for k in cached}
        return parsed if parsed["time"] else None

    def calc_margin(self, side, lot, price):
        acct = self.get_account()
        if not acct.get("available") or acct.get("leverage") is None:
            return None
        lev = max(1, int(acct["leverage"]))
        return round((lot * 100.0 * price) / lev, 2)

    def find_optional(self, candidates):
        return None

    def get_open_positions(self):
        return []

    def shutdown(self):
        self.stop_stream()
        try:
            self._http.close()
        except Exception:
            pass
