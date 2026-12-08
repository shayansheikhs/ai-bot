"""
Gold MT5 Desk - Master Configuration
Har threshold yahan hai. Agents mein koi magic number nahi.
"""
import os

try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"), override=False)
except Exception:
    pass

# ---- Symbol ----
# Broker ke hisab se naam alag hota hai: XAUUSD, XAUUSDm, XAUUSD.a, GOLD ...
# None rakho to client khud dhoond lega.
SYMBOL = None
SYMBOL_CANDIDATES = ["XAUUSD", "XAUUSDm", "XAUUSD.a", "XAUUSD.r", "XAUUSDc", "GOLD", "GOLDm", "XAUUSD#"]

# ---- Capital & Risk ----
ACCOUNT_USD_FALLBACK = float(os.environ.get("ACCOUNT_BALANCE") or 150.0)      # User ka asli live testing balance ($150)
MAX_RISK_USD = 40.0               # Unlocked: $150 balance par 0.01 lot Gold ka natural $26-$35 SL allow karein
MAX_RISK_PCT_OF_BALANCE = 28.0    # $150 x 28% = ~$42 max risk limit
MAX_MARGIN_PCT_OF_BALANCE = 40.0  # Margin allowance
MAX_LOT_RISK_OVERSHOOT = 1.25     # 25% overshoot tolerance (0.01 lot par $1-2 ke farq se Grade A trade block na ho)
STRICT_MIN_LOT_RISK_REJECT = False # True in config.yaml -> reject whenever min lot exceeds allowed risk
MAX_LOT_CAP = None                # Optional strict live lot cap (overridden via config.yaml risk.max_lot_cap)

# ---- Stop-loss / Take-profit ----
SL_ATR_MULT = 1.0                 # Intraday Gold SL = 1.0 x ATR(14) on 1H (sensible tight stop for $4,000+ Gold)
SL_STRUCT_BUFFER_ATR = 0.15       # Sweep ke extreme se thora aage buffer (1H ATR ka %)
TP1_R = 2.2                       # Walk-forward tuned TP1 = 2.2R
TP2_R = 3.5                       # Walk-forward tuned TP2 = 3.5R
MIN_NET_RR = 1.8                  # Spread nikaal kar bhi R:R >= 1.8 (2.2R TP1 allows London/NY cleanly)
# Off-session (Asian) mein Gold ki range chhoti hoti hai. TP1 ka fasla 1H ATR ke is multiple se zyada ho
# to swing setup reject hoga (sirf tight 5M Sniper setup chalega).
OFFSESSION_TP1_MAX_ATR = 2.0

# ---- Spread / market sanity ----
MAX_SPREAD_USD = 1.50             # Gold ($4,150) par realistic spread limit ($1.50)
MAX_TICK_AGE_SEC = 180            # Live tick 3 min se purana ho to market closed/stale maano
BROKER_UTC_OFFSET_HOURS = None    # Broker server time = UTC + kitne ghante (check_mt5.py batata hai). None = auto

# ---- Structure (Agent 3) ----
ATR_PERIOD = 14
EMA_FAST = 50
EMA_SLOW = 200
H4_BARS = 300
H1_BARS = 300
M15_BARS = 300
DEALING_RANGE_BARS_1H = 16        # 16 ghante (session dealing range) taake purane ATH swings current day ko lock na karein
DISCOUNT_MAX_PCT = 100.0          # v8.5 research: premium/discount gate OFF (study: "ghalat" zone wale trades behtar the; pehle 50)
PREMIUM_MIN_PCT = 0.0             # v8.5 research: OFF (pehle 50)
A_PLUS_DISCOUNT_PCT = 30.0        # Extreme discount for Grade A+
A_PLUS_PREMIUM_PCT = 70.0         # Extreme premium for Grade A+
SWING_LOOKBACK_15M = 20           # Liquidity level: pichli 20 candles ka high/low
SWEEP_WINDOW_15M = 16             # Sweep pichli 16 closed candles (4 ghante) mein
MSS_PRE_BARS = 3                  # MSS level: sweep se pehle ki 3 candles (immediate micro-swing)
MSS_MAX_AGE_BARS = 8              # v8.4 (user approved, pehle 5): CHoCH/MSS max 8 candles (2 ghante) purana
MSS_MAX_ATR_DIST = 1.75           # Current price MSS se 1.75x ATR se door ho to trade missed maanein
RVOL_LOOKBACK = 20
RVOL_MIN = 1.2                    # v8.5 research: RVOL<1.2 wale setups PF 0.74-0.80 (pehle 0.95)
A_PLUS_MIN_CONFLUENCES = 2        # Grade A+ ke liye major sweep ke ilawa kam az kam itne confluences
RVOL_A_PLUS = 1.4                 # NOTE: MT5 mein tick_volume hota hai, real volume nahi
REQUIRE_4H_TREND_STRICT = True    # Proven: 4H NEUTRAL chop bleed karta tha (-4.16R); sirf 4H BULL/BEAR trend trade karein
ALLOW_MAJOR_REVERSALS = False     # Proven: Counter-trend reversals aur NY bottom/top picking bleed rokein
REQUIRE_MAJOR_LIQUIDITY = False   # v8.5 research: major-level sweeps ka koi extra edge nahi mila (pehle True)

# ---- Sessions (UTC) - computer ka asli UTC time use hota hai, broker time nahi ----
MAJOR_SWEEP_STRICT = True         # v8.4 ON (user approved).        # v8.3 audit: True = major level (Asian/PDH/PWH) tabhi 'swept' jab sweep candle ne usay cross kar ke
                                  # wapas andar close kiya. False (purana) = level price se door ho to bhi 'swept' (BUG, lekin
                                  # True karna signals kam karega - user approval ke baghair default nahi badla)
ALLOWED_SESSIONS = None           # None = Sab sessions (London, New York, Asian, Off-session) allow hain; 14h artificial lockout khatam!
REQUIRE_KILLZONE = False          # Python fallback False (unit test compat); live runtime loads config.yaml True
ASIAN_START_UTC = "00:00"         # Asian Session start (05:00 AM PKT)
ASIAN_END_UTC = "06:00"           # Asian Session end / Range finalized (11:00 AM PKT)
LONDON_PRE_MARKET_UTC = "06:30"   # Pre-London manipulation / Judas prep window
LONDON_START_UTC = "07:00"        # London Killzone start (12:00 PM PKT)
LONDON_END_UTC = "10:30"          # London Killzone end (03:30 PM PKT)
NY_START_UTC = "12:30"            # New York Killzone start (05:30 PM PKT)
NY_END_UTC = "16:00"              # New York Killzone end (09:00 PM PKT)
ROLLOVER_BLOCK_START_UTC = "21:00"   # 02:00 AM PKT - daily broker rollover break shuru
ROLLOVER_BLOCK_END_UTC = "22:15"     # 03:15 AM PKT - broker 03:00 par khulta hai, +15 min spread normal hone ka buffer

# ---- Session-Aware Intelligence Engine ----
ASIAN_MODE_SNIPER_ONLY = False    # False = Dynamic session adaptation; no blunt session bans
ALLOW_ASIAN_REVERSALS = False     # Asian session mein counter-trend knife-catching block; sirf 4H/D1 Trend Continuation allow
ASIAN_PRE_LONDON_BE = True        # 06:30 UTC par running Asian trades ka SL entry par shift ho (Judas protection)

# ---- News ----
NEWS_BLACKOUT_MIN = 30            # High-impact news se 30 min pehle/baad no trade
NEWS_CALENDAR_MAX_AGE_DAYS = 7    # calendar.json 7 din se purani ho to fail-closed
NEWS_FAIL_CLOSED = True

# ---- Optional DXY / USD gate ----
USE_USD_GATE = False              # False = Pure SMC price action mode: Grade A+ liquidity sweep + CHoCH bina DXY rukawat execute hon
USD_GATE_STRICT_BLOCK = False     # False = Advisory only: USD divergence kabhi bhi genuine Gold trade ko hard block nahi karegi
USD_GATE_FAIL_CLOSED = False      # Agar broker par USDX/DXY symbol na mile to bypass karein (False). Strict fail-closed ke liye True karein
USD_SYMBOL_CANDIDATES = ["USDX", "DXY", "USDIDX", "DX", "DX-Y.NYB", "DX=F"]

# ---- Signal & Risk limits (journal aur live positions se check hote hain) ----
MAX_SIGNALS_PER_DAY = 15          # Rozana max signals limit
SIGNAL_COOLDOWN_MIN = 5           # Do naye signals ke beech cooldown (5 min)
MAX_OPEN_POSITIONS = 1             # Ek waqt mein Gold ki max 1 active trade (stacking strictly block)
MAX_DAILY_LOSS_USD = 30.0          # Rozana max total loss limit ($30 = 3 full losses @ MAX_RISK_USD $10)
MAX_CONSECUTIVE_LOSSES = 3         # Ek din mein agar 3 losses lagataar hon to desk trading band kar de

# ---- Scanner ----
SCAN_INTERVAL_SEC = 20
JOURNAL_FILE = "signals_log.csv"
DEMO_JOURNAL_FILE = "signals_demo.csv"   # Demo/Paper (synthetic + Live Web) signals - live journal se alag
MANAGER_STATE_FILE = "trade_manager_state.json"  # Breakeven/partial state restart ke baad bhi yaad rahe
OUTCOME_LOOKBACK_M5 = 2000            # Journal outcome check ke liye ~7 din ke M5 candles
CALENDAR_FILE = "calendar.json"

# ---- MT5 Order Execution Settings ----
AUTO_EXECUTION_DEFAULT = False        # False = Live real account par Manual 1-click execution; True = Instant auto-trade
AUTO_EXECUTION_PAPER_DEFAULT = True   # True = Paper/Demo Web feed par auto paper-trading default ON (real MT5 phir bhi blocked)
MAGIC_NUMBER = 261015                # MT5 unique trade identifier for this desk
SLIPPAGE_MAX_POINTS = 30             # Max slippage tolerance (points). News mein zaroorat ho to yahan barhayein
AUTO_EXEC_ALLOW_REAL_ACCOUNT = False # False = Auto-Trader sirf MT5 DEMO account par chalega (real account par block)
MAX_MANUAL_LOT = 0.10                # Manual 1-click order ka hard lot cap
TRADE_COMMENT = "Gold Quant AI"      # Broker terminal order tag

# ---- SMT Divergence Engine (Gold vs Silver) ----
USE_SMT_SILVER = True
SILVER_SYMBOL_CANDIDATES = ["XAGUSD", "XAGUSDm", "XAGUSD.a", "XAGUSDc", "SILVER", "SILVERm", "SI=F"]

# ---- 5M Sniper Re-Entry Engine ----
SNIPER_ENABLE_M5 = False             # v7.2: Dukascopy backtest mein 5M sniper ~0R tha; sirf 1H swing plan default (True = sniper wapas)
M5_BARS = 300
SNIPER_MIN_SL_ATR = 0.35              # Sniper SL kam az kam 0.35 x 1H ATR (is se tight SL noise mein hit hota tha)
SNIPER_LIMIT_ORDERS = True            # Sniper apni OB entry par LIMIT (pending) order hai, market chase nahi
SNIPER_LIMIT_EXPIRY_MIN = 45          # Pending limit order itne minute baad expire
SNIPER_SL_BEYOND_SWEEP = False        # True = sniper SL 15m sweep extreme ke bahar (wider, safer, lot chhota)
COUNTER_BIAS_MIN_CONFLUENCES = 0      # v8.5 research: D1 bias se koi farq nahi (PF 1.34 vs 1.28) (pehle 2)
SNIPER_MAX_SL_USD = 12.0              # Maximum $12 SL target on sniper entry (realistic for Gold $4,150 volatility)
MIN_NET_RR_OFFSESSION = 1.3           # Asian / Off-session scalp target minimum R:R

# ---- Order-Flow Proxies (approx: tick volume profile + delta/CVD) ----
# Default OFF: 30-din backtest mein in filters ne results behtar nahi kiye (CHANGES.md dekhein)
OF_REQUIRE_SWEEP_RVOL = False         # Sweep candle par volume spike laazmi
OF_SWEEP_RVOL_MIN = 1.5
OF_REQUIRE_DELTA_DIV = False          # Sweep par delta divergence / absorption laazmi
OF_REQUIRE_VOLUME_ZONE = False        # Entry POC/HVN ke paas ya FVG LVN par laazmi
OF_ZONE_TOL_ATR = 0.25
OF_PROFILE_BIN_USD = 1.0              # Volume profile bin size ($)

# ---- Inducement (IDM) Filter ----
REQUIRE_IDM_CONFIRMATION = False      # Bonus confluence for Grade A+

# ---- Automated Breakeven & Partial Profit Taking Engine ----
AUTO_BREAKEVEN_ENABLED = True         # Automatically shift SL to entry price on MT5 at +1.0R
AUTO_BREAKEVEN_R = 1.0                # Python fallback 1.0 (unit test compat); live runtime loads config.yaml 1.5
AUTO_PARTIAL_CLOSE_ENABLED = True     # Automatically close 50% volume at TP1 (2.5R)
PARTIAL_CLOSE_PCT = 50.0              # 50% lot closed at TP1, 50% left to run to TP2

# ---- Institutional Round Numbers / Psychological Levels ----
USE_ROUND_NUMBERS = True              # Detect $50 Century and $25 Half-Century institutional magnet levels
ROUND_NUMBER_MAJOR_STEP = 50.0        # Century / Major institutional barrier ($4000, $4050, $4100...)
ROUND_NUMBER_MINOR_STEP = 25.0        # Quarter / Half-century ($4025, $4075...)
ROUND_NUMBER_TOLERANCE_ATR = 0.20     # Multiple of 1H ATR for proximity buffer (e.g. 0.20 * ATR)

# ---- Unmitigated Fair Value Gap (FVG) Engine ----
FVG_CHECK_MITIGATION = True           # Detect whether FVG is fresh/unmitigated or already tested
FVG_MIN_SIZE_ATR = 0.05               # Minimum FVG height (multiple of 1H ATR) to avoid noise

# ---- ICT London Open Judas Swing Strategy ----
JUDAS_SWING_ENABLED = True            # ICT London manipulation / Judas expansion detection
JUDAS_WINDOW_START_UTC = "07:00"      # London Open start (12:00 PM PKT)
JUDAS_WINDOW_END_UTC = "09:30"        # First 2.5 hours of London session
JUDAS_SWEEP_TOLERANCE_ATR = 0.50      # Max penetration beyond Asian range

# ---- Daily (D1) Candle Bias & Day Open ----
USE_DAILY_BIAS = True                 # D1 candle sentiment and Day Open price anchor
DAILY_BARS = 30                       # Lookback for daily bias

# ---- Structural Trailing Stop Engine ----
TRAILING_STOP_ENABLED = True          # Trail SL behind structure once in strong profit
TRAILING_TRIGGER_R = 2.0              # Start trailing once +2.0R profit is reached
TRAILING_SWING_LOOKBACK = 4           # Lookback candles for 15M swing high/low trail
TRAILING_BUFFER_ATR = 0.15            # Safety buffer behind the swing point (multiple of 1H ATR)

# ---- Weekly Levels & Weekly Open Anchor (ICT Institutional Liquidity) ----
USE_WEEKLY_LEVELS = True              # Detect Previous Week High (PWH), Low (PWL) and Weekly Open
WEEKLY_LOOKBACK_BARS = 60             # Lookback for daily bars to determine weekly boundaries

# ---- Higher Timeframe Fair Value Gaps (4H / 1H HTF POI) ----
USE_HTF_FVG = True                    # Detect 4H & 1H Fair Value Gaps for institutional POI confluence
HTF_FVG_LOOKBACK = 40                 # Lookback bars on 4H/1H for unmitigated imbalances

# ---- US 10-Year Treasury Yield Macro Driver ----
USE_YIELD_GATE = True                 # Monitor US 10Y Bond Yield (Inverse macro correlation to Gold)
YIELD_SYMBOL_CANDIDATES = ["US10Y", "US10YT", "TNX", "^TNX", "10Y_BOND", "US10Y.r"]

# ---- Day-of-Week Institutional Profile (ICT Weekly Expansion Templates) ----
USE_DAY_OF_WEEK_PROFILES = True       # Mon=Accumulation, Tue/Wed=Judas/Expansion, Thu=Continuation, Fri=Profit-Taking
FRIDAY_CUTOFF_UTC = "15:00"           # Friday 15:00 UTC ke baad weekend profit-taking window (new swing entries blocked)

# ---- v7 research filters (sab default OFF - research/filter_study.py dekhein) ----
# Backtest (GC=F 1h, ~2.4 saal, walk-forward) mein sirf HTF alignment ne dono halves + 15m data par
# nateeja behtar kiya, lekin pehli half mein bhi PF < 1 tha. Is liye ON karne se pehle demo par confirm karein.
REQUIRE_HTF_ALIGNMENT = False      # D1 close > EMA20 aur 4H close > EMA50 (BUY ke liye; SELL ulta)
HTF_D1_EMA = 20
HTF_H4_EMA = 50
USE_ATR_REGIME_FILTER = False      # 1H ATR(14) / median ATR(200) is range ke bahar ho to trade nahi
ATR_REGIME_MIN = 0.8
ATR_REGIME_MAX = 1.6

# ---- v7.3: 15m swing plan (default OFF) ----
SWING_15M_PLAN = False             # True = SL 15m sweep extreme ke peeche (1x ATR floor nahi) -> chhota SL, $150 mein fit
SWING_15M_MIN_SL_ATR = 0.35

# ---- v7.4: Sweep-continuation paper mode (research, default OFF) ----
# Jab sweep->CHoCH reversal D1 aur H4 dono trend ke KHILAF ho, to ulta (trend ki taraf) trade.
# Dukascopy (May-Nov 2026): ~3.5/din, RR 1:1.5 par WR ~44%, PF 1.09 / 1.13 (dono halves). Edge chhota hai.
ENABLE_SWEEP_CONTINUATION = False
SWEEP_CONTINUATION_RR = 1.5

# ---- v8.6: Institutional Trend Continuation (4H Trend + Pullback + BOS / Internal Sweep / FVG Rejection) ----
ENABLE_SWEEP_MSS_REVERSAL = True
ENABLE_TREND_CONTINUATION = True
CONTINUATION_BOS_LOOKBACK = 6
CONTINUATION_INT_SWEEP_LOOKBACK = 5
CONTINUATION_PB_LOOKBACK = 4
CONTINUATION_FVG_LOOKBACK = 10
ENABLE_CONT_BOS = True
ENABLE_CONT_BOS_PULLBACK = True
CONTINUATION_BOS_PB_DISP_ATR = 0.35
ENABLE_CONT_INT_SW = False
ENABLE_CONT_FVG_PB = False
CONTINUATION_MIN_DISPLACEMENT_ATR = 0.30
CONTINUATION_MAX_SL_ATR = 1.60
CONTINUATION_MIN_PB_RANGE_PCT = 20.0
MIN_RUNWAY_R = 1.2
ENFORCE_LIQUIDITY_RUNWAY = True
RUNWAY_INCLUDE_M15_SWINGS = False
LIQUIDITY_RUNWAY_ON_CONTINUATION = False

# ---- v7.5: Lessons guard (lessons.json) ----
USE_LESSONS_GUARD = True           # lessons.json ke enabled rules: block = signal ruk jata, warn = sirf note
LESSONS_GUARD_ALLOW_BLOCK = False  # False = block rules bhi sirf WARN dikhate hain. Desk replay (Apr25-Nov26) mein block se
                                   # nateeja kharab hua (+3.15R PF 1.41 -> -0.67R PF 0.90), is liye abhi block band.


# ---- Audit fixes (v7.6) ----
REQUIRE_BROKER_OFFSET = True        # Broker UTC offset maloom na ho (market band par start) to trading band (fail closed)
OFFSET_REFRESH_SEC = 600            # Har 10 min fresh tick se broker offset dobara check (DST change)
STOPS_LEVEL_BUFFER_USD = 0.10       # Broker stops/freeze level ke upar extra fasla (USD)
RISK_ON_MIN_BALANCE_EQUITY = True   # Lot min(balance, equity) par size ho
BE_LOCK_SPREAD_MULT = 1.0           # Breakeven SL = entry +/- (spread x yeh) taake BE par spread ka nuqsan na ho
BE_LOCK_EXTRA_USD = 0.0             # Commission cover ke liye extra USD (per unit price)

# ---- Signal Diagnostics Journal (v7.7) - sirf logging, trading decision par asar nahi ----
SIGNAL_DIAG_ENABLED = True          # Har signal ki detail logs/signal_diagnostics.csv + .jsonl mein
SIGNAL_DIAG_DIR = None              # None = project ka logs/ folder
SIGNAL_DIAG_MAX_MB = 5              # File is size se bari ho to rotate (.1 .2 .3)
SIGNAL_DIAG_BACKUPS = 3             # Kitni purani rotated files rakhni hain
SIGNAL_DIAG_TRACK_HOURS = 24        # Signal ka (virtual/real) outcome kitne ghante tak track karna
SIGNAL_DIAG_M5_BARS = 600           # Outcome ke liye kitni M5 candles (600 = ~50 ghante)
SIGNAL_DIAG_MAX_TRACKED = 300       # Ek waqt mein max tracked signals (memory/disk bounded)
SIGNAL_DIAG_UI_ROWS = 30            # /api/diagnostics par kitni recent rows

# ---- Live chart (v7.9) ----
LIVE_BAR_POLL_MS = 1000             # SMC chart forming candle kitni dafa update ho (ms). Tab chhupa ho to polling ruk jati hai

# ---- Institutional SMC/ICT & Quant Signal Bot Extensions (v9.0) ----
SIGNALS_ONLY_MODE = False           # True = Signals only (auto paper/live order placement disabled)
OANDA_ENV = os.environ.get("OANDA_ENV", "practice")
OANDA_INSTRUMENT = "XAU_USD"
UNITS_ACCOUNT_CURRENCY = "USD"
DB_FILE = "gold_desk.db"
PAPER_POSITIONS_FILE = "paper_positions.json"
ENABLE_CANDLE_CLOSE_SYNC = False    # True = align live scanner with M15 closed candle boundaries

# Time & Session Boundaries (America/New_York DST via ZoneInfo + Asia/Karachi display)
TRADING_DAY_BOUNDARY = "18:00_ny"   # "18:00_ny" | "00:00_utc"
KILLZONE_PRESET = "ict_ny"          # "legacy_desk" | "ict_ny" | "ny_am_0830_1100"

# Definition Profiles ("strict" | "loose")
DEFINITION_PROFILE = "loose"
# Optional per-concept overrides (leave empty to inherit DEFINITION_PROFILE globally;
# example keys: "swing", "displacement", "mss", "fvg", "ob")
DEFINITION_PROFILES = {}
SWING_N_M5 = 3
SWING_N_M15 = 3
SWING_N_H1 = 5
SWING_N_H4 = 5
SWING_INTERNAL_N = 2
SWING_EXTERNAL_N = 5

DISPLACEMENT_ATR_MULT_LOOSE = 1.2
DISPLACEMENT_ATR_MULT_STRICT = 1.5
DISPLACEMENT_BODY_RANGE_MIN = 0.6

FVG_MIN_ATR = 0.30                  # Strict FVG strategy threshold (loose chart keeps FVG_MIN_SIZE_ATR)
FVG_EXPIRE_BARS = 100
OB_ZONE_MODE = "body"               # "body" | "full" | "body_wick_open"
OB_INVALIDATION_MODE = "mt"         # "mt" (50% Mean Threshold) | "far_edge"

LIQUIDITY_EQ_TOL_ATR = 0.10
LIQUIDITY_SWEEP_MIN_ATR = 0.05
MAJOR_SWEEP_TOLERANCE_USD = 1.50    # Major liquidity match buffer when sweep extreme reclaims pool

# Asymmetric News Blackout + Custom CSV Schedule + Spread / ADX Filters
NEWS_BEFORE_MIN = 30
NEWS_AFTER_MIN = 60
NEWS_EVENTS_CSV = "events.csv"
NEWS_FALLBACK_RELEASE_WINDOW = False
SPREAD_MEDIAN_MULT = 2.0
ADX_PERIOD = 14
ADX_TREND_MIN = 20.0
ADX_FILTER_ENABLED = True
VWAP_FILTER_ENABLED = True
ADX_HARD_GATE = False
VWAP_HARD_GATE = True
SNIPER_MIN_SL_USD = 3.50
SNIPER_ZONE_BUFFER_ATR = 0.35
SNIPER_SL_BUFFER_USD = 0.80

# Strategy Scoring, Targets, Expiry & Hard Loss Guards
ENABLE_ICT_STRATEGIES = True
SIGNAL_SCORE_MIN = 75
ENFORCE_MIN_SCORE = True            # True = block below SIGNAL_SCORE_MIN (proven with ict_ny + VWAP)
TP3_R = 6.0                         # Runner / ERL extension target
PARTIAL_WEIGHTS = (0.4, 0.4, 0.2)
SIGNAL_EXPIRY_BARS = 6              # Signal invalidated if unfilled after 6 M15 bars (~90 min)
SIGNAL_EXPIRY_ATR = 0.30            # Signal invalidated if price runs >= 0.30 * ATR away
MAX_DAILY_LOSS_R = 3.0
MAX_WEEKLY_LOSS_R = 5.0             # Rolling 7-day realized loss limit (R multiples)
MAX_PORTFOLIO_EXPOSURE_USD = 30.0   # Max open risk exposure ($) across active signals/positions
MAX_SLIPPAGE_USD = 0.80             # Execution slippage warning/protection threshold ($)
REQUIRE_MANUAL_LIVE_APPROVAL = True # Never enable automatic real-money order execution
STRATEGY_VERSION = "v4.1"
STRATEGY_VERSION_FROZEN = True
_RAW_PROD_CFG = str(os.environ.get("GOLD_PRODUCTION_CONFIG", "SCALPER_ONLY")).strip().upper()
PRODUCTION_CONFIG = _RAW_PROD_CFG if _RAW_PROD_CFG in ("SCALPER_ONLY", "COORDINATOR_ONLY", "COMBINED") else "SCALPER_ONLY"
ENABLE_INTRADAY_TRANSITION_LIVE = False  # Strictly RESEARCH until OOS positive validation passes
ENFORCE_STRATEGY_SELECTOR = True         # Mandatory non-bypassable strategy qualification & regime gate
AUTO_EXEC_ALLOW_REAL_ACCOUNT = False     # Hard-locked False: real-money execution disabled
_LOCKED_SAFETY_KEYS = {
    "AUTO_EXEC_ALLOW_REAL_ACCOUNT",
    "AUTO_EXEC_ALLOW_LIVE",
    "ENFORCE_STRATEGY_SELECTOR",
    "REQUIRE_MANUAL_LIVE_APPROVAL",
    "STRATEGY_VERSION",
    "STRATEGY_VERSION_FROZEN",
}
LOSS_COOLDOWN_MIN = 60              # Post-SL loss cooldown minutes (configurable; tests can override)
ENFORCE_LOSS_COOLDOWN = False       # Default off on existing unit tests unless enabled or triggered in risk profile
ZONE_DUP_OVERLAP_ENABLED = True     # Block duplicate entry too close (< 0.3 * ATR) to open/active zone

USE_YAML_CONFIG = False             # Set True or load config.yaml explicitly when customized
YAML_CONFIG_FILE = "config.yaml"


def load_yaml_overrides(path=None):
    """Optionally apply uppercase/mapped settings from config.yaml."""
    try:
        import yaml
        p = path or os.path.join(os.path.dirname(os.path.abspath(__file__)), YAML_CONFIG_FILE)
        if not os.path.exists(p):
            return {}
        with open(p, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        flat = {}
        for k, v in data.items():
            if isinstance(v, dict):
                for sk, sv in v.items():
                    flat[sk.upper()] = sv
            else:
                flat[k.upper()] = v
        g = globals()
        applied = {}
        for k, v in flat.items():
            if k in _LOCKED_SAFETY_KEYS:
                continue  # Never allow YAML config to unlock real-money execution or weaken safety locks
            if k == "PRODUCTION_CONFIG":
                cand_cfg = str(v).strip().upper()
                if cand_cfg not in ("SCALPER_ONLY", "COORDINATOR_ONLY", "COMBINED"):
                    continue
                g[k] = cand_cfg
                applied[k] = cand_cfg
                continue
            if k in g and not isinstance(v, dict):
                g[k] = v
                applied[k] = v
        g["AUTO_EXEC_ALLOW_REAL_ACCOUNT"] = False
        g["ENFORCE_STRATEGY_SELECTOR"] = True
        g["REQUIRE_MANUAL_LIVE_APPROVAL"] = True
        g["STRATEGY_VERSION_FROZEN"] = True
        if str(g.get("PRODUCTION_CONFIG", "")).strip().upper() not in ("SCALPER_ONLY", "COORDINATOR_ONLY", "COMBINED"):
            g["PRODUCTION_CONFIG"] = "SCALPER_ONLY"
        return applied
    except Exception:
        return {}


if USE_YAML_CONFIG:
    load_yaml_overrides()
