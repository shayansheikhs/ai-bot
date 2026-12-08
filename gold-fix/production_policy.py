"""
production_policy.py - Centralized Production Configuration Policy for XAU/USD Gold Desk.

Defines and enforces strict separation between:
  - SCALPER_ONLY (SELECTED PRODUCTION DEFAULT):
      Only `S1_M5_DISP_ACTIVE` (Agent 10 Scalper) may generate actionable production
      signals, alerts, paper trades, or production forward-test entries.
      Track A Coordinator (`SWEEP_MSS_FVG_RETEST`) continues running strictly for
      SMC/ICT analysis and diagnostics and CANNOT generate actionable production signals.
  - COORDINATOR_ONLY (RESEARCH / TESTING ONLY):
      Explicit opt-in research/testing mode for Track A (`SWEEP_MSS_FVG_RETEST`).
  - COMBINED (RESEARCH / TESTING ONLY):
      Explicit opt-in research/testing mode allowing both `S1_M5_DISP_ACTIVE` and Track A.

Research strategies (e.g. `INTRADAY_TRANSITION`, `MOMENTUM_CONTINUATION`, `BREAKOUT_RETEST`,
`OB_FVG_CONTINUATION`, `RANGE_REVERSAL`, `LIQUIDITY_REVERSAL`, `BOS_CONTINUATION`),
`DISABLED_NO_DATA` strategies, and unverified `V3_FAST_SNIPER` triggers are ALWAYS
non-actionable across every route.
"""

import gold_config as cfg

SCALPER_ONLY = "SCALPER_ONLY"
COORDINATOR_ONLY = "COORDINATOR_ONLY"
COMBINED = "COMBINED"

PRODUCTION_CONFIG_MODES = (SCALPER_ONLY, COORDINATOR_ONLY, COMBINED)
DEFAULT_PRODUCTION_CONFIG = SCALPER_ONLY

_V3_FAST_TRIGGERS = {
    "M5_FAST_DISPLACEMENT_SELL",
    "M5_FAST_DISPLACEMENT_BUY",
    "STAIR_STEP_CONTINUATION_SELL",
    "DYNAMIC_BREAKDOWN_SELL",
    "DYNAMIC_BREAKOUT_BUY",
    "M15_DISPLACEMENT_SELL",
    "M15_DISPLACEMENT_BUY",
    "BOT_APPROVED",
}

PRODUCTION_CONFIG_META = {
    SCALPER_ONLY: {
        "mode": SCALPER_ONLY,
        "label": "Scalper Only (S1_M5_DISP_ACTIVE)",
        "tier": "PRODUCTION",
        "is_default_production": True,
        "actionable_strategies": ("S1_M5_DISP_ACTIVE",),
        "allow_scalper": True,
        "allow_coordinator": False,
        "allow_v3_fast": False,
        "track_a_role": "ANALYSIS_AND_DIAGNOSTICS_ONLY",
        "description": (
            "Selected production default: only S1_M5_DISP_ACTIVE is actionable. "
            "Track A & all research strategies run analysis/diagnostics only."
        ),
    },
    COORDINATOR_ONLY: {
        "mode": COORDINATOR_ONLY,
        "label": "Coordinator Only (Track A — Research/Testing Only)",
        "tier": "RESEARCH_TESTING_ONLY",
        "is_default_production": False,
        "actionable_strategies": ("SWEEP_MSS_FVG_RETEST",),
        "allow_scalper": False,
        "allow_coordinator": True,
        "allow_v3_fast": False,
        "track_a_role": "RESEARCH_TESTING_ACTIONABLE",
        "description": (
            "Research/Testing only: permits Track A (SWEEP_MSS_FVG_RETEST); "
            "S1_M5_DISP_ACTIVE and research families remain non-actionable."
        ),
    },
    COMBINED: {
        "mode": COMBINED,
        "label": "Combined Portfolio (Research/Testing Only)",
        "tier": "RESEARCH_TESTING_ONLY",
        "is_default_production": False,
        "actionable_strategies": ("S1_M5_DISP_ACTIVE", "SWEEP_MSS_FVG_RETEST"),
        "allow_scalper": True,
        "allow_coordinator": True,
        "allow_v3_fast": False,
        "track_a_role": "RESEARCH_TESTING_ACTIONABLE",
        "description": (
            "Research/Testing only: permits both S1_M5_DISP_ACTIVE and Track A "
            "(SWEEP_MSS_FVG_RETEST); research families remain non-actionable."
        ),
    },
}


def normalize_production_config(value):
    """Validate and normalize a production_config string; fail closed on invalid mode."""
    if value is None:
        raise ValueError("production_config cannot be None")
    mode = str(value).strip().upper()
    if mode not in PRODUCTION_CONFIG_MODES:
        raise ValueError(
            f"Invalid production_config {value!r}; expected one of {PRODUCTION_CONFIG_MODES}"
        )
    return mode


def get_production_config(override=None):
    """Return active validated production configuration mode (defaults to SCALPER_ONLY)."""
    raw = override if override is not None else getattr(cfg, "PRODUCTION_CONFIG", DEFAULT_PRODUCTION_CONFIG)
    return normalize_production_config(raw)


def get_production_config_info(mode=None):
    """Return copy of metadata dictionary describing the active or given production config."""
    m = get_production_config(mode)
    meta = dict(PRODUCTION_CONFIG_META[m])
    meta["actionable_strategies"] = list(meta["actionable_strategies"])
    meta["strategy_version"] = str(getattr(cfg, "STRATEGY_VERSION", "v4.1"))
    meta["strategy_version_frozen"] = bool(getattr(cfg, "STRATEGY_VERSION_FROZEN", True))
    meta["real_money_execution_disabled"] = not bool(getattr(cfg, "AUTO_EXEC_ALLOW_REAL_ACCOUNT", False))
    return meta


def is_scalper_actionable(mode=None):
    m = get_production_config(mode)
    return bool(PRODUCTION_CONFIG_META[m]["allow_scalper"])


def is_coordinator_actionable(mode=None):
    m = get_production_config(mode)
    return bool(PRODUCTION_CONFIG_META[m]["allow_coordinator"])


def is_v3_fast_actionable(mode=None):
    # Legacy V3 fast triggers are always non-actionable under frozen v4.1 policy.
    get_production_config(mode)
    return False


def is_strategy_actionable(strategy_id, mode=None):
    """Return True ONLY when `strategy_id` is permitted actionable by active production_config."""
    m = get_production_config(mode)
    sid = str(strategy_id or "").strip().upper()
    if not sid:
        return False
    return sid in PRODUCTION_CONFIG_META[m]["actionable_strategies"]


_RESEARCH_CANONICAL_IDS = {
    "INTRADAY_TRANSITION",
    "MOMENTUM_CONTINUATION",
    "BREAKOUT_RETEST",
    "OB_FVG_CONTINUATION",
    "RANGE_REVERSAL",
    "LIQUIDITY_REVERSAL",
    "BOS_CONTINUATION",
    "OPTIONAL_CVD_DIVERGENCE",
    "OPTIONAL_ORDERFLOW_ABSORPTION",
}


def _classify_marker(raw_val):
    v = str(raw_val or "").strip().upper()
    if not v or v in ("NONE", "NULL", "UNKNOWN", "SMC", "MARKET", "LIMIT", "GRADE A+", "GRADE A", "GRADE B", "GRADE C", "MANUAL-EXEC"):
        return None
    if v in ("S1_M5_DISP_ACTIVE", "AGENT_10_SCALPER", "V4_SCALPER", "V4_SCALPER_S1") or v.startswith("SCALPER_"):
        return "S1_M5_DISP_ACTIVE"
    if v in _V3_FAST_TRIGGERS or v == "V3_FAST_SNIPER" or v.startswith("V3_"):
        return "V3_FAST_SNIPER"
    if v in _RESEARCH_CANONICAL_IDS:
        return v
    if v in ("SWEEP_MSS_FVG_RETEST", "COORDINATOR", "SWING_1H", "SNIPER_5M"):
        return "SWEEP_MSS_FVG_RETEST"
    if "CONTINUATION" in v or "SWEEP" in v or "JUDAS" in v or "ORDER" in v or "FVG" in v or "SILVER BULLET" in v or "SMC" in v:
        return "SWEEP_MSS_FVG_RETEST"
    return v


def inspect_signal_identity(signal_dict):
    """
    Strictly inspect all strategy-identity markers on a signal dict and fail closed
    on missing, malformed, or conflicting/spoofed strategy identities.
    Returns `(ok: bool, strategy_id: str, conflict_reason: str | None)`.
    """
    if not isinstance(signal_dict, dict):
        return False, "UNKNOWN", "Non-dict signal rejected"
    if signal_dict.get("policy_blocked") is True:
        return False, "POLICY_BLOCKED", "Signal flagged policy_blocked=True"

    for nested_k in ("ict_strategy", "strategy_selection", "agent_4", "agent_3"):
        nv = signal_dict.get(nested_k)
        if nv is not None and not isinstance(nv, dict):
            return False, "MALFORMED", f"Malformed non-dict field '{nested_k}'"

    ict = signal_dict.get("ict_strategy") or {}
    sel = signal_dict.get("strategy_selection") or {}
    a4 = signal_dict.get("agent_4") or {}

    key_val = str(signal_dict.get("key") or "").strip().upper()
    key_family = None
    if key_val.startswith("SCALPER_S1_"):
        key_family = "S1_M5_DISP_ACTIVE"
    elif key_val.startswith("V3_"):
        key_family = "V3_FAST_SNIPER"
    elif key_val.startswith("BUY:") or key_val.startswith("SELL:"):
        key_family = "SWEEP_MSS_FVG_RETEST"

    markers = [
        ("strategy_id", signal_dict.get("strategy_id")),
        ("source", signal_dict.get("source")),
        ("strategy", signal_dict.get("strategy")),
        ("grade", signal_dict.get("grade")),
        ("trigger_type", signal_dict.get("trigger_type")),
        ("ict_strategy.primary_strategy", ict.get("primary_strategy")),
        ("strategy_selection.selected_strategy", sel.get("selected_strategy")),
        ("strategy_selection.selected.id", (sel.get("selected") or {}).get("id") if isinstance(sel.get("selected"), dict) else None),
        ("agent_4.plan_type", a4.get("plan_type")),
    ]
    found = {}
    for fname, raw in markers:
        c = _classify_marker(raw)
        if c is not None:
            found[fname] = c
    if key_family is not None:
        found["key"] = key_family

    distinct = set(found.values())
    if len(distinct) > 1:
        return (
            False,
            "CONFLICTING",
            f"FAIL_CLOSED_IDENTITY_CONFLICT: Conflicting strategy markers {found}",
        )
    if len(distinct) == 1:
        return True, next(iter(distinct)), None
    if "agent_3" in signal_dict or "state_machine_10" in signal_dict or "track_a_analysis_approved" in signal_dict:
        return True, "SWEEP_MSS_FVG_RETEST", None
    return False, "UNKNOWN", "Missing strategy identity metadata"


def infer_signal_strategy_id(signal_dict):
    """Resolve canonical strategy ID from any coordinator, scalper, scanner, or forward signal dict."""
    _ok, sid, _ = inspect_signal_identity(signal_dict)
    return sid


def is_signal_actionable(signal_dict, mode=None):
    """
    Fail-closed policy gate checking whether `signal_dict` is actionable under active config.
    Rejects malformed, missing, conflicting, or policy-disallowed strategy identities.
    Returns `(allowed: bool, strategy_id: str, reason: str)`.
    """
    try:
        m = get_production_config(mode)
    except Exception as e:
        return False, "UNKNOWN", f"FAIL_CLOSED_POLICY_ERROR: {e}"

    if not isinstance(signal_dict, dict):
        return False, "UNKNOWN", "Non-dict signal blocked (fail closed)"
    if not bool(signal_dict.get("approved")):
        _ok_id, sid, _ = inspect_signal_identity(signal_dict)
        return False, sid, str(signal_dict.get("decision") or "Signal not approved")

    id_ok, sid, conflict_err = inspect_signal_identity(signal_dict)
    if not id_ok:
        return False, sid, conflict_err or "Missing or malformed strategy identity (fail closed)"

    if not is_strategy_actionable(sid, mode=m):
        allowed_list = ", ".join(PRODUCTION_CONFIG_META[m]["actionable_strategies"])
        return (
            False,
            sid,
            f"Strategy '{sid}' is non-actionable under production_config='{m}' (allowed: {allowed_list})",
        )
    return True, sid, f"Actionable under production_config='{m}'"
