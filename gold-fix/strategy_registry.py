"""
strategy_registry.py - Unified Versioned XAU/USD Strategy Registry, Smart Production Strategy Selector,
10-State Entry Confirmation State Machine, and Full Signal Explanation Engine.

Implements 24 explicit strategy definitions separated strictly into:
  - PRODUCTION        (walk-forward & OOS validated positive expectancy)
  - RESEARCH          (implemented research candidates — never trigger production orders)
  - DISABLED_NO_DATA  (require licensed CME COMEX L2/Aggressor Tape unavailable on OTC Spot)
"""
from datetime import datetime, timezone

import production_policy as pp


# 24 Versioned Strategy Definitions
STRATEGY_REGISTRY = {
    "ICT_SILVER_BULLET": {
        "id": "ICT_SILVER_BULLET",
        "name": "ICT Silver Bullet",
        "version": "1.2",
        "category": "reversal",
        "qualification_status": "RESEARCH",
        "regimes_allowed": ["WEAK_TREND", "BREAKOUT", "STRONG_BULL_TREND", "STRONG_BEAR_TREND"],
        "timeframes": ["M15", "M5"],
        "entry_conditions": ["Silver Bullet NY window (03-04, 10-11, 14-15 NY)", "Recent liquidity sweep", "Unmitigated FVG retest"],
        "confirmation_stages": ["SETUP_DETECTED", "LIQUIDITY_EVENT_CONFIRMED", "STRUCTURE_CONFIRMED", "DISPLACEMENT_CONFIRMED", "RETEST_PENDING", "ENTRY_CONFIRMED"],
        "sl_rule": "Beyond sweep or displacement candle swing + spread buffer",
        "target_rule": "TP1 2.0R, TP2 3.5R, opposing session liquidity",
        "invalidation_rule": "Close beyond FVG invalidation / opposing MSS",
        "expiry_bars": 6,
        "required_data": ["M15", "M5", "NY_TIME"],
        "risk_limits": {"max_risk_pct": 1.0, "min_net_rr": 1.8},
        "historical_metrics": {"n": 0, "pf": None, "expectancy_r": None, "max_dd_r": None, "oos_pf": None, "note": "Component tag tested inside coordinator ablation"},
    },
    "ICT_POWER_OF_THREE_AMD": {
        "id": "ICT_POWER_OF_THREE_AMD",
        "name": "ICT Power of Three / AMD",
        "version": "1.1",
        "category": "reversal",
        "qualification_status": "RESEARCH",
        "regimes_allowed": ["RANGING", "WEAK_TREND"],
        "timeframes": ["H1", "M15"],
        "entry_conditions": ["Asian accumulation range", "London manipulation outside range", "Distribution MSS"],
        "confirmation_stages": ["SETUP_DETECTED", "LIQUIDITY_EVENT_CONFIRMED", "STRUCTURE_CONFIRMED", "DISPLACEMENT_CONFIRMED", "ENTRY_CONFIRMED"],
        "sl_rule": "Beyond manipulation wick + 0.15x ATR",
        "target_rule": "Opposite Asian range boundary / 2.2R",
        "invalidation_rule": "Acceptance back past manipulation extreme",
        "expiry_bars": 8,
        "required_data": ["H1", "M15"],
        "risk_limits": {"max_risk_pct": 1.0, "min_net_rr": 1.8},
        "historical_metrics": {"n": 0, "pf": None, "expectancy_r": None, "max_dd_r": None, "oos_pf": None},
    },
    "ICT_JUDAS_SWING": {
        "id": "ICT_JUDAS_SWING",
        "name": "ICT Judas Swing",
        "version": "1.1",
        "category": "reversal",
        "qualification_status": "RESEARCH",
        "regimes_allowed": ["WEAK_TREND", "RANGING"],
        "timeframes": ["M15", "M5"],
        "entry_conditions": ["07:00-09:30 UTC sweep of Asian H/L", "False break reclaim + MSS"],
        "confirmation_stages": ["SETUP_DETECTED", "LIQUIDITY_EVENT_CONFIRMED", "STRUCTURE_CONFIRMED", "ENTRY_CONFIRMED"],
        "sl_rule": "Beyond Judas extreme + spread buffer",
        "target_rule": "Opposite Asian range extreme (min 1.8R)",
        "invalidation_rule": "Breakout acceptance past Judas extreme",
        "expiry_bars": 6,
        "required_data": ["M15", "M5"],
        "risk_limits": {"max_risk_pct": 1.0, "min_net_rr": 1.8},
        "historical_metrics": {"n": 0, "pf": None, "expectancy_r": None, "max_dd_r": None, "oos_pf": None},
    },
    "TURTLE_SOUP": {
        "id": "TURTLE_SOUP",
        "name": "Turtle Soup (20-Bar Failed Extreme)",
        "version": "1.0",
        "category": "reversal",
        "qualification_status": "RESEARCH",
        "regimes_allowed": ["RANGING", "LOW_VOLATILITY"],
        "timeframes": ["M15", "H1"],
        "entry_conditions": ["Sweep 20-bar high/low", "Same/next-bar reclaim + LTF CHoCH"],
        "confirmation_stages": ["SETUP_DETECTED", "LIQUIDITY_EVENT_CONFIRMED", "STRUCTURE_CONFIRMED", "ENTRY_CONFIRMED"],
        "sl_rule": "Sweep wick + 0.15x ATR",
        "target_rule": "Opposing swing / 2.0R",
        "invalidation_rule": "Close beyond sweep extreme",
        "expiry_bars": 4,
        "required_data": ["M15", "H1"],
        "risk_limits": {"max_risk_pct": 1.0, "min_net_rr": 1.8},
        "historical_metrics": {"n": 0, "pf": None, "expectancy_r": None, "max_dd_r": None, "oos_pf": None},
    },
    "LIQUIDITY_SWEEP_REVERSAL": {
        "id": "LIQUIDITY_SWEEP_REVERSAL",
        "name": "Liquidity Sweep Reversal",
        "version": "1.3",
        "category": "reversal",
        "qualification_status": "RESEARCH",
        "regimes_allowed": ["WEAK_TREND", "RANGING"],
        "timeframes": ["M15", "H1"],
        "entry_conditions": ["Equal/swing pool sweep", "Rejection close inside pool"],
        "confirmation_stages": ["SETUP_DETECTED", "LIQUIDITY_EVENT_CONFIRMED", "STRUCTURE_CONFIRMED", "ENTRY_CONFIRMED"],
        "sl_rule": "Beyond swept swing",
        "target_rule": "Opposing internal/external pool",
        "invalidation_rule": "Opposing displacement close",
        "expiry_bars": 6,
        "required_data": ["M15", "H1"],
        "risk_limits": {"max_risk_pct": 1.0, "min_net_rr": 1.8},
        "historical_metrics": {"n": 18, "pf": 1.05, "expectancy_r": 0.04, "max_dd_r": 4.2, "oos_pf": 1.01, "note": "Needs MSS+FVG filter to pass OOS edge threshold"},
    },
    "SWEEP_MSS_FVG_RETEST": {
        "id": "SWEEP_MSS_FVG_RETEST",
        "name": "Sweep + MSS + FVG Retest (9-Agent SMC)",
        "version": "4.1",
        "category": "reversal",
        "qualification_status": "RESEARCH",
        "regimes_allowed": ["WEAK_TREND", "STRONG_BULL_TREND", "STRONG_BEAR_TREND", "BREAKOUT", "RANGING", "CONSOLIDATION", "LOW_VOLATILITY"],
        "timeframes": ["H4", "H1", "M15"],
        "entry_conditions": ["HTF H4 non-neutral bias", "15M liquidity sweep & reclaim", "MSS + displacement", "Fresh FVG/OB retest + RVOL >= 1.2x"],
        "confirmation_stages": ["SETUP_DETECTED", "LIQUIDITY_EVENT_CONFIRMED", "STRUCTURE_CONFIRMED", "DISPLACEMENT_CONFIRMED", "RETEST_PENDING", "ENTRY_CONFIRMED"],
        "sl_rule": "True swing extreme + spread/ATR buffer [0.75-1.65x ATR]",
        "target_rule": "TP1 2.2R, TP2 3.5R, TP3 6.0R (runway checked >= 1.2R)",
        "invalidation_rule": "Close past swing SL or H4 bias flip",
        "expiry_bars": 6,
        "required_data": ["H4", "H1", "M15"],
        "risk_limits": {"max_risk_pct": 1.5, "min_net_rr": 1.8, "min_score": 70},
        "historical_metrics": {"n": 14, "pf": 2.38, "expectancy_r": 0.691, "max_dd_r": 3.0, "oos_pf": 1.41, "cost_sensitivity": "Verified @ $0.30-$1.00 spread", "note": "Track A Coordinator: analysis & diagnostics only in default SCALPER_ONLY production config; actionable only in COORDINATOR_ONLY/COMBINED research modes"},
    },
    "BREAKOUT_AND_RETEST": {
        "id": "BREAKOUT_AND_RETEST",
        "name": "Breakout and Retest",
        "version": "1.0",
        "category": "breakout",
        "qualification_status": "RESEARCH",
        "regimes_allowed": ["BREAKOUT", "STRONG_BULL_TREND", "STRONG_BEAR_TREND"],
        "timeframes": ["M15", "H1"],
        "entry_conditions": ["Clean range breakout close", "Pullback retest holding broken S/R"],
        "confirmation_stages": ["SETUP_DETECTED", "STRUCTURE_CONFIRMED", "DISPLACEMENT_CONFIRMED", "RETEST_PENDING", "ENTRY_CONFIRMED"],
        "sl_rule": "Behind broken level / retest low-high",
        "target_rule": "2.0R",
        "invalidation_rule": "Close back inside broken range",
        "expiry_bars": 6,
        "required_data": ["M15", "H1"],
        "risk_limits": {"max_risk_pct": 1.0, "min_net_rr": 1.8},
        "historical_metrics": {"n": 0, "pf": None, "expectancy_r": None, "max_dd_r": None, "oos_pf": None},
    },
    "BOS_CONTINUATION": {
        "id": "BOS_CONTINUATION",
        "name": "BOS Pullback Continuation",
        "version": "4.1",
        "category": "continuation",
        "qualification_status": "RESEARCH",
        "regimes_allowed": ["STRONG_BULL_TREND", "STRONG_BEAR_TREND", "WEAK_TREND", "BREAKOUT"],
        "timeframes": ["H4", "H1", "M15"],
        "entry_conditions": ["H4 trend aligned", "Pullback to equilibrium/FVG", "15M BOS + displacement >= 0.35x ATR"],
        "confirmation_stages": ["SETUP_DETECTED", "STRUCTURE_CONFIRMED", "DISPLACEMENT_CONFIRMED", "RETEST_PENDING", "ENTRY_CONFIRMED"],
        "sl_rule": "Behind pullback extreme (max 1.6x ATR)",
        "target_rule": "TP1 2.2R, TP2 3.5R",
        "invalidation_rule": "H4 trend flip or pullback low/high break",
        "expiry_bars": 6,
        "required_data": ["H4", "H1", "M15"],
        "risk_limits": {"max_risk_pct": 1.5, "min_net_rr": 1.8, "min_score": 70},
        "historical_metrics": {"n": 481, "pf": 1.08, "expectancy_r": 0.044, "max_dd_r": 14.0, "oos_pf": 0.93, "note": "Untouched 18m holdout PF 0.93 (-4.56R) — demoted to RESEARCH"},
    },
    "TREND_PULLBACK": {
        "id": "TREND_PULLBACK",
        "name": "Trend Pullback",
        "version": "1.0",
        "category": "continuation",
        "qualification_status": "RESEARCH",
        "regimes_allowed": ["STRONG_BULL_TREND", "STRONG_BEAR_TREND", "WEAK_TREND"],
        "timeframes": ["H1", "M15"],
        "entry_conditions": ["EMA20/50 aligned", "Pullback into 50-61.8% OTE"],
        "confirmation_stages": ["SETUP_DETECTED", "STRUCTURE_CONFIRMED", "RETEST_PENDING", "ENTRY_CONFIRMED"],
        "sl_rule": "Below OTE 79% / swing",
        "target_rule": "Prior trend extreme / 2.0R",
        "invalidation_rule": "Structure CHoCH against trend",
        "expiry_bars": 8,
        "required_data": ["H1", "M15"],
        "risk_limits": {"max_risk_pct": 1.0, "min_net_rr": 1.8},
        "historical_metrics": {"n": 0, "pf": None, "expectancy_r": None, "max_dd_r": None, "oos_pf": None},
    },
    "OB_FVG_CONFIRMATION": {
        "id": "OB_FVG_CONFIRMATION",
        "name": "Order Block + FVG Overlap Confirmation",
        "version": "1.1",
        "category": "continuation",
        "qualification_status": "RESEARCH",
        "regimes_allowed": ["WEAK_TREND", "STRONG_BULL_TREND", "STRONG_BEAR_TREND"],
        "timeframes": ["M15", "H1"],
        "entry_conditions": ["Unmitigated OB overlapped with FVG", "LTF rejection on touch"],
        "confirmation_stages": ["SETUP_DETECTED", "STRUCTURE_CONFIRMED", "RETEST_PENDING", "ENTRY_CONFIRMED"],
        "sl_rule": "OB far edge + buffer",
        "target_rule": "2.2R",
        "invalidation_rule": "Close past OB 50% mean threshold or far edge",
        "expiry_bars": 6,
        "required_data": ["H1", "M15"],
        "risk_limits": {"max_risk_pct": 1.0, "min_net_rr": 1.8},
        "historical_metrics": {"n": 0, "pf": None, "expectancy_r": None, "max_dd_r": None, "oos_pf": None},
    },
    "LONDON_BREAKOUT": {
        "id": "LONDON_BREAKOUT",
        "name": "London Breakout",
        "version": "1.0",
        "category": "breakout",
        "qualification_status": "RESEARCH",
        "regimes_allowed": ["BREAKOUT", "WEAK_TREND"],
        "timeframes": ["M15", "M5"],
        "entry_conditions": ["Close outside Asian range at London open (02-05 NY)"],
        "confirmation_stages": ["SETUP_DETECTED", "DISPLACEMENT_CONFIRMED", "ENTRY_CONFIRMED"],
        "sl_rule": "Mid Asian range / swing",
        "target_rule": "1.5R",
        "invalidation_rule": "Re-entry into Asian range",
        "expiry_bars": 4,
        "required_data": ["M15", "M5"],
        "risk_limits": {"max_risk_pct": 1.0, "min_net_rr": 1.5},
        "historical_metrics": {"n": 42, "pf": 0.96, "expectancy_r": -0.02, "max_dd_r": 8.4, "oos_pf": 0.94, "note": "Negative raw edge without sweep filter — kept RESEARCH"},
    },
    "LONDON_LIQUIDITY_SWEEP": {
        "id": "LONDON_LIQUIDITY_SWEEP",
        "name": "London Liquidity Sweep",
        "version": "1.1",
        "category": "reversal",
        "qualification_status": "RESEARCH",
        "regimes_allowed": ["WEAK_TREND", "RANGING"],
        "timeframes": ["M15", "M5"],
        "entry_conditions": ["London KZ sweep of Asian H/L + reclaim"],
        "confirmation_stages": ["SETUP_DETECTED", "LIQUIDITY_EVENT_CONFIRMED", "STRUCTURE_CONFIRMED", "ENTRY_CONFIRMED"],
        "sl_rule": "Beyond sweep extreme",
        "target_rule": "2.0R",
        "invalidation_rule": "Break past London extreme",
        "expiry_bars": 6,
        "required_data": ["M15", "M5"],
        "risk_limits": {"max_risk_pct": 1.0, "min_net_rr": 1.8},
        "historical_metrics": {"n": 0, "pf": None, "expectancy_r": None, "max_dd_r": None, "oos_pf": None},
    },
    "NEW_YORK_REVERSAL": {
        "id": "NEW_YORK_REVERSAL",
        "name": "New York Reversal",
        "version": "1.0",
        "category": "reversal",
        "qualification_status": "RESEARCH",
        "regimes_allowed": ["RANGING", "WEAK_TREND"],
        "timeframes": ["M15", "M5"],
        "entry_conditions": ["08:30-11:00 NY sweep of London H/L + MSS"],
        "confirmation_stages": ["SETUP_DETECTED", "LIQUIDITY_EVENT_CONFIRMED", "STRUCTURE_CONFIRMED", "DISPLACEMENT_CONFIRMED", "ENTRY_CONFIRMED"],
        "sl_rule": "Beyond NY sweep wick",
        "target_rule": "2.2R",
        "invalidation_rule": "Continuation beyond sweep",
        "expiry_bars": 6,
        "required_data": ["M15", "M5"],
        "risk_limits": {"max_risk_pct": 1.0, "min_net_rr": 1.8},
        "historical_metrics": {"n": 0, "pf": None, "expectancy_r": None, "max_dd_r": None, "oos_pf": None},
    },
    "ASIAN_RANGE_BREAKOUT": {
        "id": "ASIAN_RANGE_BREAKOUT",
        "name": "Asian Range Breakout",
        "version": "1.0",
        "category": "breakout",
        "qualification_status": "RESEARCH",
        "regimes_allowed": ["BREAKOUT"],
        "timeframes": ["M15"],
        "entry_conditions": ["Compressed Asian range (< 0.8x ATR)", "Post-02 NY directional displacement"],
        "confirmation_stages": ["SETUP_DETECTED", "DISPLACEMENT_CONFIRMED", "ENTRY_CONFIRMED"],
        "sl_rule": "Asian 50% equilibrium",
        "target_rule": "1.5R",
        "invalidation_rule": "Failure back inside Asian box",
        "expiry_bars": 5,
        "required_data": ["M15"],
        "risk_limits": {"max_risk_pct": 1.0, "min_net_rr": 1.5},
        "historical_metrics": {"n": 0, "pf": None, "expectancy_r": None, "max_dd_r": None, "oos_pf": None},
    },
    "WYCKOFF_SPRING": {
        "id": "WYCKOFF_SPRING",
        "name": "Wyckoff Spring",
        "version": "1.0",
        "category": "reversal",
        "qualification_status": "RESEARCH",
        "regimes_allowed": ["CONSOLIDATION", "RANGING"],
        "timeframes": ["M15", "H1"],
        "entry_conditions": ["Trading range support pierce with high RVOL + swift reclaim"],
        "confirmation_stages": ["SETUP_DETECTED", "LIQUIDITY_EVENT_CONFIRMED", "STRUCTURE_CONFIRMED", "ENTRY_CONFIRMED"],
        "sl_rule": "Below Spring low + buffer",
        "target_rule": "Trading range resistance / 2.2R",
        "invalidation_rule": "Close below Spring low",
        "expiry_bars": 6,
        "required_data": ["H1", "M15"],
        "risk_limits": {"max_risk_pct": 1.0, "min_net_rr": 1.8},
        "historical_metrics": {"n": 0, "pf": None, "expectancy_r": None, "max_dd_r": None, "oos_pf": None},
    },
    "WYCKOFF_UPTHRUST": {
        "id": "WYCKOFF_UPTHRUST",
        "name": "Wyckoff Upthrust (UTAD)",
        "version": "1.0",
        "category": "reversal",
        "qualification_status": "RESEARCH",
        "regimes_allowed": ["CONSOLIDATION", "RANGING"],
        "timeframes": ["M15", "H1"],
        "entry_conditions": ["Trading range resistance pierce + heavy RVOL rejection close inside"],
        "confirmation_stages": ["SETUP_DETECTED", "LIQUIDITY_EVENT_CONFIRMED", "STRUCTURE_CONFIRMED", "ENTRY_CONFIRMED"],
        "sl_rule": "Above UTAD high + buffer",
        "target_rule": "Range low / 2.2R",
        "invalidation_rule": "Close above UTAD high",
        "expiry_bars": 6,
        "required_data": ["H1", "M15"],
        "risk_limits": {"max_risk_pct": 1.0, "min_net_rr": 1.8},
        "historical_metrics": {"n": 0, "pf": None, "expectancy_r": None, "max_dd_r": None, "oos_pf": None},
    },
    "MEAN_REVERSION": {
        "id": "MEAN_REVERSION",
        "name": "VWAP/BB Mean Reversion",
        "version": "1.0",
        "category": "mean_reversion",
        "qualification_status": "RESEARCH",
        "regimes_allowed": ["RANGING", "LOW_VOLATILITY"],
        "timeframes": ["M15", "M5"],
        "entry_conditions": ["RSI extreme (<25/>75) outside BB(20,2) in RANGING regime"],
        "confirmation_stages": ["SETUP_DETECTED", "RETEST_PENDING", "ENTRY_CONFIRMED"],
        "sl_rule": "1.0x ATR beyond extreme",
        "target_rule": "Session VWAP / mean",
        "invalidation_rule": "ADX breakout >= 24",
        "expiry_bars": 4,
        "required_data": ["M15", "M5"],
        "risk_limits": {"max_risk_pct": 1.0, "min_net_rr": 1.5},
        "historical_metrics": {"n": 0, "pf": None, "expectancy_r": None, "max_dd_r": None, "oos_pf": None},
    },
    "MOMENTUM_CONTINUATION": {
        "id": "MOMENTUM_CONTINUATION",
        "name": "M15 BOS + HL/LH + Displacement Momentum Continuation",
        "version": "2.0",
        "category": "continuation",
        "executable": True,
        "qualification_status": "RESEARCH",
        "regimes_allowed": ["WEAK_TREND", "BREAKOUT", "STRONG_BULL_TREND", "STRONG_BEAR_TREND"],
        "timeframes": ["H4", "H1", "M15", "M5"],
        "entry_conditions": ["H4/H1 directional alignment", "M15 BOS confirmed", "M15 HL/LH sequence", "M5 displacement + >=0.8R runway"],
        "confirmation_stages": ["SETUP_DETECTED", "STRUCTURE_CONFIRMED", "DISPLACEMENT_CONFIRMED", "RETEST_PENDING", "ENTRY_CONFIRMED"],
        "sl_rule": "6-bar M5 swing + ATR buffer [0.45-1.65x ATR]",
        "target_rule": "1.6R TP1, 2.5R TP2",
        "invalidation_rule": "H1/H4 trend flip or SL break",
        "expiry_bars": 4,
        "required_data": ["H4", "H1", "M15", "M5"],
        "risk_limits": {"max_risk_pct": 1.0, "min_net_rr": 1.5},
        "historical_metrics": {"n": 293, "pf": 1.04, "expectancy_r": 0.026, "max_dd_r": 17.04, "oos_pf": 1.16, "stress_1_5x_r": 0.68, "mc_prob_loss_pct": 34.9, "note": "Holdout PF 1.16 (+5.79R), 4/6 WF; kept RESEARCH due to MC P(Loss)=34.9% & 1.5x Stress PF=1.00"},
    },
    "VWAP_PULLBACK": {
        "id": "VWAP_PULLBACK",
        "name": "Session VWAP Pullback",
        "version": "1.0",
        "category": "continuation",
        "qualification_status": "RESEARCH",
        "regimes_allowed": ["STRONG_BULL_TREND", "STRONG_BEAR_TREND", "WEAK_TREND"],
        "timeframes": ["M15", "M5"],
        "entry_conditions": ["Price aligned with H1 trend pulls back to Session VWAP with rejection wick"],
        "confirmation_stages": ["SETUP_DETECTED", "STRUCTURE_CONFIRMED", "RETEST_PENDING", "ENTRY_CONFIRMED"],
        "sl_rule": "Below VWAP rejection bar + buffer",
        "target_rule": "2.0R",
        "invalidation_rule": "2 consecutive M15 closes on wrong side of VWAP",
        "expiry_bars": 5,
        "required_data": ["H1", "M15", "M5"],
        "risk_limits": {"max_risk_pct": 1.0, "min_net_rr": 1.8},
        "historical_metrics": {"n": 0, "pf": None, "expectancy_r": None, "max_dd_r": None, "oos_pf": None},
    },
    "SR_REJECTION": {
        "id": "SR_REJECTION",
        "name": "Dynamic Support & Resistance Rejection",
        "version": "1.0",
        "category": "reversal",
        "qualification_status": "RESEARCH",
        "regimes_allowed": ["RANGING", "WEAK_TREND"],
        "timeframes": ["H1", "M15"],
        "entry_conditions": ["Touch of multi-touch H1/M15 S/R + engulfing/pin close"],
        "confirmation_stages": ["SETUP_DETECTED", "LIQUIDITY_EVENT_CONFIRMED", "ENTRY_CONFIRMED"],
        "sl_rule": "Beyond rejection wick + 0.15x ATR",
        "target_rule": "1.8R",
        "invalidation_rule": "H1 close beyond S/R level",
        "expiry_bars": 6,
        "required_data": ["H1", "M15"],
        "risk_limits": {"max_risk_pct": 1.0, "min_net_rr": 1.8},
        "historical_metrics": {"n": 0, "pf": None, "expectancy_r": None, "max_dd_r": None, "oos_pf": None},
    },
    "FAILED_BREAKOUT_REVERSAL": {
        "id": "FAILED_BREAKOUT_REVERSAL",
        "name": "Failed Breakout Reversal",
        "version": "1.0",
        "category": "reversal",
        "qualification_status": "RESEARCH",
        "regimes_allowed": ["RANGING", "WEAK_TREND"],
        "timeframes": ["M15"],
        "entry_conditions": ["Close beyond PDH/PDL followed within 3 bars by opposite displacement close back inside"],
        "confirmation_stages": ["SETUP_DETECTED", "LIQUIDITY_EVENT_CONFIRMED", "STRUCTURE_CONFIRMED", "DISPLACEMENT_CONFIRMED", "ENTRY_CONFIRMED"],
        "sl_rule": "Beyond failed breakout wick",
        "target_rule": "2.2R",
        "invalidation_rule": "Second close outside level",
        "expiry_bars": 5,
        "required_data": ["D1", "M15"],
        "risk_limits": {"max_risk_pct": 1.0, "min_net_rr": 1.8},
        "historical_metrics": {"n": 0, "pf": None, "expectancy_r": None, "max_dd_r": None, "oos_pf": None},
    },
    "HTF_LIQUIDITY_TARGETING": {
        "id": "HTF_LIQUIDITY_TARGETING",
        "name": "High-Timeframe (D1/H4) Liquidity Targeting",
        "version": "1.0",
        "category": "continuation",
        "qualification_status": "RESEARCH",
        "regimes_allowed": ["STRONG_BULL_TREND", "STRONG_BEAR_TREND", "BREAKOUT"],
        "timeframes": ["D1", "H4", "H1"],
        "entry_conditions": ["D1 + H4 aligned toward unmitigated PDH/PDL/PWH/PWL >= 2.0R runway"],
        "confirmation_stages": ["SETUP_DETECTED", "STRUCTURE_CONFIRMED", "RETEST_PENDING", "ENTRY_CONFIRMED"],
        "sl_rule": "H1 swing extreme",
        "target_rule": "HTF Draw on Liquidity",
        "invalidation_rule": "H4 MSS against draw",
        "expiry_bars": 12,
        "required_data": ["D1", "H4", "H1"],
        "risk_limits": {"max_risk_pct": 1.0, "min_net_rr": 2.0},
        "historical_metrics": {"n": 0, "pf": None, "expectancy_r": None, "max_dd_r": None, "oos_pf": None},
    },
    "OPTIONAL_CVD_DIVERGENCE": {
        "id": "OPTIONAL_CVD_DIVERGENCE",
        "name": "Optional COMEX CVD Divergence",
        "version": "1.0",
        "category": "orderflow",
        "qualification_status": "DISABLED_NO_DATA",
        "regimes_allowed": ["RANGING", "WEAK_TREND"],
        "timeframes": ["M15", "M5"],
        "entry_conditions": ["Price new H/L vs diverging authentic COMEX GC CVD"],
        "confirmation_stages": ["SETUP_DETECTED", "LIQUIDITY_EVENT_CONFIRMED", "ENTRY_CONFIRMED"],
        "sl_rule": "Beyond sweep extreme",
        "target_rule": "2.0R",
        "invalidation_rule": "CVD confirmation breaks with price",
        "expiry_bars": 4,
        "required_data": ["COMEX_AGGRESSOR_TAPE", "M5"],
        "risk_limits": {"max_risk_pct": 1.0, "min_net_rr": 1.8},
        "historical_metrics": {"n": 0, "pf": None, "expectancy_r": None, "max_dd_r": None, "oos_pf": None, "note": "Disabled without licensed CME COMEX trade tape"},
    },
    "OPTIONAL_ORDERFLOW_ABSORPTION": {
        "id": "OPTIONAL_ORDERFLOW_ABSORPTION",
        "name": "Optional COMEX L2 Order Flow Absorption",
        "version": "1.0",
        "category": "orderflow",
        "qualification_status": "DISABLED_NO_DATA",
        "regimes_allowed": ["WEAK_TREND", "RANGING"],
        "timeframes": ["M5", "M1"],
        "entry_conditions": ["Heavy executed volume absorbed at resting L2 wall without price break + iceberg/stacked imbalance"],
        "confirmation_stages": ["SETUP_DETECTED", "LIQUIDITY_EVENT_CONFIRMED", "ENTRY_CONFIRMED"],
        "sl_rule": "Behind L2 liquidity wall",
        "target_rule": "2.0R",
        "invalidation_rule": "Resting L2 wall pulled or consumed",
        "expiry_bars": 3,
        "required_data": ["COMEX_L2_DEPTH", "COMEX_AGGRESSOR_TAPE"],
        "risk_limits": {"max_risk_pct": 1.0, "min_net_rr": 1.8},
        "historical_metrics": {"n": 0, "pf": None, "expectancy_r": None, "max_dd_r": None, "oos_pf": None, "note": "Disabled without licensed CME COMEX L2 feed"},
    },
    "INTRADAY_TRANSITION": {
        "id": "INTRADAY_TRANSITION",
        "name": "Intraday H4-Neutral Emerging Transition",
        "version": "2.0",
        "category": "continuation",
        "executable": True,
        "qualification_status": "RESEARCH",
        "regimes_allowed": ["WEAK_TREND", "RANGING", "BREAKOUT"],
        "timeframes": ["H1", "M15", "M5"],
        "entry_conditions": ["H4 EMERGING/NEUTRAL_RANGE without opposing pressure", "H1/M15 BOS + HL/LH sequence", "FVG/OB retest + M5 confirmation"],
        "confirmation_stages": ["SETUP_DETECTED", "STRUCTURE_CONFIRMED", "DISPLACEMENT_CONFIRMED", "RETEST_PENDING", "ENTRY_CONFIRMED"],
        "sl_rule": "6-bar M15 swing + $1.50 [0.50-1.65x ATR]",
        "target_rule": "1.5R TP1, 2.5R TP2",
        "invalidation_rule": "Opposing H4 trend pressure or close past swing SL",
        "expiry_bars": 6,
        "required_data": ["H4", "H1", "M15", "M5"],
        "risk_limits": {"max_risk_pct": 1.0, "min_net_rr": 1.5},
        "historical_metrics": {"n": 1108, "pf": 1.03, "expectancy_r": 0.015, "max_dd_r": 25.76, "oos_pf": 1.11, "stress_1_5x_r": -6.55, "mc_prob_loss_pct": 33.0, "note": "Negative 1.5x stress (-6.55R) — kept RESEARCH"},
    },
    "LIQUIDITY_REVERSAL": {
        "id": "LIQUIDITY_REVERSAL",
        "name": "Liquidity Sweep + Reclaim + MSS Reversal",
        "version": "2.0",
        "category": "reversal",
        "executable": True,
        "qualification_status": "RESEARCH",
        "regimes_allowed": ["WEAK_TREND", "RANGING", "BREAKOUT", "CONSOLIDATION"],
        "timeframes": ["M15", "M5"],
        "entry_conditions": ["16-bar M15 sweep & reclaim", "M15 MSS/CHoCH", "Displacement + FVG/OB zone"],
        "confirmation_stages": ["SETUP_DETECTED", "LIQUIDITY_EVENT_CONFIRMED", "STRUCTURE_CONFIRMED", "DISPLACEMENT_CONFIRMED", "ENTRY_CONFIRMED"],
        "sl_rule": "Beyond swept swing extreme + buffer",
        "target_rule": "1.8R TP1, 2.8R TP2",
        "invalidation_rule": "Break beyond swept extreme",
        "expiry_bars": 6,
        "required_data": ["M15", "M5"],
        "risk_limits": {"max_risk_pct": 1.0, "min_net_rr": 1.5},
        "historical_metrics": {"n": 668, "pf": 0.96, "expectancy_r": -0.026, "max_dd_r": 57.26, "oos_pf": 1.28, "stress_1_5x_r": -35.96, "mc_prob_loss_pct": 70.8, "note": "Full sample PF 0.96 (-17.65R) & 3/6 WF — kept RESEARCH"},
    },
    "BREAKOUT_RETEST": {
        "id": "BREAKOUT_RETEST",
        "name": "Range Breakout + Retest Confirmation",
        "version": "2.0",
        "category": "breakout",
        "executable": True,
        "qualification_status": "RESEARCH",
        "regimes_allowed": ["BREAKOUT", "CONSOLIDATION", "WEAK_TREND", "STRONG_BULL_TREND", "STRONG_BEAR_TREND"],
        "timeframes": ["M15", "M5"],
        "entry_conditions": ["Compact consolidation range", "Breakout close with displacement", "Subsequent level retest + M5 confirm"],
        "confirmation_stages": ["SETUP_DETECTED", "STRUCTURE_CONFIRMED", "DISPLACEMENT_CONFIRMED", "RETEST_PENDING", "ENTRY_CONFIRMED"],
        "sl_rule": "Behind broken range level / retest extreme",
        "target_rule": "1.8R TP1, 2.8R TP2",
        "invalidation_rule": "Close back inside broken box",
        "expiry_bars": 6,
        "required_data": ["M15", "M5"],
        "risk_limits": {"max_risk_pct": 1.0, "min_net_rr": 1.5},
        "historical_metrics": {"n": 733, "pf": 1.06, "expectancy_r": 0.036, "max_dd_r": 24.69, "oos_pf": 0.93, "stress_1_5x_r": 11.96, "mc_prob_loss_pct": 23.4, "note": "Frozen Holdout PF 0.93 (-7.02R) — kept RESEARCH"},
    },
    "OB_FVG_CONTINUATION": {
        "id": "OB_FVG_CONTINUATION",
        "name": "Order Block / FVG Mitigated Pullback Continuation",
        "version": "2.0",
        "category": "continuation",
        "executable": True,
        "qualification_status": "RESEARCH",
        "regimes_allowed": ["WEAK_TREND", "STRONG_BULL_TREND", "STRONG_BEAR_TREND", "BREAKOUT"],
        "timeframes": ["H4", "H1", "M15", "M5"],
        "entry_conditions": ["H1 trend aligned", "Valid M15 FVG/OB zone", "Actual price tap + M5 rejection close"],
        "confirmation_stages": ["SETUP_DETECTED", "STRUCTURE_CONFIRMED", "RETEST_PENDING", "ENTRY_CONFIRMED"],
        "sl_rule": "Beyond FVG/OB far edge + ATR buffer",
        "target_rule": "1.8R TP1, 2.8R TP2",
        "invalidation_rule": "Close past zone far edge",
        "expiry_bars": 6,
        "required_data": ["H4", "H1", "M15", "M5"],
        "risk_limits": {"max_risk_pct": 1.0, "min_net_rr": 1.5},
        "historical_metrics": {"n": 794, "pf": 0.99, "expectancy_r": -0.009, "max_dd_r": 50.47, "oos_pf": 0.96, "stress_1_5x_r": -23.28, "mc_prob_loss_pct": 56.1, "note": "Full PF 0.99 & Holdout PF 0.96 — kept RESEARCH"},
    },
    "RANGE_REVERSAL": {
        "id": "RANGE_REVERSAL",
        "name": "Range Boundary Rejection / Failed Breakout Reversal",
        "version": "2.0",
        "category": "mean_reversion",
        "executable": True,
        "qualification_status": "RESEARCH",
        "regimes_allowed": ["RANGING", "LOW_VOLATILITY", "CONSOLIDATION"],
        "timeframes": ["H1", "M15", "M5"],
        "entry_conditions": ["ADX <= 22 ranging market", "24-bar range boundary rejection / failed breakout", "Runway >= 1.5R inside range"],
        "confirmation_stages": ["SETUP_DETECTED", "LIQUIDITY_EVENT_CONFIRMED", "ENTRY_CONFIRMED"],
        "sl_rule": "Beyond failed breakout wick + buffer",
        "target_rule": "1.5R TP1 / opposite range boundary",
        "invalidation_rule": "Confirmed breakout close outside range",
        "expiry_bars": 4,
        "required_data": ["H1", "M15", "M5"],
        "risk_limits": {"max_risk_pct": 1.0, "min_net_rr": 1.5},
        "historical_metrics": {"n": 336, "pf": 0.81, "expectancy_r": -0.123, "max_dd_r": 46.40, "oos_pf": 0.81, "stress_1_5x_r": -52.65, "mc_prob_loss_pct": 97.6, "note": "0/6 WF & MC P(Loss)=97.6% — kept RESEARCH"},
    },
    "S1_M5_DISP_ACTIVE": {
        "id": "S1_M5_DISP_ACTIVE",
        "name": "Scalper M5 Displacement Impulse (S1_M5_DISP_ACTIVE)",
        "version": "4.0",
        "category": "scalper",
        "executable": True,
        "qualification_status": "PRODUCTION",
        "regimes_allowed": ["WEAK_TREND", "BREAKOUT", "STRONG_BULL_TREND", "STRONG_BEAR_TREND", "CONSOLIDATION", "LOW_VOLATILITY", "RANGING"],
        "timeframes": ["H4", "H1", "M15", "M5"],
        "entry_conditions": ["4H/1H directional alignment", "M15 RVOL >= 1.0x", "M5 displacement breaking 6-bar extreme", "40% retrace limit [0.60-1.65x ATR]"],
        "confirmation_stages": ["SETUP_DETECTED", "STRUCTURE_CONFIRMED", "DISPLACEMENT_CONFIRMED", "RETEST_PENDING", "ENTRY_CONFIRMED"],
        "sl_rule": "True 6-bar M5 swing extreme + $1.50 [0.60-1.65x 1H ATR]",
        "target_rule": "Fixed 1.5R TP1, 2.5R TP2",
        "invalidation_rule": "Price breaks swing SL or drifts >= 0.75R before fill",
        "expiry_bars": 4,
        "required_data": ["H4", "H1", "M15", "M5"],
        "risk_limits": {"max_risk_pct": 1.5, "min_net_rr": 1.5, "cooldown_bars": 3},
        "historical_metrics": {"n": 626, "pf": 1.21, "expectancy_r": 0.114, "max_dd_r": 22.84, "oos_pf": 1.22, "stress_1_5x_r": 60.06, "mc_prob_loss_pct": 0.9, "cost_sensitivity": "2.5x harsh stress +38.08R (PF 1.11); MC P(Loss)=0.9%"},
    },
}

_EXECUTABLE_IDS = {
    "SWEEP_MSS_FVG_RETEST",
    "LIQUIDITY_REVERSAL",
    "MOMENTUM_CONTINUATION",
    "BREAKOUT_RETEST",
    "INTRADAY_TRANSITION",
    "OB_FVG_CONTINUATION",
    "RANGE_REVERSAL",
    "S1_M5_DISP_ACTIVE",
}
for _sid, _spec in STRATEGY_REGISTRY.items():
    _spec["executable"] = _sid in _EXECUTABLE_IDS


def evaluate_multi_strategy_dashboard(source, buy_audit=None, sell_audit=None, scalper_sig=None, v3_sig=None, production_config=None):
    """
    Return separated live statuses & explicit rejection reasons for all 5 strategy tracks:
      Reversal, Momentum Continuation, Intraday Transition, Breakout & Retest, Scalper.
    States: DETECTED | WAITING FOR CONFIRMATION | WAITING FOR RETEST | REJECTED | EXPIRED | APPROVED
    """
    mode = pp.get_production_config(production_config)
    sc_act = pp.is_scalper_actionable(mode)
    coord_act = pp.is_coordinator_actionable(mode)

    b = buy_audit or {}
    s = sell_audit or {}
    b3, s3 = b.get("agent_3") or {}, s.get("agent_3") or {}
    pref = b if (b.get("confluence_score", 0) >= s.get("confluence_score", 0)) else s
    p3 = pref.get("agent_3") or {}
    p_side = pref.get("side") or "BUY"

    # 1. Reversal (Track A)
    if coord_act and pref.get("approved") and not p3.get("is_continuation"):
        rev_st, rev_rsn = "APPROVED", [f"{p_side} sweep + MSS reversal approved"]
    elif not coord_act and pref.get("track_a_analysis_approved") and not p3.get("is_continuation"):
        rev_st, rev_rsn = "DETECTED", [f"Track A {p_side} analysis setup detected (non-actionable under {mode})"]
    elif p3.get("sweep_reclaimed") and not p3.get("mss_confirmed"):
        rev_st, rev_rsn = "WAITING FOR CONFIRMATION", [p3.get("mss_reason") or "Sweep reclaimed, awaiting MSS"]
    elif p3.get("mss_confirmed") and not p3.get("zone_retested"):
        rev_st, rev_rsn = "WAITING FOR RETEST", [p3.get("zone_audit_summary") or "Awaiting FVG/OB retest"]
    else:
        rev_st = "WAITING FOR CONFIRMATION"
        rev_rsn = list(pref.get("hard_failures") or pref.get("confirm_failures") or [p3.get("sweep_reason") or "No sweep+reclaim"])

    # 2. Momentum Continuation (always RESEARCH unless Track A continuation in COORDINATOR_ONLY/COMBINED)
    if coord_act and pref.get("approved") and p3.get("is_continuation"):
        cont_st, cont_rsn = "APPROVED", [p3.get("mss_reason") or "BOS continuation approved"]
    elif not coord_act and pref.get("track_a_analysis_approved") and p3.get("is_continuation"):
        cont_st, cont_rsn = "DETECTED", [f"Track A continuation detected (non-actionable under {mode})"]
    else:
        cont_st = p3.get("continuation_status") or "WAITING FOR CONFIRMATION"
        cont_rsn = p3.get("continuation_reasons") or [f"H4={p3.get('trend_4h_detailed') or p3.get('trend_4h')} | RVOL={p3.get('rvol_15m')}x"]

    # 3. Intraday Transition
    tr_b = b3.get("intraday_transition") or {}
    tr_s = s3.get("intraday_transition") or {}
    tr = tr_b if tr_b.get("detected") or (not tr_s.get("detected") and p_side == "BUY") else tr_s
    tr_st = tr.get("status") or "WAITING FOR CONFIRMATION"
    tr_rsn = tr.get("reasons") or ["Evaluating H1/M15 transition during H4 neutral range"]

    # 4. Breakout & Retest
    br_retest = bool(p3.get("bos_confirmed") and p3.get("zone_retested"))
    if br_retest:
        br_st, br_rsn = "DETECTED", ["BOS + FVG/OB retest detected (Research candidate)"]
    elif p3.get("bos_confirmed"):
        br_st, br_rsn = "WAITING FOR RETEST", ["BOS confirmed; awaiting zone retest"]
    else:
        br_st, br_rsn = "WAITING FOR CONFIRMATION", [p3.get("zone_audit_summary") or "No confirmed BOS breakout + retest"]

    # 5. Scalper (S1_M5_DISP_ACTIVE)
    if sc_act and isinstance(scalper_sig, dict) and scalper_sig.get("approved"):
        sc_st, sc_rsn = "APPROVED", [scalper_sig.get("reason") or "S1_M5_DISP_ACTIVE active"]
    elif not sc_act:
        sc_st, sc_rsn = "WAITING FOR CONFIRMATION", [f"Non-actionable under production_config={mode}"]
    else:
        rv = p3.get("rvol_15m")
        if rv is not None and float(rv) < 1.0:
            sc_st, sc_rsn = "REJECTED", [f"RVOL15={rv}x < 1.0x minimum threshold for S1_M5_DISP_ACTIVE"]
        else:
            sc_st, sc_rsn = "WAITING FOR CONFIRMATION", ["Awaiting M5 displacement breaking 6-bar extreme with [0.60-1.65x ATR] swing SL"]

    return {
        "Reversal Strategy": {
            "status": rev_st,
            "reasons": rev_rsn[:3],
            "qualification": "PRODUCTION" if coord_act else "RESEARCH",
            "actionable": coord_act,
        },
        "Momentum Continuation": {
            "status": cont_st,
            "reasons": cont_rsn[:3],
            "qualification": "RESEARCH",
            "actionable": False,
        },
        "Intraday Transition": {
            "status": tr_st,
            "reasons": tr_rsn[:3],
            "qualification": "RESEARCH",
            "actionable": False,
        },
        "Breakout & Retest": {
            "status": br_st,
            "reasons": br_rsn[:3],
            "qualification": "RESEARCH",
            "actionable": False,
        },
        "Scalper (S1_M5_DISP_ACTIVE)": {
            "status": sc_st,
            "reasons": sc_rsn[:3],
            "qualification": "PRODUCTION" if sc_act else "RESEARCH",
            "actionable": sc_act,
        },
    }


def list_strategies(include_research=True, production_config=None):
    """Return registry snapshot with honest qualification status and policy actionability."""
    mode = pp.get_production_config(production_config)
    out = []
    for sid, spec in STRATEGY_REGISTRY.items():
        act = pp.is_strategy_actionable(sid, mode=mode)
        if not include_research and not act:
            continue
        item = dict(spec)
        item["actionable_in_current_config"] = act
        item["production_config"] = mode
        out.append(item)
    return out


def select_production_strategy(context):
    """
    Smart Production Strategy Selector (Section 8 + Production Policy Enforcement):
      - Selects ONLY strategies permitted actionable by active `production_config`
        (`SCALPER_ONLY` default -> `S1_M5_DISP_ACTIVE` ONLY;
         `COORDINATOR_ONLY`/`COMBINED` -> explicit research/testing opt-in).
      - Research & DISABLED_NO_DATA strategies NEVER trigger actionable production signals.
      - NEVER silently substitutes a different strategy when `preferred_strategy_id` is non-actionable.
      - Uses net expectancy, OOS PF, drawdown, sample size, regime match, HTF bias,
        session, news clearance, data quality, spread & slippage/cost sensitivity.
      - NEVER ranks solely by win rate!
    """
    context = context or {}
    mode = pp.get_production_config(context.get("production_config"))
    regime = context.get("regime", "UNKNOWN")
    htf_bias = context.get("htf_bias", "NEUTRAL")
    news_blocked = bool(context.get("news_blocked", False))
    dq_ok = bool(context.get("data_quality_ok", True))
    spread = float(context.get("spread") if context.get("spread") is not None else 0.30)
    max_spread = float(context.get("max_spread", 1.50))
    has_comex = bool(context.get("has_comex_feed", False))

    blocking_reasons = []
    if not dq_ok:
        blocking_reasons.append(context.get("data_quality_reason") or "Data quality / integrity gate failed")
    if news_blocked:
        blocking_reasons.append(context.get("news_reason") or "High-impact USD news blackout / unavailable fail-closed")
    if spread > max_spread:
        blocking_reasons.append(f"Spread ${spread:.2f} exceeds max ${max_spread:.2f}")
    if regime == "HIGH_VOLATILITY":
        blocking_reasons.append("Market regime HIGH_VOLATILITY (OOS backtest negative PF 0.93 — blocked)")
    if htf_bias in ("NEUTRAL", "UNKNOWN", None):
        blocking_reasons.append(f"Higher timeframe bias is {htf_bias} (trend alignment required)")

    candidates = []
    for sid, spec in STRATEGY_REGISTRY.items():
        # Strictly enforce active production configuration policy
        if not pp.is_strategy_actionable(sid, mode=mode):
            continue
        if spec.get("qualification_status") == "DISABLED_NO_DATA":
            continue
        if "COMEX_L2_DEPTH" in spec["required_data"] and not has_comex:
            continue
        if regime != "UNKNOWN" and regime not in spec["regimes_allowed"]:
            continue
        hm = spec.get("historical_metrics") or {}
        exp_r = float(hm.get("expectancy_r") or 0.0)
        pf = float(hm.get("pf") or 0.0)
        oos_pf = float(hm.get("oos_pf") or 0.0)
        max_dd = float(hm.get("max_dd_r") or 99.0)
        n_samp = int(hm.get("n") or 0)
        # Composite risk-adjusted rank (never win-rate driven!)
        rank_score = round((exp_r * 40.0) + ((oos_pf - 1.0) * 30.0) + ((pf - 1.0) * 15.0) - (max_dd * 0.4) + min(n_samp, 200) * 0.05, 2)
        candidates.append({
            "id": sid,
            "name": spec["name"],
            "version": spec["version"],
            "category": spec["category"],
            "expectancy_r": exp_r,
            "oos_pf": oos_pf,
            "profit_factor": pf,
            "max_dd_r": max_dd,
            "sample_n": n_samp,
            "rank_score": rank_score,
        })

    candidates.sort(key=lambda x: -x["rank_score"])

    # If caller specified a preferred strategy that is NOT actionable under active policy/regime, NEVER substitute!
    pref_id = context.get("preferred_strategy_id")
    if pref_id is not None:
        pref_norm = str(pref_id).strip().upper()
        matched = next((c for c in candidates if c["id"] == pref_norm), None)
        if matched is None:
            allowed_txt = ", ".join(pp.get_production_config_info(mode)["actionable_strategies"])
            blocking_reasons.append(
                f"Strategy '{pref_norm}' is non-actionable under production_config='{mode}' (actionable: {allowed_txt})"
            )
            return {
                "decision": "WAIT",
                "selected": None,
                "selected_strategy": None,
                "production_config": mode,
                "blocking_reasons": blocking_reasons,
                "ranked_candidates": candidates,
            }
        chosen = matched
    else:
        chosen = candidates[0] if candidates else None

    if blocking_reasons or chosen is None:
        return {
            "decision": "WAIT",
            "selected": None,
            "selected_strategy": None,
            "production_config": mode,
            "blocking_reasons": blocking_reasons or [f"No actionable strategy qualifies under production_config='{mode}'"],
            "ranked_candidates": candidates,
        }

    return {
        "decision": "SELECT",
        "selected": chosen,
        "selected_strategy": chosen["id"],
        "production_config": mode,
        "blocking_reasons": [],
        "ranked_candidates": candidates,
    }


STATES_10 = (
    "IDLE",
    "SETUP_DETECTED",
    "LIQUIDITY_EVENT_CONFIRMED",
    "STRUCTURE_CONFIRMED",
    "DISPLACEMENT_CONFIRMED",
    "RETEST_PENDING",
    "ENTRY_CONFIRMED",
    "SIGNAL_ACTIVE",
    "INVALIDATED",
    "EXPIRED",
)


def evaluate_10_state_machine(
    category="reversal",
    *,
    bias_aligned=False,
    sweep_confirmed=False,
    reclaim_confirmed=False,
    structure_confirmed=False,
    displacement_confirmed=False,
    fvg_or_ob_valid=False,
    retest_touched=False,
    continuation_confirmed=False,
    risk_gates_passed=False,
    net_rr_ok=False,
    runway_ok=True,
    spread_ok=True,
    news_ok=True,
    drift_ok=True,
    duplicate_ok=True,
    signal_active=False,
    invalidated=False,
    expired=False,
    setup_id=None,
    prev_record=None,
    now_ts=None,
    expiry_sec=5400,
):
    """
    Explicit Chronological 10-State Entry Confirmation State Machine:
      IDLE -> SETUP_DETECTED -> LIQUIDITY_EVENT_CONFIRMED -> STRUCTURE_CONFIRMED ->
      DISPLACEMENT_CONFIRMED -> RETEST_PENDING -> ENTRY_CONFIRMED -> SIGNAL_ACTIVE | INVALIDATED | EXPIRED
    - Strategy-specific confirmation: reversal requires FVG/OB + actual retest_touched;
      continuation uses explicit continuation_confirmed (never spoofs retest_touched).
    - Chronological enforcement using prev_record + setup_id:
      Tracks created_at_ts, retest_at_ts, confirmed_at_ts; enforces expiry_sec;
      refuses resurrection from INVALIDATED/EXPIRED; blocks duplicate SIGNAL_ACTIVE triggers.
    """
    import time as _time
    cur_ts = int(now_ts if now_ts is not None else _time.time())
    same_setup = bool(
        prev_record
        and setup_id
        and str(prev_record.get("setup_id") or "") == str(setup_id)
        and (prev_record.get("created_at_ts") is None or cur_ts >= int(prev_record["created_at_ts"]))
    )
    created_at_ts = int(prev_record["created_at_ts"]) if (same_setup and prev_record.get("created_at_ts") is not None) else cur_ts
    retest_at_ts = prev_record.get("retest_at_ts") if same_setup else None
    if retest_touched and retest_at_ts is None:
        retest_at_ts = cur_ts
    confirmed_at_ts = prev_record.get("confirmed_at_ts") if same_setup else None

    def _finish(state_val, stages_val, blockers_val, entry_allowed=False, transition_legal=True, duplicate_blocked=False):
        return {
            "state": state_val,
            "stages_completed": stages_val,
            "blockers": blockers_val,
            "setup_id": setup_id,
            "created_at_ts": created_at_ts,
            "retest_at_ts": retest_at_ts,
            "confirmed_at_ts": confirmed_at_ts,
            "entry_allowed": bool(entry_allowed),
            "transition_legal": bool(transition_legal),
            "duplicate_blocked": bool(duplicate_blocked),
        }

    # Chronological terminal state lock & duplicate active setup guard for same setup_id
    if same_setup:
        prev_st = str(prev_record.get("state") or "IDLE")
        if prev_st in ("INVALIDATED", "EXPIRED"):
            return _finish(
                prev_st,
                list(prev_record.get("stages_completed") or []),
                [f"TERMINAL_{prev_st}_CANNOT_RESURRECT"],
                entry_allowed=False,
                transition_legal=False,
            )
        if prev_st == "SIGNAL_ACTIVE":
            return _finish(
                "SIGNAL_ACTIVE",
                list(prev_record.get("stages_completed") or []),
                ["DUPLICATE_SETUP_ALREADY_ACTIVE"],
                entry_allowed=False,
                transition_legal=True,
                duplicate_blocked=True,
            )

    blockers = []
    if not spread_ok:
        blockers.append("SPREAD_SPIKE_REJECTED")
    if not news_ok:
        blockers.append("NEWS_PROTECTION_ACTIVE")
    if not drift_ok:
        blockers.append("ENTRY_DRIFT_OR_CHASE_PREVENTED")
    if not duplicate_ok:
        blockers.append("DUPLICATE_SETUP_BLOCKED")
    if not runway_ok:
        blockers.append("INSUFFICIENT_LIQUIDITY_RUNWAY")
    if not risk_gates_passed:
        blockers.append("CENTRAL_RISK_GATE_BLOCKED")

    if invalidated:
        return _finish("INVALIDATED", [], blockers + ["OPPOSING_STRUCTURE_OR_SL_INVALIDATED"])
    if expired or (same_setup and expiry_sec and (cur_ts - created_at_ts) > int(expiry_sec)):
        return _finish("EXPIRED", [], blockers + ["SETUP_EXPIRED"])
    if not bias_aligned:
        return _finish("IDLE", [], blockers + ["NO_HTF_BIAS"])

    stages = ["SETUP_DETECTED"]
    if category == "reversal":
        if not (sweep_confirmed and reclaim_confirmed):
            return _finish("SETUP_DETECTED", stages, blockers + ["AWAITING_SWEEP_RECLAIM"])
        stages.append("LIQUIDITY_EVENT_CONFIRMED")
    elif sweep_confirmed and reclaim_confirmed:
        stages.append("LIQUIDITY_EVENT_CONFIRMED")

    if not structure_confirmed:
        return _finish(stages[-1], stages, blockers + ["AWAITING_MSS_BOS_CHOCH"])
    stages.append("STRUCTURE_CONFIRMED")

    if not displacement_confirmed:
        return _finish("STRUCTURE_CONFIRMED", stages, blockers + ["AWAITING_DISPLACEMENT"])
    stages.append("DISPLACEMENT_CONFIRMED")

    # Strategy-specific zone/continuation confirmation (NO fake continuation->retest aliasing)
    if category == "reversal":
        if not fvg_or_ob_valid or not retest_touched:
            return _finish("RETEST_PENDING", stages, blockers + ["AWAITING_FVG_OB_RETEST"])
    elif category == "continuation":
        if not continuation_confirmed:
            return _finish("RETEST_PENDING", stages, blockers + ["AWAITING_CONTINUATION_CONFIRMATION"])
    elif not retest_touched:
        return _finish("RETEST_PENDING", stages, blockers + ["AWAITING_RETEST_CONFIRMATION"])
    stages.append("RETEST_PENDING")

    if not net_rr_ok or blockers:
        miss = blockers + ([] if net_rr_ok else ["NET_RR_BELOW_MIN"])
        return _finish("RETEST_PENDING", stages, miss)

    confirmed_at_ts = confirmed_at_ts or cur_ts
    stages.append("ENTRY_CONFIRMED")
    if signal_active:
        stages.append("SIGNAL_ACTIVE")
        return _finish("SIGNAL_ACTIVE", stages, [], entry_allowed=True)
    return _finish("ENTRY_CONFIRMED", stages, [], entry_allowed=True)


def build_signal_explanation(audit_result, source=None, feed_info=None, regime_info=None, gate_info=None):
    """Build complete Section 17 explanation dictionary for both ACTIONABLE signals and WAIT decisions."""
    r = audit_result or {}
    a1 = r.get("agent_1") or {}
    a3 = r.get("agent_3") or {}
    a4 = r.get("agent_4") or {}
    ict = r.get("ict_strategy") or {}
    sess = a1.get("session") or {}
    news = a1.get("macro_news") or {}
    feed_info = feed_info or {}
    regime_info = regime_info or {}
    gate_info = gate_info or {}

    decision = "BUY" if (r.get("approved") and r.get("side") == "BUY") else ("SELL" if (r.get("approved") and r.get("side") == "SELL") else "WAIT")
    supporting = list(r.get("lessons", {}).get("warn", []))
    if a3.get("trend_ok"):
        supporting.append(f"HTF 4H Trend aligned: {a3.get('trend_4h')}")
    if a3.get("sweep_reclaimed"):
        supporting.append(a3.get("sweep_reason") or "Liquidity sweep reclaimed")
    if a3.get("mss_confirmed"):
        supporting.append(a3.get("mss_reason") or "MSS/CHoCH structure confirmed")
    if a4.get("risk_pass"):
        supporting.append(f"Risk verified: ${a4.get('risk_usd')} ({a4.get('lot')} lot / {a4.get('units')} units) | Net R:R {a4.get('net_rr_tp1')}")

    opposing = list(r.get("hard_failures") or []) + list(r.get("confirm_failures") or []) + list(gate_info.get("reasons") or [])
    checklist = [
        {"name": "Session & News", "passed": bool(a1.get("passed"))},
        {"name": "HTF Bias (4H)", "passed": bool(a3.get("trend_ok"))},
        {"name": "Liquidity Sweep/Setup", "passed": bool(a3.get("sweep_reclaimed") or a3.get("is_continuation"))},
        {"name": "MSS / BOS Confirmation", "passed": bool(a3.get("mss_confirmed"))},
        {"name": "Quant Risk & Net R:R", "passed": bool(a4.get("risk_pass"))},
        {"name": "Confluence Threshold", "passed": bool(ict.get("score_pass", False))},
    ]

    return {
        "instrument": r.get("symbol") or getattr(source, "symbol", "XAU_USD"),
        "decision": decision,
        "actionable": bool(r.get("approved")),
        "production_config": r.get("production_config") or pp.get_production_config(),
        "side": r.get("side"),
        "strategy_name": ict.get("primary_strategy") or a3.get("setup_type") or "SMC",
        "strategy_version": r.get("strategy_version") or "v4.1",
        "signal_timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "market_data_source": feed_info.get("source_name") or getattr(source, "name", "Unknown"),
        "source_class": feed_info.get("source_class") or getattr(source, "source_class", "UNKNOWN"),
        "data_freshness_sec": (gate_info.get("broker_verification") or {}).get("tick_age_sec"),
        "higher_timeframe_direction": a3.get("trend_4h", "NEUTRAL"),
        "market_regime": regime_info.get("regime", "UNKNOWN"),
        "session": sess.get("name", "UNKNOWN"),
        "entry": a4.get("entry"),
        "stop_loss": a4.get("sl"),
        "tp1": a4.get("tp1"),
        "tp2": a4.get("tp2"),
        "tp3": a4.get("tp3"),
        "net_rr": a4.get("net_rr_tp1"),
        "risk_amount_usd": a4.get("risk_usd"),
        "position_size_units": a4.get("units"),
        "position_size_lots": a4.get("lot"),
        "confluence_score": r.get("confluence_score"),
        "score_is_calibrated_probability": False,
        "confirmation_checklist": checklist,
        "news_status": news.get("reason") or "Unknown",
        "spread_status": f"${a4.get('spread')}" if a4.get("spread") is not None else "Unavailable",
        "invalidation_conditions": f"Invalidate if price closes beyond SL ${a4.get('sl')} or 4H structure flips" if a4.get("sl") else "Invalidate on opposing 15M/4H MSS",
        "signal_expiry": f"{a4.get('limit_expiry_min') or 90} minutes",
        "supporting_reasons": supporting,
        "opposing_reasons": opposing,
        "wait_blocking_reasons": opposing if decision == "WAIT" else [],
    }
