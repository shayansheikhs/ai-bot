"""
MT5 Client - mexc_client.py ka MetaTrader 5 version.

Do data sources:
  * MT5Source   : asli MetaTrader5 terminal se live data (sirf Windows, terminal chalna zaroori)
  * DemoSource  : synthetic gold data - logic test karne ke liye (kisi bhi OS par)

Rules (mexc_client jaisi):
  - Fail closed: data na mile to None, kabhi fake price nahi.
  - Sirf CLOSED candles dete hain (forming candle hata di jati hai).
"""
import json
from datetime import datetime, timezone
import os
import random
import math
import time
import requests

import gold_config as cfg

import threading

MT5_LOCK = threading.RLock()  # MetaTrader5 python lib thread-safe nahi: scan thread + live-bar/HTTP threads ek ek kar ke


class _LockedMT5:
    """mt5 module ka thin wrapper: har function call MT5_LOCK ke andar (constants waise hi)."""
    def __init__(self, mod):
        self._mod = mod

    def __getattr__(self, name):
        v = getattr(self._mod, name)
        if callable(v) and not isinstance(v, type):
            def locked(*a, **k):
                with MT5_LOCK:
                    return v(*a, **k)
            return locked
        return v


try:
    import MetaTrader5 as _mt5_raw  # pip install MetaTrader5  (Windows only)
    mt5 = _LockedMT5(_mt5_raw)
except Exception:  # Linux/Mac ya install nahi
    mt5 = None

RC_PLACED, RC_DONE, RC_DONE_PARTIAL, RC_TIMEOUT, RC_INVALID_FILL = 10008, 10009, 10010, 10012, 10030


def _rc(name, default):
    return getattr(mt5, name, default) if mt5 is not None else default


def _send_ok(res, pending=False):
    """DONE aur DONE_PARTIAL (aur pending ke liye PLACED) success hain - partial fill ko fail samajh kar dobara entry na ho."""
    if not res:
        return False
    ok = {_rc("TRADE_RETCODE_DONE", RC_DONE), _rc("TRADE_RETCODE_DONE_PARTIAL", RC_DONE_PARTIAL)}
    if pending:
        ok.add(_rc("TRADE_RETCODE_PLACED", RC_PLACED))
    return res.retcode in ok


def normalize_volume(lot, step, vmin, vmax):
    """Lot ko broker ke volume_step par floor karo; min se kam ho to 0 (invalid)."""
    step = float(step or 0.01)
    v = math.floor(float(lot) / step + 1e-9) * step
    v = round(min(v, float(vmax or v)), 8)
    return v if v >= float(vmin or step) - 1e-9 else 0.0


def min_stop_distance(info):
    """Broker ka stops/freeze level (price units) + config buffer."""
    lvl = max(int(getattr(info, "trade_stops_level", 0) or 0), int(getattr(info, "trade_freeze_level", 0) or 0))
    return lvl * float(getattr(info, "point", 0.01) or 0.01) + float(getattr(cfg, "STOPS_LEVEL_BUFFER_USD", 0.0))


TF_MINUTES = {"M1": 1, "M5": 5, "M15": 15, "H1": 60, "H4": 240, "D1": 1440}


def broker_time_to_utc(t, broker_offset_sec):
    """MT5 candle/tick time broker server time hota hai (e.g. UTC+2/+3). Asli UTC epoch mein badlo."""
    return int(t) - int(broker_offset_sec or 0)


def resample_by_clock(src, minutes):
    """Candles ko asli clock buckets (e.g. 4H = 00,04,08.. UTC) par group karta hai, count par nahi."""
    sec = minutes * 60
    keys = ("time", "open", "high", "low", "close", "vol")
    out = {k: [] for k in keys}
    cur = None
    for i, t in enumerate(src["time"]):
        b = (int(t) // sec) * sec
        if cur != b:
            cur = b
            out["time"].append(b); out["open"].append(src["open"][i]); out["high"].append(src["high"][i])
            out["low"].append(src["low"][i]); out["close"].append(src["close"][i]); out["vol"].append(src["vol"][i])
        else:
            out["high"][-1] = max(out["high"][-1], src["high"][i])
            out["low"][-1] = min(out["low"][-1], src["low"][i])
            out["close"][-1] = src["close"][i]
            out["vol"][-1] += src["vol"][i]
    return out


def _to_dict(rates, broker_offset_sec=0):
    """numpy structured array -> dict of lists. Time hamesha asli UTC mein."""
    return {
        "time": [broker_time_to_utc(r["time"], broker_offset_sec) for r in rates],
        "open": [float(r["open"]) for r in rates],
        "high": [float(r["high"]) for r in rates],
        "low": [float(r["low"]) for r in rates],
        "close": [float(r["close"]) for r in rates],
        "vol": [float(r["tick_volume"]) for r in rates],
    }


class MT5Source:
    data_quality = "broker_live"
    is_delayed = False
    candles_delayed = False
    is_realtime_verified = True
    live_broker_verified = True
    feed_classification = "LIVE_BROKER"
    is_proxy = False
    name = "MT5"

    def __init__(self, login=None, password=None, server=None, path=None):
        if mt5 is None:
            raise RuntimeError(
                "MetaTrader5 package nahi mila. Windows par 'pip install MetaTrader5' chalayein."
            )
        kw = {}
        if path:
            kw["path"] = path
        if login:
            kw.update(login=int(login), password=password, server=server)
        if not mt5.initialize(**kw):
            raise RuntimeError(f"MT5 initialize fail: {mt5.last_error()}  (terminal khula aur login hai?)")
        self.tf = {
            "M1": mt5.TIMEFRAME_M1,
            "M5": mt5.TIMEFRAME_M5,
            "M15": mt5.TIMEFRAME_M15,
            "H1": mt5.TIMEFRAME_H1,
            "H4": mt5.TIMEFRAME_H4,
            "D1": mt5.TIMEFRAME_D1
        }
        self.symbol = self._find_symbol(cfg.SYMBOL, cfg.SYMBOL_CANDIDATES)
        if not self.symbol:
            raise RuntimeError("Gold symbol nahi mila. Market Watch mein gold ka exact naam dekh kar gold_config.SYMBOL set karein.")
        mt5.symbol_select(self.symbol, True)
        off = self._init_broker_offset()
        self.broker_offset_known = off is not None
        self.broker_offset_sec = off or 0
        self._offset_checked_at = time.time()

    def _init_broker_offset(self):
        if cfg.BROKER_UTC_OFFSET_HOURS is not None:
            return cfg.BROKER_UTC_OFFSET_HOURS * 3600
        t = mt5.symbol_info_tick(self.symbol)
        if t and t.time > 0:
            diff_sec = int(t.time) - time.time()
            # Broker offset sirf tab nikalta hai jab tick recent ho (market pause ke purane tick ko timezone na maanein)
            if diff_sec > -7200:
                est_hours = round(diff_sec / 3600)
                if -1 <= est_hours <= 14:
                    return est_hours * 3600
        return None  # market band / tick purana: offset maloom nahi (fail closed, refresh baad mein)

    def refresh_broker_offset(self, force=False):
        """Har OFFSET_REFRESH_SEC baad fresh tick se offset dobara nikalo (DST change / weekend start)."""
        if cfg.BROKER_UTC_OFFSET_HOURS is not None:
            return
        if not force and time.time() - getattr(self, "_offset_checked_at", 0) < getattr(cfg, "OFFSET_REFRESH_SEC", 600):
            return
        t = mt5.symbol_info_tick(self.symbol)
        if not t or t.time <= 0:
            return
        diff = int(t.time) - time.time()
        est = round(diff / 3600)
        # sirf tab jab tick waqai taaza ho (diff poore ghante ke 5 min ke andar)
        if -1 <= est <= 14 and abs(diff - est * 3600) <= 300:
            self._offset_checked_at = time.time()
            if not getattr(self, "broker_offset_known", False) or est * 3600 != self.broker_offset_sec:
                self.broker_offset_sec = est * 3600
                self.broker_offset_known = True

    @staticmethod
    def _get_filling_mode(info):
        if info and hasattr(info, "filling_mode"):
            if info.filling_mode & 2:
                return mt5.ORDER_FILLING_IOC
            elif info.filling_mode & 1:
                return mt5.ORDER_FILLING_FOK
        return mt5.ORDER_FILLING_RETURN

    @staticmethod
    def _find_symbol(preferred, candidates):
        names = [preferred] if preferred else list(candidates)
        for n in names:
            if n and mt5.symbol_info(n) is not None:
                return n
        # fallback: koi bhi symbol jis mein XAU ya GOLD ho
        allsyms = mt5.symbols_get() or []
        for s in allsyms:
            if "XAUUSD" in s.name.upper() or s.name.upper().startswith("GOLD"):
                return s.name
        return None

    def find_optional(self, candidates):
        for n in candidates:
            if mt5.symbol_info(n) is not None:
                mt5.symbol_select(n, True)
                return n
        return None

    def get_rates(self, tf, n, symbol=None):
        """Closed candles. Aakhri (forming) candle drop hoti hai."""
        sym = symbol or self.symbol
        rates = mt5.copy_rates_from_pos(sym, self.tf[tf], 0, n + 1)
        if rates is None or len(rates) < 30:
            return None
        return _to_dict(rates[:-1], self.broker_offset_sec)

    def get_forming_bar(self, tf):
        """Chart ke liye abhi bann rahi candle (live). Time UTC (broker offset minus) - get_rates jaisa."""
        r = mt5.copy_rates_from_pos(self.symbol, self.tf[tf], 0, 1)
        t = mt5.symbol_info_tick(self.symbol)
        if r is None or len(r) < 1:
            return None
        b = r[0]
        bid = float(t.bid) if t is not None and t.bid > 0 else float(b["close"])
        return {"time": broker_time_to_utc(b["time"], self.broker_offset_sec), "open": float(b["open"]),
                "high": max(float(b["high"]), bid), "low": min(float(b["low"]), bid), "close": bid,
                "bid": bid, "ask": float(t.ask) if t is not None else None}

    def get_tick(self):
        self.refresh_broker_offset()
        t = mt5.symbol_info_tick(self.symbol)
        if t is None or t.bid <= 0 or t.ask <= 0:
            return None
        if not getattr(self, "broker_offset_known", True) and getattr(cfg, "REQUIRE_BROKER_OFFSET", True):
            # Offset nahi pata to candle/session times ghalat honge: age None => Agent 4 fail closed
            return {"bid": float(t.bid), "ask": float(t.ask), "time": int(t.time), "age_sec": None}
        # Tick time broker-server time mein hota hai. Fixed broker offset use karein taake stale tick detect ho sake.
        age = max(0, int(time.time() + self.broker_offset_sec - int(t.time)))
        return {"bid": float(t.bid), "ask": float(t.ask), "time": int(t.time), "age_sec": age}

    def get_symbol_info(self):
        i = mt5.symbol_info(self.symbol)
        if i is None:
            return None
        return {
            "point": i.point,
            "digits": i.digits,
            "tick_size": i.trade_tick_size,
            "tick_value": i.trade_tick_value,
            "contract_size": i.trade_contract_size,
            "volume_min": i.volume_min,
            "volume_max": i.volume_max,
            "volume_step": i.volume_step,
            "spread_points": i.spread,
            "stops_level": int(getattr(i, "trade_stops_level", 0) or 0),
            "freeze_level": int(getattr(i, "trade_freeze_level", 0) or 0),
            "trade_allowed": i.trade_mode != mt5.SYMBOL_TRADE_MODE_DISABLED,
        }

    def get_account(self):
        a = mt5.account_info()
        if a is None:
            return None
        demo_mode = getattr(mt5, "ACCOUNT_TRADE_MODE_DEMO", 0)
        return {"balance": float(a.balance), "equity": float(a.equity), "leverage": int(a.leverage),
                "currency": a.currency, "is_demo_account": getattr(a, "trade_mode", None) == demo_mode}

    def get_today_realized_pnl(self):
        """Aaj (UTC) ke is desk (MAGIC_NUMBER) ke closed deals ka asli P/L broker history se.
        Returns (pnl_usd, loss_count, consecutive_losses). Error par exception (caller fail-closed)."""
        from datetime import datetime as _dt, timezone as _tz
        now = _dt.now(_tz.utc)
        start_utc = _dt(now.year, now.month, now.day, tzinfo=_tz.utc).timestamp()
        # history_deals_get broker time leta hai
        frm = _dt.fromtimestamp(start_utc + self.broker_offset_sec, tz=_tz.utc).replace(tzinfo=None)
        to = _dt.fromtimestamp(time.time() + self.broker_offset_sec + 3600, tz=_tz.utc).replace(tzinfo=None)
        deals = mt5.history_deals_get(frm, to)
        if deals is None:
            raise RuntimeError(f"history_deals_get fail: {mt5.last_error()}")
        out_entry = getattr(mt5, "DEAL_ENTRY_OUT", 1)
        pnl, losses, consec = 0.0, 0, 0
        for d in sorted(deals, key=lambda x: x.time):
            if getattr(d, "magic", 0) != cfg.MAGIC_NUMBER or getattr(d, "entry", None) != out_entry:
                continue
            p = float(d.profit) + float(getattr(d, "commission", 0.0)) + float(getattr(d, "swap", 0.0))
            pnl += p
            if p < 0:
                losses += 1; consec += 1
            elif p > 0:
                consec = 0
        return round(pnl, 2), losses, consec

    def calc_margin(self, side, lot, price):
        typ = mt5.ORDER_TYPE_BUY if side == "BUY" else mt5.ORDER_TYPE_SELL
        m = mt5.order_calc_margin(typ, self.symbol, lot, price)
        return float(m) if m is not None else None

    def broker_utc_offset_hours(self):
        """Tick time broker-server time hota hai; asli UTC se farq nikalta hai (sirf info ke liye)."""
        return round(self.broker_offset_sec / 3600)

    def execute_order(self, side, lot, sl, tp, comment=cfg.TRADE_COMMENT):
        if not sl or float(sl) <= 0.0:
            return {"success": False, "error": "STRICT RISK RULE: Stop Loss (SL) laazmi hona chahiye! Bina SL trade lagana strictly block hai."}
        if not lot or float(lot) <= 0.0:
            return {"success": False, "error": "STRICT RISK RULE: Lot size invalid!"}
        info = mt5.symbol_info(self.symbol)
        if info is None:
            return {"success": False, "error": f"Symbol {self.symbol} broker terminal par nahi mila"}
        if not info.visible:
            mt5.symbol_select(self.symbol, True)
        
        tick = mt5.symbol_info_tick(self.symbol)
        if not tick:
            return {"success": False, "error": "Broker se live tick rate nahi mil raha"}
        
        order_type = mt5.ORDER_TYPE_BUY if side == "BUY" else mt5.ORDER_TYPE_SELL
        price = tick.ask if side == "BUY" else tick.bid
        digits = info.digits

        lot = normalize_volume(lot, info.volume_step, info.volume_min, info.volume_max)
        if lot <= 0:
            return {"success": False, "error": "Lot broker ke volume_step/min ke mutabiq invalid"}
        md = min_stop_distance(info)
        if (side == "BUY" and not float(sl) <= tick.bid - md) or (side == "SELL" and not float(sl) >= tick.ask + md):
            return {"success": False, "error": f"SL {sl} broker stops level ({md:.2f}) ke andar / galat taraf"}
        if tp and ((side == "BUY" and not float(tp) >= tick.bid + md) or (side == "SELL" and not float(tp) <= tick.ask - md)):
            return {"success": False, "error": f"TP {tp} broker stops level ({md:.2f}) ke andar / galat taraf"}

        filling = self._get_filling_mode(info)
        req = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": self.symbol,
            "volume": float(lot),
            "type": order_type,
            "price": round(price, digits),
            "sl": round(float(sl), digits) if sl else 0.0,
            "tp": round(float(tp), digits) if tp else 0.0,
            "deviation": int(getattr(cfg, "SLIPPAGE_MAX_POINTS", 30)),
            "magic": cfg.MAGIC_NUMBER,
            "comment": comment,
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": filling,
        }

        res = mt5.order_send(req)
        # Broker agar filling mode reject kare (TRADE_RETCODE_INVALID_FILL = 10030), sirf tab alternative filling try karein.
        # Timeout ya invalid stops par retry nahi karna chahiye taake duplicate positions na banein!
        invalid_fill_code = getattr(mt5, "TRADE_RETCODE_INVALID_FILL", 10030)
        if res and res.retcode == invalid_fill_code:
            for alt_fill in (mt5.ORDER_FILLING_IOC, mt5.ORDER_FILLING_FOK, mt5.ORDER_FILLING_RETURN):
                if alt_fill != filling:
                    req["type_filling"] = alt_fill
                    res = mt5.order_send(req)
                    if _send_ok(res):
                        break

        if not _send_ok(res) and (res is None or res.retcode == _rc("TRADE_RETCODE_TIMEOUT", RC_TIMEOUT)):
            # Jawab nahi aaya: order shayad lag chuka ho. Retry se pehle broker positions check (duplicate se bachao)
            found = self._find_recent_position(side, comment)
            if found is not None:
                return {"success": True, "order": found.ticket, "price": float(found.price_open),
                        "volume": float(found.volume), "comment": f"Order #{found.ticket} (timeout ke baad mila)"}
        if _send_ok(res):
            partial = res.retcode == _rc("TRADE_RETCODE_DONE_PARTIAL", RC_DONE_PARTIAL)
            return {
                "success": True,
                "order": res.order,
                "price": res.price,
                "volume": res.volume,
                "partial": partial,
                "comment": f"Order #{res.order} {'PARTIAL ' if partial else ''}Executed @ {res.price} ({res.volume} lot)"
            }
        else:
            ret_msg = res.comment if res else str(mt5.last_error())
            return {"success": False, "error": f"Broker error ({res.retcode if res else 'N/A'}): {ret_msg}"}

    def _find_recent_position(self, side, comment, max_age_sec=120):
        want = mt5.ORDER_TYPE_BUY if side == "BUY" else mt5.ORDER_TYPE_SELL
        now_b = time.time() + self.broker_offset_sec
        for p in mt5.positions_get(symbol=self.symbol) or []:
            if (getattr(p, "magic", 0) == cfg.MAGIC_NUMBER and p.type == want
                    and abs(now_b - int(getattr(p, "time", 0))) <= max_age_sec):
                return p
        return None

    def place_limit_order(self, side, lot, price, sl, tp, expiry_min=45, comment=cfg.TRADE_COMMENT):
        """Asli MT5 pending BUY/SELL LIMIT order, expiry ke saath (broker time)."""
        if not sl or float(sl) <= 0.0 or not lot or float(lot) <= 0.0 or not price:
            return {"success": False, "error": "Limit order: SL/lot/price invalid"}
        info = mt5.symbol_info(self.symbol)
        if info is None:
            return {"success": False, "error": f"Symbol {self.symbol} nahi mila"}
        digits = info.digits
        lot = normalize_volume(lot, info.volume_step, info.volume_min, info.volume_max)
        if lot <= 0:
            return {"success": False, "error": "Limit order: lot volume_step/min ke mutabiq invalid"}
        md = min_stop_distance(info)
        if abs(float(price) - float(sl)) < md:
            return {"success": False, "error": f"Limit order: SL broker stops level ({md:.2f}) ke andar"}
        # Broker SPECIFIED expiry support karta hai? (SYMBOL_EXPIRATION_SPECIFIED = 4). Warna GTC + desk khud cancel
        exp_mode = int(getattr(info, "expiration_mode", 4) or 0)
        supports_specified = bool(exp_mode & _rc("SYMBOL_EXPIRATION_SPECIFIED", 4))
        expire_at = time.time() + float(expiry_min) * 60
        req = {
            "action": mt5.TRADE_ACTION_PENDING, "symbol": self.symbol, "volume": float(lot),
            "type": mt5.ORDER_TYPE_BUY_LIMIT if side == "BUY" else mt5.ORDER_TYPE_SELL_LIMIT,
            "price": round(float(price), digits), "sl": round(float(sl), digits),
            "tp": round(float(tp), digits) if tp else 0.0,
            "deviation": int(getattr(cfg, "SLIPPAGE_MAX_POINTS", 30)), "magic": cfg.MAGIC_NUMBER, "comment": comment,
            "type_time": mt5.ORDER_TIME_SPECIFIED if supports_specified else mt5.ORDER_TIME_GTC,
            "type_filling": mt5.ORDER_FILLING_RETURN,
        }
        if supports_specified:
            req["expiration"] = int(expire_at + self.broker_offset_sec)
        res = mt5.order_send(req)
        if res and res.retcode == _rc("TRADE_RETCODE_INVALID_FILL", RC_INVALID_FILL):
            for alt_fill in (mt5.ORDER_FILLING_IOC, mt5.ORDER_FILLING_FOK):
                req["type_filling"] = alt_fill
                res = mt5.order_send(req)
                if _send_ok(res, pending=True):
                    break
        if _send_ok(res, pending=True):
            if not supports_specified:
                if not hasattr(self, "_desk_expiry"):
                    self._desk_expiry = {}
                self._desk_expiry[res.order] = expire_at
            return {"success": True, "order": res.order, "price": req["price"], "volume": float(lot), "pending": True,
                    "comment": f"{side} LIMIT #{res.order} @ {req['price']} (expiry {expiry_min} min)"}
        return {"success": False, "error": f"Limit order fail ({res.retcode if res else 'N/A'}): {res.comment if res else mt5.last_error()}"}

    def cancel_expired_pending(self):
        """GTC fallback wale limit orders ko desk khud expiry par cancel karta hai."""
        exp = getattr(self, "_desk_expiry", {})
        for ticket, ts in list(exp.items()):
            if time.time() >= ts:
                r = mt5.order_send({"action": mt5.TRADE_ACTION_REMOVE, "order": ticket})
                if r is not None:
                    exp.pop(ticket, None)

    def get_pending_orders(self):
        self.cancel_expired_pending()
        orders = mt5.orders_get(symbol=self.symbol) or []
        return [{"ticket": o.ticket, "type": "BUY" if o.type == mt5.ORDER_TYPE_BUY_LIMIT else "SELL",
                 "volume": float(o.volume_current), "price": float(o.price_open), "sl": float(o.sl), "tp": float(o.tp)}
                for o in orders if getattr(o, "magic", 0) == cfg.MAGIC_NUMBER]

    def get_open_positions(self, filter_magic=True):
        positions = mt5.positions_get(symbol=self.symbol)
        if positions is None:
            return []
        out = []
        target_magic = getattr(cfg, "MAGIC_NUMBER", 261015)
        for p in positions:
            if filter_magic and getattr(p, "magic", 0) != target_magic:
                continue
            out.append({
                "ticket": p.ticket,
                "symbol": p.symbol,
                "magic": getattr(p, "magic", 0),
                "type": "BUY" if p.type == mt5.ORDER_TYPE_BUY else "SELL",
                "volume": float(p.volume),
                "price_open": float(p.price_open),
                "price_current": float(p.price_current),
                "sl": float(p.sl),
                "tp": float(p.tp),
                "profit": round(float(p.profit), 2),
                "time": int(p.time),
                "comment": p.comment
            })
        return out

    def close_position(self, ticket):
        positions = mt5.positions_get(ticket=ticket)
        if not positions:
            return {"success": False, "error": f"Position #{ticket} not found on MT5"}
        pos = positions[0]
        order_type = mt5.ORDER_TYPE_SELL if pos.type == mt5.ORDER_TYPE_BUY else mt5.ORDER_TYPE_BUY
        tick = mt5.symbol_info_tick(pos.symbol)
        price = tick.bid if pos.type == mt5.ORDER_TYPE_BUY else tick.ask
        info = mt5.symbol_info(pos.symbol)
        filling = self._get_filling_mode(info)
        req = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": pos.symbol,
            "volume": pos.volume,
            "type": order_type,
            "position": ticket,
            "price": price,
            "deviation": int(getattr(cfg, "SLIPPAGE_MAX_POINTS", 30)),
            "magic": cfg.MAGIC_NUMBER,
            "comment": "Gold Desk Manual Close",
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": filling,
        }
        res = mt5.order_send(req)
        if res and res.retcode == _rc("TRADE_RETCODE_INVALID_FILL", RC_INVALID_FILL):  # sirf filling reject par retry
            for alt_fill in (mt5.ORDER_FILLING_IOC, mt5.ORDER_FILLING_FOK, mt5.ORDER_FILLING_RETURN):
                if alt_fill != filling:
                    req["type_filling"] = alt_fill
                    res = mt5.order_send(req)
                    if _send_ok(res):
                        break
        if _send_ok(res):
            return {"success": True, "comment": f"Position #{ticket} closed @ {price}"}
        return {"success": False, "error": f"Close failed ({res.retcode if res else 'N/A'}): {res.comment if res else mt5.last_error()}"}

    def modify_position_sl(self, ticket, new_sl):
        positions = mt5.positions_get(ticket=ticket)
        if not positions:
            return {"success": False, "error": f"Position #{ticket} not found on MT5"}
        pos = positions[0]
        info = mt5.symbol_info(pos.symbol)
        digits = info.digits if info else 2
        tick = mt5.symbol_info_tick(pos.symbol)
        if info is not None and tick is not None:
            md = min_stop_distance(info)
            is_buy = pos.type == mt5.ORDER_TYPE_BUY
            cur = tick.bid if is_buy else tick.ask
            if (is_buy and not float(new_sl) <= cur - md) or (not is_buy and not float(new_sl) >= cur + md):
                return {"success": False, "error": f"SL {new_sl} broker stops/freeze level ({md:.2f}) ke andar - abhi modify nahi", "stops_too_close": True}
        req = {
            "action": mt5.TRADE_ACTION_SLTP,
            "position": ticket,
            "symbol": pos.symbol,
            "sl": round(float(new_sl), digits),
            "tp": pos.tp
        }
        res = mt5.order_send(req)
        if res and res.retcode == mt5.TRADE_RETCODE_DONE:
            return {"success": True, "comment": f"Position #{ticket} SL updated to {new_sl}"}
        return {"success": False, "error": f"SL modify failed: {res.comment if res else mt5.last_error()}"}

    def close_partial_position(self, ticket, volume_to_close):
        positions = mt5.positions_get(ticket=ticket)
        if not positions:
            return {"success": False, "error": f"Position #{ticket} not found on MT5"}
        pos = positions[0]
        vol = min(float(pos.volume), float(volume_to_close))
        info0 = mt5.symbol_info(pos.symbol)
        if info0 is not None:
            vol = normalize_volume(vol, info0.volume_step, info0.volume_min, info0.volume_max)
            if vol <= 0:
                return {"success": False, "error": "Partial volume broker step/min se kam"}
        order_type = mt5.ORDER_TYPE_SELL if pos.type == mt5.ORDER_TYPE_BUY else mt5.ORDER_TYPE_BUY
        tick = mt5.symbol_info_tick(pos.symbol)
        price = tick.bid if pos.type == mt5.ORDER_TYPE_BUY else tick.ask
        info = mt5.symbol_info(pos.symbol)
        filling = self._get_filling_mode(info)
        req = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": pos.symbol,
            "volume": vol,
            "type": order_type,
            "position": ticket,
            "price": price,
            "deviation": int(getattr(cfg, "SLIPPAGE_MAX_POINTS", 30)),
            "magic": cfg.MAGIC_NUMBER,
            "comment": "Gold Desk 50% TP1 Partial",
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": filling,
        }
        res = mt5.order_send(req)
        invalid_fill_code = getattr(mt5, "TRADE_RETCODE_INVALID_FILL", 10030)
        if res and res.retcode == invalid_fill_code:
            for alt_fill in (mt5.ORDER_FILLING_IOC, mt5.ORDER_FILLING_FOK, mt5.ORDER_FILLING_RETURN):
                if alt_fill != filling:
                    req["type_filling"] = alt_fill
                    res = mt5.order_send(req)
                    if res and res.retcode == mt5.TRADE_RETCODE_DONE:
                        break
        if res and res.retcode == mt5.TRADE_RETCODE_DONE:
            return {"success": True, "comment": f"Position #{ticket} partial closed {vol} lot @ {price}"}
        return {"success": False, "error": f"Partial close failed: {res.comment if res else mt5.last_error()}"}

    def shutdown(self):
        mt5.shutdown()


class PaperBookMixin:
    """Paper/Demo broker: pending LIMIT orders (expiry ke saath) aur open positions ka SL/TP hit simulation."""

    def enable_paper_persistence(self, path):
        """Enable disk persistence for live paper server restarts (kept off in isolated unit tests)."""
        self._paper_persist_path = path
        self._load_paper_state()

    def _save_paper_state(self):
        p = getattr(self, "_paper_persist_path", None)
        if not p:
            return
        try:
            state = {
                "positions": getattr(self, "_sim_positions", []),
                "pending": getattr(self, "_sim_pending", []),
                "closed": getattr(self, "_sim_closed", [])[-200:],
                "last_ts": getattr(self, "_paper_last_ts", 0),
            }
            tmp = p + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(state, f, indent=2)
            os.replace(tmp, p)
        except Exception as e:
            print(f"[PAPER PERSIST WARN] save failed: {e}")

    def _load_paper_state(self):
        p = getattr(self, "_paper_persist_path", None)
        if not p or not os.path.exists(p):
            return
        try:
            with open(p, "r", encoding="utf-8") as f:
                st = json.load(f) or {}
            self._sim_positions = list(st.get("positions") or [])
            self._sim_pending = list(st.get("pending") or [])
            self._sim_closed = list(st.get("closed") or [])
            self._paper_last_ts = int(st.get("last_ts") or 0)
        except Exception as e:
            print(f"[PAPER PERSIST WARN] load failed: {e}")

    def _paper_lists(self):
        if not hasattr(self, "_sim_positions"):
            self._sim_positions = []
        if not hasattr(self, "_sim_pending"):
            self._sim_pending = []
        if not hasattr(self, "_sim_closed"):
            self._sim_closed = []
        if not hasattr(self, "_paper_last_ts"):
            self._paper_last_ts = 0

    def place_limit_order(self, side, lot, price, sl, tp, expiry_min=45, comment=cfg.TRADE_COMMENT):
        self._paper_lists()
        if not sl or float(sl) <= 0 or not lot or float(lot) <= 0 or not price:
            return {"success": False, "error": "Limit order: SL/lot/price invalid"}
        price, sl = float(price), float(sl)
        if (side == "BUY" and not sl < price) or (side == "SELL" and not sl > price):
            return {"success": False, "error": "Limit order: SL galat taraf"}
        ticket = int(time.time() * 1000) % 10000000 + len(self._sim_pending) + 1
        self._sim_pending.append({"ticket": ticket, "symbol": self.symbol, "type": side, "volume": float(lot),
                                  "price": price, "sl": sl, "tp": float(tp or 0), "time": int(time.time()),
                                  "expiry": int(time.time() + float(expiry_min) * 60), "comment": f"{comment} (Paper LIMIT)"})
        self._save_paper_state()
        return {"success": True, "order": ticket, "price": price, "volume": float(lot), "pending": True,
                "comment": f"Paper {side} LIMIT #{ticket} @ {price} (expiry {expiry_min} min)"}

    def get_pending_orders(self):
        self._paper_lists()
        return list(self._sim_pending)

    def cancel_order(self, ticket):
        self._paper_lists()
        before = len(self._sim_pending)
        self._sim_pending = [o for o in self._sim_pending if o["ticket"] != ticket]
        if len(self._sim_pending) < before:
            self._save_paper_state()
            return {"success": True}
        return {"success": False}

    def paper_closed_trades(self):
        self._paper_lists()
        return list(self._sim_closed)

    def paper_update(self, bars, now=None):
        """bars: [(time, high, low)] purane se naye. Pending fill/expiry aur SL/TP hits (same bar mein SL pehle)."""
        self._paper_lists()
        changed = False
        now = now or time.time()
        for t, h, l in bars:
            for o in list(self._sim_pending):
                if t < o["time"]:
                    continue
                if (o["type"] == "BUY" and l <= o["price"]) or (o["type"] == "SELL" and h >= o["price"]):
                    self._sim_pending.remove(o)
                    self._sim_positions.append({"ticket": o["ticket"], "symbol": o["symbol"], "type": o["type"],
                                                "volume": o["volume"], "price_open": o["price"], "price_current": o["price"],
                                                "sl": o["sl"], "tp": o["tp"], "profit": 0.0, "time": int(t),
                                                "comment": o["comment"].replace("LIMIT", "FILLED")})
                    changed = True
            for p in list(self._sim_positions):
                if t < p["time"]:
                    continue
                buy = p["type"] == "BUY"
                exit_px, why = None, None
                if p["sl"] and ((buy and l <= p["sl"]) or (not buy and h >= p["sl"])):
                    exit_px, why = p["sl"], "SL"
                elif p["tp"] and ((buy and h >= p["tp"]) or (not buy and l <= p["tp"])):
                    exit_px, why = p["tp"], "TP"
                if exit_px is not None:
                    self._sim_positions.remove(p)
                    pnl = ((exit_px - p["price_open"]) if buy else (p["price_open"] - exit_px)) * p["volume"] * 100.0
                    self._sim_closed.append({**p, "price_close": exit_px, "reason": why, "profit": round(pnl, 2),
                                             "close_time": int(t)})
                    changed = True
        before_exp = len(self._sim_pending)
        self._sim_pending = [o for o in self._sim_pending if o["expiry"] > now]
        if changed or len(self._sim_pending) < before_exp:
            self._save_paper_state()

    def _paper_step(self):
        """Naye M5 bars + abhi ka tick paper book par apply karo."""
        self._paper_lists()
        if not (self._sim_positions or self._sim_pending):
            return
        bars = []
        try:
            m5 = self.get_rates("M5", 50)
            if m5:
                bars = [(t, h, l) for t, h, l in zip(m5["time"], m5["high"], m5["low"]) if t >= self._paper_last_ts]
                if m5["time"]:
                    self._paper_last_ts = m5["time"][-1] + 1
        except Exception:
            pass
        tick = self.get_tick()
        if tick:
            bars.append((int(time.time()), tick["bid"], tick["bid"]))
        self.paper_update(bars)


class DemoSource(PaperBookMixin):
    data_quality = "synthetic"
    is_delayed = False
    candles_delayed = False
    is_realtime_verified = False
    live_broker_verified = False
    feed_classification = "SYNTHETIC"
    is_proxy = True
    """Synthetic gold market. Real data nahi - sirf logic/pipeline test ke liye."""
    name = "DEMO (synthetic)"
    is_demo = True  # demo/paper journal mein likha jayega, live journal mein nahi

    def __init__(self, seed=7, scenario="random"):
        self.symbol = "XAUUSD-DEMO"
        rnd = random.Random(seed)
        self.scenario = scenario
        # Calibrate base price to current live Gold market levels (~$4150)
        if scenario == "bull_setup":
            now = (int(time.time()) // 86400) * 86400 - 102 * 900
        else:
            now = int(time.time()) // 900 * 900
        n15 = 4000
        price = 3900.0 if scenario == "bull_setup" else 4150.0
        self._m15 = {k: [] for k in ("time", "open", "high", "low", "close", "vol")}
        drift = 0.0
        for i in range(n15):
            drift = (0.95 * drift + rnd.gauss(0, 0.02)) if scenario != "bull_setup" else 0.0
            o = price
            c = o + (0.15 if scenario == "bull_setup" else drift) + rnd.gauss(0, 0.4)
            h = max(o, c) + abs(rnd.gauss(0, 0.3))
            l = min(o, c) - abs(rnd.gauss(0, 0.3))
            self._m15["time"].append(now - (n15 - i) * 900)
            self._m15["open"].append(round(o, 2))
            self._m15["high"].append(round(h, 2))
            self._m15["low"].append(round(l, 2))
            self._m15["close"].append(round(c, 2))
            self._m15["vol"].append(float(rnd.randint(300, 900)))
            price = c
        if scenario == "bull_setup":
            self._inject_bull_setup()

    def _inject_bull_setup(self):
        """
        Scenario: bade uptrend ke andar ek pullback (discount zone), phir
        neeche liquidity sweep -> reclaim -> upar MSS, high volume.
        """
        m = self._m15

        def add(o, h, l, c, v):
            m["time"].append(m["time"][-1] + 900)
            m["open"].append(round(o, 2)); m["high"].append(round(h, 2))
            m["low"].append(round(l, 2)); m["close"].append(round(c, 2)); m["vol"].append(float(v))

        px = m["close"][-1]
        # 1) ~24h pullback: 100 candles, har ek -0.20 (kul ~ -20)
        for _ in range(100):
            add(px, px + 0.35, px - 0.55, px - 0.20, 600)
            px -= 0.20
        # 2) 8 candles ki chhoti girawat -> swing low
        for _ in range(8):
            add(px, px + 0.3, px - 0.7, px - 0.4, 500)
            px -= 0.4
        swing_low = min(m["low"][-8:])
        # 3) sweep candle: swing low todta hai, upar close
        add(px, px + 0.6, swing_low - 1.6, px + 0.5, 800)
        px += 0.5
        # 4) reclaim + MSS candles, high volume
        for _ in range(3):
            add(px, px + 1.6, px - 0.2, px + 1.2, 1500)
            px += 1.2
        # 5) forming candle (hata di jayegi)
        add(px, px, px, px, 10)

    def _resample(self, minutes):
        src = self._m15
        out = {k: [] for k in src}
        n = len(src["close"])
        if minutes >= 15:
            step = minutes // 15
            start = n % step
            for i in range(start, n - step + 1, step):
                sl = slice(i, i + step)
                out["time"].append(src["time"][i])
                out["open"].append(src["open"][i])
                out["high"].append(max(src["high"][sl]))
                out["low"].append(min(src["low"][sl]))
                out["close"].append(src["close"][i + step - 1])
                out["vol"].append(sum(src["vol"][sl]))
            return out
        else:
            # Sub-divide into M5 or M1 candles
            sub = 15 // max(1, minutes)
            for i in range(n):
                t0 = src["time"][i]
                o0, h0, l0, c0 = src["open"][i], src["high"][i], src["low"][i], src["close"][i]
                v0 = src["vol"][i] / float(sub)
                cur_o = o0
                for s in range(sub):
                    frac = float(s + 1) / float(sub)
                    cur_c = round(o0 + (c0 - o0) * frac, 2)
                    cur_h = max(cur_o, cur_c) if s < sub - 1 else h0
                    cur_l = min(cur_o, cur_c) if s < sub - 1 else l0
                    out["time"].append(t0 + s * (minutes * 60))
                    out["open"].append(cur_o)
                    out["high"].append(cur_h)
                    out["low"].append(cur_l)
                    out["close"].append(cur_c)
                    out["vol"].append(v0)
                    cur_o = cur_c
            return out

    def get_rates(self, tf, n, symbol=None):
        if tf == "M15":
            d = {k: v[:] for k, v in self._m15.items()}
        else:
            d = self._resample(TF_MINUTES.get(tf, 15))
        d = {k: v[:-1] for k, v in d.items()}  # forming candle drop
        return {k: v[-n:] for k, v in d.items()}

    def get_forming_bar(self, tf):
        """DEMO: sirf chart display ke liye forming candle par halka synthetic tick movement (trading logic par asar nahi)."""
        d = self._m15 if tf == "M15" else self._resample(TF_MINUTES.get(tf, 15))
        if not d or not d["time"]:
            return None
        st = getattr(self, "_live_demo", None)
        if not st or st["tf"] != tf:
            st = self._live_demo = {"tf": tf, "time": int(d["time"][-1]), "open": float(d["open"][-1]),
                                    "high": float(d["high"][-1]), "low": float(d["low"][-1]), "close": float(d["close"][-1])}
        st["close"] = round(st["close"] + random.uniform(-0.25, 0.25), 2)
        st["high"], st["low"] = max(st["high"], st["close"]), min(st["low"], st["close"])
        out = {k: st[k] for k in ("time", "open", "high", "low", "close")}
        out.update(bid=st["close"], ask=round(st["close"] + 0.2, 2))
        return out

    def get_tick(self):
        last = self._m15["close"][-1]
        return {"bid": last - 0.1, "ask": last + 0.1, "time": int(time.time()), "age_sec": 0}

    def get_symbol_info(self):
        return {"point": 0.01, "digits": 2, "tick_size": 0.01, "tick_value": 1.0, "contract_size": 100.0,
                "volume_min": 0.01, "volume_max": 100.0, "volume_step": 0.01, "spread_points": 20,
                "trade_allowed": True}

    def get_account(self):
        bal = getattr(self, "balance", 1000.0)
        return {"balance": bal, "equity": bal, "leverage": 500,
                "currency": "USD"}

    def calc_margin(self, side, lot, price):
        return price * 100.0 * lot / 500.0

    def find_optional(self, candidates):
        return None

    def broker_utc_offset_hours(self):
        return 0

    def execute_order(self, side, lot, sl, tp, comment=cfg.TRADE_COMMENT):
        if not sl or float(sl) <= 0.0:
            return {"success": False, "error": "STRICT RISK RULE: Stop Loss (SL) laazmi hona chahiye! Bina SL trade lagana strictly block hai."}
        if not lot or float(lot) <= 0.0:
            return {"success": False, "error": "STRICT RISK RULE: Lot size invalid!"}
        tick = self.get_tick()
        price = tick["ask"] if side == "BUY" else tick["bid"]
        ticket = int(time.time() * 1000) % 10000000
        pos = {
            "ticket": ticket,
            "symbol": self.symbol,
            "type": side,
            "volume": float(lot),
            "price_open": price,
            "price_current": price,
            "sl": float(sl) if sl else 0.0,
            "tp": float(tp) if tp else 0.0,
            "profit": 0.0,
            "time": int(time.time()),
            "comment": f"{comment} (Simulated)"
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
            "comment": f"Paper Trade #{ticket} Executed @ {price}"
        }

    def get_open_positions(self):
        self._paper_step()  # pending fill + SL/TP hit simulation
        tick = self.get_tick()
        if not tick:
            return self._sim_positions
        for p in self._sim_positions:
            cur_price = tick["bid"] if p["type"] == "BUY" else tick["ask"]
            p["price_current"] = cur_price
            diff = (cur_price - p["price_open"]) if p["type"] == "BUY" else (p["price_open"] - cur_price)
            p["profit"] = round(diff * p["volume"] * 100.0, 2)
        return self._sim_positions

    def close_position(self, ticket):
        if not hasattr(self, "_sim_positions"):
            self._sim_positions = []
        before = len(self._sim_positions)
        self._sim_positions = [p for p in self._sim_positions if p["ticket"] != ticket]
        if len(self._sim_positions) < before:
            self._save_paper_state()
            return {"success": True, "comment": f"Position #{ticket} closed"}
        return {"success": False, "error": f"Position #{ticket} not found"}

    def modify_position_sl(self, ticket, new_sl):
        if not hasattr(self, "_sim_positions"):
            self._sim_positions = []
        for p in self._sim_positions:
            if p["ticket"] == ticket:
                p["sl"] = round(float(new_sl), 2)
                self._save_paper_state()
                return {"success": True, "comment": f"Position #{ticket} SL updated to {new_sl}"}
        return {"success": False, "error": f"Position #{ticket} not found"}

    def close_partial_position(self, ticket, volume_to_close):
        if not hasattr(self, "_sim_positions"):
            self._sim_positions = []
        for p in self._sim_positions:
            if p["ticket"] == ticket:
                vol = min(float(p["volume"]), float(volume_to_close))
                p["volume"] = round(p["volume"] - vol, 2)
                if p["volume"] <= 0:
                    self._sim_positions = [x for x in self._sim_positions if x["ticket"] != ticket]
                self._save_paper_state()
                return {"success": True, "comment": f"Position #{ticket} partial closed {vol} lot"}
        return {"success": False, "error": f"Position #{ticket} not found"}

    def shutdown(self):
        pass


class LiveWebSource(PaperBookMixin):
    """
    Paper Web Feed (broker nahi). IMAANDAR LABEL:
      * Candles: Yahoo Finance COMEX GC=F (gold FUTURES) - ~10 min delayed. Spot XAUUSD nahi.
        Har candle par ek basis (spot - futures) add hota hai taake price OANDA spot ke qareeb aaye.
        Candle ki shape futures ki hai, isliye TradingView OANDA:XAUUSD se thori alag hogi.
      * Live price: TradingView scanner OANDA:XAUUSD (spot) quote.
      * Time: UTC (broker offset 0). Paper orders sirf desk memory mein.
    """
    name = "Paper Web Feed (COMEX GC=F futures ~10m delayed, basis-adjusted to OANDA spot)"
    is_demo = True  # paper mode: orders broker par nahi jate
    broker_offset_sec = 0
    broker_offset_known = True

    def __init__(self):
        self.symbol = "XAUUSD"
        self._cache = {}
        self._cache_time = {}
        self._meta = {}
        self._tv_cache = None
        self._tv_time = 0
        self._spot_hist = []      # [(ts, spot)] - basis ke liye (bounded)
        self._basis = None        # (value, method, computed_at)

    def _get_tv_spot_data(self):
        now = time.time()
        if self._tv_cache and (now - self._tv_time) < 8:
            return self._tv_cache
        try:
            url = "https://scanner.tradingview.com/cfd/scan"
            payload = {
                "symbols": {"tickers": ["OANDA:XAUUSD"]},
                "columns": ["close", "open", "high", "low", "change"]
            }
            r = requests.post(url, json=payload, headers={"User-Agent": "Mozilla/5.0"}, timeout=5).json()
            d = r["data"][0]["d"]
            res = {
                "close": float(d[0]),
                "open": float(d[1]),
                "high": float(d[2]),
                "low": float(d[3]),
                "change": float(d[4]) if d[4] is not None else 0.0
            }
            self._tv_cache = res
            self._tv_time = now
            self._spot_hist.append((now, res["close"]))
            del self._spot_hist[:-720]  # ~1.5 ghante @ 8s
            return res
        except Exception:
            return None

    def _fetch_yahoo(self, symbol, interval, range_str):
        cache_key = f"{symbol}:{interval}:{range_str}"
        now = time.time()
        if cache_key in self._cache and (now - self._cache_time.get(cache_key, 0)) < 15:
            return self._cache[cache_key]

        url = f"https://query2.finance.yahoo.com/v8/finance/chart/{symbol}?interval={interval}&range={range_str}"
        try:
            r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=8)
            res_chart = r.json()["chart"]["result"][0]
            ts = res_chart["timestamp"]
            q = res_chart["indicators"]["quote"][0]
            valid = [i for i, c in enumerate(q["close"]) if c is not None and q["open"][i] is not None and q["high"][i] is not None and q["low"][i] is not None]
            out = {
                "time": [ts[i] for i in valid],
                "open": [float(q["open"][i]) for i in valid],
                "high": [float(q["high"][i]) for i in valid],
                "low": [float(q["low"][i]) for i in valid],
                "close": [float(q["close"][i]) for i in valid],
                # FIX: volume na ho to 0 (pehle fake 100)
                "vol": [float((q.get("volume") or [0] * len(ts))[i] or 0.0) for i in valid],
            }
            meta = res_chart.get("meta") or {}
            self._meta[cache_key] = {"rmt": int(meta.get("regularMarketTime") or (out["time"][-1] if out["time"] else 0)),
                                     "rmp": meta.get("regularMarketPrice")}
            self._cache[cache_key] = out
            self._cache_time[cache_key] = now
            return out
        except Exception:
            return None

    def _data_clock(self, symbol, interval, range_str):
        """Yahoo data kis waqt tak ka hai (regularMarketTime) - futures ~10 min delayed."""
        return (self._meta.get(f"{symbol}:{interval}:{range_str}") or {}).get("rmt")

    @staticmethod
    def closed_aligned(d, sec, data_clock):
        """FIX: Yahoo series ke aakhir mein ek be-waqt 'live point' (e.g. 16:39 in 15m) hota hai aur us se pehle
        abhi bann rahi candle. Pehle sirf [-1] drop hota tha -> forming candle 'closed' ban jati thi (har scan par
        indicators badal jate). Ab: clock buckets par align + sirf woh candles jinka end <= data clock."""
        if not d or not d.get("time"):
            return d
        a = resample_by_clock(d, sec // 60) if sec < 86400 else d
        clock = data_clock or (int(d["time"][-1]))
        keep = [i for i, t in enumerate(a["time"]) if int(t) + sec <= clock]
        return {k: [a[k][i] for i in keep] for k in a}

    def basis(self):
        """spot - futures, SAME waqt par (spot history vs Yahoo 1m). 60s cache. Returns (value, method)."""
        now = time.time()
        # matched basis 60s cache; approx (delayed futures vs abhi ka spot) 10 min hold - har minute history na hile
        if self._basis and now - self._basis[2] < (60 if self._basis[1].startswith("matched") else 600):
            return self._basis[0], self._basis[1]
        tv = self._get_tv_spot_data()
        m1 = self._fetch_yahoo("GC=F", "1m", "1d")
        val, method = None, "none"
        if m1 and self._spot_hist:
            clock = self._data_clock("GC=F", "1m", "1d") or 0
            from bisect import bisect_right
            diffs = []
            for ts, sp in self._spot_hist:
                if ts > clock:
                    continue
                i = bisect_right(m1["time"], ts) - 1
                if i >= 0 and ts - m1["time"][i] < 60:
                    diffs.append(sp - m1["close"][i])
            if len(diffs) >= 3:
                diffs = sorted(diffs[-60:])
                val, method = diffs[len(diffs) // 2], f"matched ({len(diffs)} samples)"
        if val is None and tv and m1:
            val, method = tv["close"] - m1["close"][-1], "approx (spot now vs delayed futures)"
        if val is not None:
            self._basis = (round(val, 2), method, now)
        return (self._basis[0], self._basis[1]) if self._basis else (None, "none")

    def feed_status(self):
        tv_age = (time.time() - self._tv_time) if self._tv_time else None
        clock = self._data_clock("GC=F", "1m", "1d") or self._data_clock("GC=F", "15m", "5d")
        b, m = (self._basis[0], self._basis[1]) if self._basis else (None, "none")
        return {"feed": self.name, "spot_symbol": "OANDA:XAUUSD (TradingView quote)", "candles": "COMEX GC=F futures (Yahoo)", "data_quality": self.data_quality,
                "spot_age_sec": round(tv_age, 1) if tv_age is not None else None,
                "futures_delay_sec": int(time.time() - clock) if clock else None,
                "basis": b, "basis_method": m}

    data_quality = "delayed_proxy"   # GC=F futures ~10m delayed - SMC plans live actionable NAHI
    is_delayed = True
    candles_delayed = True
    is_realtime_verified = False
    live_broker_verified = False
    feed_classification = "DELAYED"
    is_proxy = True

    def _recent_m1(self):
        return self._fetch_yahoo("GC=F", "1m", "1d")

    _TF_SPEC = {"M1": ("1m", "1d", 60), "M5": ("5m", "2d", 300), "M15": ("15m", "5d", 900),
                "H1": ("1h", "1mo", 3600), "D1": ("1d", "6mo", 86400)}

    def get_rates(self, tf, n, symbol=None):
        sym_u = (symbol or "").upper()
        is_silver = bool(any(s in sym_u for s in ["XAG", "SILVER", "SI=F"]))
        is_usd = bool(sym_u and not is_silver and not any(g in sym_u for g in ["XAU", "GOLD"]) and any(u in sym_u for u in ["USDX", "DXY", "DX", "DX-Y", "DX=F"]))
        is_yield = bool(sym_u and not is_silver and not is_usd and not any(g in sym_u for g in ["XAU", "GOLD"]) and any(y in sym_u for y in ["US10", "TNX", "YIELD", "UST10"]))
        if is_silver:
            target_sym = "SI=F"
        elif is_usd:
            target_sym = "DX-Y.NYB"
        elif is_yield:
            target_sym = "^TNX"
        else:
            target_sym = "GC=F"

        if tf == "H4":
            raw_h1 = self._fetch_yahoo(target_sym, "1h", "3mo")
            if not raw_h1:
                return None
            d = resample_by_clock(raw_h1, 240)  # asli 4H clock buckets (00/04/08.. UTC)
            closed = self.closed_aligned(d, 14400, self._data_clock(target_sym, "1h", "3mo"))
        elif tf in self._TF_SPEC:
            iv, rg, sec = self._TF_SPEC[tf]
            d = self._fetch_yahoo(target_sym, iv, rg)
            if not d or len(d["close"]) < 30:
                return None
            closed = self.closed_aligned(d, sec, self._data_clock(target_sym, iv, rg))
        else:
            return None
        if not closed or len(closed["close"]) < 30:
            return None

        # Gold: basis (spot - futures, same waqt) add karo taake price OANDA spot ke qareeb ho
        if not is_usd and not is_silver and not is_yield:
            b, _ = self.basis()
            if b is not None:
                for k in ("open", "high", "low", "close"):
                    closed[k] = [round(x + b, 2) for x in closed[k]]

        return {k: v[-n:] for k, v in closed.items()}

    def get_forming_bar(self, tf):
        """Chart live candle(s): aakhri closed (delayed) candle ke baad se ab tak ke buckets, Yahoo 1m (+basis)
        + OANDA spot ticks se. Sparse polled ticks se poori OHLC nahi banti (pehle yahi hota tha)."""
        spec = self._TF_SPEC.get(tf) or ((None, None, 14400) if tf == "H4" else None)
        if not spec:
            return None
        sec = spec[2]
        tv = self._get_tv_spot_data()
        b, _ = self.basis()
        m1 = self._recent_m1() or {"time": [], "open": [], "high": [], "low": [], "close": []}
        now = int(time.time())
        cur = now // sec * sec
        closed = self.get_rates(tf, 2)
        start = (closed["time"][-1] + sec) if closed and closed.get("time") else cur
        start = max(start, cur - 6 * sec)
        bars = []
        for bt in range(start, cur + 1, sec):
            o = h = l = c = None
            for t, oo, hh, ll, cc in zip(m1["time"], m1["open"], m1["high"], m1["low"], m1["close"]):
                if bt <= t < bt + sec:
                    adj = b or 0.0
                    if o is None:
                        o = oo + adj
                    h = hh + adj if h is None else max(h, hh + adj)
                    l = ll + adj if l is None else min(l, ll + adj)
                    c = cc + adj
            for ts, sp in self._spot_hist:   # delayed hisse ke baad spot ticks
                if bt <= ts < bt + sec:
                    if o is None:
                        o = sp
                    h = sp if h is None else max(h, sp)
                    l = sp if l is None else min(l, sp)
                    c = sp
            if bt == cur and tv and (now - self._tv_time) < 30:   # forming bar ka close = abhi ka spot
                sp = tv["close"]
                if o is None:
                    o = bars[-1]["close"] if bars else sp
                    h = l = o
                h, l, c = max(h, sp), min(l, sp), sp
            if o is None:
                continue
            if not any(bt <= t < bt + 60 for t in m1["time"]) and bars:
                o = bars[-1]["close"]          # bucket ka shuru delayed hissa nahi: pichla close = open (gap-free)
                h, l = max(h, o), min(l, o)
            bars.append({"time": bt, "open": round(o, 2), "high": round(h, 2), "low": round(l, 2), "close": round(c, 2)})
        if not bars:
            if not tv:
                return None
            bars = [{"time": cur, "open": tv["close"], "high": tv["close"], "low": tv["close"], "close": tv["close"]}]
        last = dict(bars[-1])
        spread = 0.30
        out = dict(last)
        out.update(bid=round((tv["close"] if tv else last["close"]) - spread / 2, 2),
                   ask=round((tv["close"] if tv else last["close"]) + spread / 2, 2),
                   bars=bars, feed=self.feed_status())
        return out

    def get_tick(self):
        tv = self._get_tv_spot_data()
        if tv:
            price = tv["close"]
            age = time.time() - self._tv_time   # FIX: asli umar (pehle hamesha 0)
        else:
            m15 = self.get_rates("M15", 5)
            if not m15:
                return None
            price = m15["close"][-1]
            age = time.time() - (m15["time"][-1] + 900)  # delayed futures candle - Agent 4 stale tick par fail closed
        spread = 0.30  # live spot spread (andaza)
        return {
            "bid": round(price - spread / 2.0, 2),
            "ask": round(price + spread / 2.0, 2),
            "time": int(time.time()),
            "age_sec": max(0, int(age))
        }

    def get_symbol_info(self):
        return {
            "point": 0.01,
            "digits": 2,
            "tick_size": 0.01,
            "tick_value": 1.0,
            "contract_size": 100.0,
            "volume_min": 0.01,
            "volume_max": 100.0,
            "volume_step": 0.01,
            "spread_points": 35,
            "trade_allowed": True
        }

    def get_account(self):
        bal = float(os.environ.get("ACCOUNT_BALANCE", cfg.ACCOUNT_USD_FALLBACK))
        return {
            "balance": bal,
            "equity": bal,
            "leverage": 500,
            "currency": "USD"
        }

    def calc_margin(self, side, lot, price):
        return price * 100.0 * lot / 500.0

    def find_optional(self, candidates):
        for c in (candidates or []):
            cu = c.upper()
            if any(s in cu for s in ["XAG", "SILVER", "SI="]):
                return "SI=F"
            if any(u in cu for u in ["USDX", "DXY", "DX"]):
                return "DX-Y.NYB"
            if any(y in cu for y in ["US10", "TNX", "YIELD", "UST10"]):
                return "^TNX"
        return candidates[0] if candidates else None

    def broker_utc_offset_hours(self):
        return 0

    def execute_order(self, side, lot, sl, tp, comment=cfg.TRADE_COMMENT):
        if not sl or float(sl) <= 0.0:
            return {"success": False, "error": "STRICT RISK RULE: Stop Loss (SL) laazmi hona chahiye! Bina SL trade lagana strictly block hai."}
        if not lot or float(lot) <= 0.0:
            return {"success": False, "error": "STRICT RISK RULE: Lot size invalid!"}
        tick = self.get_tick()
        price = tick["ask"] if side == "BUY" else tick["bid"]
        ticket = int(time.time() * 1000) % 10000000
        pos = {
            "ticket": ticket,
            "symbol": self.symbol,
            "type": side,
            "volume": float(lot),
            "price_open": price,
            "price_current": price,
            "sl": float(sl) if sl else 0.0,
            "tp": float(tp) if tp else 0.0,
            "profit": 0.0,
            "time": int(time.time()),
            "comment": f"{comment} (Live Web Paper)"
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
            "comment": f"Live Web Paper Order #{ticket} Executed @ {price}"
        }

    def get_open_positions(self):
        self._paper_step()  # pending fill + SL/TP hit simulation
        tick = self.get_tick()
        if not tick:
            return self._sim_positions
        for p in self._sim_positions:
            cur_price = tick["bid"] if p["type"] == "BUY" else tick["ask"]
            p["price_current"] = cur_price
            diff = (cur_price - p["price_open"]) if p["type"] == "BUY" else (p["price_open"] - cur_price)
            p["profit"] = round(diff * p["volume"] * 100.0, 2)
        return self._sim_positions

    def close_position(self, ticket):
        if not hasattr(self, "_sim_positions"):
            self._sim_positions = []
        before = len(self._sim_positions)
        self._sim_positions = [p for p in self._sim_positions if p["ticket"] != ticket]
        if len(self._sim_positions) < before:
            self._save_paper_state()
            return {"success": True, "comment": f"Position #{ticket} closed"}
        return {"success": False, "error": f"Position #{ticket} not found"}

    def modify_position_sl(self, ticket, new_sl):
        if not hasattr(self, "_sim_positions"):
            self._sim_positions = []
        for p in self._sim_positions:
            if p["ticket"] == ticket:
                p["sl"] = round(float(new_sl), 2)
                self._save_paper_state()
                return {"success": True, "comment": f"Position #{ticket} SL updated to {new_sl}"}
        return {"success": False, "error": f"Position #{ticket} not found"}

    def close_partial_position(self, ticket, volume_to_close):
        if not hasattr(self, "_sim_positions"):
            self._sim_positions = []
        for p in self._sim_positions:
            if p["ticket"] == ticket:
                vol = min(float(p["volume"]), float(volume_to_close))
                p["volume"] = round(p["volume"] - vol, 2)
                if p["volume"] <= 0:
                    self._sim_positions = [x for x in self._sim_positions if x["ticket"] != ticket]
                self._save_paper_state()
                return {"success": True, "comment": f"Position #{ticket} partial closed {vol} lot"}
        return {"success": False, "error": f"Position #{ticket} not found"}

    def shutdown(self):
        pass


class SpotWebSource(LiveWebSource):
    """
    Paper Web Feed - asli SPOT XAU/USD candles (Dukascopy public chart feed, BID, ~1 min delay) + OANDA quote
    (TradingView) se forming candle. Futures/basis nahi. Broker feed nahi, is liye TradingView OANDA se
    thora (aam taur par < $1) farq ho sakta hai.
    """
    name = "Paper Web Feed (Dukascopy SPOT XAU/USD bid ~1m delay + OANDA quote)"
    data_quality = "spot_web"
    is_delayed = False
    candles_delayed = True
    is_realtime_verified = False
    live_broker_verified = False
    feed_classification = "DELAYED"
    is_proxy = False
    _DUKA_URL = "https://freeserv.dukascopy.com/2.0/index.php"
    # tf -> (dukascopy interval, bar sec, lookback sec - 2000 bar cap ke andar)
    _DUKA_SPEC = {"M1": ("1MIN", 60, 86400), "M5": ("5MIN", 300, 6 * 86400), "M15": ("15MIN", 900, 20 * 86400),
                  "H1": ("1HOUR", 3600, 80 * 86400), "H4": ("4HOUR", 14400, 300 * 86400), "D1": ("1DAY", 86400, 1500 * 86400)}

    def _duka(self, interval, lookback):
        key = f"duka:{interval}:{lookback}"
        now = time.time()
        if key in self._cache and now - self._cache_time.get(key, 0) < 20:
            return self._cache[key]
        try:
            r = requests.get(self._DUKA_URL, params={
                "path": "chart/json3", "instrument": "XAU/USD", "offer_side": "B", "interval": interval,
                "splits": "true", "stocks": "true", "limit": 2000, "last_update": int((now - lookback) * 1000),
                "jsonp": "_cb"}, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://freeserv.dukascopy.com/2.0/?path=chart/index"},
                timeout=8)
            t = r.text
            rows = json.loads(t[t.index("(") + 1:t.rindex(")")])
            rows = [x for x in rows if x and len(x) >= 5]
            if not rows:
                return None
            out = {"time": [int(x[0] // 1000) for x in rows], "open": [float(x[1]) for x in rows],
                   "high": [float(x[2]) for x in rows], "low": [float(x[3]) for x in rows],
                   "close": [float(x[4]) for x in rows], "vol": [float(x[5]) if len(x) > 5 and x[5] is not None else 0.0 for x in rows]}
            self._cache[key] = out
            self._cache_time[key] = now
            return out
        except Exception:
            return None

    def basis(self):
        return 0.0, "spot (no basis)"

    def _recent_m1(self):
        return self._duka("1MIN", 26 * 3600)   # D1 forming candle ke liye bhi kaafi

    def get_rates(self, tf, n, symbol=None):
        sym_u = (symbol or "").upper()
        if sym_u and not any(g in sym_u for g in ["XAU", "GOLD"]):
            return super().get_rates(tf, n, symbol)   # DXY/silver: purana Yahoo path
        spec = self._DUKA_SPEC.get(tf)
        if not spec:
            return None
        d = self._duka(spec[0], spec[2])
        if not d:
            return None
        now = int(time.time())
        keep = [i for i, t in enumerate(d["time"]) if t + spec[1] <= now]   # sirf closed candles
        if len(keep) < 30:
            return None
        return {k: [d[k][i] for i in keep][-n:] for k in d}

    def feed_status(self):
        tv_age = (time.time() - self._tv_time) if self._tv_time else None
        m1 = self._cache.get(f"duka:1MIN:{26 * 3600}")
        delay = int(time.time() - (m1["time"][-1] + 60)) if m1 and m1.get("time") else None
        return {"feed": self.name, "spot_symbol": "OANDA:XAUUSD (TradingView quote)",
                "candles": "Dukascopy SPOT XAU/USD bid", "data_quality": self.data_quality,
                "spot_age_sec": round(tv_age, 1) if tv_age is not None else None,
                "futures_delay_sec": None, "candle_delay_sec": delay, "basis": None, "basis_method": "spot"}

    def check(self):
        """Feed sach mein load ho raha hai? (init par)."""
        r = self.get_rates("M15", 50)
        return bool(r and time.time() - (r["time"][-1] + 900) < 4 * 3600) or bool(r and self._market_closed_hint())

    def _market_closed_hint(self):
        wd = datetime.now(timezone.utc).weekday()
        return wd >= 5


# ---- v8.2 data quality gating (server + CLI scanner dono) ----
DELAYED_BLOCK_REASON = "Delayed futures feed (GC=F ~10m). Connect MT5 for live signals."
_DQ_TEXT = {
    "broker_live": "MT5 broker live candles - chart aur agents dono broker feed par.",
    "biquote_live": "BIQUOTE LIVE (FREE OTC XAUUSD): SignalR/REST candles & tickVolume (not exchange volume) - Paper simulation only.",
    "spot_web": "PAPER: Dukascopy SPOT XAU/USD candles (~1 min delay) - OANDA nahi; TradingView OANDA se thora farq mumkin.",
    "delayed_proxy": "PAPER: Indicators DELAYED COMEX GC=F futures (~10 min) par hain, OANDA live NAHI. Trade plans blocked.",
    "synthetic": "DEMO: Synthetic (banawati) data - sirf logic test, asli market nahi.",
}


def data_quality_info(src):
    q = getattr(src, "data_quality", None) or ("broker_live" if isinstance(src, MT5Source) else "synthetic")
    cls = getattr(src, "feed_classification", None)
    if not cls:
        cls = "LIVE_BROKER" if q == "broker_live" else ("SYNTHETIC" if q == "synthetic" else ("PAPER" if q == "oanda_v20" else ("VERIFIED_BIQUOTE_LIVE" if q == "biquote_live" else "DELAYED")))
    block_reason = None
    if src is not None and hasattr(src, "data_quality_block_reason"):
        try:
            block_reason = src.data_quality_block_reason()
        except Exception:
            block_reason = "DATA_QUALITY_CHECK_ERROR"
    elif q == "delayed_proxy" or (getattr(src, "is_delayed", False) and q != "synthetic"):
        block_reason = DELAYED_BLOCK_REASON
    conn_status = None
    tmode = None
    if src is not None:
        try:
            if hasattr(src, "connection_status"):
                conn_status = src.connection_status()
            if hasattr(src, "transport_mode"):
                tmode = src.transport_mode()
        except Exception:
            pass
    return {
        "quality": q,
        "classification": cls,
        "provider": getattr(src, "provider", q),
        "is_delayed": bool(getattr(src, "is_delayed", False)),
        "candles_delayed": bool(getattr(src, "candles_delayed", getattr(src, "is_delayed", False))),
        "is_realtime_verified": bool(getattr(src, "is_realtime_verified", False)),
        "live_broker_verified": bool(getattr(src, "live_broker_verified", False)),
        "is_proxy": bool(getattr(src, "is_proxy", False)),
        "connection_status": conn_status,
        "transport_mode": tmode,
        "volume_source": getattr(src, "volume_source", None),
        "block_reason": block_reason,
        "text": _DQ_TEXT.get(q, q),
        "actionable": (q in ("broker_live", "spot_web", "synthetic", "oanda_v20", "biquote_live") and not getattr(src, "is_delayed", False) and not block_reason),
    }


def data_quality_block(src):
    """Delayed/proxy/unhealthy market data par SMC plan live actionable nahi. Returns reason ya None."""
    q = getattr(src, "data_quality", None)
    if q == "delayed_proxy" or (getattr(src, "is_delayed", False) and q != "synthetic"):
        return DELAYED_BLOCK_REASON
    if src is not None and hasattr(src, "data_quality_block_reason"):
        try:
            why = src.data_quality_block_reason()
            if why:
                return str(why)
        except Exception as e:
            return f"DATA_QUALITY_ERROR: {e}"
    return None


def gate_audit(src, res):
    why = data_quality_block(src)
    if res and why:
        res["data_quality_block"] = why
        if res.get("approved"):
            res["approved"] = False
            res["decision"] = f"BLOCKED: {why}"
        else:
            res["decision"] = f"WAIT ({why}) | {res.get('decision', '')}"
    return res


def make_web_source(add_log=print):
    """Web default: Dukascopy SPOT (verify karke); na chale to purana delayed GC=F feed (warning + blocked plans)."""
    try:
        s = SpotWebSource()
        if s.check():
            return s
        add_log("⚠️ Dukascopy spot feed load nahi hua - delayed GC=F futures feed par fallback (plans BLOCKED)")
    except Exception as e:
        add_log(f"⚠️ Spot feed error {e} - delayed GC=F fallback")
    return LiveWebSource()


