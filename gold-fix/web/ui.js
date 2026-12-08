// v6 UI shell: navigation, dock, clock, bid/ask, indicator popover, plan cards, order ticket.
// Sirf frontend — backend APIs wahi hain (/api/status, /api/smc_chart).
(function () {
  const $ = id => document.getElementById(id);
  const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const fx = v => (v == null || isNaN(v)) ? "--" : Number(v).toFixed(2);

  // ---- sidebar views ----
  function showView(v) {
    document.querySelectorAll(".nav-btn").forEach(b => b.classList.toggle("active", b.dataset.view === v));
    document.querySelectorAll(".view").forEach(s => s.classList.toggle("active", s.id === "view-" + v));
    const term = document.querySelector(".term");
    if (term) term.classList.toggle("floor-mode", v === "floor" || v === "heatmap");
    if (v === "chart") window.dispatchEvent(new Event("resize"));
    if (v === "floor" && typeof window.renderAgentFloor === "function") window.renderAgentFloor();
    if (v === "heatmap" && typeof window.renderHeatmapView === "function") window.renderHeatmapView(true);
  }
  document.querySelectorAll(".nav-btn").forEach(b => b.addEventListener("click", () => showView(b.dataset.view)));
  window.showView = showView;

  // ---- dock ----
  document.querySelectorAll(".dock-tab").forEach(b => b.addEventListener("click", () => {
    document.querySelectorAll(".dock-tab").forEach(x => x.classList.toggle("active", x === b));
    document.querySelectorAll(".dock-pane").forEach(p => p.classList.toggle("active", p.id === "dock-" + b.dataset.dock));
    document.querySelector(".term").classList.remove("dock-min");
  }));
  $("dock-collapse").addEventListener("click", () => {
    const t = document.querySelector(".term"); t.classList.toggle("dock-min");
    $("dock-collapse").innerHTML = t.classList.contains("dock-min") ? "&#9652;" : "&#9662;";
    setTimeout(() => window.dispatchEvent(new Event("resize")), 50);
  });

  // ---- chart source tabs: toolbar sirf SMC par ----
  const origShow = window.showChartTab;
  window.showChartTab = function (w) {
    origShow(w);
    $("tb-smc").style.display = w === "smc" ? "" : "none";
    $("smc-plan-bar").style.display = w === "smc" ? "" : "none";
    $("smc-sub").style.display = w === "smc" ? "" : "none";
    try { localStorage.setItem("gd_chart_tab", w); } catch (e) {}
  };

  // ---- indicator popover ----
  window.togglePop = function (e) { e.stopPropagation(); $("smc-toggles").classList.toggle("open"); };
  document.addEventListener("click", e => { if (!e.target.closest(".pop-wrap")) $("smc-toggles").classList.remove("open"); });
  const updCount = () => { const all = document.querySelectorAll("#smc-toggles input"); const on = [...all].filter(i => i.checked).length; $("ind-count").textContent = on + "/" + all.length; };
  document.querySelectorAll("#smc-toggles input").forEach(i => i.addEventListener("change", updCount));
  updCount();

  // ---- clock (PKT) ----
  const tick = () => { $("ui-clock").textContent = new Date().toLocaleTimeString("en-GB", { timeZone: "Asia/Karachi", hour12: false }); };
  tick(); setInterval(tick, 1000);

  // ---- status-derived header bits ----
  function hdr() {
    const s = typeof latestState !== "undefined" ? latestState : null;
    if (!s) return;
    const t = s.live_tick;
    if (t && t.bid) $("ui-bid").textContent = Number(t.bid).toFixed(2);
    const f = $("ticker-feed");
    f.classList.toggle("live", !!s.is_live_mt5); f.classList.toggle("paper", !s.is_live_mt5);
    f.textContent = (s.is_live_mt5 ? "MT5 LIVE · " : (s.source_type === "demo" ? "DEMO · " : "PAPER · ")) + String(s.source_name || "").replace(/\s*\(.*\)\s*/, "");
    f.title = s.source_name || "";
    const sp = $("ticker-spread"); if (sp.textContent.startsWith("Spread: $")) sp.textContent = "SPR " + sp.textContent.slice(9);
    const se = $("ticker-session"); se.textContent = se.textContent.replace("SESSION: ", "");
    const ms = $("mode-selector"); if (s.source_type && ms.value !== s.source_type && document.activeElement !== ms) ms.value = s.source_type;
  }
  setInterval(hdr, 1000);

  // ---- plan cards (desk ke apne /api/smc_chart plan + confluence) ----
  function pillFor(p) {
    const st = String(p.status || "");
    if (p.data_quality_block) return ["BLOCKED · DELAYED FEED", "block"];
    if (p.approved) return ["APPROVED", "ok"];
    if (/^BLOCKED|^REJECT|risk/i.test(st)) return ["BLOCKED", "block"];
    return ["WAITING", "wait"];
  }
  function card(p) {
    const side = p.side === "BUY" ? "buy" : "sell";
    const z = p.zone ? `${fx(p.zone.bottom)} – ${fx(p.zone.top)} <span class="muted">${esc(p.zone.type)}</span>` : `<span class="muted">zone abhi nahi</span>`;
    const [pl, pc] = pillFor(p);
    const rr = (p.entry && p.sl && p.tp1) ? (Math.abs(p.tp1 - p.entry) / Math.abs(p.entry - p.sl)).toFixed(2) : "--";
    const cf = p.confluence || { score: 0, total: 8, factors: [] };
    const bars = Array.from({ length: cf.total }, (_, i) => `<i class="${i < cf.score ? "on" : ""}"></i>`).join("");
    const tip = (cf.factors || []).map(f => (f.ok ? "✓ " : "✗ ") + f.name).join("\n");
    const st = String(p.status || "").replace(/;/g, " ·");
    return `<div class="panel plan">
      <div class="plan-top"><span class="side-tag ${side}">${p.side}</span><span class="plan-zone">${z}</span><span class="pill ${pc}">${pl}</span></div>
      <div class="plan-lv"><div><span>ENTRY</span><b>${fx(p.entry)}</b></div><div class="sl"><span>SL</span><b>${fx(p.sl)}</b></div>
        <div class="tp"><span>TP1</span><b>${fx(p.tp1)}</b></div><div class="tp"><span>TP2</span><b>${fx(p.tp2)}</b></div></div>
      <div class="plan-meta" title="${esc(tip)}"><span class="meta-n">R:R ${rr}</span><div class="meter">${bars}</div><span class="meta-n">Conf ${cf.score}/${cf.total}</span></div>
      <div class="plan-status" title="${esc(st)}">${esc(st)}${p.risk_note ? " · Risk: " + esc(p.risk_note) : ""}</div>
    </div>`;
  }
  function scenPill(st) {
    if (st === "TRIGGER_READY") return ["ENTRY READY", "ready"];
    if (st === "AT_ZONE_WAIT_CONFIRM" || st === "CONFIRMED_WAIT_PULLBACK") return ["IN ZONE", "zone"];
    if (st === "INVALIDATED" || st === "DEMAND_BROKEN") return ["CANCELLED", "block"];
    return ["WATCHING", "wait"];
  }
  function scenarioCard(s) {
    const side = s.side === "BUY" ? "buy" : "sell";
    const [pl, pc] = scenPill(s.status);
    const zTxt = `$${fx(s.zone_low)}–$${fx(s.zone_high)}`;
    const rsk = `$${fx(s.risk_min)}–$${fx(s.risk_max)}`;
    const rvolStr = s.rvol15 != null ? `RVOL ${Number(s.rvol15).toFixed(2)}x` : "RVOL n/a";
    return `<div class="panel plan scenario-card ${s.status === "TRIGGER_READY" ? "sc-ready" : ""}">
      <div class="plan-top">
        <span class="side-tag ${side}">${esc(s.side)}</span>
        <span class="plan-zone sc-title">${esc(s.title)}</span>
        <span class="pill ${pc}">${pl}</span>
      </div>
      <div class="sc-tag">${esc(s.bias_tag)} · ${esc(rvolStr)} · ${esc(Number(s.distance_usd || 0).toFixed(2))} pts away</div>
      <div class="plan-lv sc-lv">
        <div><span>ENTRY ZONE</span><b>${zTxt}</b></div>
        <div class="sl"><span>SL (${rsk})</span><b>${fx(s.sl)}</b></div>
        <div class="tp"><span>TP1 (${s.rr_tp1 || "--"}R)</span><b>${fx(s.tp1)}</b></div>
        <div class="tp"><span>TP2 (${s.rr_tp2 || "--"}R)</span><b>${fx(s.tp2)}</b></div>
      </div>
      <div class="sc-trig"><b>Trigger:</b> ${esc(s.trigger_rule)}</div>
      <div class="sc-trig"><b>Mgmt / Inval:</b> ${esc(s.partial_rule)} · ${esc(s.invalidation_rule)}</div>
      <div class="sc-verdict ${pc}">${esc(s.verdict)}</div>
    </div>`;
  }
  async function plans() {
    try {
      const r = await fetch("/api/smc_chart?tf=15m"); const d = await r.json();
      if (!d.ok) { $("plan-cards").innerHTML = `<div class="panel muted small">${esc(d.error)}</div>`; return; }
      const scHtml = Array.isArray(d.conditional_scenarios) && d.conditional_scenarios.length
        ? `<div class="sc-section-h"><span>Live Conditional Triggers (A / B)</span><span class="muted">Advisory Only</span></div>` + d.conditional_scenarios.map(scenarioCard).join("")
        : "";
      const plHtml = d.plans.length ? d.plans.map(card).join("") : `<div class="panel muted small">${esc(d.plan_note || "Plan nahi")}</div>`;
      $("plan-cards").innerHTML = scHtml + plHtml;
      $("plan-src").textContent = "15m · " + new Date().toLocaleTimeString("en-GB", { timeZone: "Asia/Karachi", hour12: false }) + " PKT";
    } catch (e) { $("plan-cards").innerHTML = `<div class="panel muted small">Plan fetch error</div>`; }
  }
  let lastScan = null;
  let lastPlanTs = 0;
  async function refreshPlans() { lastPlanTs = Date.now(); return plans(); }
  setInterval(() => {
    const s = typeof latestState !== "undefined" ? latestState : null;
    if ((s && s.last_scan_time !== lastScan) || (Date.now() - lastPlanTs > 15000)) {
      if (s) lastScan = s.last_scan_time;
      refreshPlans();
    }
  }, 2000);
  refreshPlans();

  // ---- order ticket modal ----
  let resolver = null;
  window.ticketConfirm = function (sig, a4, paper, split) {
    $("tk-title").textContent = `Order ticket · ${sig.symbol || "XAUUSD"}`;
    $("tk-warn").style.display = paper ? "" : "none";
    const sd = $("tk-side"); sd.textContent = `${sig.side} · ${sig.grade || ""}`; sd.className = "tk-side " + (sig.side === "BUY" ? "buy" : "sell");
    $("tk-type").textContent = a4.order_type || "MARKET";
    $("tk-lot").textContent = a4.lot ?? "0.01";
    $("tk-entry").textContent = fx(a4.entry); $("tk-sl").textContent = fx(a4.sl);
    $("tk-tp1").textContent = fx(a4.tp1); $("tk-tp2").textContent = fx(a4.tp2);
    $("tk-risk").textContent = a4.risk_usd != null ? "$" + fx(a4.risk_usd) : "--";
    $("tk-rr").textContent = a4.net_rr_tp1 != null ? fx(a4.net_rr_tp1) : "--";
    $("tk-note").textContent = split ? "Broker TP = TP2; TP1 par desk 50% khud band karega." : "Broker TP = TP1 (0.01 lot split nahi hota).";
    $("ticket-modal").style.display = "";
    return new Promise(res => { resolver = res; });
  };
  window.ticketClose = function (ok) { $("ticket-modal").style.display = "none"; if (resolver) { resolver(ok); resolver = null; } };
  document.addEventListener("keydown", e => { if (e.key === "Escape" && resolver) window.ticketClose(false); });

  // ---- initial ----
  let tab = "smc"; try { tab = localStorage.getItem("gd_chart_tab") || "smc"; } catch (e) {}
  if (location.hash === "#tv") tab = "tv";
  const v = (location.hash.match(/view=(\w+)/) || [])[1];
  const init = () => { window.showChartTab(tab); if (v) showView(v);
    if (/pop/.test(location.hash)) $("smc-toggles").classList.add("open");
    if (/details/.test(location.hash)) window.toggleSmcPlan(); };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();
