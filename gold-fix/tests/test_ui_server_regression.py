import os
import sys
import json
import threading
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import gold_ui_server as srv


def test_state_lock_is_reentrant_and_add_log_no_deadlock():
    assert isinstance(srv.state_lock, type(threading.RLock()))
    done = threading.Event()

    def worker():
        with srv.state_lock:
            srv.desk_state["active_signal"] = {"key": "TEST_KEY", "side": "BUY"}
            srv.desk_state["active_signal_time"] = 0
            srv.add_log("Regression check: active signal log inside lock")
        done.set()

    t = threading.Thread(target=worker, daemon=True)
    t.start()
    assert done.wait(timeout=2.0), "state_lock deadlocked when add_log was called"


def test_atomic_desk_snapshot_write(tmp_path):
    target = tmp_path / "desk_status.json"
    ok = srv._write_desk_snapshot_atomic({"total_scans": 42, "symbol": "XAUUSD"}, path=str(target))
    assert ok is True
    assert target.exists()
    data = json.loads(target.read_text(encoding="utf-8"))
    assert data["total_scans"] == 42


def test_json_helper_swallows_client_disconnect():
    class _BrokenWFile:
        def write(self, _data):
            raise ConnectionAbortedError("client disconnected")

    handler = srv.DeskRequestHandler.__new__(srv.DeskRequestHandler)
    handler.headers = {}
    handler.wfile = _BrokenWFile()
    handler.send_response = lambda code: None
    handler.send_header = lambda k, v: None
    handler.end_headers = lambda: None
    handler._json(200, {"ok": True})
