import json
import os
import sys
import time

import production_policy as pp

STATUS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "desk_status.json")

def main():
    start_time = time.time()

    while True:
        try:
            if os.path.exists(STATUS_FILE):
                with open(STATUS_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)

                prod_cfg = data.get("production_config") or pp.get_production_config()
                active_sig = data.get("active_signal")
                scalper_sig = data.get("scalper_signal")
                sell_audit = data.get("last_audit_sell") or {}
                buy_audit = data.get("last_audit_buy") or {}

                # Trigger ONLY on actionable signals permitted under active production_config
                if active_sig and pp.is_signal_actionable(active_sig, mode=prod_cfg)[0]:
                    print("TRIGGER_ACTIVE_SIGNAL:" + json.dumps(active_sig))
                    sys.exit(0)
                if scalper_sig and pp.is_signal_actionable(scalper_sig, mode=prod_cfg)[0]:
                    print("TRIGGER_SCALPER_SIGNAL:" + json.dumps(scalper_sig))
                    sys.exit(0)
                if pp.is_signal_actionable(sell_audit, mode=prod_cfg)[0]:
                    print("TRIGGER_SELL_APPROVED:" + json.dumps(sell_audit))
                    sys.exit(0)
                if pp.is_signal_actionable(buy_audit, mode=prod_cfg)[0]:
                    print("TRIGGER_BUY_APPROVED:" + json.dumps(buy_audit))
                    sys.exit(0)

        except Exception:
            pass

        # Timeout after 2 hours (7200s)
        if time.time() - start_time > 7200:
            print("WATCHER_TIMEOUT")
            sys.exit(0)

        time.sleep(5)

if __name__ == "__main__":
    main()

