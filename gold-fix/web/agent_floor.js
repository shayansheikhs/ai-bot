// Interactive Isometric 3D Multi-Agent Floor Studio (Gold Multi-Agent Desk)
// Purely driven by live /api/status + /api/agent_comms state; zero mock numbers.
(function () {
  const SVG_NS = "http://www.w3.org/2000/svg";
  const W = 1200, H = 610;
  // Isometric origin & step (2:1 projection matching reference studio perspective)
  const OX = 588, OY = 126, SX = 46, SY = 23;
  const U_MAX = 8.8, V_MAX = 10.2, WALL_H = 98, SLAB_H = 18;

  let selectedId = null;
  let floorSide = "SELL"; // defaults intelligently to active_signal or stronger side on first state
  let userPickedSide = false;
  let darkMode = false;
  let lastState = null;
  let lastComms = [];

  try {
    darkMode = localStorage.getItem("gd_floor_dark") === "1";
  } catch (e) { }

  function iso(u, v, z = 0) {
    return {
      x: OX - u * SX + v * SX,
      y: OY + u * SY + v * SY - z
    };
  }

  function toPct(p) {
    return {
      left: ((p.x / W) * 100).toFixed(3) + "%",
      top: ((p.y / H) * 100).toFixed(3) + "%"
    };
  }

  function pts(list) {
    return list.map(p => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" ");
  }

  function el(tag, attrs = {}, text = null) {
    const node = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (v != null) node.setAttribute(k, String(v));
    }
    if (text != null) node.textContent = text;
    return node;
  }

  function isoBox(parent, u1, u2, v1, v2, z1, z2, cTop, cLeft, cRight, stroke = "none") {
    const g = el("g");
    const t0 = iso(u1, v1, z2), t1 = iso(u2, v1, z2), t2 = iso(u2, v2, z2), t3 = iso(u1, v2, z2);
    const b1 = iso(u2, v1, z1), b2 = iso(u2, v2, z1), b3 = iso(u1, v2, z1);
    g.appendChild(el("polygon", { points: pts([t1, t2, b2, b1]), fill: cLeft, stroke, "stroke-width": 0.7 }));
    g.appendChild(el("polygon", { points: pts([t2, t3, b3, b2]), fill: cRight, stroke, "stroke-width": 0.7 }));
    g.appendChild(el("polygon", { points: pts([t0, t1, t2, t3]), fill: cTop, stroke, "stroke-width": 0.7 }));
    parent.appendChild(g);
    return g;
  }

  function esc(s) {
    return String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  }

  function fx(v, d = 2) {
    return (v == null || isNaN(v)) ? "--" : Number(v).toFixed(d);
  }

  // ---- Agent & Landmark Catalog (aligned 1:1 with backend senders & 3 zones, collision-free spacing) ----
  const AGENTS = [
    { id: "SENTINEL", name: "Sentinel", zone: "MACRO & DATA", u: 2.75, v: 1.35, zPill: 48, color: "#2563eb", shirt: "#2563eb", role: "Session & News Guard" },
    { id: "CORRELATION_BOT", name: "Correlation", zone: "MACRO & DATA", u: 5.35, v: 2.05, zPill: 48, color: "#2563eb", shirt: "#1d4ed8", role: "USD / DXY / Yields Filter" },
    { id: "SCOUT", name: "Scout", zone: "SMC & LIQUIDITY", u: 2.75, v: 4.10, zPill: 48, color: "#ea580c", shirt: "#f97316", role: "Sweep & 4H Continuation" },
    { id: "INSPECTOR", name: "Inspector", zone: "SMC & LIQUIDITY", u: 2.95, v: 5.85, zPill: 48, color: "#ea580c", shirt: "#fb923c", role: "MSS / FVG / OTE Validator" },
    { id: "LIQUIDITY_MAPPER", name: "Liquidity", zone: "SMC & LIQUIDITY", u: 6.35, v: 4.10, zPill: 48, color: "#ea580c", shirt: "#ea580c", role: "BSL/SSL Draw on Liquidity" },
    { id: "FLOW_MASTER", name: "FlowMaster", zone: "SMC & LIQUIDITY", u: 6.50, v: 6.00, zPill: 48, color: "#ea580c", shirt: "#c2410c", role: "CVD & Volume Profile POC" },
    { id: "COMMANDER", name: "Commander", zone: "COMMAND & RISK", u: 3.50, v: 9.30, zPill: 50, color: "#0f172a", shirt: "#1e293b", role: "Chief Coordinator · Verdict", director: true },
    { id: "GUARDIAN", name: "Guardian", zone: "COMMAND & RISK", u: 5.65, v: 7.80, zPill: 48, color: "#16a34a", shirt: "#16a34a", role: "Position Sizing · SL/TP Risk" },
    { id: "SNIPER_EXEC", name: "SniperExec", zone: "COMMAND & RISK", u: 6.20, v: 9.45, zPill: 48, color: "#16a34a", shirt: "#15803d", role: "5M Micro OB Execution" }
  ];

  const LANDMARKS = [
    { id: "VAULT", name: "Market Vault", u: 7.35, v: 1.30, zPill: 62 },
    { id: "BRAIN", name: "Shared Brain", u: 2.55, v: 7.65, zPill: 74 },
    { id: "PLINTH", name: "Paper Trades", u: 7.85, v: 8.65, zPill: 56 }
  ];

  // ---- Derive structured live status for every entity ----
  function getEntitySnapshot(id, state, comms) {
    const s = state || {};
    const audit = (floorSide === "BUY" ? s.last_audit_buy : s.last_audit_sell) || s.last_audit_buy || s.last_audit_sell || {};
    const a1 = audit.agent_1 || {};
    const a2 = audit.agent_2 || {};
    const a3 = audit.agent_3 || {};
    const a4 = audit.agent_4 || {};
    const of = a3.orderflow || {};
    const sig = s.active_signal || null;
    const tick = s.live_tick || {};
    const myMsgs = (comms || []).filter(m => m.sender === id || (id === "COMMANDER" && m.sender === "COMMANDER"));
    const latestMsg = myMsgs.length ? myMsgs[myMsgs.length - 1] : null;
    const pl = latestMsg?.payload || {};

    switch (id) {
      case "SENTINEL": {
        const ok = !!a1.passed;
        const sess = a1.session?.name || "Scanning";
        const newsBlocked = !!a1.macro_news?.blocked;
        return {
          status: ok ? "pass" : (newsBlocked ? "block" : "wait"),
          statusLabel: ok ? "CLEAR" : (newsBlocked ? "NEWS BLOCK" : "FILTER"),
          shortText: `${sess} · ${newsBlocked ? "News Hold" : "News Safe"}`,
          metrics: [
            ["Session", sess],
            ["Macro News", newsBlocked ? "BLOCKED" : "SAFE"],
            ["Audit Side", floorSide],
            ["Gate 1", ok ? "PASSED" : "BLOCKED"]
          ],
          reason: a1.session?.reason || latestMsg?.dialogue_urdu || "Session aur news calendar monitor ho raha hai."
        };
      }
      case "CORRELATION_BOT": {
        const ok = !!a2.usd_gate_pass;
        return {
          status: ok ? "pass" : "block",
          statusLabel: a2.enabled ? (ok ? "ALIGNED" : "HOSTILE") : "BYPASSED",
          shortText: a2.enabled ? (ok ? "USD Correlation OK" : "DXY Against Side") : "Gate Bypassed",
          metrics: [
            ["USD Gate", a2.enabled ? (ok ? "ALIGNED" : "HOSTILE") : "BYPASSED"],
            ["DXY Bias", a2.dxy_bias || a2.dxy_trend || "--"],
            ["Side Check", floorSide],
            ["Weight", a2.score != null ? `${a2.score}` : (ok ? "OK" : "0")]
          ],
          reason: a2.status_reason || latestMsg?.dialogue_urdu || "US Dollar & Treasury correlation audit active."
        };
      }
      case "SCOUT": {
        const sweepOk = !!(a3.sweep_reclaimed || a3.cont_ok || a3.tradable);
        const trend = a3.trend_4h || "NEUTRAL";
        return {
          status: a3.tradable ? "pass" : (sweepOk ? "active" : "wait"),
          statusLabel: a3.tradable ? "CONFIRMED" : (sweepOk ? "RECLAIMED" : "SCANNING"),
          shortText: `4H ${trend} · Range ${a3.range_pos_1h_pct ?? 0}%`,
          metrics: [
            ["4H Trend", trend],
            ["1H Range %", `${a3.range_pos_1h_pct ?? "--"}%`],
            ["Sweep State", sweepOk ? "RECLAIMED" : "WAITING"],
            ["Setup Mode", a3.cont_ok ? "4H Continuation" : "Sweep + MSS"]
          ],
          reason: a3.sweep_reason || latestMsg?.dialogue_urdu || "4H trend aur liquidity sweep levels scan ho rahe hain."
        };
      }
      case "INSPECTOR": {
        const mssOk = !!a3.mss_confirmed;
        const zone = a3.zone ? `${fx(a3.zone.bottom)}–${fx(a3.zone.top)}` : "--";
        return {
          status: mssOk ? "pass" : "wait",
          statusLabel: mssOk ? "MSS OK" : "WAITING MSS",
          shortText: mssOk ? `Zone ${zone}` : (a3.mss_reason || "MSS / CHoCH Watch").slice(0, 38),
          metrics: [
            ["MSS / CHoCH", mssOk ? "CONFIRMED" : "PENDING"],
            ["Entry Zone", zone],
            ["Zone Type", a3.zone?.type || a3.entry_model || "--"],
            ["Tradable", a3.tradable ? "YES" : "NO"]
          ],
          reason: a3.mss_reason || latestMsg?.dialogue_urdu || "15M/1H MSS, FVG aur Order Block validation jaari."
        };
      }
      case "LIQUIDITY_MAPPER": {
        const dol = a4.dol_desc || pl.desc || latestMsg?.dialogue_urdu || "";
        const dolTarget = a4.dol_target ? `$${fx(a4.dol_target)}` : "--";
        const hasDol = !!a4.dol_target;
        return {
          status: a3.tradable ? "pass" : (hasDol ? "active" : "wait"),
          statusLabel: hasDol ? "MAPPED" : "WATCH",
          shortText: a4.dol_desc ? a4.dol_desc.replace("Draw on Liquidity:", "DOL:") : "Equal H/L & PDH/PDL Map",
          metrics: [
            ["Draw Target", dolTarget],
            ["Audit Side", floorSide],
            ["4H Trend", a3.trend_4h || "--"],
            ["Range %", `${a3.range_pos_1h_pct ?? "--"}%`]
          ],
          reason: dol || "BSL / SSL equal highs, PDH aur PDL magnets track kiye ja rahe hain."
        };
      }
      case "FLOW_MASTER": {
        const poc = of.profile_ui?.poc ?? pl.poc;
        const desc = of.desc || pl.desc || latestMsg?.dialogue_urdu || "CVD / Volume Profile monitor";
        const dirOk = a3.tradable || (floorSide === "SELL" && /seller|falling/i.test(desc)) || (floorSide === "BUY" && /buyer|rising/i.test(desc));
        return {
          status: dirOk ? "pass" : "wait",
          statusLabel: poc ? `POC ${fx(poc)}` : "FLOW",
          shortText: poc ? `POC $${fx(poc)} · ${/seller|falling/i.test(desc) ? "CVD Falling" : /buyer|rising/i.test(desc) ? "CVD Rising" : "Balanced"}` : "Volume Delta Scan",
          metrics: [
            ["POC", poc ? `$${fx(poc)}` : "--"],
            ["VAH / VAL", of.profile_ui ? `${fx(of.profile_ui.vah)} / ${fx(of.profile_ui.val)}` : "--"],
            ["Method", of.delta_method || "tick-proxy"],
            ["Flow Bias", /seller/i.test(desc) ? "BEARISH" : (/buyer/i.test(desc) ? "BULLISH" : "NEUTRAL")]
          ],
          reason: desc
        };
      }
      case "GUARDIAN": {
        const ok = !!a4.risk_pass;
        return {
          status: ok ? "pass" : "block",
          statusLabel: ok ? "RISK OK" : "BLOCKED",
          shortText: a4.sl ? `SL $${fx(a4.sl)} · RR ${fx(a4.net_rr_tp1)} · ${a4.lot || 0.01}` : (a4.status_reason || "Risk Audit"),
          metrics: [
            ["Entry / SL", `${fx(a4.entry)} / ${fx(a4.sl)}`],
            ["TP1 / TP2", `${fx(a4.tp1)} / ${fx(a4.tp2)}`],
            ["Lot / Risk", `${a4.lot ?? "--"} lot ($${fx(a4.risk_usd)})`],
            ["ATR 1H / RR", `$${fx(a4.atr_1h)} / ${fx(a4.net_rr_tp1)}`]
          ],
          reason: a4.status_reason || latestMsg?.dialogue_urdu || "Account risk cap, ATR SL aur net R:R verify ho raha hai."
        };
      }
      case "SNIPER_EXEC": {
        const hasOb = !!a4.ob_entry;
        return {
          status: sig ? "pass" : (hasOb ? "active" : "wait"),
          statusLabel: sig ? "ARMED" : (hasOb ? `OB ${fx(a4.ob_entry)}` : "STANDBY"),
          shortText: hasOb ? `OB $${fx(a4.ob_entry)} (${fx(a4.ob_rr, 1)}R)` : "5M Micro OB Watch",
          metrics: [
            ["Auto Paper", s.auto_execution ? "ENABLED" : "OFF"],
            ["5M OB Entry", hasOb ? `$${fx(a4.ob_entry)}` : "--"],
            ["OB R:R", a4.ob_rr ? `${fx(a4.ob_rr, 1)}R` : "--"],
            ["Order Type", a4.order_type || "MARKET"]
          ],
          reason: a4.ob_desc || latestMsg?.dialogue_urdu || "5M micro order block aur limit entry timing monitor ho rahi hai."
        };
      }
      case "COMMANDER": {
        const score = pl.score ?? computeScoreFromAudit(audit);
        const approved = !!sig;
        return {
          status: approved ? "pass" : (score >= 65 ? "active" : "wait"),
          statusLabel: approved ? `${sig.side} APPROVED` : `WAIT · ${score}%`,
          shortText: approved ? `${sig.side} @ $${fx(sig.entry)} (${sig.grade || "A"})` : `Confluence ${score}% · ${floorSide} Scan`,
          metrics: [
            ["Signal", approved ? `${sig.side} ${sig.grade || ""}` : "NONE (WAIT)"],
            ["Confluence", `${score}%`],
            ["Auto-Exec", s.auto_execution ? "ON (AUTO)" : "MANUAL"],
            ["Total Scans", `${s.total_scans ?? 0}`]
          ],
          reason: approved
            ? `APPROVED ${sig.side}: Entry $${fx(sig.entry)}, SL $${fx(sig.sl)}, TP1 $${fx(sig.tp1)}.`
            : (latestMsg?.dialogue_urdu || a3.mss_reason || "Tamam agents fresh SMC + liquidity confluence ka intezar kar rahe hain.")
        };
      }
      case "VAULT": {
        const bid = tick.bid ? `$${fx(tick.bid)}` : "--";
        const spr = (tick.ask && tick.bid) ? `$${fx(tick.ask - tick.bid)}` : "--";
        return {
          status: tick.bid ? "pass" : "wait",
          statusLabel: s.is_live_mt5 ? "MT5 LIVE" : "PAPER FEED",
          shortText: `${s.symbol || "XAUUSD"} ${bid} · ${s.total_scans ?? 0} scans`,
          metrics: [
            ["Bid / Ask", `${fx(tick.bid)} / ${fx(tick.ask)}`],
            ["Spread", spr],
            ["Feed Mode", s.is_live_mt5 ? "Live MT5" : (s.source_type || "paper").toUpperCase()],
            ["Last Scan", s.last_scan_time || "--"]
          ],
          reason: s.source_name || "Live XAUUSD candle & tick telemetry vault."
        };
      }
      case "BRAIN": {
        const score = computeScoreFromAudit(audit);
        const passedGates = [a1.passed, a2.usd_gate_pass, a3.sweep_reclaimed || a3.cont_ok, a3.mss_confirmed, a4.risk_pass].filter(Boolean).length;
        return {
          status: sig ? "pass" : (passedGates >= 3 ? "active" : "wait"),
          statusLabel: `${score}% SCORE`,
          shortText: `${passedGates}/5 gates pass · ${s.total_scans ?? 0} scans`,
          metrics: [
            ["Confluence", `${score}%`],
            ["Gates Passed", `${passedGates} / 5`],
            ["Auto Mode", s.auto_execution ? "ON" : "OFF"],
            ["Focus Side", floorSide]
          ],
          reason: "Shared Brain har scan mein BUY & SELL dono pipelines ke 5 SMC/Risk gates sync karta hai."
        };
      }
      case "PLINTH": {
        const openN = (s.open_positions || []).length;
        const histN = (s.signals_history || []).length;
        return {
          status: openN > 0 ? "active" : "pass",
          statusLabel: s.auto_execution ? "AUTO ON" : "AUTO OFF",
          shortText: `${openN} open · ${histN} signals`,
          metrics: [
            ["Open Trades", `${openN}`],
            ["Signals Logged", `${histN}`],
            ["Auto Paper", s.auto_execution ? "ON" : "OFF"],
            ["Active Signal", sig ? `${sig.side} @ ${fx(sig.entry)}` : "NONE"]
          ],
          reason: openN ? "Open positions aur TP/BE trail Guardian monitor kar raha hai." : "Abhi koi open position nahi — next high-confluence setup par auto entry ready hai."
        };
      }
    }
    return { status: "wait", statusLabel: "IDLE", shortText: "", metrics: [], reason: "" };
  }

  function computeScoreFromAudit(audit) {
    if (!audit) return 0;
    const a1 = audit.agent_1 || {}, a2 = audit.agent_2 || {}, a3 = audit.agent_3 || {}, a4 = audit.agent_4 || {};
    let score = 0;
    if (a1.passed) score += 20;
    if (a2.usd_gate_pass) score += 15;
    if (a3.sweep_reclaimed || a3.cont_ok) score += 20;
    if (a3.mss_confirmed) score += 25;
    if (a4.risk_pass) score += 20;
    return Math.min(100, score);
  }

  // ---- Palette helper (Light cream studio vs Dark obsidian studio) ----
  function pal() {
    if (darkMode) {
      return {
        wallL: "#19202e", wallLTop: "#273145", wallR: "#1e2636", wallRTop: "#2c374d",
        wallTrim: "#2f3b52", floor: "#141a25", slabL: "#0d121a", slabR: "#111722",
        deskTop: "#3a455a", deskL: "#272f40", deskR: "#313b4f",
        zoneBlue: "rgba(37,99,235,0.14)", zoneBlueBr: "rgba(96,165,250,0.35)",
        zoneOrg: "rgba(234,88,12,0.13)", zoneOrgBr: "rgba(251,146,60,0.35)",
        zoneGrn: "rgba(22,163,74,0.13)", zoneGrnBr: "rgba(74,222,128,0.35)",
        zoneCmd: "rgba(148,163,184,0.10)", zoneCmdBr: "rgba(148,163,184,0.22)",
        boardBg: "#1b2333", boardCardBg: "#242e42", boardHdr: "#94a3b8",
        clockBg: "#1e2738", clockRim: "#475569", clockHand: "#f8fafc",
        pedTop: "#283246", pedSide1: "#1c2434", pedSide2: "#222b3d",
        traceBase: "rgba(148,163,184,0.25)", traceHot: "#60a5fa",
        shadow: "rgba(0,0,0,0.45)"
      };
    }
    return {
      wallL: "#ece4dc", wallLTop: "#f9f6f2", wallR: "#f5efe9", wallRTop: "#fcf9f6",
      wallTrim: "#ddd2c8", floor: "#faf7f3", slabL: "#d7cdc3", slabR: "#e5dcd3",
      deskTop: "#e6cdb2", deskL: "#cba987", deskR: "#d9b998",
      zoneBlue: "#edf3fc", zoneBlueBr: "#bfd2f6",
      zoneOrg: "#fdf3ea", zoneOrgBr: "#f2cba9",
      zoneGrn: "#edf7f0", zoneGrnBr: "#b7dfc4",
      zoneCmd: "#f2eff4", zoneCmdBr: "#dcd5e3",
      boardBg: "#ffffff", boardCardBg: "#f5f2ef", boardHdr: "#64748b",
      clockBg: "#ffffff", clockRim: "#cbd5e1", clockHand: "#1e293b",
      pedTop: "#ffffff", pedSide1: "#d9d4ce", pedSide2: "#ece8e2",
      traceBase: "rgba(116,106,98,0.22)", traceHot: "#2563eb",
      shadow: "rgba(38,24,12,0.13)"
    };
  }

  // ---- Project an iso wall quad onto either Left Wall (v fixed) or Right Wall (u fixed) ----
  function wallQuadLeft(u1, u2, z1, z2, vOff = 0.03) {
    return pts([iso(u1, vOff, z2), iso(u2, vOff, z2), iso(u2, vOff, z1), iso(u1, vOff, z1)]);
  }
  function wallQuadRight(v1, v2, z1, z2, uOff = 0.03) {
    return pts([iso(uOff, v1, z2), iso(uOff, v2, z2), iso(uOff, v2, z1), iso(uOff, v1, z1)]);
  }

  // ---- Draw Room Walls, Floor Platform, and 4 Zones ----
  function drawRoom(parent, p) {
    // Ground ambient shadow
    const sh = [iso(0, 0, -SLAB_H), iso(U_MAX + 0.12, 0, -SLAB_H), iso(U_MAX + 0.12, V_MAX + 0.12, -SLAB_H), iso(0, V_MAX + 0.12, -SLAB_H)];
    parent.appendChild(el("polygon", { points: pts(sh), fill: p.shadow, filter: "url(#fl-blur)" }));

    // Floor Slab Edges + Main Floor Plane
    const c0 = iso(0, 0, 0), cu = iso(U_MAX, 0, 0), cuv = iso(U_MAX, V_MAX, 0), cv = iso(0, V_MAX, 0);
    const bu = iso(U_MAX, 0, -SLAB_H), buv = iso(U_MAX, V_MAX, -SLAB_H), bv = iso(0, V_MAX, -SLAB_H);
    parent.appendChild(el("polygon", { points: pts([cu, cuv, buv, bu]), fill: p.slabL }));
    parent.appendChild(el("polygon", { points: pts([cuv, cv, bv, buv]), fill: p.slabR }));
    parent.appendChild(el("polygon", { points: pts([c0, cu, cuv, cv]), fill: p.floor, stroke: p.wallTrim, "stroke-width": 1 }));

    // Back Left Wall & Back Right Wall + Top Rim & Baseboard
    const wt = 0.18;
    // Left wall face
    parent.appendChild(el("polygon", {
      points: pts([iso(0, 0, 0), iso(U_MAX, 0, 0), iso(U_MAX, 0, WALL_H), iso(0, 0, WALL_H)]),
      fill: p.wallL, stroke: p.wallTrim, "stroke-width": 0.8
    }));
    // Left wall top cap
    parent.appendChild(el("polygon", {
      points: pts([iso(-wt, -wt, WALL_H), iso(U_MAX, -wt, WALL_H), iso(U_MAX, 0, WALL_H), iso(0, 0, WALL_H)]),
      fill: p.wallLTop
    }));
    // Left wall outer thickness end-cap
    parent.appendChild(el("polygon", {
      points: pts([iso(U_MAX, -wt, 0), iso(U_MAX, 0, 0), iso(U_MAX, 0, WALL_H), iso(U_MAX, -wt, WALL_H)]),
      fill: p.slabL
    }));
    // Left baseboard
    parent.appendChild(el("polygon", { points: wallQuadLeft(0, U_MAX, 0, 5, 0.01), fill: p.wallTrim }));

    // Right wall face
    parent.appendChild(el("polygon", {
      points: pts([iso(0, 0, 0), iso(0, V_MAX, 0), iso(0, V_MAX, WALL_H), iso(0, 0, WALL_H)]),
      fill: p.wallR, stroke: p.wallTrim, "stroke-width": 0.8
    }));
    // Right wall top cap
    parent.appendChild(el("polygon", {
      points: pts([iso(-wt, -wt, WALL_H), iso(0, 0, WALL_H), iso(0, V_MAX, WALL_H), iso(-wt, V_MAX, WALL_H)]),
      fill: p.wallRTop
    }));
    // Right wall outer thickness end-cap
    parent.appendChild(el("polygon", {
      points: pts([iso(0, V_MAX, 0), iso(-wt, V_MAX, 0), iso(-wt, V_MAX, WALL_H), iso(0, V_MAX, WALL_H)]),
      fill: p.slabR
    }));
    // Right baseboard
    parent.appendChild(el("polygon", { points: wallQuadRight(0, V_MAX, 0, 5, 0.01), fill: p.wallTrim }));

    // Floor Zone Cards (Back Command strip + 3 Parallel Zones)
    const zones = [
      { u1: 0.40, u2: 1.75, v1: 0.45, v2: 9.70, fill: p.zoneCmd, stroke: p.zoneCmdBr, label: "PIPELINE BUS", sub: "AUTO SCAN · ORCHESTRATION", tc: "#64748b", edge: "left" },
      { u1: 2.05, u2: 8.40, v1: 0.45, v2: 3.05, fill: p.zoneBlue, stroke: p.zoneBlueBr, label: "MACRO & DATA", sub: "SESSION · DXY · VAULT", tc: "#2563eb", edge: "front" },
      { u1: 2.05, u2: 8.40, v1: 3.35, v2: 6.85, fill: p.zoneOrg, stroke: p.zoneOrgBr, label: "SMC & LIQUIDITY", sub: "SWEEP · MSS · LIQ · CVD", tc: "#ea580c", edge: "front" },
      { u1: 2.05, u2: 8.40, v1: 7.15, v2: 9.75, fill: p.zoneGrn, stroke: p.zoneGrnBr, label: "COMMAND & RISK", sub: "BRAIN · GUARDIAN · SNIPER", tc: "#16a34a", edge: "front" }
    ];

    zones.forEach(z => {
      const q = [iso(z.u1, z.v1), iso(z.u2, z.v1), iso(z.u2, z.v2), iso(z.u1, z.v2)];
      parent.appendChild(el("polygon", { points: pts(q), fill: z.fill, stroke: z.stroke, "stroke-width": 1.3 }));
      if (z.edge === "front") {
        // Place isometric rotated edge label along front-bottom rim (u = u2 + 0.16, along +v slope ~ +26.57 deg)
        const midV = (z.v1 + z.v2) * 0.5;
        const lp = iso(z.u2 + 0.24, midV - 0.18, 0);
        const t = el("text", {
          x: lp.x.toFixed(1),
          y: lp.y.toFixed(1),
          fill: z.tc,
          "font-size": 10.5,
          "font-weight": 800,
          "letter-spacing": "0.9",
          "text-anchor": "middle",
          transform: `rotate(26.565 ${lp.x.toFixed(1)} ${lp.y.toFixed(1)})`
        }, z.label);
        parent.appendChild(t);
      } else {
        const lp = iso((z.u1 + z.u2) * 0.5, z.v1 + 0.9, 0);
        parent.appendChild(el("text", {
          x: lp.x.toFixed(1),
          y: lp.y.toFixed(1),
          fill: z.tc,
          "font-size": 9.5,
          "font-weight": 700,
          "letter-spacing": "0.8",
          "text-anchor": "middle",
          transform: `rotate(26.565 ${lp.x.toFixed(1)} ${lp.y.toFixed(1)})`
        }, z.label));
      }
    });
  }

  // ---- Draw Live Wall Monitors, Equalizer & Kanban Pipeline Board ----
  function drawWallBoards(parent, p, state) {
    const s = state || {};
    const buyA = s.last_audit_buy || {};
    const sellA = s.last_audit_sell || {};
    const focusA = floorSide === "BUY" ? buyA : sellA;
    const a1 = focusA.agent_1 || {}, a2 = focusA.agent_2 || {}, a3 = focusA.agent_3 || {}, a4 = focusA.agent_4 || {};

    // 1) Left Wall: Dark Funnel Monitor (u: 4.1 .. 8.0, z: 22 .. 74)
    parent.appendChild(el("polygon", { points: wallQuadLeft(3.95, 8.15, 20, 76), fill: "#283040", stroke: "#475569", "stroke-width": 1 }));
    parent.appendChild(el("polygon", { points: wallQuadLeft(4.10, 8.00, 22, 74), fill: "#0f172a" }));
    // Isometric skew transforms cleanly onto Left Wall (+u goes down-left; moving +x goes up-right at -26.565 deg)
    const lwM = (u, z) => {
      const pt = iso(u, 0.05, z);
      return `translate(${pt.x.toFixed(1)},${pt.y.toFixed(1)}) skewY(-26.565)`;
    };
    const lfGrp = el("g", { transform: lwM(7.75, 65) });
    lfGrp.appendChild(el("text", { x: 0, y: 0, fill: "#cbd5e1", "font-size": 8.5, "font-weight": 700, "letter-spacing": 0.6 }, `FUNNEL · ${floorSide}`));
    const gates = [
      { lbl: "G1 MACRO", ok: !!a1.passed, w: a1.passed ? 148 : 52, col: "#38bdf8" },
      { lbl: "G2 USD", ok: !!a2.usd_gate_pass, w: a2.usd_gate_pass ? 132 : 44, col: "#60a5fa" },
      { lbl: "G3 SWEEP", ok: !!(a3.sweep_reclaimed || a3.cont_ok), w: (a3.sweep_reclaimed || a3.cont_ok) ? 116 : 48, col: "#f59e0b" },
      { lbl: "G4 MSS", ok: !!a3.mss_confirmed, w: a3.mss_confirmed ? 104 : 38, col: "#fb923c" },
      { lbl: "G5 RISK", ok: !!a4.risk_pass, w: a4.risk_pass ? 92 : 34, col: "#22c55e" }
    ];
    gates.forEach((g, idx) => {
      const y = 10 + idx * 8.5;
      lfGrp.appendChild(el("rect", { x: 0, y, width: 152, height: 5.5, rx: 1.5, fill: "rgba(255,255,255,0.08)" }));
      lfGrp.appendChild(el("rect", { x: 0, y, width: g.w, height: 5.5, rx: 1.5, fill: g.ok ? g.col : "#475569" }));
    });
    parent.appendChild(lfGrp);

    // 2) Left Wall: Colorful Confluence Equalizer Chart (u: 1.2 .. 3.4, z: 42 .. 74)
    const barColors = ["#2563eb", "#3b82f6", "#f59e0b", "#ea580c", "#16a34a", "#10b981", "#6366f1", "#ec4899"];
    const activeFlags = [
      !!a1.passed, !!a2.usd_gate_pass, !!(a3.sweep_reclaimed || a3.cont_ok),
      !!a3.mss_confirmed, !!a3.tradable, !!a4.risk_pass, !!a4.dol_target, !!s.active_signal
    ];
    for (let i = 0; i < 8; i++) {
      const u1 = 1.25 + i * 0.25, u2 = u1 + 0.16;
      const h = activeFlags[i] ? (18 + (i % 3) * 5) : (8 + (i % 2) * 3);
      parent.appendChild(el("polygon", {
        points: wallQuadLeft(u1, u2, 44, 44 + h),
        fill: activeFlags[i] ? barColors[i] : "#cbd5e1",
        opacity: activeFlags[i] ? 0.92 : 0.45
      }));
    }

    // 3) Right Wall: Small XAU Poster (v: 0.7 .. 1.5, z: 54 .. 80)
    parent.appendChild(el("polygon", { points: wallQuadRight(0.7, 1.55, 52, 82), fill: "#1d4ed8", stroke: "#93c5fd", "stroke-width": 0.7 }));
    const rPost = iso(0.05, 1.12, 67);
    parent.appendChild(el("circle", { cx: rPost.x, cy: rPost.y, r: 6.5, fill: "#f97316" }));

    // 4) Right Wall: 4-Column Kanban Pipeline Board (SWEEP | MSS | LIQ | RISK)
    parent.appendChild(el("polygon", {
      points: wallQuadRight(2.05, 6.45, 28, 84),
      fill: p.boardBg, stroke: p.wallTrim, "stroke-width": 1.2
    }));
    const rwGrp = el("g", { transform: `translate(${iso(0.05, 2.22, 79).x.toFixed(1)},${iso(0.05, 2.22, 79).y.toFixed(1)}) skewY(26.565)` });
    const cols = ["SWEEP", "MSS/CONT", "LIQ DOL", "RISK"];
    const colState = (aud) => {
      const au3 = aud.agent_3 || {}, au4 = aud.agent_4 || {};
      return [
        (au3.sweep_reclaimed || au3.cont_ok) ? "ok" : "wait",
        au3.mss_confirmed ? "ok" : "wait",
        au4.dol_target ? "ok" : "wait",
        au4.risk_pass ? "ok" : "bad"
      ];
    };
    const bStates = colState(buyA), sStates = colState(sellA);
    const chipCol = st => st === "ok" ? "#22c55e" : (st === "bad" ? "#ef4444" : "#f59e0b");
    cols.forEach((cName, idx) => {
      const cx = idx * 45;
      rwGrp.appendChild(el("rect", { x: cx, y: 0, width: 41, height: 48, rx: 3, fill: p.boardCardBg }));
      rwGrp.appendChild(el("text", { x: cx + 20.5, y: 8.5, "text-anchor": "middle", fill: p.boardHdr, "font-size": 6.3, "font-weight": 800 }, cName));
      // BUY row
      rwGrp.appendChild(el("rect", { x: cx + 3, y: 13, width: 35, height: 14, rx: 2, fill: chipCol(bStates[idx]), opacity: 0.22 }));
      rwGrp.appendChild(el("rect", { x: cx + 3, y: 13, width: 3.5, height: 14, rx: 1, fill: chipCol(bStates[idx]) }));
      rwGrp.appendChild(el("text", { x: cx + 9, y: 22, fill: darkMode ? "#e2e8f0" : "#1e293b", "font-size": 6.5, "font-weight": 700 }, `BUY · ${bStates[idx].toUpperCase()}`));
      // SELL row
      rwGrp.appendChild(el("rect", { x: cx + 3, y: 30, width: 35, height: 14, rx: 2, fill: chipCol(sStates[idx]), opacity: 0.22 }));
      rwGrp.appendChild(el("rect", { x: cx + 3, y: 30, width: 3.5, height: 14, rx: 1, fill: chipCol(sStates[idx]) }));
      rwGrp.appendChild(el("text", { x: cx + 9, y: 39, fill: darkMode ? "#e2e8f0" : "#1e293b", "font-size": 6.5, "font-weight": 700 }, `SEL · ${sStates[idx].toUpperCase()}`));
    });
    parent.appendChild(rwGrp);

    // 5) Right Wall: Isometric Analog Clock (v: 7.25, z: 62)
    const clk = iso(0.06, 7.25, 62);
    parent.appendChild(el("ellipse", {
      cx: clk.x, cy: clk.y, rx: 11.5, ry: 13.5,
      fill: p.clockBg, stroke: p.clockRim, "stroke-width": 1.6,
      transform: `rotate(-18 ${clk.x.toFixed(1)} ${clk.y.toFixed(1)})`
    }));
    const now = new Date();
    const minAng = (now.getMinutes() / 60) * Math.PI * 2 - Math.PI / 2;
    const hrAng = (((now.getHours() % 12) + now.getMinutes() / 60) / 12) * Math.PI * 2 - Math.PI / 2;
    parent.appendChild(el("line", {
      x1: clk.x, y1: clk.y,
      x2: clk.x + Math.cos(hrAng) * 5.5, y2: clk.y + Math.sin(hrAng) * 6.5,
      stroke: p.clockHand, "stroke-width": 1.8, "stroke-linecap": "round"
    }));
    parent.appendChild(el("line", {
      x1: clk.x, y1: clk.y,
      x2: clk.x + Math.cos(minAng) * 8.5, y2: clk.y + Math.sin(minAng) * 9.5,
      stroke: "#2563eb", "stroke-width": 1.4, "stroke-linecap": "round"
    }));
    parent.appendChild(el("circle", { cx: clk.x, cy: clk.y, r: 1.5, fill: "#ef4444" }));

    // 6) Right Wall: Dark KPI Ticker Screen (v: 7.9 .. 9.8, z: 22 .. 54)
    parent.appendChild(el("polygon", { points: wallQuadRight(7.85, 9.85, 22, 54), fill: "#0f172a", stroke: "#334155", "stroke-width": 1 }));
    const tickPt = iso(0.05, 8.0, 48);
    const kpGrp = el("g", { transform: `translate(${tickPt.x.toFixed(1)},${tickPt.y.toFixed(1)}) skewY(26.565)` });
    const atrVal = a4.atr_1h ? `$${fx(a4.atr_1h)}` : "--";
    const trend4 = a3.trend_4h || "NEUTRAL";
    kpGrp.appendChild(el("text", { x: 0, y: 0, fill: "#94a3b8", "font-size": 7.5, "font-weight": 700 }, "LIVE MARKET KPI"));
    kpGrp.appendChild(el("text", { x: 0, y: 12, fill: trend4 === "BULLISH" ? "#34d399" : (trend4 === "BEARISH" ? "#f87171" : "#fbbf24"), "font-size": 10.5, "font-weight": 800 }, trend4));
    kpGrp.appendChild(el("text", { x: 0, y: 22, fill: "#cbd5e1", "font-size": 8, "font-weight": 600 }, `ATR1H ${atrVal} · #${s.total_scans ?? 0}`));
    parent.appendChild(kpGrp);
  }

  // ---- Draw Glowing Inter-Agent Circuit Paths on Floor ----
  function drawPaths(parent, p, comms, state) {
    const recentSenders = new Set((comms || []).slice(-10).map(m => m.sender));
    const activeSig = !!(state && state.active_signal);

    const links = [
      // Bus along Pipeline corridor
      { from: [2.75, 1.35], via: [[1.25, 1.35], [1.25, 4.10]], to: [2.75, 4.10], agents: ["SENTINEL", "SCOUT"] },
      { from: [5.35, 2.05], via: [[5.35, 3.20], [2.75, 3.20]], to: [2.75, 4.10], agents: ["CORRELATION_BOT", "SCOUT"] },
      { from: [7.35, 1.30], via: [[7.35, 2.05]], to: [5.35, 2.05], agents: ["VAULT", "CORRELATION_BOT"] },
      // SMC flow toward Shared Brain
      { from: [2.75, 4.10], via: [[2.75, 5.85]], to: [2.95, 5.85], agents: ["SCOUT", "INSPECTOR"] },
      { from: [6.35, 4.10], via: [[6.35, 5.10], [6.50, 5.10]], to: [6.50, 6.00], agents: ["LIQUIDITY_MAPPER", "FLOW_MASTER"] },
      { from: [2.95, 5.85], via: [[1.25, 5.85], [1.25, 7.65]], to: [2.55, 7.65], agents: ["INSPECTOR", "BRAIN"] },
      { from: [6.50, 6.00], via: [[4.55, 6.00], [4.55, 7.65]], to: [2.55, 7.65], agents: ["FLOW_MASTER", "BRAIN"] },
      // Shared Brain -> Guardian -> Sniper -> Commander -> Plinth
      { from: [2.55, 7.65], via: [[4.25, 7.65]], to: [5.65, 7.80], agents: ["BRAIN", "GUARDIAN"] },
      { from: [5.65, 7.80], via: [[5.65, 9.45]], to: [6.20, 9.45], agents: ["GUARDIAN", "SNIPER_EXEC"] },
      { from: [2.55, 7.65], via: [[2.55, 9.30]], to: [3.50, 9.30], agents: ["BRAIN", "COMMANDER"] },
      { from: [6.20, 9.45], via: [[7.85, 9.45]], to: [7.85, 8.65], agents: ["SNIPER_EXEC", "PLINTH"] }
    ];

    links.forEach(lk => {
      const chain = [lk.from, ...lk.via, lk.to].map(c => iso(c[0], c[1], 0.5));
      const dStr = chain.map((pt, idx) => `${idx === 0 ? "M" : "L"}${pt.x.toFixed(1)} ${pt.y.toFixed(1)}`).join(" ");
      const hot = activeSig || lk.agents.some(a => recentSenders.has(a));
      parent.appendChild(el("path", {
        d: dStr, fill: "none", stroke: p.traceBase, "stroke-width": 2.2, "stroke-linecap": "round", "stroke-linejoin": "round"
      }));
      if (hot) {
        parent.appendChild(el("path", {
          d: dStr, fill: "none",
          stroke: activeSig ? "#10b981" : p.traceHot,
          "stroke-width": 2.2,
          "stroke-linecap": "round",
          "stroke-linejoin": "round",
          opacity: 0.72,
          class: "fl-trace-anim"
        }));
      }
      // Junction node dot
      parent.appendChild(el("circle", {
        cx: chain[0].x, cy: chain[0].y, r: 2.3,
        fill: hot ? "#2563eb" : p.wallTrim
      }));
    });
  }

  // ---- 3D Isometric Desk + Dual Monitors + Seated Agent ----
  function drawAgentDesk(parent, ag, snap, p) {
    const g = el("g", {
      class: `fl-desk-hit${selectedId === ag.id ? " selected" : ""}`,
      "data-id": ag.id
    });
    const { u, v } = ag;
    const base = iso(u, v, 0);

    // Status floor halo ring when active/passing
    if (snap.status === "pass" || snap.status === "active") {
      const ringCol = snap.status === "pass" ? "#22c55e" : "#3b82f6";
      g.appendChild(el("ellipse", {
        cx: base.x, cy: base.y + 2, rx: 32, ry: 16,
        fill: "none", stroke: ringCol, "stroke-width": 1.8, opacity: 0.48
      }));
    }

    // Soft drop shadow
    g.appendChild(el("ellipse", { cx: base.x - 2, cy: base.y + 4, rx: 28, ry: 14, fill: p.shadow }));

    // Desk dimensions in grid coordinates
    const u1 = u - 0.50, u2 = u + 0.50, v1 = v - 0.34, v2 = v + 0.34;
    // Steel desk legs
    [[u1 + 0.08, v1 + 0.08], [u2 - 0.08, v1 + 0.08], [u2 - 0.08, v2 - 0.08], [u1 + 0.08, v2 - 0.08]].forEach(([lu, lv]) => {
      const top = iso(lu, lv, 17), bot = iso(lu, lv, 0);
      g.appendChild(el("line", { x1: top.x, y1: top.y, x2: bot.x, y2: bot.y, stroke: "#64748b", "stroke-width": 2.1 }));
    });
    // Desk tabletop
    isoBox(g, u1, u2, v1, v2, 16, 19.5, p.deskTop, p.deskL, p.deskR, "rgba(0,0,0,0.08)");

    // Dual Monitors facing seated worker (placed along back edge v1)
    const mColor = snap.status === "pass" ? "#22c55e" : (snap.status === "block" ? "#ef4444" : "#38bdf8");
    [-0.22, 0.22].forEach(du => {
      isoBox(g, u + du - 0.16, u + du + 0.16, v1 + 0.04, v1 + 0.10, 22, 34, "#334155", "#0f172a", "#1e293b");
      // Tiny glowing screen content bars on monitor front (+v side facing worker)
      const s0 = iso(u + du - 0.11, v1 + 0.11, 31);
      const s1 = iso(u + du + 0.11, v1 + 0.11, 25);
      g.appendChild(el("line", {
        x1: s0.x, y1: s0.y, x2: s1.x, y2: s0.y + (s1.y - s0.y) * 0.4,
        stroke: mColor, "stroke-width": 2.2, "stroke-linecap": "round", opacity: 0.9
      }));
    });

    // Ergonomic Chair + Seated Agent sitting on front side (v2)
    const seat = iso(u, v2 - 0.05, 11);
    const body = iso(u, v2 - 0.03, 19);
    const head = iso(u, v2 - 0.03, 35);
    // Chair base & backrest
    g.appendChild(el("ellipse", { cx: seat.x, cy: seat.y + 8, rx: 10, ry: 5, fill: "#334155" }));
    g.appendChild(el("rect", { x: seat.x - 6, y: seat.y - 4, width: 12, height: 10, rx: 3, fill: "#1e293b" }));
    // Agent torso
    g.appendChild(el("ellipse", { cx: body.x, cy: body.y + 2, rx: 8.5, ry: 10, fill: ag.shirt, stroke: "rgba(0,0,0,0.18)", "stroke-width": 0.7 }));
    // Arms typing toward desk
    const deskHand = iso(u - 0.1, v2 - 0.2, 21);
    g.appendChild(el("line", { x1: body.x - 5, y1: body.y, x2: deskHand.x, y2: deskHand.y, stroke: ag.shirt, "stroke-width": 3.5, "stroke-linecap": "round" }));
    // Head + dark hair
    g.appendChild(el("circle", { cx: head.x, cy: head.y, r: 5.5, fill: "#e7b99b" }));
    g.appendChild(el("path", {
      d: `M${head.x - 5.5},${head.y - 1} A5.5,5.5 0 0,1 ${head.x + 5.5},${head.y - 1} Q${head.x},${head.y - 4} ${head.x - 5.5},${head.y - 1}`,
      fill: ag.director ? "#0f172a" : "#27272a"
    }));
    // Commander desk mini plant & VIP lamp accent
    if (ag.director) {
      const lamp = iso(u + 0.42, v1 + 0.16, 20);
      g.appendChild(el("circle", { cx: lamp.x, cy: lamp.y - 6, r: 4, fill: "#f59e0b", opacity: 0.9 }));
    }

    g.addEventListener("click", (e) => {
      e.stopPropagation();
      openInspector(ag.id);
    });
    parent.appendChild(g);
  }

  // ---- 3D Cylindrical Market Vault ----
  function drawVault(parent, lm, snap, p) {
    const g = el("g", { class: `fl-desk-hit${selectedId === lm.id ? " selected" : ""}` });
    const base = iso(lm.u, lm.v, 0);
    g.appendChild(el("ellipse", { cx: base.x, cy: base.y + 4, rx: 28, ry: 14, fill: p.shadow }));

    const glow = snap.status === "pass" ? "#38bdf8" : "#f59e0b";
    // Stacked server discs
    [0, 12, 24, 36].forEach((zOff, i) => {
      const b = iso(lm.u, lm.v, zOff);
      const t = iso(lm.u, lm.v, zOff + 10);
      g.appendChild(el("path", {
        d: `M${b.x - 22},${b.y} A22,11 0 0,0 ${b.x + 22},${b.y} L${t.x + 22},${t.y} A22,11 0 0,1 ${t.x - 22},${t.y} Z`,
        fill: i % 2 === 0 ? "#1e3a8a" : "#1d4ed8", stroke: "#0f172a", "stroke-width": 0.6
      }));
      g.appendChild(el("ellipse", { cx: t.x, cy: t.y, rx: 22, ry: 11, fill: "#2563eb", stroke: glow, "stroke-width": 0.9 }));
      // Glowing LED ring line
      g.appendChild(el("path", {
        d: `M${t.x - 16},${t.y + 6} A22,11 0 0,0 ${t.x + 16},${t.y + 6}`,
        fill: "none", stroke: glow, "stroke-width": 1.8, opacity: 0.9
      }));
    });
    g.addEventListener("click", (e) => { e.stopPropagation(); openInspector(lm.id); });
    parent.appendChild(g);
  }

  // ---- 3D Pedestal Shared Brain Orb ----
  function drawSharedBrain(parent, lm, snap, p) {
    const g = el("g", { class: `fl-desk-hit${selectedId === lm.id ? " selected" : ""}` });
    const base = iso(lm.u, lm.v, 0);
    g.appendChild(el("ellipse", { cx: base.x, cy: base.y + 3, rx: 36, ry: 18, fill: p.shadow }));

    // Two stepped circular white pedestal tiers
    [[31, 15.5, 0, 10], [23, 11.5, 10, 18]].forEach(([rx, ry, z1, z2]) => {
      const b = iso(lm.u, lm.v, z1), t = iso(lm.u, lm.v, z2);
      g.appendChild(el("path", {
        d: `M${b.x - rx},${b.y} A${rx},${ry} 0 0,0 ${b.x + rx},${b.y} L${t.x + rx},${t.y} A${rx},${ry} 0 0,1 ${t.x - rx},${t.y} Z`,
        fill: p.pedSide1, stroke: p.pedSide2, "stroke-width": 0.7
      }));
      g.appendChild(el("ellipse", { cx: t.x, cy: t.y, rx, ry, fill: p.pedTop, stroke: p.wallTrim, "stroke-width": 0.8 }));
    });

    // Floating Faceted Neural Orb
    const c = iso(lm.u, lm.v, 36);
    const orbCol = snap.status === "pass" ? "#10b981" : "#6366f1";
    const glowR = snap.status === "pass" ? "url(#fl-brain-green)" : "url(#fl-brain-grad)";
    g.appendChild(el("circle", { cx: c.x, cy: c.y, r: 22, fill: orbCol, opacity: 0.22, filter: "url(#fl-blur)", class: "fl-brain-glow" }));
    g.appendChild(el("circle", { cx: c.x, cy: c.y, r: 16, fill: glowR, stroke: "rgba(255,255,255,0.65)", "stroke-width": 1.1 }));
    // Facet wireframe inside orb
    g.appendChild(el("ellipse", { cx: c.x, cy: c.y, rx: 15, ry: 6, fill: "none", stroke: "rgba(255,255,255,0.55)", "stroke-width": 0.8 }));
    g.appendChild(el("ellipse", { cx: c.x, cy: c.y, rx: 6, ry: 15, fill: "none", stroke: "rgba(255,255,255,0.45)", "stroke-width": 0.8 }));
    [[-6, -4], [7, -3], [0, 6], [-8, 5], [5, 7]].forEach(([dx, dy]) => {
      g.appendChild(el("circle", { cx: c.x + dx, cy: c.y + dy, r: 1.6, fill: "#ffffff" }));
    });

    g.addEventListener("click", (e) => { e.stopPropagation(); openInspector(lm.id); });
    parent.appendChild(g);
  }

  // ---- KPI Plinth Counter ("Paper Trades") ----
  function drawCounterPlinth(parent, lm, snap, state, p) {
    const g = el("g", { class: `fl-desk-hit${selectedId === lm.id ? " selected" : ""}` });
    const base = iso(lm.u, lm.v, 0);
    g.appendChild(el("ellipse", { cx: base.x, cy: base.y + 3, rx: 24, ry: 12, fill: p.shadow }));

    isoBox(g, lm.u - 0.38, lm.u + 0.38, lm.v - 0.38, lm.v + 0.38, 0, 34, p.pedTop, p.pedSide1, p.pedSide2, p.wallTrim);
    // Green glowing indicator strip at top
    isoBox(g, lm.u - 0.28, lm.u + 0.28, lm.v - 0.28, lm.v + 0.28, 34, 37, state?.auto_execution ? "#22c55e" : "#94a3b8", "#16a34a", "#15803d");

    // Dark screen readout dead-centered on front-right (+v) face
    const sPt = iso(lm.u, lm.v + 0.39, 17);
    const scr = el("g", { transform: `translate(${sPt.x.toFixed(1)},${sPt.y.toFixed(1)}) skewY(-26.565)` });
    scr.appendChild(el("rect", { x: -14, y: -10, width: 28, height: 20, rx: 3, fill: "#0f172a" }));
    const openN = (state?.open_positions || []).length;
    const histN = (state?.signals_history || []).length;
    const fig = openN > 0 ? String(openN) : String(histN);
    scr.appendChild(el("text", { x: 0, y: 5, "text-anchor": "middle", fill: "#34d399", "font-size": 13, "font-weight": 800, "font-family": "monospace" }, fig));
    g.appendChild(scr);

    g.addEventListener("click", (e) => { e.stopPropagation(); openInspector(lm.id); });
    parent.appendChild(g);
  }

  // ---- Decorative Potted Floor Plant ----
  function drawPlant(parent, u, v, p) {
    const g = el("g");
    const b = iso(u, v, 0), t = iso(u, v, 11);
    g.appendChild(el("ellipse", { cx: b.x, cy: b.y + 2, rx: 9, ry: 4.5, fill: p.shadow }));
    g.appendChild(el("path", {
      d: `M${b.x - 5.5},${b.y} L${t.x - 7},${t.y} A7,3.5 0 0,0 ${t.x + 7},${t.y} L${b.x + 5.5},${b.y} Z`,
      fill: p.pedSide2, stroke: p.wallTrim, "stroke-width": 0.6
    }));
    g.appendChild(el("ellipse", { cx: t.x, cy: t.y, rx: 7, ry: 3.5, fill: "#3f2e21" }));
    [[-6, -15], [0, -19], [6, -14], [-3, -12], [4, -12]].forEach(([dx, dy]) => {
      g.appendChild(el("path", {
        d: `M${t.x},${t.y} Q${t.x + dx * 0.4},${t.y + dy} ${t.x + dx},${t.y + dy}`,
        fill: "none", stroke: "#16a34a", "stroke-width": 2.2, "stroke-linecap": "round"
      }));
    });
    parent.appendChild(g);
  }

  // ---- Build HTML Floating Pills & Dark Speech Bubbles ----
  function renderOverlays(state, comms) {
    const wrap = document.getElementById("floor-overlays");
    if (!wrap) return;
    wrap.innerHTML = "";

    // 3) Up to 3 crisp Dark Floating Speech/Action Bubbles positioned cleanly with ZERO pill collisions
    const sig = state?.active_signal || null;
    const b1Snap = getEntitySnapshot("CORRELATION_BOT", state, comms);
    const b2Snap = getEntitySnapshot("LIQUIDITY_MAPPER", state, comms);
    const cmdSnap = getEntitySnapshot("COMMANDER", state, comms);
    const flowSnap = getEntitySnapshot("FLOW_MASTER", state, comms);

    const bubbles = [
      {
        agentId: "CORRELATION_BOT",
        title: "Correlation · Sentinel",
        msg: `${getEntitySnapshot("SENTINEL", state, comms).statusLabel} | ${b1Snap.shortText}`,
        cta: "Check ▸",
        exec: false,
        u: 5.35, v: 2.05, z: 80,
        hideOwnPill: false,
        onCta: () => openInspector("CORRELATION_BOT")
      },
      {
        agentId: "LIQUIDITY_MAPPER",
        title: "Liquidity Mapper",
        msg: b2Snap.shortText,
        cta: "Inspect ▸",
        exec: false,
        u: 6.35, v: 4.10, z: 62,
        hideOwnPill: true,
        onCta: () => openInspector("LIQUIDITY_MAPPER")
      },
      sig ? {
        agentId: "COMMANDER",
        title: `Commander · ${sig.side} READY`,
        msg: `Entry $${fx(sig.entry)} · SL $${fx(sig.sl)} · TP1 $${fx(sig.tp1)}`,
        cta: "Execute ▸",
        exec: true,
        u: 3.50, v: 9.30, z: 88,
        hideOwnPill: false,
        onCta: () => typeof executeCurrentSignal === "function" ? executeCurrentSignal() : openInspector("COMMANDER")
      } : {
        agentId: "COMMANDER",
        title: `Commander · ${cmdSnap.statusLabel}`,
        msg: flowSnap.shortText,
        cta: "Scan ▸",
        exec: false,
        u: 3.50, v: 9.30, z: 88,
        hideOwnPill: false,
        onCta: () => typeof triggerManualScan === "function" ? triggerManualScan() : openInspector("COMMANDER")
      }
    ];

    const hiddenPillIds = new Set(bubbles.filter(b => b.hideOwnPill).map(b => b.agentId));
    wrap.innerHTML = "";

    // 1) Name pills above agents (skipping only if dark bubble sits straight over that agent's pill slot)
    AGENTS.forEach(ag => {
      if (hiddenPillIds.has(ag.id)) return;
      const snap = getEntitySnapshot(ag.id, state, comms);
      const pos = toPct(iso(ag.u, ag.v, ag.zPill || 48));
      const pill = document.createElement("button");
      pill.type = "button";
      pill.className = `fl-name-pill${selectedId === ag.id ? " selected" : ""}`;
      pill.style.left = pos.left;
      pill.style.top = pos.top;
      pill.title = `${ag.name}: ${snap.shortText}`;
      pill.innerHTML = `<i class="fl-dot ${snap.status}"></i><span>${esc(ag.name)}</span>`;
      pill.addEventListener("click", (e) => { e.stopPropagation(); openInspector(ag.id); });
      wrap.appendChild(pill);
    });

    // 2) Landmark floating info pills (Market Vault, Shared Brain, Paper Trades)
    LANDMARKS.forEach(lm => {
      const snap = getEntitySnapshot(lm.id, state, comms);
      const pos = toPct(iso(lm.u, lm.v, lm.zPill));
      const card = document.createElement("div");
      card.className = "fl-landmark-pill";
      card.style.left = pos.left;
      card.style.top = pos.top;
      card.innerHTML = `<div class="fl-lm-title">${esc(lm.name)}</div><div class="fl-lm-sub">${esc(snap.shortText)}</div>`;
      card.addEventListener("click", (e) => { e.stopPropagation(); openInspector(lm.id); });
      wrap.appendChild(card);
    });

    // 3) Render dark callout bubbles last so pointer tails layer above grid cleanly

    bubbles.forEach(b => {
      const pos = toPct(iso(b.u, b.v, b.z));
      const box = document.createElement("div");
      box.className = "fl-bubble";
      box.style.left = pos.left;
      box.style.top = pos.top;
      box.innerHTML = `<div class="fl-bubble-txt"><div class="fl-bubble-name">${esc(b.title)}</div>` +
        `<div class="fl-bubble-msg" title="${esc(b.msg)}">${esc(b.msg)}</div></div>` +
        `<button type="button" class="fl-bubble-cta${b.exec ? " exec" : ""}">${esc(b.cta)}</button>`;
      box.addEventListener("click", (e) => {
        e.stopPropagation();
        openInspector(b.agentId);
      });
      box.querySelector(".fl-bubble-cta").addEventListener("click", (e) => {
        e.stopPropagation();
        b.onCta();
      });
      wrap.appendChild(box);
    });
  }

  // ---- Render Bottom 3 Decision Action Cards ----
  function renderBottomCards(state, comms) {
    const strip = document.getElementById("floor-cards");
    if (!strip) return;
    const s = state || {};
    const sig = s.active_signal || null;
    const cmdSnap = getEntitySnapshot("COMMANDER", s, comms);
    const liqSnap = getEntitySnapshot("LIQUIDITY_MAPPER", s, comms);
    const grdSnap = getEntitySnapshot("GUARDIAN", s, comms);
    const scanStr = s.last_scan_time ? String(s.last_scan_time).slice(11, 16) : "LIVE";

    strip.innerHTML = `
      <div class="fl-card">
        <div class="fl-card-h">
          <div class="fl-avatar cmd">C</div>
          <div class="fl-card-meta">${sig ? `COMMANDER APPROVED · ${esc(sig.side)}` : `COMMANDER (${esc(floorSide)} AUDIT) · ${esc(scanStr)}`}</div>
        </div>
        <div class="fl-card-body">${esc(cmdSnap.reason)}</div>
        <div class="fl-card-actions">
          <button type="button" class="fl-btn-pri${sig ? " exec" : ""}" id="fl-card-cmd-pri">${sig ? `Execute ${esc(sig.side)} ▸` : "Scan Now ▸"}</button>
          <button type="button" class="fl-btn-sec" id="fl-card-cmd-sec">${sig ? "Dismiss" : "Inspect Brain"}</button>
        </div>
      </div>
      <div class="fl-card">
        <div class="fl-card-h">
          <div class="fl-avatar liq">L</div>
          <div class="fl-card-meta">LIQUIDITY &amp; FLOW · ${esc(floorSide)}</div>
        </div>
        <div class="fl-card-body">${esc(liqSnap.shortText)} | ${esc(getEntitySnapshot("FLOW_MASTER", s, comms).shortText)}</div>
        <div class="fl-card-actions">
          <button type="button" class="fl-btn-pri" id="fl-card-liq-pri">Inspect Map ▸</button>
          <button type="button" class="fl-btn-sec" id="fl-card-liq-sec">Switch ${floorSide === "BUY" ? "SELL" : "BUY"}</button>
        </div>
      </div>
      <div class="fl-card">
        <div class="fl-card-h">
          <div class="fl-avatar grd">G</div>
          <div class="fl-card-meta">GUARDIAN RISK · ${s.auto_execution ? "AUTO ON" : "AUTO OFF"}</div>
        </div>
        <div class="fl-card-body">${esc(grdSnap.shortText)} · ${esc((s.open_positions || []).length)} Open · ${esc((s.signals_history || []).length)} Logged</div>
        <div class="fl-card-actions">
          <button type="button" class="fl-btn-pri" id="fl-card-grd-pri">${s.auto_execution ? "Pause Auto ▸" : "Enable Auto ▸"}</button>
          <button type="button" class="fl-btn-sec" id="fl-card-grd-sec">Open Chart</button>
        </div>
      </div>`;

    document.getElementById("fl-card-cmd-pri").onclick = () => {
      if (sig && typeof executeCurrentSignal === "function") executeCurrentSignal();
      else if (typeof triggerManualScan === "function") triggerManualScan();
    };
    document.getElementById("fl-card-cmd-sec").onclick = () => {
      if (sig && typeof clearActiveSignal === "function") clearActiveSignal();
      else openInspector("BRAIN");
    };
    document.getElementById("fl-card-liq-pri").onclick = () => openInspector("LIQUIDITY_MAPPER");
    document.getElementById("fl-card-liq-sec").onclick = () => setFloorSide(floorSide === "BUY" ? "SELL" : "BUY");
    document.getElementById("fl-card-grd-pri").onclick = () => typeof toggleAutoExecution === "function" && toggleAutoExecution();
    document.getElementById("fl-card-grd-sec").onclick = () => window.showView && window.showView("chart");
  }

  // ---- Agent Inspector Drawer ----
  function openInspector(id) {
    selectedId = id;
    const panel = document.getElementById("floor-inspector");
    if (!panel) return;
    panel.classList.add("open");
    renderInspectorContent();
    if (lastState) renderAgentFloor(lastState, lastComms);
  }

  function closeInspector() {
    selectedId = null;
    const panel = document.getElementById("floor-inspector");
    if (panel) panel.classList.remove("open");
    if (lastState) renderAgentFloor(lastState, lastComms);
  }

  function renderInspectorContent() {
    const panel = document.getElementById("floor-inspector");
    if (!panel || !selectedId || !panel.classList.contains("open")) return;
    const meta = AGENTS.find(a => a.id === selectedId) || LANDMARKS.find(l => l.id === selectedId) || { id: selectedId, name: selectedId, role: "Desk Entity", zone: "DESK" };
    const snap = getEntitySnapshot(selectedId, lastState, lastComms);
    const relevant = (lastComms || [])
      .filter(m => selectedId === "BRAIN" || selectedId === "VAULT" || selectedId === "PLINTH" || m.sender === selectedId || (selectedId === "COMMANDER" && m.recipient === "BROADCAST"))
      .slice(-6)
      .reverse();

    const kvs = (snap.metrics || []).map(([k, v]) => `<div><span>${esc(k)}</span><b>${esc(v)}</b></div>`).join("");
    const msgsHtml = relevant.length
      ? relevant.map(m => `<div class="fl-ins-msg"><div class="fl-ins-msg-t">${esc(m.time_str || "--:--")} · ${esc(m.sender)} &rarr; ${esc(m.recipient)}</div>${esc(m.dialogue_urdu || JSON.stringify(m.payload || {}))}</div>`).join("")
      : `<div class="fl-ins-msg">${esc(snap.reason || "Abhi tak koi message nahi.")}</div>`;

    panel.innerHTML = `
      <div class="fl-ins-hdr">
        <div>
          <div class="fl-ins-title">${esc(meta.name)} <span class="pill ${snap.status === "pass" ? "ok" : (snap.status === "block" ? "block" : "wait")}" style="margin-left:6px">${esc(snap.statusLabel)}</span></div>
          <div class="fl-ins-role">${esc(meta.role || meta.zone || "Station")}</div>
        </div>
        <button type="button" class="fl-ins-close" title="Close">&times;</button>
      </div>
      <div class="fl-ins-body">
        <div class="fl-ins-kv">${kvs}</div>
        <div style="font-size:12px;line-height:1.45">${esc(snap.reason)}</div>
        <div class="fl-card-meta" style="margin-top:2px">Live Urdu Comms</div>
        <div class="fl-ins-msgs">${msgsHtml}</div>
      </div>`;
    panel.querySelector(".fl-ins-close").onclick = closeInspector;
  }

  function setFloorSide(side) {
    userPickedSide = true;
    floorSide = side === "BUY" ? "BUY" : "SELL";
    document.querySelectorAll(".fl-side-btn").forEach(b => b.classList.toggle("active", b.dataset.side === floorSide));
    if (typeof switchAuditTab === "function") {
      try { switchAuditTab(floorSide); } catch (e) { }
    }
    renderAgentFloor(lastState, lastComms);
  }

  function toggleTheme(isDark) {
    darkMode = !!isDark;
    try { localStorage.setItem("gd_floor_dark", darkMode ? "1" : "0"); } catch (e) { }
    const root = document.getElementById("view-floor");
    if (root) root.classList.toggle("floor-dark", darkMode);
    document.querySelectorAll(".fl-theme-btn").forEach(b => b.classList.toggle("active", (b.dataset.theme === "dark") === darkMode));
    renderAgentFloor(lastState, lastComms);
  }

  // ---- Main Render Entrypoint ----
  function renderAgentFloor(state, comms) {
    if (state !== undefined && state !== null) lastState = state;
    if (comms !== undefined && comms !== null) lastComms = comms;

    const svg = document.getElementById("floor-svg");
    if (!svg) return;

    // Auto-select BUY/SELL side initially based on active_signal or 4H trend unless user manually switched
    if (!userPickedSide && lastState) {
      if (lastState.active_signal?.side) floorSide = lastState.active_signal.side;
      else if (lastState.last_audit_sell?.agent_3?.trend_4h === "BEARISH") floorSide = "SELL";
      else if (lastState.last_audit_buy?.agent_3?.trend_4h === "BULLISH") floorSide = "BUY";
      document.querySelectorAll(".fl-side-btn").forEach(b => b.classList.toggle("active", b.dataset.side === floorSide));
    }

    const p = pal();
    svg.innerHTML = "";

    // Gradients & filters
    const defs = el("defs");
    defs.innerHTML = `
      <filter id="fl-blur" x="-30%" y="-30%" width="160%" height="160%"><feGaussianBlur stdDeviation="8"/></filter>
      <radialGradient id="fl-brain-grad" cx="35%" cy="30%" r="70%">
        <stop offset="0%" stop-color="#c4b5fd"/><stop offset="45%" stop-color="#6366f1"/><stop offset="100%" stop-color="#1d4ed8"/>
      </radialGradient>
      <radialGradient id="fl-brain-green" cx="35%" cy="30%" r="70%">
        <stop offset="0%" stop-color="#a7f3d0"/><stop offset="45%" stop-color="#10b981"/><stop offset="100%" stop-color="#047857"/>
      </radialGradient>`;
    svg.appendChild(defs);

    const roomGrp = el("g");
    const pathGrp = el("g");
    const objGrp = el("g");
    svg.appendChild(roomGrp);
    svg.appendChild(pathGrp);
    svg.appendChild(objGrp);

    drawRoom(roomGrp, p);
    drawWallBoards(roomGrp, p, lastState);
    drawPaths(pathGrp, p, lastComms, lastState);

    // Depth-sorted 3D items (Vault, Brain, Plinth, Plants, 9 Desks) using isometric u+v painter's order
    const items = [
      ...AGENTS.map(ag => ({ kind: "agent", depth: ag.u + ag.v, ag })),
      ...LANDMARKS.map(lm => ({ kind: lm.id, depth: lm.u + lm.v, lm })),
      { kind: "plant", depth: 2.3 + 3.2, u: 2.3, v: 3.2 },
      { kind: "plant", depth: 7.9 + 3.2, u: 7.9, v: 3.2 },
      { kind: "plant", depth: 2.3 + 7.0, u: 2.3, v: 7.0 },
      { kind: "plant", depth: 7.8 + 7.0, u: 7.8, v: 7.0 }
    ].sort((a, b) => a.depth - b.depth);

    items.forEach(it => {
      if (it.kind === "agent") drawAgentDesk(objGrp, it.ag, getEntitySnapshot(it.ag.id, lastState, lastComms), p);
      else if (it.kind === "VAULT") drawVault(objGrp, it.lm, getEntitySnapshot("VAULT", lastState, lastComms), p);
      else if (it.kind === "BRAIN") drawSharedBrain(objGrp, it.lm, getEntitySnapshot("BRAIN", lastState, lastComms), p);
      else if (it.kind === "PLINTH") drawCounterPlinth(objGrp, it.lm, getEntitySnapshot("PLINTH", lastState, lastComms), lastState, p);
      else if (it.kind === "plant") drawPlant(objGrp, it.u, it.v, p);
    });

    // Update top-bar live summary pill
    const topBadge = document.getElementById("floor-live-summary");
    if (topBadge) {
      const tick = lastState?.live_tick;
      const px = tick?.bid ? `$${fx(tick.bid)}` : "--";
      const sig = lastState?.active_signal;
      topBadge.textContent = sig
        ? `SIGNAL ${sig.side} @ $${fx(sig.entry)}`
        : `${lastState?.symbol || "XAUUSD"} ${px} · ${lastState?.auto_execution ? "AUTO PAPER ON" : "AUTO OFF"}`;
    }

    renderOverlays(lastState, lastComms);
    renderBottomCards(lastState, lastComms);
    renderInspectorContent();
  }

  function initFloor() {
    const root = document.getElementById("view-floor");
    if (!root) return;
    root.classList.toggle("floor-dark", darkMode);

    document.querySelectorAll(".fl-side-btn").forEach(btn => {
      btn.addEventListener("click", () => setFloorSide(btn.dataset.side));
    });
    document.querySelectorAll(".fl-theme-btn").forEach(btn => {
      btn.classList.toggle("active", (btn.dataset.theme === "dark") === darkMode);
      btn.addEventListener("click", () => toggleTheme(btn.dataset.theme === "dark"));
    });

    const stage = document.getElementById("floor-stage");
    if (stage) {
      stage.addEventListener("click", () => closeInspector());
    }

    renderAgentFloor(typeof latestState !== "undefined" ? latestState : null, []);
  }

  window.renderAgentFloor = renderAgentFloor;
  window.openFloorAgent = openInspector;

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initFloor);
  } else {
    initFloor();
  }
})();