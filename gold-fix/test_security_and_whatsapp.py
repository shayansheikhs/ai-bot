import base64
import json
import os
import sys
import unittest
from io import BytesIO
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import alerts_email as em
import alerts_telegram as tg
import alerts_whatsapp as wa
import gold_ui_server as srv
import smc_chart


class _FakeResp:
    def __init__(self, status=200, body=b'{"ok":true}'):
        self.status = status
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self._body


def _make_fake_handler(method="GET", path="/api/status", headers=None, client_ip="203.0.113.10"):
    h = srv.DeskRequestHandler.__new__(srv.DeskRequestHandler)
    h.command = method
    h.path = path
    h.request_version = "HTTP/1.1"
    h.client_address = (client_ip, 51234)
    raw_hdrs = headers or {}
    h.headers = {k: v for k, v in raw_hdrs.items()}
    h._sent_code = None
    h._sent_headers = {}
    h.wfile = BytesIO()

    def send_response(code, message=None):
        h._sent_code = code

    def send_header(k, v):
        h._sent_headers[k] = v

    def end_headers():
        h._security_headers()

    h.send_response = send_response
    h.send_header = send_header
    h.end_headers = end_headers
    return h


class TestSecurityAndWhatsApp(unittest.TestCase):
    def setUp(self):
        em._SENT_CACHE.clear()
        wa._SENT_CACHE.clear()
        with srv._AUTH_LOCK:
            srv._AUTH_FAILURES.clear()

    def test_bind_security_blocks_public_without_strong_auth(self):
        ok, err = srv.validate_bind_security("0.0.0.0", "", "")
        self.assertFalse(ok)
        self.assertIn("Refusing", err)

        ok2, _ = srv.validate_bind_security("0.0.0.0", "admin", "short")
        self.assertFalse(ok2)

        ok3, err3 = srv.validate_bind_security("127.0.0.1", "", "")
        self.assertTrue(ok3)
        self.assertIsNone(err3)

        ok4, err4 = srv.validate_bind_security("0.0.0.0", "shayan", "StrongPass#2026")
        self.assertTrue(ok4)
        self.assertIsNone(err4)

    def test_basic_auth_and_rate_limit_and_headers(self):
        with mock.patch.dict(os.environ, {"GOLD_DESK_AUTH_USER": "shayan", "GOLD_DESK_AUTH_PASS": "StrongPass#2026"}, clear=False):
            # Missing credentials -> 401 + security headers
            h1 = _make_fake_handler(headers={}, client_ip="198.51.100.7")
            self.assertFalse(h1._require_auth_if_configured())
            self.assertEqual(h1._sent_code, 401)
            self.assertEqual(h1._sent_headers.get("X-Content-Type-Options"), "nosniff")
            self.assertEqual(h1._sent_headers.get("X-Frame-Options"), "SAMEORIGIN")
            self.assertEqual(h1._sent_headers.get("Referrer-Policy"), "no-referrer")

            # Valid credentials -> passes + authorized mutation from same host
            tok = base64.b64encode(b"shayan:StrongPass#2026").decode("ascii")
            h_ok = _make_fake_handler(
                headers={
                    "Authorization": f"Basic {tok}",
                    "Host": "gold.example.com",
                    "Origin": "https://gold.example.com",
                },
                client_ip="198.51.100.7",
            )
            self.assertTrue(h_ok._require_auth_if_configured())
            self.assertTrue(h_ok._is_authorized_mutation())

            # 10 consecutive bad attempts trigger 429 rate limit
            bad_tok = base64.b64encode(b"shayan:WrongPass").decode("ascii")
            for _ in range(10):
                h_bad = _make_fake_handler(headers={"Authorization": f"Basic {bad_tok}"}, client_ip="198.51.100.99")
                self.assertFalse(h_bad._require_auth_if_configured())
                self.assertEqual(h_bad._sent_code, 401)
            h_lim = _make_fake_handler(headers={"Authorization": f"Basic {bad_tok}"}, client_ip="198.51.100.99")
            self.assertFalse(h_lim._require_auth_if_configured())
            self.assertEqual(h_lim._sent_code, 429)

    def test_whatsapp_callmebot_meta_twilio_and_policy_gate(self):
        fake_track_a = {"approved": True, "strategy_id": "SMC_SWEEP_MSS", "side": "BUY", "grade": "GRADE A", "agent_4": {"entry": 3770.0, "sl": 3760.0, "tp1": 3785.0}}
        fake_s1 = {"approved": True, "strategy_id": "S1_M5_DISP_ACTIVE", "key": "SCALPER_S1_BUY_1", "side": "BUY", "grade": "V4_SCALPER", "agent_3": {"mss_reason": "M5 disp"}, "agent_4": {"entry": 3775.0, "sl": 3765.0, "tp1": 3790.0, "tp2": 3800.0, "sl_distance": 10.0, "lot": 0.01, "risk_usd": 10.0, "net_rr_tp1": 1.5}}

        # 1. CallMeBot
        captured = []
        def fake_urlopen(req, timeout=12):
            captured.append((req.full_url, req.method, dict(req.header_items()), req.data))
            return _FakeResp(200)

        with mock.patch.dict(os.environ, {"WHATSAPP_PROVIDER": "callmebot", "WHATSAPP_CALLMEBOT_PHONE": "+923001234567", "WHATSAPP_CALLMEBOT_APIKEY": "cb_key_123"}, clear=False):
            with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
                self.assertFalse(wa.notify_signal(fake_track_a))  # Track A blocked under SCALPER_ONLY
                self.assertTrue(wa.notify_signal(fake_s1))
                self.assertFalse(wa.notify_signal(fake_s1))  # Dedup blocks duplicate
        self.assertEqual(len(captured), 1)
        self.assertIn("api.callmebot.com/whatsapp.php", captured[0][0])
        self.assertIn("apikey=cb_key_123", captured[0][0])

        # 2. Meta Cloud API
        captured.clear()
        with mock.patch.dict(os.environ, {"WHATSAPP_PROVIDER": "meta", "WHATSAPP_META_TOKEN": "meta_tok", "WHATSAPP_META_PHONE_NUMBER_ID": "999888", "WHATSAPP_TO_PHONE": "923001234567"}, clear=False):
            with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
                self.assertTrue(wa.send_alert("Test Meta"))
        self.assertIn("graph.facebook.com/v20.0/999888/messages", captured[0][0])
        body = json.loads(captured[0][3].decode("utf-8"))
        self.assertEqual(body["messaging_product"], "whatsapp")
        self.assertEqual(body["text"]["body"], "Test Meta")

        # 3. Twilio
        captured.clear()
        with mock.patch.dict(os.environ, {"WHATSAPP_PROVIDER": "twilio", "TWILIO_ACCOUNT_SID": "AC123", "TWILIO_AUTH_TOKEN": "tw_tok", "TWILIO_WHATSAPP_FROM": "+14155238886", "TWILIO_WHATSAPP_TO": "+923001234567"}, clear=False):
            with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
                self.assertTrue(wa.send_alert("Test Twilio"))
        self.assertIn("api.twilio.com/2010-04-01/Accounts/AC123/Messages.json", captured[0][0])
        self.assertIn("Basic ", captured[0][2].get("Authorization", ""))

    def test_whatsapp_scenario_opt_in(self):
        scen_ready = {"id": "SCENARIO_A_PULLBACK_SELL", "title": "Scenario A", "side": "SELL", "status": "TRIGGER_READY", "zone_low": 3776.0, "zone_high": 3778.0, "live_mid": 3776.5, "sl": 3784.0, "tp1": 3757.0, "tp2": 3750.0, "partial_rule": "55%", "invalidation_rule": "M15 > 3781", "verdict": "READY", "bar_time_sec": 1796745900}
        with mock.patch.dict(os.environ, {"WHATSAPP_PROVIDER": "callmebot", "WHATSAPP_CALLMEBOT_PHONE": "923001234567", "WHATSAPP_CALLMEBOT_APIKEY": "k", "WHATSAPP_NOTIFY_SCENARIOS": "0"}, clear=False):
            with mock.patch("alerts_whatsapp.send_alert", return_value=True) as m_send:
                self.assertFalse(wa.notify_scenario(scen_ready))
                m_send.assert_not_called()
        with mock.patch.dict(os.environ, {"WHATSAPP_PROVIDER": "callmebot", "WHATSAPP_CALLMEBOT_PHONE": "923001234567", "WHATSAPP_CALLMEBOT_APIKEY": "k", "WHATSAPP_NOTIFY_SCENARIOS": "1"}, clear=False):
            with mock.patch("alerts_whatsapp.send_alert", return_value=True) as m_send:
                self.assertTrue(wa.notify_scenario(scen_ready))
                self.assertFalse(wa.notify_scenario(scen_ready))  # deduplicated
                m_send.assert_called_once()

    def test_email_alerts_config_policy_smtp_and_telegram_fanout(self):
        with mock.patch.dict(os.environ, {"SMTP_USER": "", "SMTP_APP_PASSWORD": "", "EMAIL_TO": ""}, clear=False):
            self.assertFalse(em.is_configured())

        # Strips spaces in Gmail App Password and falls back EMAIL_TO -> SMTP_USER
        with mock.patch.dict(os.environ, {"SMTP_USER": "sender@example.com", "SMTP_APP_PASSWORD": "abcd efgh ijkl mnop", "EMAIL_TO": ""}, clear=False):
            self.assertTrue(em.is_configured())
            self.assertEqual(em._smtp_password(), "abcdefghijklmnop")
            self.assertEqual(em.recipients(), ["sender@example.com"])

        fake_track_a = {"approved": True, "strategy_id": "SMC_SWEEP_MSS", "side": "BUY", "grade": "GRADE A", "agent_4": {"entry": 3770.0, "sl": 3760.0, "tp1": 3785.0}}
        fake_s1 = {"approved": True, "strategy_id": "S1_M5_DISP_ACTIVE", "key": "SCALPER_S1_BUY_EM_1", "side": "BUY", "grade": "V4_SCALPER", "agent_3": {"mss_reason": "M5 disp"}, "agent_4": {"entry": 3775.0, "sl": 3765.0, "tp1": 3785.0, "tp2": 3797.0, "sl_distance": 10.0, "lot": 0.01, "risk_usd": 10.0, "net_rr_tp1": 1.0}}

        sent_msgs = []
        class _FakeSMTP:
            def __init__(self, host, port, timeout=15):
                self.host = host
                self.port = port
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def login(self, user, pw):
                self.logged_in = (user, pw)
            def send_message(self, msg):
                sent_msgs.append(msg)

        with mock.patch.dict(os.environ, {"SMTP_USER": "sender@example.com", "SMTP_APP_PASSWORD": "abcd efgh ijkl mnop", "EMAIL_TO": "target@example.com", "WHATSAPP_PROVIDER": "disabled"}, clear=False):
            with mock.patch("smtplib.SMTP_SSL", side_effect=_FakeSMTP):
                # Track A blocked by SCALPER_ONLY
                self.assertFalse(em.notify_signal(fake_track_a))
                self.assertEqual(len(sent_msgs), 0)
                # S1 allowed
                self.assertTrue(em.notify_signal(fake_s1))
                self.assertFalse(em.notify_signal(fake_s1))  # dedup
                self.assertEqual(len(sent_msgs), 1)
                self.assertEqual(sent_msgs[0]["To"], "target@example.com")
                self.assertIn("GOLD SIGNAL", sent_msgs[0]["Subject"])

                # Telegram notify_outcome fans out to Email
                with mock.patch("alerts_telegram.send_alert", return_value=True):
                    tg.notify_outcome("SCALPER_S1_BUY_EM_1", "TP1_HIT", price=3785.0, r_mult=0.55)
                self.assertEqual(len(sent_msgs), 2)
                self.assertIn("TP1_HIT", sent_msgs[1]["Subject"])

    def test_healthz_unauthenticated_safe_and_post_test_email_protected(self):
        secret_pw = "super_secret_app_pw"
        with mock.patch.dict(os.environ, {
            "GOLD_DESK_AUTH_USER": "shayan",
            "GOLD_DESK_AUTH_PASS": "StrongPass#2026",
            "SMTP_USER": "private_sender@example.com",
            "SMTP_APP_PASSWORD": secret_pw,
            "EMAIL_TO": "private_dest@example.com",
            "GOLD_DESK_CLOUD_PAPER": "1",
            "CLOUD_EXIT_POLICY": "PARTIAL_BE_V4",
        }, clear=False):
            # 1. GET /api/healthz succeeds WITHOUT auth and leaks zero credentials
            h_hz = _make_fake_handler(method="GET", path="/api/healthz", headers={}, client_ip="203.0.113.55")
            h_hz.do_GET()
            self.assertEqual(h_hz._sent_code, 200)
            raw_body = h_hz.wfile.getvalue().decode("utf-8")
            self.assertNotIn("private_sender@example.com", raw_body)
            self.assertNotIn("private_dest@example.com", raw_body)
            self.assertNotIn(secret_pw, raw_body)
            payload = json.loads(raw_body)
            self.assertTrue(payload["ok"])
            self.assertTrue(payload["real_money_disabled"])
            self.assertTrue(payload["email_configured"])
            self.assertTrue(payload["cloud_paper_enabled"])
            self.assertEqual(payload["exit_policy"], "PARTIAL_BE_V4")

            # 2. POST /api/test_email without auth is blocked (401)
            h_unauth = _make_fake_handler(method="POST", path="/api/test_email", headers={}, client_ip="198.51.100.77")
            h_unauth.do_POST()
            self.assertEqual(h_unauth._sent_code, 401)

            # 3. POST /api/test_email with valid Basic Auth succeeds when SMTP mocked
            tok = base64.b64encode(b"shayan:StrongPass#2026").decode("ascii")
            h_ok = _make_fake_handler(
                method="POST",
                path="/api/test_email",
                headers={"Authorization": f"Basic {tok}", "Host": "gold.example.com"},
                client_ip="198.51.100.77",
            )
            with mock.patch("alerts_email.send_alert", return_value=True) as m_em:
                h_ok.do_POST()
                m_em.assert_called_once()
            self.assertEqual(h_ok._sent_code, 200)
            resp_ok = json.loads(h_ok.wfile.getvalue().decode("utf-8"))
            self.assertTrue(resp_ok["ok"])
            self.assertTrue(resp_ok["sent"])
            self.assertEqual(resp_ok["recipients_count"], 1)

    def test_run_cloud_paper_tick_gating_and_state(self):
        fake_src = object()
        with mock.patch.dict(os.environ, {"GOLD_DESK_CLOUD_PAPER": "0"}, clear=False):
            with mock.patch("cloud_scan_and_paper.run_once") as m_run:
                self.assertIsNone(srv._run_cloud_paper_tick(fake_src))
                m_run.assert_not_called()

        mock_res = {
            "ok": True,
            "exit_policy": "PARTIAL_BE_V4",
            "reason": "NO_S1_TRIGGER",
            "trade_events": [],
            "new_signal": None,
            "active_trade": None,
            "stats": {"total_runs": 1, "closed_count": 0, "net_r": 0.0},
        }
        with mock.patch.dict(os.environ, {"GOLD_DESK_CLOUD_PAPER": "1"}, clear=False):
            with mock.patch("cloud_scan_and_paper.run_once", return_value=mock_res) as m_run:
                out = srv._run_cloud_paper_tick(fake_src)
                m_run.assert_called_once_with(src=fake_src, dry_run=False)
                self.assertEqual(out["exit_policy"], "PARTIAL_BE_V4")
                self.assertEqual(srv.desk_state["cloud_paper"]["exit_policy"], "PARTIAL_BE_V4")
                self.assertEqual(srv.desk_state["cloud_paper"]["stats"]["total_runs"], 1)

    def test_scenario_b_m5_red_dump_knife_guard(self):
        class _FakeChartSrc:
            def __init__(self, mid_px, m5_bars, m15_bars, h1_bars):
                self._mid = mid_px
                self._m5 = m5_bars
                self._m15 = m15_bars
                self._h1 = h1_bars

            def get_tick(self):
                return {"bid": self._mid - 0.07, "ask": self._mid + 0.07}

            def get_rates(self, tf, count):
                if tf == "M5":
                    return self._m5
                if tf == "M15":
                    return self._m15
                if tf == "H1":
                    return self._h1
                return {}

        def _bars(rows):
            return {
                "time": [1796740000 + i * 300 for i in range(len(rows))],
                "open": [r[0] for r in rows],
                "high": [r[1] for r in rows],
                "low": [r[2] for r in rows],
                "close": [r[3] for r in rows],
                "vol": [1500.0 for _ in rows],
            }

        # Uptrend M15 closing green @ 3790.92 above EMA20/50 (~3760-3770) and H1 uptrend
        m15_rows = [(3750.0 + i * 1.0, 3752.0 + i * 1.0, 3748.0 + i * 1.0, 3751.0 + i * 1.0) for i in range(59)]
        m15_rows.append((3770.93, 3797.03, 3756.74, 3790.92))
        m15_bars = _bars(m15_rows)
        h1_bars = _bars([(3740.0 + i * 0.5, 3743.0 + i * 0.5, 3738.0 + i * 0.5, 3741.0 + i * 0.5) for i in range(60)])

        # Case 1: FOMC 01:05 crash pattern — -$19.46 sharp red M5 dump
        m5_base = [(3772.0 + (i % 4), 3775.0 + (i % 4), 3770.0 + (i % 4), 3773.0 + (i % 4)) for i in range(58)]
        m5_crash = _bars(m5_base + [
            (3790.70, 3806.94, 3779.76, 3801.16),
            (3800.77, 3804.14, 3779.69, 3781.31),
        ])
        scens_crash = smc_chart.build_conditional_scenarios(_FakeChartSrc(3783.90, m5_crash, m15_bars, h1_bars), fvgs_m15=[])
        scen_b_crash = next(s for s in scens_crash if s["id"] == "SCENARIO_B_CONFIRMATION_BUY")
        self.assertTrue(scen_b_crash["m5_red_dump_guard"])
        self.assertEqual(scen_b_crash["status"], "WATCHING")
        self.assertIn("M5 RED DUMP GUARD", scen_b_crash["verdict"])

        # Case 2: Healthy gentle pullback (small -$1.50 body, live mid holds cleanly above confirm_close)
        m5_healthy = _bars(m5_base + [
            (3786.00, 3792.00, 3785.00, 3791.00),
            (3791.00, 3792.00, 3788.00, 3789.50),
        ])
        scens_ok = smc_chart.build_conditional_scenarios(_FakeChartSrc(3789.80, m5_healthy, m15_bars, h1_bars), fvgs_m15=[])
        scen_b_ok = next(s for s in scens_ok if s["id"] == "SCENARIO_B_CONFIRMATION_BUY")
        self.assertFalse(scen_b_ok["m5_red_dump_guard"])
        self.assertIn(scen_b_ok["status"], ("CONFIRMED_WAIT_PULLBACK", "TRIGGER_READY"))


if __name__ == "__main__":
    unittest.main()
