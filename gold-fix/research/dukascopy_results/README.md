Full-desk replay, Dukascopy XAUUSD spot M5 (bid, UTC), window 2025-04-01 -> 2026-11-04, spread $0.30, step 15m.
Walk-forward split 2026-01-17. Balance $150 (trades_*.csv) aur $1000 (bal1000_*.csv, MAX_RISK_USD cap $10).
$150: default 34 tr, 20.6% WR, +3.09R, PF 1.25, DD 3.28R | H1 PF 1.32 | H2 PF 0.69
      htf_align 23 tr, +0.64R, PF 1.07 | H1 1.25 | H2 0.00 ; atr_regime 15 tr, -2.03R, PF 0.64
      news_hist = default (koi trade news window mein nahi tha) ; htf+atr+news 7 tr, +0.33R PF 1.15 | H2 0.00
$1000: default 51 tr, 19.6%, -1.39R, PF 0.94, DD 6.82R ; htf_align 34 tr, +2.33R, PF 1.14 (H2 0.00)
Nateeja: koi filter dono halves mein behtar nahi -> sab default OFF.
