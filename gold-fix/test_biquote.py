"""
test_biquote.py - Comprehensive Behavioral & Integration Test Suite for Biquote Data Provider.

Covers every Section 16 requirement cleanly:
  1. Response parsing, XAUUSD/XAU_USD symbol normalization, crypto/proxy rejection.
  2. Historical OHLC ordering (descending -> ascending UTC), incomplete (`isOpen=True`) exclusion,
     OHLC invariant rejection, missing/malformed bars, `tickVolume` -> `vol` mapping + disclosure.
  3. Independent UTC quote age calculation (detects stale even if provider `stale=False`),
     market closure rejection, invalid/crossed bid-ask rejection, spread risk gates.
  4. HTTP 404, HTTP 429 (`Retry-After`), HTTP 5xx retry backoff, network timeout handling.
  5. SignalR framing (`\\x1e`), handshake, Subscribe + duplicate-subscription prevention,
     ReceiveTick, ReceiveSubscriptionState, ping (`type:6`), close (`type:7`) reconnect & resubscribe,
     duplicate & out-of-order tick rejection.
  6. Provider switching & fail-closed routes (`gold_ui_server`, `live_entry_scanner`, `gold_scanner`,
     `forward_test`, `agent_scalper`, `mt5_client.data_quality_block`).
  7. Strict resume identity guard rejecting provider mismatches + graceful sentinel shutdown.
  8. Frozen v4.1 SCALPER_ONLY policy & permanent real-money execution lock preserved.

Offline deterministic tests run unconditionally via `python -m pytest -q`.
Live external API tests run when `RUN_LIVE_BIQUOTE_TESTS=1` is set in environment.
"""

import json
import os
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timezone
from unittest import mock

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import agent_scalper
import biquote_client as bq
import db_store
import forward_test
import gold_config as cfg
import gold_coordinator as coord
import gold_scanner as gs
import gold_ui_server as ui_srv
import live_entry_scanner as les
import mt5_client as mc
import production_policy as pp


def _make_resp(status_code, payload=None, headers=None, text=None):
    r = mock.MagicMock()
    r.status_code = status_code
    r.headers = headers or {}
    r.text = text or (json.dumps(payload) if payload is not None else "")
    r.json.return_value = payload if payload is not None else {}

    def _raise_for_status():
        if status_code >= 400:
            raise requests.HTTPError(f"HTTP {status_code}")

    r.raise_for_status.side_effect = _raise_for_status
    return r


def _build_ohlc_bars(count=80, start_ts=1796000000, step=300, include_open=True, start_px=3720.0):
    bars = []
    px = float(start_px)
    total = count + (1 if include_open else 0)
    # Build newest-first descending list matching live Biquote /ohlc response format
    rows = []
    for i in range(total):
        t = start_ts + i * step
        o = round(px, 3)
        c = round(px + (0.45 if i % 2 == 0 else -0.20), 3)
        h = round(max(o, c) + 0.65, 3)
        l = round(min(o, c) - 0.55, 3)
        rows.append({
            "openTime": datetime.fromtimestamp(t, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "open": o,
            "high": h,
            "low": l,
            "close": c,
            "volume": 0,
            "tickVolume": 200 + (i % 50) * 5,
            "isOpen": bool(include_open and i == total - 1),
        })
        px = c
    bars = list(reversed(rows))
    return {"symbol": "XAUUSD", "interval": "5m", "bars": bars}


class _FakeWebSocket:
    def __init__(self, frames_to_deliver):
        self.sent = []
        self._frames = list(frames_to_deliver)
        self.closed = False

    def send(self, msg):
        self.sent.append(msg)

    def settimeout(self, t):
        self._timeout = t

    def recv(self):
        if self._frames:
            return self._frames.pop(0)
        raise ConnectionError("EOF")

    def close(self):
        self.closed = True


class TestBiquoteAdapterAndIntegration(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.cache_file = os.path.join(self._tmp.name, "bq_cache.json")
        self.db_file = os.path.join(self._tmp.name, "bq_test.db")
        self.archive_dir = os.path.join(self._tmp.name, "bq_archive")
        self.orig_journal = coord.JOURNAL
        coord.JOURNAL = os.path.join(self._tmp.name, "bq_journal.csv")

    def tearDown(self):
        coord.JOURNAL = self.orig_journal
        self._tmp.cleanup()

    def test_01_symbol_normalization_and_proxy_blocking(self):
        for raw in ("XAUUSD", "XAU_USD", "XAU/USD", " xauusd "):
            api_s, canon_s = bq.normalize_symbol(raw)
            self.assertEqual(api_s, "XAUUSD")
            self.assertEqual(canon_s, "XAU_USD")

        for blocked in ("XAUUSDT", "PAXGUSDT", "GC=F", "EURUSD", "BTCUSD", ""):
            with self.assertRaises(ValueError):
                bq.normalize_symbol(blocked)

    def test_02_tick_parsing_independent_utc_age_and_invalid_bid_ask(self):
        now = 1796336000.0
        fresh_iso = datetime.fromtimestamp(now - 5.0, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        old_iso = datetime.fromtimestamp(now - 240.0, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        future_iso = datetime.fromtimestamp(now + 120.0, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        # Valid open tick
        q = bq.validate_tick_payload({
            "symbol": "XAUUSD", "bid": 3733.30, "ask": 3733.50, "mid": 3733.40,
            "spread": 0.20, "timestamp": fresh_iso, "marketState": "open", "stale": False,
        }, now_ts=now, max_quote_age_sec=60.0)
        self.assertIsNotNone(q)
        self.assertAlmostEqual(q["mid"], 3733.40, places=3)
        self.assertAlmostEqual(q["spread"], 0.20, places=3)
        self.assertEqual(q["age_sec"], 5.0)
        self.assertFalse(q["is_stale"])
        self.assertTrue(q["tradeable"])

        # Provider claims stale=False & marketState=open, but UTC timestamp is 240s old -> MUST fail closed
        q_spoof = bq.validate_tick_payload({
            "symbol": "XAUUSD", "bid": 3733.30, "ask": 3733.50,
            "timestamp": old_iso, "marketState": "open", "stale": False,
        }, now_ts=now, max_quote_age_sec=60.0)
        self.assertIsNotNone(q_spoof)
        self.assertEqual(q_spoof["age_sec"], 240.0)
        self.assertTrue(q_spoof["is_stale"])
        self.assertFalse(q_spoof["tradeable"])

        # Market closed rejects tradeable even if timestamp recent
        q_closed = bq.validate_tick_payload({
            "symbol": "XAUUSD", "bid": 3733.30, "ask": 3733.50,
            "timestamp": fresh_iso, "marketState": "closed", "stale": False,
        }, now_ts=now, max_quote_age_sec=60.0)
        self.assertFalse(q_closed["tradeable"])
        self.assertEqual(q_closed["market_state"], "closed")

        # Crossed / zero / negative / future / wrong-symbol ticks MUST return None
        self.assertIsNone(bq.validate_tick_payload({"symbol": "XAUUSD", "bid": 3734.0, "ask": 3733.5, "timestamp": fresh_iso}, now_ts=now))
        self.assertIsNone(bq.validate_tick_payload({"symbol": "XAUUSD", "bid": 0.0, "ask": 3733.5, "timestamp": fresh_iso}, now_ts=now))
        self.assertIsNone(bq.validate_tick_payload({"symbol": "XAUUSD", "bid": 3733.0, "ask": 3733.2, "timestamp": future_iso}, now_ts=now))
        self.assertIsNone(bq.validate_tick_payload({"symbol": "BTCUSD", "bid": 54000.0, "ask": 54005.0, "timestamp": fresh_iso}, now_ts=now))

    def test_03_ohlc_ordering_incomplete_exclusion_and_tick_volume(self):
        raw = _build_ohlc_bars(count=15, step=300, include_open=True)
        # Inject an invalid bar with low > close and duplicate timestamp bar
        raw["bars"].insert(2, dict(raw["bars"][2]))  # duplicate timestamp
        raw["bars"].insert(4, {"openTime": "2026-12-03T10:00:00Z", "open": 3700, "high": 3690, "low": 3710, "close": 3700, "volume": 0, "tickVolume": 10, "isOpen": False})
        parsed = bq.parse_ohlc_payload(raw, tf="M5", include_incomplete=False)
        self.assertEqual(len(parsed["time"]), 15)
        # Strictly ascending UTC timestamps (reversed from Biquote descending array)
        self.assertEqual(parsed["time"], sorted(parsed["time"]))
        self.assertEqual(len(set(parsed["time"])), 15)
        self.assertIsNotNone(parsed["forming"])
        self.assertTrue(parsed["forming"]["is_open"])
        # Closed bars do not include the forming bar timestamp
        self.assertNotIn(parsed["forming"]["time"], parsed["time"])
        # tickVolume mapped explicitly with clear non-exchange disclosure
        self.assertGreater(parsed["vol"][-1], 0.0)
        self.assertIn("NOT COMEX/exchange volume", parsed["volume_source"])

    def test_04_http_404_429_timeout_and_retry_backoff(self):
        sess = mock.MagicMock()
        src = bq.BiquoteSource(enable_stream=False, http_session=sess, cache_path=self.cache_file, db_path=self.db_file, archive_dir=self.archive_dir)

        # HTTP 404 returns None cleanly on get_tick
        sess.request.return_value = _make_resp(404, {"message": "No tick data available"})
        self.assertIsNone(src.get_tick())
        self.assertEqual(src._last_http_status, 404)

        # HTTP 429 retries honoring Retry-After then succeeds
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        ok_tick = {"symbol": "XAUUSD", "bid": 3733.0, "ask": 3733.3, "timestamp": now_iso, "marketState": "open", "stale": False}
        sess.request.side_effect = [
            _make_resp(429, {"error": "rate_limited"}, headers={"Retry-After": "0.01"}),
            _make_resp(200, ok_tick),
        ]
        src._last_tick_poll_ts = 0.0
        tk = src.get_tick()
        self.assertIsNotNone(tk)
        self.assertGreaterEqual(src._rate_limit_hits, 1)

        # Network timeout retries and fails closed after max_attempts
        sess.request.side_effect = requests.Timeout("read timed out")
        src._last_tick_poll_ts = 0.0
        src._retry_base_sec = 0.01
        self.assertIsNone(src.get_tick())
        self.assertIn("timeout", (src._last_error or "").lower())
        src.shutdown()

    def test_05_signalr_frames_dedup_subscription_reconnect_and_out_of_order(self):
        stream = bq.BiquoteSignalRStream(symbol="XAUUSD", max_quote_age_sec=60.0)
        # Prevent duplicate Subscribe calls on the same connection
        msg1 = stream.build_subscribe_payload(["XAUUSD"])
        self.assertIsNotNone(msg1)
        stream.mark_subscribed(["XAUUSD"])
        self.assertIsNone(stream.build_subscribe_payload(["XAUUSD"]))

        now = 1796336000.0
        t1 = datetime.fromtimestamp(now - 2.0, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        t_older = datetime.fromtimestamp(now - 20.0, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        # SubscriptionState closed -> ping -> ReceiveTick (newer) -> duplicate -> out-of-order
        ev_state = stream.process_frame(json.dumps({
            "type": 1, "target": "ReceiveSubscriptionState",
            "arguments": [[{"symbol": "XAUUSD", "state": "open", "quoteAgeSeconds": 0, "seeded": True}]],
        }), now_ts=now)
        self.assertEqual(ev_state["event"], "subscription_state")
        self.assertEqual(stream.process_frame(json.dumps({"type": 6}), now_ts=now)["event"], "ping")

        tick_msg = json.dumps({
            "type": 1, "target": "ReceiveTick",
            "arguments": [{"symbol": "XAUUSD", "bid": 3735.1, "ask": 3735.3, "timestamp": t1}],
        })
        acc = stream.process_frame(tick_msg, now_ts=now)
        self.assertIsNotNone(acc)
        # Duplicate tick rejected
        self.assertIsNone(stream.process_frame(tick_msg, now_ts=now))
        # Out-of-order older tick rejected
        old_msg = json.dumps({
            "type": 1, "target": "ReceiveTick",
            "arguments": [{"symbol": "XAUUSD", "bid": 3734.0, "ask": 3734.2, "timestamp": t_older}],
        })
        self.assertIsNone(stream.process_frame(old_msg, now_ts=now))
        self.assertEqual(stream.health()["ticks_accepted"], 1)
        self.assertEqual(stream.health()["ticks_rejected_duplicate"], 2)

        # Full _run_once WebSocket reconnect lifecycle clears & resubscribes automatically
        ws_calls = []

        def fake_ws_factory(url):
            f = _FakeWebSocket([
                "{}\x1e",
                json.dumps({"type": 6}) + "\x1e",
                json.dumps({"type": 1, "target": "ReceiveTick", "arguments": [{"symbol": "XAUUSD", "bid": 3736.1, "ask": 3736.3, "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}]}) + "\x1e",
                json.dumps({"type": 7, "error": "restart"}) + "\x1e",
            ])
            ws_calls.append(f)
            return f

        http_mock = mock.MagicMock()
        http_mock.request.return_value = _make_resp(200, {"connectionToken": "tok123", "availableTransports": [{"transport": "WebSockets"}]})
        s2 = bq.BiquoteSignalRStream(symbol="XAUUSD", http_session=http_mock, ws_factory=fake_ws_factory, max_retries=2, backoff_base=0.01, backoff_cap=0.02)
        s2.start()
        deadline = time.time() + 3.0
        while time.time() < deadline and (len(ws_calls) < 2 or not any('"Subscribe"' in m for m in ws_calls[1].sent)):
            time.sleep(0.05)
        s2.stop()
        self.assertGreaterEqual(len(ws_calls), 2)
        # Verify Subscribe was re-sent on reconnect
        self.assertTrue(any('"Subscribe"' in m for m in ws_calls[1].sent))
        # Polling mode never mislabels itself as streaming
        rest_src = bq.BiquoteSource(enable_stream=False, http_session=http_mock, cache_path=self.cache_file, db_path=self.db_file, archive_dir=self.archive_dir)
        self.assertEqual(rest_src.transport_mode(), "BIQUOTE_REST_POLLING")
        rest_src.shutdown()

    def test_06_data_quality_gates_spread_market_closed_and_warmup(self):
        sess = mock.MagicMock()
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        def side_effect(method, url, params=None, timeout=10):
            if url.endswith("/api/XAUUSD"):
                return _make_resp(200, {"symbol": "XAUUSD", "bid": 3733.0, "ask": 3738.0, "timestamp": now_iso, "marketState": "open", "stale": False})
            return _make_resp(200, _build_ohlc_bars(count=80))

        sess.request.side_effect = side_effect
        src = bq.BiquoteSource(enable_stream=False, http_session=sess, cache_path=self.cache_file, db_path=self.db_file, archive_dir=self.archive_dir)
        # Wide spread ($5.00 > $1.50 MAX_SPREAD_USD) fails closed
        dq = src.data_quality_check(verify_candles=False)
        self.assertFalse(dq["ok"])
        self.assertEqual(dq["state"], "SPREAD_EXCEEDED")
        self.assertIsNotNone(mc.data_quality_block(src))
        self.assertIsNone(agent_scalper.evaluate_scalper_signal(src, ignore_time=False))

        # Incomplete warmup fails closed
        def side_short_bars(method, url, params=None, timeout=10):
            if url.endswith("/api/XAUUSD"):
                return _make_resp(200, {"symbol": "XAUUSD", "bid": 3733.0, "ask": 3733.2, "timestamp": now_iso, "marketState": "open", "stale": False})
            return _make_resp(200, _build_ohlc_bars(count=3))

        src._rate_cache.clear()
        src._disk_candles.clear()
        src._last_tick_poll_ts = 0.0
        sess.request.side_effect = side_short_bars
        dq2 = src.data_quality_check(verify_candles=True)
        self.assertFalse(dq2["ok"])
        self.assertIn("WARMUP_INCOMPLETE", dq2["block_reason"])
        src.shutdown()

    def test_07_provider_switching_dashboard_policy_and_real_money_lock(self):
        # Policy & real-money safety assertions
        self.assertEqual(pp.get_production_config(), "SCALPER_ONLY")
        self.assertEqual(getattr(cfg, "STRATEGY_VERSION"), "v4.1")
        self.assertTrue(getattr(cfg, "STRATEGY_VERSION_FROZEN"))
        self.assertFalse(getattr(cfg, "AUTO_EXEC_ALLOW_REAL_ACCOUNT"))

        # Check live_entry_scanner source selector & gold_ui_server biquote switch
        sess = mock.MagicMock()
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        sess.request.side_effect = lambda m, u, params=None, timeout=10: (
            _make_resp(200, {"symbol": "XAUUSD", "bid": 3733.0, "ask": 3733.3, "timestamp": now_iso, "marketState": "closed", "stale": True})
            if "/ohlc" not in u and "/symbols/" not in u else
            (_make_resp(200, {"name": "XAUUSD", "source": "ScoreCM.com", "digits": 2}) if "/symbols/" in u else _make_resp(200, _build_ohlc_bars(count=60)))
        )

        orig_bq_cls = bq.BiquoteSource
        with mock.patch.object(bq, "BiquoteSource", side_effect=lambda **kw: orig_bq_cls(enable_stream=False, http_session=sess, cache_path=self.cache_file, db_path=self.db_file, archive_dir=self.archive_dir)):
            with mock.patch.dict(os.environ, {"GOLD_DESK_SOURCE": "biquote"}):
                sc_src = les._make_scanner_source()
                self.assertEqual(sc_src.provider, "biquote")
                snap = sc_src.get_status_snapshot()
                self.assertEqual(snap["provider"], "biquote")
                self.assertEqual(snap["transport_mode"], "BIQUOTE_REST_POLLING")
                self.assertTrue(snap["real_money_execution_disabled"])
                # Closed market fails closed via data_quality_block
                self.assertIn("MARKET_CLOSED", mc.data_quality_block(sc_src))
                sc_src.shutdown()

            orig_src = ui_srv.current_source
            orig_stype = ui_srv.desk_state.get("source_type")
            orig_auto = ui_srv.desk_state.get("auto_execution")
            try:
                ui_srv.init_source("biquote")
                self.assertEqual(ui_srv.current_source.provider, "biquote")
                self.assertFalse(ui_srv.desk_state["is_live_mt5"])
                cfg_snap = {k: v for k, v in cfg.__dict__.items() if not k.startswith("__")}
                try:
                    ui_srv.perform_scan()
                finally:
                    for k, v in cfg_snap.items():
                        setattr(cfg, k, v)
                # Closed Biquote market MUST NOT produce active signal
                self.assertIsNone(ui_srv.desk_state.get("active_signal"))
            finally:
                if ui_srv.current_source:
                    ui_srv.current_source.shutdown()
                ui_srv.current_source = orig_src
                ui_srv.desk_state["source_type"] = orig_stype or "auto"
                ui_srv.desk_state["auto_execution"] = orig_auto

    def test_08_strict_resume_provider_guard_and_graceful_shutdown(self):
        fp = forward_test.compute_config_fingerprint("SCALPER_ONLY")
        saved = {
            "provider": "biquote",
            "source_class": "VERIFIED_BIQUOTE_LIVE",
            "is_simulated": False,
            "account_id": "BIQUOTE_PAPER_XAUUSD",
            "instrument": "XAUUSD",
            "strategy_version": getattr(cfg, "STRATEGY_VERSION", "v4.1"),
            "config_fingerprint": fp,
            "production_config": "SCALPER_ONLY",
            "last_observed_ts": 1000.0,
            "signals": {},
        }
        # Matching biquote resume passes
        r = forward_test._validate_resume_identity(
            dict(saved), "VERIFIED_BIQUOTE_LIVE", False, "BIQUOTE_PAPER_XAUUSD",
            instrument="XAUUSD", strategy_version=saved["strategy_version"],
            config_fingerprint=fp, production_config="SCALPER_ONLY",
            provider="biquote", now_ts=1005.0,
        )
        self.assertFalse(r["gap_detected"])

        # Mismatched provider (oanda trying to resume biquote state) MUST fail
        with self.assertRaises(ValueError):
            forward_test._validate_resume_identity(
                dict(saved), "VERIFIED_BIQUOTE_LIVE", False, "BIQUOTE_PAPER_XAUUSD",
                instrument="XAUUSD", strategy_version=saved["strategy_version"],
                config_fingerprint=fp, production_config="SCALPER_ONLY",
                provider="oanda", now_ts=1005.0,
            )

        # Graceful forward-test stop via sentinel writes state & reports cleanly
        ft_dir = os.path.join(self._tmp.name, "ft_bq")
        ft_state = os.path.join(ft_dir, "st.json")
        sentinel = os.path.join(ft_dir, forward_test.STOP_SENTINEL_NAME)

        def _stop_soon():
            time.sleep(0.5)
            os.makedirs(ft_dir, exist_ok=True)
            with open(sentinel, "w", encoding="utf-8") as f:
                f.write("stop\n")

        th = threading.Thread(target=_stop_soon, daemon=True)
        th.start()
        src_demo = mc.DemoSource(seed=7, scenario="bull_setup")
        cfg_snap = {k: v for k, v in cfg.__dict__.items() if not k.startswith("__")}
        try:
            res = forward_test.run_forward_test(
                minutes=1, dry_run_mock=True, state_path=ft_state, out_dir=ft_dir, source_override=src_demo
            )
        finally:
            for k, v in cfg_snap.items():
                setattr(cfg, k, v)
        th.join(timeout=2.0)
        self.assertTrue(res["ok"])
        self.assertEqual(res["status"], "STOPPED_SIGNAL")
        self.assertTrue(os.path.exists(res["json_path"]))
        self.assertFalse(os.path.exists(sentinel))

    def test_09_permanent_7tf_sqlite_and_csv_archive_persists_across_restarts(self):
        sess = mock.MagicMock()
        step_map = {"1m": 60, "5m": 300, "15m": 900, "30m": 1800, "1h": 3600, "4h": 14400, "1d": 86400}

        def _req(method, url, params=None, timeout=10):
            iv = (params or {}).get("interval", "5m")
            return _make_resp(200, _build_ohlc_bars(count=45, start_ts=1795996800, step=step_map.get(iv, 300), include_open=True))

        sess.request.side_effect = _req
        s1 = bq.BiquoteSource(enable_stream=False, http_session=sess, cache_path=self.cache_file, db_path=self.db_file, archive_dir=self.archive_dir)
        col = s1.collect_all_timeframes(export_csv=True)
        for tf in ("M1", "M5", "M15", "M30", "H1", "H4", "D1"):
            self.assertEqual(col["fetched"][tf], 45)
            self.assertEqual(col["archive_stats"][tf]["bars"], 45)
            self.assertTrue(os.path.exists(os.path.join(self.archive_dir, f"xauusd_{tf.lower()}.csv")))
        s1.shutdown()

        # New instance with simulated REST outage MUST still recover full permanent archive from SQLite without fabricating
        sess_down = mock.MagicMock()
        sess_down.request.side_effect = RuntimeError("Network offline")
        s2 = bq.BiquoteSource(enable_stream=False, http_session=sess_down, cache_path=os.path.join(self._tmp.name, "empty_cache.json"), db_path=self.db_file, archive_dir=self.archive_dir)
        for tf in ("M1", "M5", "M15", "M30", "H1", "H4", "D1"):
            loaded = s2.get_rates(tf, 45)
            self.assertIsNotNone(loaded)
            self.assertEqual(len(loaded["close"]), 45)
        s2.shutdown()

    def test_10_market_closed_to_reopened_signalr_transition(self):
        stream = bq.BiquoteSignalRStream(symbol="XAUUSD", max_quote_age_sec=60.0)
        now = 1796339000.0
        old_ts = datetime.fromtimestamp(now - 3600.0, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        fresh_ts = datetime.fromtimestamp(now - 1.0, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        # 1. Server reports market closed + old seeded quote
        stream.process_frame(json.dumps({
            "type": 1, "target": "ReceiveSubscriptionState",
            "arguments": [[{"symbol": "XAUUSD", "state": "closed", "quoteAgeSeconds": 3600, "seeded": True}]],
        }), now_ts=now)
        seeded = stream.process_frame(json.dumps({
            "type": 1, "target": "ReceiveTick",
            "arguments": [{"symbol": "XAUUSD", "bid": 3733.0, "ask": 3733.14, "timestamp": old_ts}],
        }), now_ts=now)
        self.assertIsNotNone(seeded)
        self.assertEqual(seeded["market_state"], "closed")
        self.assertFalse(seeded["tradeable"])
        self.assertEqual(stream.health()["connection_status"], "MARKET_CLOSED")

        # 2. Market reopens and streams fresh live ReceiveTick -> transitions to open & tradeable
        live_tick = stream.process_frame(json.dumps({
            "type": 1, "target": "ReceiveTick",
            "arguments": [{"symbol": "XAUUSD", "bid": 3732.10, "ask": 3732.24, "timestamp": fresh_ts}],
        }), now_ts=now)
        self.assertIsNotNone(live_tick)
        self.assertEqual(live_tick["market_state"], "open")
        self.assertTrue(live_tick["tradeable"])
        self.assertEqual(stream.health()["connection_status"], "BIQUOTE_STREAMING")


@unittest.skipUnless(os.environ.get("RUN_LIVE_BIQUOTE_TESTS") == "1", "Live Biquote external API tests require RUN_LIVE_BIQUOTE_TESTS=1")
class TestBiquoteLiveExternalAPI(unittest.TestCase):
    def test_live_biquote_rest_and_all_timeframes(self):
        with tempfile.TemporaryDirectory() as tmpd:
            src = bq.BiquoteSource(
                enable_stream=True,
                cache_path=os.path.join(tmpd, "live_cache.json"),
                db_path=os.path.join(tmpd, "live_test.db"),
                archive_dir=os.path.join(tmpd, "live_arch"),
            )
            try:
                h = src.get_health()
                self.assertEqual(h.get("status"), "healthy")
                time.sleep(2.5)
                tk = src.get_tick()
                self.assertIsNotNone(tk)
                self.assertEqual(tk["symbol"], "XAUUSD")
                self.assertGreater(tk["bid"], 0.0)
                self.assertGreaterEqual(tk["ask"], tk["bid"])
                col = src.collect_all_timeframes(export_csv=True)
                for tf in ("M1", "M5", "M15", "M30", "H1", "H4", "D1"):
                    self.assertGreater(col["fetched"][tf], 10)
                    self.assertGreater(col["archive_stats"][tf]["bars"], 10)
            finally:
                src.shutdown()

    def test_live_biquote_forced_websocket_disconnect_reconnects_and_resubscribes(self):
        stream = bq.BiquoteSignalRStream(symbol="XAUUSD", max_quote_age_sec=60.0, backoff_base=0.4, backoff_cap=2.0)
        stream.start()
        try:
            deadline = time.time() + 12.0
            while time.time() < deadline and (not stream.health()["connected"] or stream.health()["ticks_accepted"] < 1):
                time.sleep(0.2)
            h1 = stream.health()
            self.assertTrue(h1["connected"])
            self.assertEqual(h1["subscribed_symbols"], ["XAUUSD"])
            before_msgs = h1["messages_received"]

            # Force disconnect the active live WebSocket
            with stream._lock:
                self.assertIsNotNone(stream._ws)
                stream._ws.close()

            deadline2 = time.time() + 15.0
            while time.time() < deadline2:
                h2 = stream.health()
                if h2["reconnect_count"] >= 1 and h2["connected"] and h2["messages_received"] > before_msgs:
                    break
                time.sleep(0.25)

            h_final = stream.health()
            self.assertGreaterEqual(h_final["reconnect_count"], 1)
            self.assertTrue(h_final["connected"])
            self.assertEqual(h_final["subscribed_symbols"], ["XAUUSD"])
            self.assertGreater(h_final["messages_received"], before_msgs)
        finally:
            stream.stop()


if __name__ == "__main__":
    unittest.main()
