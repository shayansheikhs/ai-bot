"""v7 optional filters (config flags, default OFF). Har function (ok, reason) deta hai; data na mile to fail-closed."""
import statistics
import gold_config as cfg


def _ema(vals, span):
    k = 2 / (span + 1); e = vals[0]
    for v in vals[1:]:
        e = v * k + e * (1 - k)
    return e


def htf_alignment(source, side):
    d1 = source.get_rates("D1", 120); h4 = source.get_rates("H4", 200)
    if not d1 or not h4:
        return False, "HTF alignment: D1/H4 data nahi (fail-closed)"
    d_up = d1["close"][-1] > _ema(d1["close"], cfg.HTF_D1_EMA)
    h_up = h4["close"][-1] > _ema(h4["close"], cfg.HTF_H4_EMA)
    want = side == "BUY"
    if d_up == want and h_up == want:
        return True, ""
    return False, f"HTF alignment nahi (D1 {'UP' if d_up else 'DOWN'}, 4H {'UP' if h_up else 'DOWN'}) - {side} skip"


def atr_regime(source):
    h1 = source.get_rates("H1", 260)
    if not h1 or len(h1["close"]) < 220:
        return False, "ATR regime: H1 data kam (fail-closed)"
    h, l, c = h1["high"], h1["low"], h1["close"]
    tr = [max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1])) for i in range(1, len(c))]
    atr = [sum(tr[i - 13:i + 1]) / 14 for i in range(13, len(tr))]
    ratio = atr[-1] / statistics.median(atr[-200:])
    if cfg.ATR_REGIME_MIN <= ratio <= cfg.ATR_REGIME_MAX:
        return True, ""
    return False, f"ATR regime {ratio:.2f}x ({cfg.ATR_REGIME_MIN}-{cfg.ATR_REGIME_MAX} ke bahar)"


def research_confirm_failures(source, side):
    out = []
    for flag, fn in (("REQUIRE_HTF_ALIGNMENT", lambda: htf_alignment(source, side)),
                     ("USE_ATR_REGIME_FILTER", lambda: atr_regime(source))):
        if getattr(cfg, flag, False):
            try:
                ok, why = fn()
            except Exception as e:
                ok, why = False, f"{flag} error ({e}) - fail-closed"
            if not ok:
                out.append(why)
    return out
