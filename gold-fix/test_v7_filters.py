import gold_config as cfg, research_filters as rf

class Src:
    def __init__(self, up): self.up = up
    def get_rates(self, tf, n, symbol=None):
        c = [100 + (i if self.up else -i) * 0.5 for i in range(n)]
        return {"open": c, "close": c, "high": [x + 1 for x in c], "low": [x - 1 for x in c], "time": list(range(n))}

def test_flags_off_by_default():
    assert cfg.REQUIRE_HTF_ALIGNMENT is False and cfg.USE_ATR_REGIME_FILTER is False
    assert rf.research_confirm_failures(Src(True), "SELL") == []

def test_htf_alignment():
    assert rf.htf_alignment(Src(True), "BUY")[0]
    assert not rf.htf_alignment(Src(True), "SELL")[0]

def test_fail_closed(monkeypatch):
    monkeypatch.setattr(cfg, "REQUIRE_HTF_ALIGNMENT", True)
    class Bad:
        def get_rates(self, *a, **k): return None
    assert rf.research_confirm_failures(Bad(), "BUY")
