import gold_config as cfg
def test_continuation_off_by_default():
    assert cfg.ENABLE_SWEEP_CONTINUATION is False and cfg.SWEEP_CONTINUATION_RR == 1.5
