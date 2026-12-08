// Gold MT5 Desk - Visual Application Controller
let currentAuditTab = "BUY";
let latestState = null;
let lastSignalKey = null;
let tradingViewLoaded = false;

// Audio Chime Synthesizer using Web Audio API
function playSignalChime(side) {
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    const now = ctx.currentTime;
    
    const osc1 = ctx.createOscillator();
    const osc2 = ctx.createOscillator();
    const gain = ctx.createGain();

    osc1.type = "sine";
    osc2.type = "triangle";

    const baseFreq = side === "BUY" ? 587.33 : 440.0;
    osc1.frequency.setValueAtTime(baseFreq, now);
    osc1.frequency.exponentialRampToValueAtTime(baseFreq * 1.5, now + 0.15);

    osc2.frequency.setValueAtTime(baseFreq * 1.25, now);
    osc2.frequency.exponentialRampToValueAtTime(baseFreq * 2.0, now + 0.3);

    gain.gain.setValueAtTime(0.35, now);
    gain.gain.exponentialRampToValueAtTime(0.001, now + 0.6);

    osc1.connect(gain);
    osc2.connect(gain);
    gain.connect(ctx.destination);

    osc1.start(now);
    osc2.start(now);
    osc1.stop(now + 0.6);
    osc2.stop(now + 0.6);
  } catch (e) {
    console.log("Audio alert blocked:", e);
  }
}

function testSoundAlert() {
  playSignalChime("BUY");
  alert("🔔 Sound alert test successful! Real signal aane par yeh alert bajega.");
}

// Load Live TradingView Widget
// FIX v8.1: purana tv.js -> s.tradingview.com/widgetembed iframe 403 deta tha (legacy embed). Ab naya official
// "Advanced Chart" embed (tradingview-widget.com). Load na ho (blocker/network) to saaf message + new-tab link.
const TV_URL = "https://www.tradingview.com/chart/?symbol=OANDA%3AXAUUSD";
function tvFallback(container, why) {
  container.innerHTML = `<div style="padding:24px;color:#cbd5e1;font:14px system-ui">
    <b>TradingView chart embed load nahi hua</b> (${why}).<br>Ad-blocker / network / TradingView ki embed policy wajah ho sakti hai.<br><br>
    <a href="${TV_URL}" target="_blank" rel="noopener" style="color:#60a5fa;font-weight:600">TradingView par OANDA:XAUUSD naye tab mein kholo &#8599;</a></div>`;
}
function loadTradingViewWidget() {
  if (tradingViewLoaded) return;
  const container = document.getElementById("tradingview_widget_box");
  if (!container) return;
  tradingViewLoaded = true;
  container.style.height = "100%";
  container.innerHTML = `<div class="tradingview-widget-container" style="height:100%;width:100%">
    <div class="tradingview-widget-container__widget" style="height:calc(100% - 22px);width:100%"></div>
    <div style="font:12px system-ui;padding:3px 6px;text-align:right"><a href="${TV_URL}" target="_blank" rel="noopener" style="color:#60a5fa">TradingView par kholo &#8599;</a></div></div>`;
  const wrap = container.firstElementChild;
  const script = document.createElement("script");
  script.type = "text/javascript";
  script.async = true;
  script.src = "https://s3.tradingview.com/external-embedding/embed-widget-advanced-chart.js";
  script.text = JSON.stringify({
    autosize: true, symbol: "OANDA:XAUUSD", interval: "15", timezone: "Asia/Karachi", theme: "dark", style: "1",
    locale: "en", allow_symbol_change: true, calendar: false, support_host: "https://www.tradingview.com"
  });
  script.onerror = () => tvFallback(container, "script blocked");
  wrap.appendChild(script);
  setTimeout(() => { if (!container.querySelector("iframe")) tvFallback(container, "15s mein iframe nahi bana"); }, 15000);
}

// Fetch Status Loop
async function fetchDeskStatus() {
  try {
    const res = await fetch("/api/status");
    if (!res.ok) throw new Error("Status API error");
    const data = await res.json();
    latestState = data;
    renderUI(data);
  } catch (err) {
    console.warn("Polling error:", err);
    document.getElementById("ticker-feed").textContent = "Reconnecting...";
    document.getElementById("market-status-dot").classList.remove("active");
  }
}

function renderConnectionBanner(data) {
  let el = document.getElementById("paper-mode-banner");
  if (!el) {
    el = document.createElement("div");
    el.id = "paper-mode-banner";
    el.style.cssText = "position:sticky;top:0;z-index:9999;padding:10px 16px;font-weight:700;" +
      "font-family:Inter,system-ui,sans-serif;font-size:0.95rem;text-align:center;" +
      "background:linear-gradient(90deg,#7f1d1d,#b91c1c,#7f1d1d);color:#fff;" +
      "box-shadow:0 2px 12px rgba(185,28,28,0.5);letter-spacing:0.3px;";
    document.body.prepend(el);
  }
  const isDemo = data.source_type === "demo";
  const isBiquote = (data.source_type === "biquote") || (data.data_quality && data.data_quality.provider === "biquote");
  renderDataQualityBanner(data.data_quality);
  if (data.is_live_mt5) {
    el.style.display = "none";
    return;
  }
  el.style.display = "block";
  const why = data.mt5_error ? ` — Reason: ${escapeHtml(String(data.mt5_error))}` : "";
  if (isDemo) {
    el.innerHTML = "🧪 DEMO MODE: synthetic data. Real-money orders permanently disabled.";
  } else if (isBiquote) {
    const pt = data.provider_telemetry || {};
    const mkt = String(pt.market_state || "unknown").toUpperCase();
    const tmode = pt.transport_mode || "BIQUOTE";
    const dqWhy = pt.data_quality_block_reason ? ` | BLOCKED: ${escapeHtml(String(pt.data_quality_block_reason))}` : "";
    el.innerHTML = `📡 BIQUOTE FREE OTC FEED (${escapeHtml(tmode)} · MARKET=${escapeHtml(mkt)}${dqWhy}) — Paper simulation only; real-money execution permanently disabled.`;
  } else {
    el.innerHTML = `⚠️ PAPER MODE: Orders are paper simulation only (real-money execution permanently disabled)${why}`;
  }
  const dq = data.data_quality;
  if (dq && dq.text) el.innerHTML += `<div style="font-weight:600;font-size:0.85rem;margin-top:3px">📊 ${escapeHtml(dq.text)}</div>`;
}

// v8.2: chart par data quality banner (indicators kis feed par hain)
function renderDataQualityBanner(dq) {
  const card = document.getElementById("smc-chart-card");
  if (!card) return;
  let b = document.getElementById("smc-dq-banner");
  if (!b) {
    b = document.createElement("div"); b.id = "smc-dq-banner";
    b.style.cssText = "position:absolute;top:6px;left:50%;transform:translateX(-50%);z-index:20;padding:4px 12px;border-radius:6px;" +
      "font:600 12px Inter,system-ui,sans-serif;pointer-events:none;max-width:80%;text-align:center";
    if (getComputedStyle(card).position === "static") card.style.position = "relative";
    card.appendChild(b);
  }
  if (!dq || dq.quality === "broker_live") { b.style.display = "none"; return; }
  const bad = dq.quality === "delayed_proxy" || dq.quality === "synthetic";
  b.style.display = "block";
  b.style.background = bad ? "rgba(185,28,28,0.92)" : "rgba(180,83,9,0.9)"; b.style.color = "#fff";
  b.textContent = (bad ? "⚠️ " : "ℹ️ ") + dq.text;
}

function renderUI(data) {
  renderConnectionBanner(data);
  // Ticker & Header Info
  const pt = data.provider_telemetry || null;
  document.getElementById("ticker-symbol").textContent = (pt && pt.canonical_symbol) ? `${pt.symbol} (${pt.canonical_symbol})` : (data.symbol || "XAUUSD");
  document.getElementById("ticker-feed").textContent = (data.is_live_mt5 ? "🟢 MT5 LIVE: " : (pt && pt.provider === "biquote" ? "📡 BIQUOTE: " : "🔴 PAPER: ")) + (data.source_name || "Active");
  const modeSel = document.getElementById("mode-selector");
  if (modeSel && data.source_type && modeSel.value !== data.source_type) {
    const optExists = Array.from(modeSel.options).some(o => o.value === data.source_type);
    if (optExists) modeSel.value = data.source_type;
  }
  const pCfg = data.production_config || "SCALPER_ONLY";
  const pInfo = data.production_config_info || {};
  const pChip = document.getElementById("ticker-prod-config");
  if (pChip) {
    const acts = Array.isArray(pInfo.actionable_strategies) ? pInfo.actionable_strategies.join("+") : "S1_M5_DISP_ACTIVE";
    const isDefaultProd = pCfg === "SCALPER_ONLY";
    pChip.textContent = isDefaultProd ? `CONFIG: ${pCfg} (${acts})` : `RESEARCH CONFIG: ${pCfg} (${acts})`;
    pChip.title = pInfo.description || `Active Production Policy: ${pCfg}`;
    pChip.style.background = isDefaultProd ? "rgba(16,185,129,0.16)" : "rgba(245,158,11,0.18)";
    pChip.style.color = isDefaultProd ? "#6ee7b7" : "#fcd34d";
    pChip.style.borderColor = isDefaultProd ? "rgba(16,185,129,0.4)" : "rgba(245,158,11,0.45)";
  }
  const sCfg = document.getElementById("settings-prod-config");
  if (sCfg) sCfg.textContent = `${pCfg} (${pInfo.tier || "PRODUCTION"})`;
  const sCfgDesc = document.getElementById("settings-prod-config-desc");
  if (sCfgDesc && pInfo.description) sCfgDesc.textContent = pInfo.description;

  const bCfg = document.getElementById("badge-prod-config");
  if (bCfg) {
    const isDefaultProd = pCfg === "SCALPER_ONLY";
    bCfg.textContent = `CONFIG: ${pCfg}`;
    bCfg.className = `policy-pill ${isDefaultProd ? "ok" : "warn"}`;
  }
  const bStrat = document.getElementById("badge-prod-strategy");
  if (bStrat) {
    const acts = Array.isArray(pInfo.actionable_strategies) ? pInfo.actionable_strategies.join(", ") : "S1_M5_DISP_ACTIVE";
    bStrat.textContent = `STRATEGY: ${acts}`;
    bStrat.className = `policy-pill ${pCfg === "SCALPER_ONLY" ? "ok" : "warn"}`;
  }
  const bVer = document.getElementById("badge-strategy-version");
  if (bVer) {
    const ver = data.strategy_version || pInfo.strategy_version || "v4.1";
    const frz = data.strategy_version_frozen !== false;
    bVer.textContent = `VERSION: ${ver}${frz ? " (FROZEN)" : ""}`;
  }
  const bEnv = document.getElementById("badge-env-mode");
  if (bEnv) {
    const envLbl = data.environment_label || "OANDA PRACTICE";
    const verifiedOanda = (data.data_quality && data.data_quality.feed_classification === "VERIFIED_OANDA_PRACTICE");
    bEnv.textContent = `ENVIRONMENT: ${envLbl}`;
    bEnv.className = `policy-pill ${verifiedOanda ? "ok" : "warn"}`;
  }
  const bLock = document.getElementById("badge-real-money-lock");
  if (bLock) {
    const disabled = data.real_money_execution_disabled !== false;
    bLock.textContent = `REAL MONEY EXECUTION: ${disabled ? "DISABLED" : "CHECK"}`;
    bLock.className = `policy-pill ${disabled ? "lock" : "warn"}`;
  }
  const tick = data.live_tick;
  if (tick) {
    const bidEl = document.getElementById("ui-bid");
    if (bidEl) bidEl.textContent = tick.bid ? tick.bid.toFixed(2) : "--.--";
    document.getElementById("ticker-price").textContent = tick.ask ? tick.ask.toFixed(2) : "--.--";
    const midVal = (tick.mid != null) ? Number(tick.mid) : ((tick.bid && tick.ask) ? (Number(tick.bid) + Number(tick.ask)) / 2 : null);
    const midEl = document.getElementById("ticker-mid");
    if (midEl) midEl.textContent = `Mid: ${midVal != null ? midVal.toFixed(2) : "--"}`;
    const spread = (tick.ask && tick.bid) ? (tick.ask - tick.bid).toFixed(2) : "--";
    document.getElementById("ticker-spread").textContent = `Spread: $${spread}`;
    if (!pt || pt.data_quality_ok !== false) {
      document.getElementById("market-status-dot").classList.add("active");
    } else {
      document.getElementById("market-status-dot").classList.remove("active");
    }
  }
  renderProviderTelemetry(data);

  // Session
  const buyA1 = data.last_audit_buy?.agent_1?.session;
  if (buyA1) {
    document.getElementById("ticker-session").textContent = `SESSION: ${buyA1.name || "OFF-SESSION"}`;
  }

  // Auto-Trader Button State
  const autoBtn = document.getElementById("btn-auto-trade");
  const autoTxt = document.getElementById("auto-status-text");
  if (autoBtn && autoTxt) {
    if (data.auto_execution) {
      autoBtn.className = "btn btn-auto-trade on";
      autoTxt.textContent = "ON (AUTO)";
    } else {
      autoBtn.className = "btn btn-auto-trade off";
      autoTxt.textContent = "OFF";
    }
  }

  // Live MT5 Positions
  renderPositions(data.open_positions);

  // 2. Countdown Progress
  const remaining = data.seconds_to_next_scan || 0;
  const total = data.scan_interval || 60;
  document.getElementById("countdown-timer").textContent = remaining;
  const pct = Math.max(0, Math.min(100, (remaining / total) * 100));
  document.getElementById("countdown-progress").style.width = `${pct}%`;

  // 3. Human Verdict Banner & Funnel
  renderVerdictAndFunnel(data);

  // 4. Active Signal Hero Card
  renderActiveSignal(data.active_signal);

  // 5. 4-Agent Diagnostics
  renderAgents(data);

  // 6. Audit Tabs (BUY vs SELL)
  renderAuditTab(data);

  // 7. Signals Journal Table
  renderJournal(data.signals_history);

  // 8. Terminal Logs
  renderTerminal(data.logs);

  // 9. Order-flow proxies (approx)
  renderOrderFlow(data);

  // 10. Isometric Agent Floor sync
  if (typeof renderAgentFloor === "function") renderAgentFloor(data, undefined);
}

// Calculate Plain Language Verdict & Funnel State
function renderVerdictAndFunnel(data) {
  const audit = currentAuditTab === "BUY" ? data.last_audit_buy : data.last_audit_sell;
  const side = currentAuditTab;
  const banner = document.getElementById("verdict-box");
  const badge = document.getElementById("verdict-badge");
  const headline = document.getElementById("verdict-headline");
  const exp = document.getElementById("verdict-explanation");
  const trigger = document.getElementById("verdict-trigger");

  if (!audit) return;

  const a1 = audit.agent_1 || {};
  const a2 = audit.agent_2 || {};
  const a3 = audit.agent_3 || {};
  const a4 = audit.agent_4 || {};

  // Funnel Step Elements
  const s1 = document.getElementById("step-1");
  const s2 = document.getElementById("step-2");
  const s3 = document.getElementById("step-3");
  const s4 = document.getElementById("step-4");
  const s5 = document.getElementById("step-5");

  // Reset steps
  [s1, s2, s3, s4, s5].forEach(el => el.className = "funnel-step pending");

  let completedSteps = 0;

  // Step 1: Session & News
  const s1Ok = a1.passed;
  if (s1Ok) {
    s1.className = "funnel-step ok";
    s1.querySelector(".step-icon").textContent = "✔";
    document.getElementById("step-1-desc").textContent = `${a1.session?.name} Active`;
    completedSteps++;
  } else {
    s1.className = "funnel-step active";
    s1.querySelector(".step-icon").textContent = "❌";
    document.getElementById("step-1-desc").textContent = a1.session?.blocked ? a1.session.name : "News Blackout";
  }

  // Step 2: 4H Trend
  const s2Ok = a3.trend_ok;
  if (s2Ok) {
    s2.className = "funnel-step ok";
    s2.querySelector(".step-icon").textContent = "✔";
    document.getElementById("step-2-desc").textContent = `4H ${a3.trend_4h} Aligned`;
    completedSteps++;
  } else {
    s2.className = s1Ok ? "funnel-step active" : "funnel-step pending";
    s2.querySelector(".step-icon").textContent = s1Ok ? "⏳" : "🔒";
    document.getElementById("step-2-desc").textContent = `4H ${a3.trend_4h || "Neutral"}`;
  }

  // Step 3: Dealing Range
  const s3Ok = a3.zone_ok;
  if (s3Ok) {
    s3.className = "funnel-step ok";
    s3.querySelector(".step-icon").textContent = "✔";
    document.getElementById("step-3-desc").textContent = `${a3.range_pos_1h_pct}% In Zone`;
    completedSteps++;
  } else {
    s3.className = (s1Ok && s2Ok) ? "funnel-step active" : "funnel-step pending";
    s3.querySelector(".step-icon").textContent = (s1Ok && s2Ok) ? "⏳" : "🔒";
    document.getElementById("step-3-desc").textContent = `${a3.range_pos_1h_pct || 0}% Outside Zone`;
  }

  // Step 4: Liquidity Sweep
  const s4Ok = a3.sweep_reclaimed;
  if (s4Ok) {
    s4.className = "funnel-step ok";
    s4.querySelector(".step-icon").textContent = "✔";
    document.getElementById("step-4-desc").textContent = "Sweep Reclaimed!";
    completedSteps++;
  } else {
    s4.className = (s1Ok && s2Ok && s3Ok) ? "funnel-step active" : "funnel-step pending";
    s4.querySelector(".step-icon").textContent = (s1Ok && s2Ok && s3Ok) ? "⏳" : "🔒";
    document.getElementById("step-4-desc").textContent = "Waiting for Sweep";
  }

  // Step 5: CHoCH / MSS & Risk
  const s5Ok = a3.mss_confirmed && a4.risk_pass;
  if (s5Ok) {
    s5.className = "funnel-step ok";
    s5.querySelector(".step-icon").textContent = "✔";
    document.getElementById("step-5-desc").textContent = "CHoCH & Signal Ready!";
    completedSteps++;
  } else {
    s5.className = (s1Ok && s2Ok && s3Ok && s4Ok) ? "funnel-step active" : "funnel-step pending";
    s5.querySelector(".step-icon").textContent = (s1Ok && s2Ok && s3Ok && s4Ok) ? "⏳" : "🔒";
    document.getElementById("step-5-desc").textContent = a3.mss_confirmed ? "Calculating Risk" : "Waiting for CHoCH / MSS";
  }

  document.getElementById("funnel-pct-text").textContent = `Step ${completedSteps} of 5 Completed (${completedSteps * 20}%)`;

  // Build Human Verdict
  if (audit.approved) {
    banner.className = "verdict-banner approved";
    badge.textContent = `🔥 HIGH PROBABILITY ${side} TRADE APPROVED!`;
    badge.style.background = "var(--buy-green-bg)";
    badge.style.color = "var(--buy-green)";
    headline.textContent = `Gold (${side}) Setup 100% Tayar Hai [${audit.grade}]`;
    exp.textContent = `Tamam 4 agents ne setup confirm kar diya hai. Entry rate: ${a4.entry}, SL: ${a4.sl}, TP1: ${a4.tp1}. Niche diye gaye card se order specs note karein.`;
    trigger.innerHTML = `✅ <b>Status:</b> Market order lagane ke liye tayar hai.`;
  } else {
    banner.className = "verdict-banner";
    badge.textContent = `⏳ MARKET WATCHING (INTEZAR)`;
    badge.style.background = "rgba(245, 158, 11, 0.15)";
    badge.style.color = "var(--gold-primary)";

    if (!s1Ok) {
      headline.textContent = `Is Waqt Trade Kyun Nahi? -> Market Session / News Blocked`;
      exp.textContent = `Gold market is waqt Killzone (London 07:00-10:30 UTC / NY 12:30-16:00 UTC) ke bahar hai ya rollover/news blackout chal raha hai. Killzone mein volume aur volatility zyada hoti hai.`;
      trigger.innerHTML = `🎯 <b>Agla Trigger:</b> London ya New York killzone khulne ka intezar karein.`;
    } else if (!s2Ok) {
      headline.textContent = `Is Waqt Trade Kyun Nahi? -> 4H Trend (${a3.trend_4h}) Mukhalif Hai`;
      exp.textContent = `Gold ka 4H timeframe trend ${a3.trend_4h} hai, jabke aap ${side} setup dekh rahe hain. Hamara desk trend ke khilaf trade nahi leta taake fakeouts se bacha ja sake.`;
      trigger.innerHTML = `🎯 <b>Agla Trigger:</b> Trend align hone ka ya ${side === "BUY" ? "SELL" : "BUY"} setup ka intezar karein.`;
    } else if (!s3Ok) {
      headline.textContent = `Is Waqt Trade Kyun Nahi? -> Price Sasti/Mehengi Nahi Hai`;
      exp.textContent = `Gold is waqt Dealing Range ke ${a3.range_pos_1h_pct}% par hai. BUY ke liye price ka Discount (<45%) mein hona zaroori hai, taake hum sasta khareed sakein.`;
      trigger.innerHTML = `🎯 <b>Agla Trigger:</b> Price ke pullback ka intezar karein taake discount zone mil sake.`;
    } else if (!s4Ok) {
      headline.textContent = `Is Waqt Trade Kyun Nahi? -> Liquidity Sweep (Whale Trap) Ka Intezar Hai`;
      exp.textContent = `Session, Trend aur Zone teeno theek hain! Lekin market makers ne abhi pichla low/high break karke stop-losses sweep nahi kiye. Jab price wick bana kar wapis aayegi tab trigger hoga.`;
      trigger.innerHTML = `🎯 <b>Agla Trigger:</b> 15-minute candle par liquidity sweep wick ka intezar hai.`;
    } else if (!a3.mss_confirmed) {
      headline.textContent = `Is Waqt Trade Kyun Nahi? -> Structure Break (MSS) Ka Intezar Hai`;
      exp.textContent = `Liquidity sweep ho chuki hai! Ab hum dekh rahe hain ke agli candle structure tod kar confirm kare taake fakeout na ho.`;
      trigger.innerHTML = `🎯 <b>Agla Trigger:</b> 15M candle ka level ke upar/niche close hona zaroori hai.`;
    } else {
      headline.textContent = `Is Waqt Trade Kyun Nahi? -> Quant Risk Check`;
      exp.textContent = a4.status_reason || `Risk parameters verify ho rahe hain.`;
      trigger.innerHTML = `🎯 <b>Agla Trigger:</b> Risk alignment check in progress.`;
    }
  }
}

function renderActiveSignal(sig) {
  const approvedCard = document.getElementById("signal-approved");

  if (!sig || !sig.approved) {
    approvedCard.style.display = "none";
    return;
  }

  // 1. Agar desk Live Mode mein hai, to Demo preview signal ko screen par bilkul mat dikhao
  const isDemo = Boolean(
    sig.is_demo ||
    sig.agent_1?.session?.name === "DEMO" ||
    (sig.key && sig.key.includes("DEMO")) ||
    (latestState && latestState.source_type === "demo")
  );
  const isLiveDesk = latestState && latestState.source_type !== "demo";

  if (isLiveDesk && isDemo) {
    approvedCard.style.display = "none";
    return;
  }

  // 2. Agar user ne is preview ko manually dismiss kiya ho
  if (sig.key && sessionStorage.getItem("dismissed_signal_key") === sig.key) {
    approvedCard.style.display = "none";
    return;
  }

  if (sig.key && sig.key !== lastSignalKey) {
    lastSignalKey = sig.key;
    playSignalChime(sig.side);
  }

  approvedCard.style.display = "block";

  const demoBanner = document.getElementById("sig-demo-banner");
  if (demoBanner) {
    demoBanner.style.display = isDemo ? "flex" : "none";
  }

  if (sig.side === "SELL") {
    approvedCard.classList.add("sell");
  } else {
    approvedCard.classList.remove("sell");
  }

  document.getElementById("sig-badge").textContent = isDemo ? `TEST ${sig.side} SIGNAL` : `APPROVED ${sig.side} SIGNAL`;
  document.getElementById("sig-grade").textContent = sig.grade || "GRADE A";
  const planLabel = sig.agent_4?.plan_type === "SNIPER_5M" ? "🎯 5M SNIPER PLAN" : "📊 1H SWING PLAN";
  document.getElementById("sig-time").textContent = isDemo ? "DEMO SIMULATION" : `${sig.agent_1?.session?.name || "Active Session"} • ${planLabel}`;

  const a4 = sig.agent_4 || {};
  document.getElementById("sig-entry").textContent = a4.entry?.toFixed(2) || "0.00";
  document.getElementById("sig-sl").textContent = a4.sl?.toFixed(2) || "0.00";
  document.getElementById("sig-tp1").textContent = a4.tp1?.toFixed(2) || "0.00";
  document.getElementById("sig-tp2").textContent = a4.tp2?.toFixed(2) || "0.00";

  document.getElementById("sig-lot").textContent = a4.lot ?? "0.01";
  document.getElementById("sig-risk").textContent = `$${a4.risk_usd?.toFixed(2) || "0.00"}`;
  document.getElementById("sig-margin").textContent = `$${a4.margin_usd?.toFixed(2) || "0.00"}`;
  document.getElementById("sig-rr").textContent = a4.net_rr_tp1?.toFixed(2) || "2.50";

  const a3 = sig.agent_3 || {};
  const fvgText = a4.fvg_limit_entry && a4.fvg_limit_entry !== a4.entry 
    ? ` <span style="color: var(--gold-primary); font-size: 0.85rem;">(FVG Retest: ${a4.fvg_limit_entry})</span>` 
    : "";
  document.getElementById("sig-entry").innerHTML = `${a4.entry?.toFixed(2) || "0.00"}${fvgText}`;
  document.getElementById("sig-sl").textContent = a4.sl?.toFixed(2) || "0.00";
  document.getElementById("sig-tp1").textContent = a4.tp1?.toFixed(2) || "0.00";
  document.getElementById("sig-tp2").textContent = a4.tp2?.toFixed(2) || "0.00";

  document.getElementById("sig-lot").textContent = a4.lot ?? "0.01";
  const execLotEl = document.getElementById("exec-lot-preview");
  if (execLotEl) execLotEl.textContent = a4.lot ?? "0.01";
  document.getElementById("sig-risk").textContent = `$${a4.risk_usd?.toFixed(2) || "0.00"}`;
  document.getElementById("sig-margin").textContent = `$${a4.margin_usd?.toFixed(2) || "0.00"}`;
  document.getElementById("sig-rr").textContent = a4.net_rr_tp1?.toFixed(2) || "2.50";

  let divBadge = a3.rsi_divergence ? `<span style="background: rgba(16, 185, 129, 0.15); color: var(--buy-green); padding: 2px 8px; border-radius: 4px; font-weight: 600;">⚡ RSI Divergence Confirmed (${a3.rsi_val})</span>` : "";
  let majBadge = a3.major_liquidity ? `<span style="background: rgba(245, 158, 11, 0.15); color: var(--gold-primary); padding: 2px 8px; border-radius: 4px; font-weight: 600;">🎯 ${a3.major_liquidity}</span>` : "";
  let smtBadge = a3.smt_found ? `<span style="background: rgba(14, 165, 233, 0.2); color: #38bdf8; padding: 2px 8px; border-radius: 4px; font-weight: 600;">💎 ${a3.smt_desc || 'SMT Divergence'}</span>` : "";
  let idmBadge = a3.idm_swept ? `<span style="background: rgba(168, 85, 247, 0.2); color: #c084fc; padding: 2px 8px; border-radius: 4px; font-weight: 600;">🪤 Inducement (IDM) Swept</span>` : "";
  let sniperBadge = a4.sniper_entry ? `<span style="background: rgba(234, 179, 8, 0.2); color: #facc15; padding: 2px 8px; border-radius: 4px; font-weight: 600;">🎯 5M Sniper Entry: ${a4.sniper_entry} (SL: ${a4.sniper_sl} | 1:${a4.sniper_rr || '5.0'} R:R)</span>` : "";
  let obBadge = a4.ob_entry ? `<span style="background: rgba(99, 102, 241, 0.18); color: #a5b4fc; padding: 2px 8px; border-radius: 4px; font-weight: 600;">🧱 ${a3.ob_desc || 'Order Block'}</span>` : "";
  let confBadge = a4.ob_confluence ? `<span style="background: rgba(236, 72, 153, 0.18); color: #f472b6; padding: 2px 8px; border-radius: 4px; font-weight: 600;">🔥 OB + FVG Confluence</span>` : "";
  let beNotice = a4.be_rule ? `<div style="margin-top: 6px; color: var(--gold-primary); font-weight: 600;">🛡️ <b>Breakeven Alert:</b> ${a4.be_rule}</div>` : "";

  const reasonsHtml = `
    <div style="display: flex; gap: 8px; margin-bottom: 6px; flex-wrap: wrap;">${divBadge}${majBadge}${smtBadge}${idmBadge}${obBadge}${sniperBadge}${confBadge}</div>
    <div>• <b>Liquidity Sweep:</b> ${a3.sweep_reason || "Low sweep & reclaim verified"}</div>
    <div>• <b>Structure Shift:</b> ${a3.mss_reason || "15M MSS confirmed"}</div>
    <div>• <b>Context:</b> 4H Trend: ${a3.trend_4h} | Range Position: ${a3.range_pos_1h_pct}% | RVOL: ${a3.rvol_15m}x</div>
    ${beNotice}
  `;
  document.getElementById("sig-reasons").innerHTML = reasonsHtml;
}

function renderAgents(data) {
  const audit = currentAuditTab === "BUY" ? data.last_audit_buy : data.last_audit_sell;
  if (!audit) return;

  const a1 = audit.agent_1 || {};
  const a2 = audit.agent_2 || {};
  const a3 = audit.agent_3 || {};
  const a4 = audit.agent_4 || {};

  // Agent 1
  const ag1Pill = document.getElementById("agent-1-status");
  const ag1Passed = a1.passed;
  ag1Pill.textContent = ag1Passed ? "PASSED" : "BLOCKED";
  ag1Pill.className = `agent-pill ${ag1Passed ? "pass" : "block"}`;
  document.getElementById("ag1-session").textContent = a1.session?.name || "Unknown";
  document.getElementById("ag1-news").textContent = a1.macro_news?.blocked ? "BLOCKED" : "CLEAR";
  document.getElementById("ag1-reason").textContent = a1.session?.reason || "";

  // Agent 2
  const ag2Pill = document.getElementById("agent-2-status");
  const ag2Passed = a2.usd_gate_pass;
  ag2Pill.textContent = ag2Passed ? "PASSED" : "BLOCKED";
  ag2Pill.className = `agent-pill ${ag2Passed ? "pass" : "block"}`;
  document.getElementById("ag2-status").textContent = a2.enabled ? (ag2Passed ? "Aligned" : "Hostile") : "Bypassed";
  document.getElementById("ag2-reason").textContent = a2.status_reason || "";

  // Agent 3
  const ag3Pill = document.getElementById("agent-3-status");
  const ag3Passed = a3.tradable;
  ag3Pill.textContent = ag3Passed ? "APPROVED" : (a3.sweep_reclaimed ? "WAITING MSS" : "WAITING SWEEP");
  ag3Pill.className = `agent-pill ${ag3Passed ? "pass" : "wait"}`;
  document.getElementById("ag3-trend").textContent = a3.trend_4h || "NEUTRAL";
  document.getElementById("ag3-range").textContent = `${a3.range_pos_1h_pct || 0}%`;
  document.getElementById("ag3-mss").textContent = a3.mss_confirmed ? "Confirmed" : "Pending";
  document.getElementById("ag3-reason").textContent = a3.mss_reason || a3.sweep_reason || "Scanning structure...";

  // Agent 4
  const ag4Pill = document.getElementById("agent-4-status");
  const ag4Passed = a4.risk_pass;
  ag4Pill.textContent = ag4Passed ? "PASSED" : "CHECKING";
  ag4Pill.className = `agent-pill ${ag4Passed ? "pass" : "block"}`;
  document.getElementById("ag4-atr").textContent = a4.atr_1h ? `$${a4.atr_1h}` : "--";
  document.getElementById("ag4-allowed").textContent = a4.allowed_risk_usd ? `$${a4.allowed_risk_usd}` : "2%";
  document.getElementById("ag4-lot").textContent = a4.lot ? `${a4.lot} lot` : "--";
  document.getElementById("ag4-reason").textContent = a4.status_reason || "Risk rules aligned";
}

function switchAuditTab(tab) {
  currentAuditTab = tab;
  document.getElementById("tab-buy").classList.toggle("active", tab === "BUY");
  document.getElementById("tab-sell").classList.toggle("active", tab === "SELL");
  if (latestState) {
    renderAuditTab(latestState);
    renderAgents(latestState);
    renderVerdictAndFunnel(latestState);
  }
}

function renderAuditTab(data) {
  const audit = currentAuditTab === "BUY" ? data.last_audit_buy : data.last_audit_sell;
  if (!audit) return;

  const decisionEl = document.getElementById("audit-decision-text");
  decisionEl.textContent = audit.decision || "Awaiting scan...";
  if (audit.approved) {
    decisionEl.style.borderLeftColor = "var(--buy-green)";
    decisionEl.style.color = "var(--buy-green)";
  } else {
    decisionEl.style.borderLeftColor = "var(--gold-primary)";
    decisionEl.style.color = "var(--text-primary)";
  }

  const a1 = audit.agent_1 || {};
  const a2 = audit.agent_2 || {};
  const a3 = audit.agent_3 || {};
  const a4 = audit.agent_4 || {};

  const items = [
    { label: "1. Market Hours & Rollover Check", ok: !a1.session?.blocked, info: a1.session?.name },
    { label: "2. Macro High-Impact News Blackout Window", ok: !a1.macro_news?.blocked, info: a1.macro_news?.reason },
    { label: "3. Dollar Index (DXY) Inverse Correlation Gate", ok: a2.usd_gate_pass, info: a2.status_reason },
    { label: "4. SMT Divergence (Gold vs Silver Matrix)", ok: Boolean(a3.smt_found), info: a3.smt_desc || "Synced" },
    { label: "5. 4H Macro Trend Direction Bias", ok: a3.trend_ok, info: `4H: ${a3.trend_4h}` },
    { label: `6. 1H Dealing Range (${currentAuditTab === "BUY" ? "Discount <45%" : "Premium >55%"})`, ok: a3.zone_ok, info: `${a3.range_pos_1h_pct}%` },
    { label: "7. 15M Liquidity Sweep & Reclaim", ok: a3.sweep_reclaimed, info: a3.sweep_reason },
    { label: "8. Inducement (IDM) Liquidity Trap", ok: Boolean(a3.idm_swept), info: a3.idm_desc || "No IDM" },
    { label: "9. 15M Change of Character (CHoCH / MSS)", ok: a3.mss_confirmed, info: a3.mss_reason },
    { label: "10. Institutional Order Block (OB) & 50% MT", ok: Boolean(a3.ob_found), info: a3.ob_desc || "Scanning" },
    { label: "11. 5M Sniper Re-Entry Engine", ok: Boolean(a4.sniper_entry), info: a4.sniper_desc || "Monitoring 5M" },
    { label: "12. Optimal Trade Entry (OTE Fib 62-79%)", ok: Boolean(a3.ote_705), info: a3.ote_705 ? `Sweet Spot: ${a3.ote_705}` : "Calculated" },
    { label: "13. Equal Highs / Lows (EQH/EQL Pools)", ok: Boolean(a3.eqh || a3.eql), info: a3.eqh ? `EQH: ${a3.eqh}` : (a3.eql ? `EQL: ${a3.eql}` : "Clean") },
    { label: "14. Trend Continuation (BOS)", ok: a3.bos_confirmed, info: a3.bos_desc || "Awaiting BOS" },
    { label: "15. Volume Confirmation (RVOL >= 1.0x)", ok: a3.rvol_pass, info: `${a3.rvol_15m || 0}x` },
    { label: "16. Quant Sizing & Auto-Breakeven Engine", ok: a4.risk_pass, info: a4.status_reason }
  ];

  const html = items.map(it => `
    <div class="check-item ${it.ok ? "ok" : "fail"}">
      <span>${it.label}</span>
      <span class="badge">${it.ok ? "PASSED" : "WAIT / BLOCK"}</span>
    </div>
  `).join("");

  document.getElementById("audit-checklist").innerHTML = html;
}

function renderJournal(rows) {
  const tbody = document.getElementById("journal-table-body");
  document.getElementById("journal-count").textContent = `${rows ? rows.length : 0} Recorded`;

  if (!rows || rows.length === 0) {
    tbody.innerHTML = `<tr><td colspan="6" class="text-center text-muted">No signals triggered yet today.</td></tr>`;
    return;
  }

  const html = rows.map(r => `
    <tr>
      <td>${r.ts_utc ? r.ts_utc.slice(11) : "--:--"}</td>
      <td class="${r.side === 'BUY' ? 'tag-buy' : 'tag-sell'}">${r.side}</td>
      <td>${r.grade}</td>
      <td>${parseFloat(r.entry || 0).toFixed(2)}</td>
      <td>${parseFloat(r.sl || 0).toFixed(2)} / ${parseFloat(r.tp1 || 0).toFixed(2)}</td>
      <td>${r.lot}</td>
    </tr>
  `).join("");

  tbody.innerHTML = html;
}

function renderPositions(positions) {
  const tbody = document.getElementById("positions-table-body");
  const countEl = document.getElementById("positions-count");
  const pnlEl = document.getElementById("total-floating-pnl");
  if (!tbody || !countEl || !pnlEl) return;

  const count = positions ? positions.length : 0;
  countEl.textContent = `${count} Open`;

  if (!positions || positions.length === 0) {
    tbody.innerHTML = `<tr><td colspan="7" class="text-center text-muted">No open trades in MT5 right now.</td></tr>`;
    pnlEl.textContent = "$0.00";
    pnlEl.className = "floating-pnl-pill";
    return;
  }

  let totalPnl = 0.0;
  const html = positions.map(p => {
    const profit = parseFloat(p.profit || 0);
    totalPnl += profit;
    const isProfit = profit >= 0;
    const pnlStyle = isProfit ? "color: var(--buy-green); font-weight: 700;" : "color: var(--sell-red); font-weight: 700;";
    return `
      <tr>
        <td style="font-family: var(--font-mono); font-size: 0.78rem;">#${p.ticket}</td>
        <td class="${p.type === 'BUY' ? 'tag-buy' : 'tag-sell'}">${p.type}</td>
        <td style="font-family: var(--font-mono); font-weight: 600;">${p.volume}</td>
        <td style="font-family: var(--font-mono); font-size: 0.78rem;">${parseFloat(p.price_open).toFixed(2)} / ${parseFloat(p.price_current).toFixed(2)}</td>
        <td style="font-family: var(--font-mono); font-size: 0.78rem;">${parseFloat(p.sl).toFixed(2)} / ${parseFloat(p.tp).toFixed(2)}</td>
        <td style="${pnlStyle}">${profit >= 0 ? '+' : ''}$${profit.toFixed(2)}</td>
        <td>
          <button class="btn-close-pos" onclick="closePosition(${p.ticket})">Close ✕</button>
        </td>
      </tr>
    `;
  }).join("");

  tbody.innerHTML = html;
  pnlEl.textContent = `${totalPnl >= 0 ? '+' : ''}$${totalPnl.toFixed(2)}`;
  pnlEl.className = `floating-pnl-pill ${totalPnl >= 0 ? "profit" : "loss"}`;
}

function renderTerminal(logs) {
  if (!logs) return;
  const feed = document.getElementById("terminal-feed");
  const isScrolledToBottom = feed.scrollHeight - feed.clientHeight <= feed.scrollTop + 30;

  const html = logs.map(line => {
    let cls = "";
    if (line.includes("APPROVED")) cls = "success";
    else if (line.includes("error") || line.includes("fail") || line.includes("BLOCKED")) cls = "warn";
    return `<div class="log-line ${cls}">${escapeHtml(line)}</div>`;
  }).join("");

  feed.innerHTML = html;
  if (isScrolledToBottom) {
    feed.scrollTop = feed.scrollHeight;
  }
}

async function triggerManualScan() {
  const btn = document.getElementById("btn-scan-now");
  const icon = document.getElementById("scan-icon");
  const text = document.getElementById("scan-btn-text");

  btn.disabled = true;
  icon.classList.add("active");
  text.textContent = "Scanning...";

  try {
    await fetch("/api/scan_now");
    await fetchDeskStatus();
  } catch (e) {
    console.error("Manual scan error:", e);
  } finally {
    setTimeout(() => {
      btn.disabled = false;
      icon.classList.remove("active");
      text.textContent = "Scan Now";
    }, 1200);
  }
}

async function changeDataSource(mode) {
  try {
    await fetch("/api/set_mode", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode: mode, scenario: "random" })
    });
    await fetchDeskStatus();
  } catch (e) {
    console.error("Mode switch error:", e);
  }
}

async function clearActiveSignal() {
  if (latestState && latestState.active_signal && latestState.active_signal.key) {
    sessionStorage.setItem("dismissed_signal_key", latestState.active_signal.key);
  }
  const card = document.getElementById("signal-approved");
  if (card) card.style.display = "none";
  if (latestState) latestState.active_signal = null;
  try {
    await fetch("/api/clear_signal", { method: "POST" });
  } catch (e) {
    console.error("Clear signal error:", e);
  }
}

async function simulateDemoSetup() {
  sessionStorage.removeItem("dismissed_signal_key");
  try {
    await fetch("/api/set_mode", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode: "demo", scenario: "bull_setup" })
    });
    const sel = document.getElementById("mode-selector");
    if (sel) sel.value = "demo";
    await triggerManualScan();
  } catch (e) {
    console.error("Demo setup error:", e);
  }
}

async function toggleAutoExecution() {
  const isCurrentlyOn = document.getElementById("btn-auto-trade")?.classList.contains("on");
  if (!isCurrentlyOn) {
    const confirmOn = confirm(
      "⚡ AUTO-TRADER MODE ON KARNA CHAHTE HAIN?\n\n" +
      "Jab bhi hamara desk koi Grade-A setup approve karega, yeh broker terminal par khud ba khud exact calculated Lot, Stop Loss aur Take Profit ke sath order execute karega!\n\n" +
      "Kya aap Auto-Trader ON karna chahte hain?"
    );
    if (!confirmOn) return;
  }

  try {
    const res = await fetch("/api/toggle_auto_exec", { method: "POST" });
    const data = await res.json();
    if (data.status === "ok") {
      if (latestState) latestState.auto_execution = data.auto_execution;
      const btn = document.getElementById("btn-auto-trade");
      const txt = document.getElementById("auto-status-text");
      if (data.auto_execution) {
        btn.className = "btn btn-auto-trade on";
        txt.textContent = "ON (AUTO)";
        alert("🚀 Auto-Trader ENABLED! Desk ab signals par automatically trade lagayega.");
      } else {
        btn.className = "btn btn-auto-trade off";
        txt.textContent = "OFF";
        alert("🛡️ Auto-Trader DISABLED. Trades ab manual button click se lagengi.");
      }
    }
  } catch (e) {
    console.error("Toggle auto exec error:", e);
  }
}

async function executeCurrentSignal() {
  const sig = latestState ? latestState.active_signal : null;
  if (!sig || !sig.approved) {
    alert("Is waqt koi active approved trade signal nahi hai!");
    return;
  }

  const btn = document.getElementById("btn-exec-order");
  const txt = document.getElementById("btn-exec-text");
  const a4 = sig.agent_4 || {};

  const paperWarn = latestState && !latestState.is_live_mt5
    ? `⚠️ PAPER MODE: yeh order MT5 mein NAHI jayega (sirf simulation)!\n\n` : "";
  const splitLot = (a4.lot || 0.01) >= 0.02;
  const confirmMsg = paperWarn + `⚡ ORDER CONFIRMATION:\n\n` +
    `• Side: ${sig.side}\n` +
    `• Lot Size: ${a4.lot || 0.01}\n` +
    `• Rate: Market Rate (~${a4.entry || "Live"})\n` +
    `• Stop Loss: ${a4.sl || 0}\n` +
    `• Target 1: ${a4.tp1 || 0}\n` +
    `• Target 2: ${a4.tp2 || 0}\n` +
    (splitLot ? `• Broker TP = TP2; TP1 par desk 50% khud band karega\n\n` : `• Broker TP = TP1 (0.01 lot split nahi hota)\n\n`) +
    `Kya aap yeh order execute karna chahte hain?`;

  // v6: clean order-ticket modal (fallback: purana confirm dialog)
  const okTicket = (typeof window.ticketConfirm === "function")
    ? await window.ticketConfirm(sig, a4, !!paperWarn, splitLot)
    : confirm(confirmMsg);
  if (!okTicket) return;

  btn.disabled = true;
  txt.textContent = "Executing on MT5...";

  try {
    const payload = {
      side: sig.side,
      lot: a4.lot || 0.01,
      sl: a4.sl || 0.0,
      tp: a4.tp1 || 0.0,
      tp1: a4.tp1 || 0.0,
      tp2: a4.tp2 || 0.0,
      comment: `GoldDesk-${sig.grade || 'A'}`
    };
    const res = await fetch("/api/execute_trade", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    const result = await res.json();

    if (result.success) {
      playSignalChime(sig.side);
      alert(`✅ ORDER EXECUTED ON BROKER!\n\n${result.comment || 'Order placed successfully!'}\nLot: ${result.volume} @ ${result.price}`);
      await fetchDeskStatus();
    } else {
      alert(`❌ ORDER EXECUTION FAILED:\n\n${result.error || 'Broker rejected order'}`);
    }
  } catch (e) {
    alert(`Order execution error: ${e.message}`);
  } finally {
    btn.disabled = false;
    txt.textContent = "EXECUTE ORDER ON MT5 NOW";
  }
}

async function closePosition(ticket) {
  if (!confirm(`Kya aap Position #${ticket} ko close karna chahte hain?`)) return;
  try {
    const res = await fetch("/api/close_trade", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ticket: ticket })
    });
    const data = await res.json();
    if (data.success) {
      alert(`✅ Position #${ticket} closed successfully!`);
      await fetchDeskStatus();
    } else {
      alert(`❌ Close failed: ${data.error || 'Unknown error'}`);
    }
  } catch (e) {
    alert(`Close trade error: ${e.message}`);
  }
}

async function resetDailyLimits() {
  try {
    const res = await fetch("/api/reset_limits", { method: "POST" });
    if (res.ok) {
      alert("✅ Daily limit reset ho gayi! Purana block hat gaya hai aur naye signals allow hain.");
      await fetchDeskStatus();
    }
  } catch (e) {
    console.error("Reset limits error:", e);
  }
}

function clearLocalLogs() {
  document.getElementById("terminal-feed").innerHTML = `<div class="log-line text-muted">[Console Cleared]</div>`;
}

function renderOrderFlow(data) {
  const of = data.last_audit_buy?.agent_3?.orderflow || data.last_audit_sell?.agent_3?.orderflow;
  const lv = document.getElementById("of-levels");
  if (!lv) return;
  if (!of || !of.available || !of.profile_ui) {
    lv.textContent = "Volume profile data abhi nahi mila.";
    return;
  }
  const p = of.profile_ui;
  const px = data.live_tick?.bid;
  lv.innerHTML = `POC <b>${p.poc.toFixed(2)}</b> · VAH <b>${p.vah.toFixed(2)}</b> · VAL <b>${p.val.toFixed(2)}</b><br>` +
    `HVN: ${escapeHtml(p.hvn.slice(-4).map(x => x.toFixed(1)).join(", ") || "-")} · LVN: ${escapeHtml(p.lvn.slice(-4).map(x => x.toFixed(1)).join(", ") || "-")}`;
  document.getElementById("of-note").textContent = `Delta: ${of.delta_method || "approx"} · ${of.label || "approx"}`;

  // Volume profile (horizontal bars, upar = high price)
  const c1 = document.getElementById("of-profile"), g1 = c1.getContext("2d");
  g1.clearRect(0, 0, c1.width, c1.height);
  const bins = p.bins || [], n = bins.length, mx = Math.max(...bins, 1);
  const bh = c1.height / Math.max(n, 1);
  const yOf = price => c1.height - ((price - p.low) / (p.ui_bin * n)) * c1.height;
  bins.forEach((v, i) => {
    const mid = p.low + (i + 0.5) * p.ui_bin;
    const inVA = mid >= p.val && mid <= p.vah;
    g1.fillStyle = inVA ? "rgba(245,158,11,0.55)" : "rgba(156,163,175,0.35)";
    g1.fillRect(0, c1.height - (i + 1) * bh, (v / mx) * (c1.width - 4), Math.max(1, bh - 1));
  });
  const line = (price, color) => { const y = yOf(price); g1.strokeStyle = color; g1.beginPath(); g1.moveTo(0, y); g1.lineTo(c1.width, y); g1.stroke(); };
  line(p.poc, "#fbbf24");
  if (px) line(px, "#3b82f6");

  // CVD mini chart
  const c2 = document.getElementById("of-cvd"), g2 = c2.getContext("2d");
  g2.clearRect(0, 0, c2.width, c2.height);
  const s = of.cvd_series || [];
  if (s.length > 1) {
    const lo = Math.min(...s), hi = Math.max(...s), rng = (hi - lo) || 1;
    g2.strokeStyle = s[s.length - 1] >= s[0] ? "#10b981" : "#ef4444";
    g2.lineWidth = 1.5; g2.beginPath();
    s.forEach((v, i) => {
      const x = (i / (s.length - 1)) * c2.width, y = c2.height - ((v - lo) / rng) * (c2.height - 10) - 5;
      i ? g2.lineTo(x, y) : g2.moveTo(x, y);
    });
    g2.stroke();
  }
}

function escapeHtml(str) {
  return str.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

// ===== Multi-Agent Live Comms Room =====
let lastRenderedCommsCount = 0;

async function fetchAgentComms() {
  try {
    const res = await fetch("/api/agent_comms");
    if (!res.ok) return;
    const data = await res.json();
    if (!data.messages) return;

    const badge = document.getElementById("dock-comms-count");
    if (badge) badge.textContent = `${data.messages.length} msgs`;

    const statusBadge = document.getElementById("agent-comms-status");
    if (statusBadge) statusBadge.textContent = `${data.messages.length} Events Logged`;

    renderAgentComms(data.messages);
  } catch (e) {
    console.debug("Comms fetch error:", e);
  }
}

function renderAgentComms(messages) {
  const diagContainer = document.getElementById("diagAgentDialogueFeed");
  const dockContainer = document.getElementById("dockAgentDialogueFeed");
  if (!diagContainer && !dockContainer) return;

  if (messages.length === 0) {
    const emptyHtml = `<div class="comms-line comms-sys"><span class="comms-time">[Waiting]</span><span class="comms-sender sender-system">SYSTEM</span> <span class="comms-text">Multi-agent bus ready. Awaiting scan events...</span></div>`;
    if (diagContainer) diagContainer.innerHTML = emptyHtml;
    if (dockContainer) dockContainer.innerHTML = emptyHtml;
    return;
  }

  const senderClassMap = {
    "SCOUT": "sender-scout",
    "INSPECTOR": "sender-inspector",
    "SENTINEL": "sender-sentinel",
    "GUARDIAN": "sender-guardian",
    "LIQUIDITY_MAPPER": "sender-liquidity",
    "FLOW_MASTER": "sender-flow",
    "CORRELATION_BOT": "sender-correlation",
    "SNIPER_EXEC": "sender-sniper",
    "COMMANDER": "sender-commander",
    "TRADE_PILOT": "sender-sniper",
    "SYSTEM": "sender-system"
  };

  const html = messages.map(m => {
    const timeStr = m.timestamp ? new Date(m.timestamp * 1000).toLocaleTimeString() : "--:--:--";
    const sender = escapeHtml(m.sender || "AGENT");
    const recipient = escapeHtml(m.recipient || "ALL");
    const sClass = senderClassMap[m.sender] || "sender-system";
    const textClass = m.msg_type === "TRADE_APPROVED" ? "approved" : (m.msg_type && (m.msg_type.includes("FAIL") || m.msg_type.includes("WARN")) ? "warning" : "");
    const text = escapeHtml(m.dialogue_urdu || JSON.stringify(m.payload || {}));

    return `<div class="comms-line">` +
      `<span class="comms-time">[${timeStr}]</span>` +
      `<span class="comms-sender ${sClass}">${sender}</span>` +
      `<span class="comms-arrow">&rarr; ${recipient}:</span>` +
      `<span class="comms-text ${textClass}">${text}</span>` +
      `</div>`;
  }).join("");

  const shouldScrollDiag = diagContainer && (diagContainer.scrollTop + diagContainer.clientHeight >= diagContainer.scrollHeight - 30);
  const shouldScrollDock = dockContainer && (dockContainer.scrollTop + dockContainer.clientHeight >= dockContainer.scrollHeight - 30);

  if (diagContainer) {
    diagContainer.innerHTML = html;
    if (shouldScrollDiag || lastRenderedCommsCount === 0) diagContainer.scrollTop = diagContainer.scrollHeight;
  }
  if (dockContainer) {
    dockContainer.innerHTML = html;
    if (shouldScrollDock || lastRenderedCommsCount === 0) dockContainer.scrollTop = dockContainer.scrollHeight;
  }

  lastRenderedCommsCount = messages.length;
  if (typeof renderAgentFloor === "function") renderAgentFloor(undefined, messages);
}

function renderProviderTelemetry(data) {
  const pt = data.provider_telemetry || {};
  const dq = data.data_quality || {};
  const tk = data.live_tick || {};
  const provEl = document.getElementById("tele-provider");
  const modeEl = document.getElementById("tele-mode");
  const mktEl = document.getElementById("tele-mkt-state");
  const ageEl = document.getElementById("tele-age");
  const utcEl = document.getElementById("tele-quote-utc");
  const dqEl = document.getElementById("tele-dq");
  const canEl = document.getElementById("tele-candle");
  const tfEl = document.getElementById("tele-tfs");
  const volEl = document.getElementById("tele-vol");
  if (!provEl) return;

  const provName = pt.provider ? `${String(pt.provider).toUpperCase()} (${pt.upstream_source || "OTC"})` : (dq.provider || data.source_type || "AUTO");
  provEl.textContent = `PROVIDER: ${provName}`;

  const conn = pt.connection_status || dq.connection_status || dq.classification || "--";
  const tmode = pt.transport_mode || dq.transport_mode || "";
  modeEl.textContent = tmode && tmode !== conn ? `MODE: ${tmode} (${conn})` : `MODE: ${conn}`;
  modeEl.className = `tele-pill ${pt.data_quality_ok ? "ok" : (conn === "MARKET_CLOSED" || conn === "STALE" ? "warn" : "bad")}`;

  const mkt = String(pt.market_state || tk.market_state || "unknown").toUpperCase();
  mktEl.textContent = `MARKET: ${mkt}`;
  mktEl.className = `tele-pill ${mkt === "OPEN" ? "ok" : "warn"}`;

  const age = pt.quote_age_sec != null ? pt.quote_age_sec : tk.age_sec;
  ageEl.textContent = `AGE: ${age != null ? age + "s" : "--"}`;
  ageEl.className = `tele-pill ${(age != null && age <= 60) ? "ok" : "warn"}`;

  utcEl.textContent = `QUOTE UTC: ${pt.last_quote_utc || tk.source_time_iso || "--"}`;

  const dqTxt = pt.data_quality_ok ? "VERIFIED_LIVE" : (pt.data_quality_block_reason || dq.block_reason || pt.data_quality_state || dq.quality || "--");
  dqEl.textContent = `DQ: ${String(dqTxt).slice(0, 48)}`;
  dqEl.className = `tele-pill ${pt.data_quality_ok ? "ok" : "bad"}`;

  const m5 = pt.latest_closed_candle_m5;
  canEl.textContent = m5 ? `CLOSED M5: ${m5.time_utc} @ $${Number(m5.close).toFixed(2)}` : "CLOSED M5: --";

  const tfs = Array.isArray(pt.available_timeframes) && pt.available_timeframes.length ? pt.available_timeframes.join(",") : "M1..D1";
  tfEl.textContent = `TFs: ${tfs}`;

  const vsrc = pt.tick_volume_source || dq.volume_source || "Broker TickVol Only";
  volEl.textContent = `VOL: ${vsrc.includes("BIQUOTE") ? "TickVol (NOT Exchange)" : String(vsrc).slice(0, 26)}`;
}

function clearAgentComms() {
  const emptyHtml = `<div class="comms-line comms-sys"><span class="comms-time">[Cleared]</span><span class="comms-sender sender-system">SYSTEM</span> <span class="comms-text">Console cleared by user.</span></div>`;
  const diagContainer = document.getElementById("diagAgentDialogueFeed");
  const dockContainer = document.getElementById("dockAgentDialogueFeed");
  if (diagContainer) diagContainer.innerHTML = emptyHtml;
  if (dockContainer) dockContainer.innerHTML = emptyHtml;
}

// Initialize on page load
loadTradingViewWidget();
setInterval(fetchDeskStatus, 2000);
fetchDeskStatus();
setInterval(fetchAgentComms, 2000);
fetchAgentComms();
