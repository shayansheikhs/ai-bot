// v7.8: SMC Chart - TradingView Lightweight Charts (local bundle) + desk SMC objects
// Fixes: overlay har frame view-signature se re-sync (pan/zoom/price-scale drag/resize), DPR-sharp canvas,
// pane ke andar clip, scan refresh par zoom/scroll preserve (update() / range restore), declutter + label collision.
(function () {
  let chart = null, series = null, data = null, priceLines = [], tf = "15m", timer = null;
  let firstLoadForTf = true, lastSig = "", rafId = 0, loading = false;
  let liveBar = null, liveBars = [], liveFeed = null, seriesLast = 0, bidLine = null, liveTimer = null, livePollMs = 1000, liveBusy = false;
  const vis = {};
  const LIM = { structure: 6, zones: 4, swings: 12, sweeps: 3, htf: 4, idm: 3 };   // sirf taaza objects
  const C = {
    bull: "#26a69a", bear: "#ef5350", text: "#c9ced8", dim: "#6b7380",
    fvgB: "rgba(38,166,154,0.12)", fvgS: "rgba(239,83,80,0.12)", fvgBl: "rgba(38,166,154,0.45)", fvgSl: "rgba(239,83,80,0.45)",
    obB: "rgba(76,141,255,0.16)", obS: "rgba(224,160,58,0.16)", obBl: "rgba(76,141,255,0.55)", obSl: "rgba(224,160,58,0.55)",
    mit: "rgba(120,130,150,0.07)", liq: "#d4a73b", eq: "#9c7cf0", pd: "#5d6573",
    entry: "#4c8dff", sl: "#ef5350", tp: "#26a69a", zone: "rgba(76,141,255,0.10)",
  };
  const FONT = "500 10px Inter, sans-serif";

  function el(id) { return document.getElementById(id); }

  window.showChartTab = function (which) {
    el("tv-chart-card").style.display = which === "tv" ? "" : "none";
    el("smc-chart-card").style.display = which === "smc" ? "" : "none";
    el("tab-btn-tv").classList.toggle("active", which === "tv");
    el("tab-btn-smc").classList.toggle("active", which === "smc");
    if (which === "smc") { ensureChart(); load(); }
  };

  function ensureChart() {
    if (chart || !window.LightweightCharts) return;
    const box = el("smc-chart");
    chart = LightweightCharts.createChart(box, {
      width: box.clientWidth, height: box.clientHeight || 500,
      layout: { background: { color: "#0b0e14" }, textColor: "#8a92a0", fontFamily: "JetBrains Mono, monospace", fontSize: 11 },
      grid: { vertLines: { color: "rgba(255,255,255,0.03)" }, horzLines: { color: "rgba(255,255,255,0.03)" } },
      rightPriceScale: { borderColor: "#1f2530", scaleMargins: { top: 0.08, bottom: 0.08 } },
      timeScale: {
        timeVisible: true, secondsVisible: false, rightOffset: 10, borderColor: "#1f2530",
        tickMarkFormatter: (t, type) => {
          const ms = (typeof t === "number" ? t : Date.UTC(t.year, (t.month || 1) - 1, t.day || 1) / 1000) * 1000;
          const d = new Date(ms);
          if (type === 0) return d.toLocaleDateString("en-GB", { timeZone: "Asia/Karachi", year: "numeric" });
          if (type === 1) return d.toLocaleDateString("en-GB", { timeZone: "Asia/Karachi", month: "short" });
          if (type === 2) return d.toLocaleDateString("en-GB", { timeZone: "Asia/Karachi", day: "numeric", month: "short" });
          return d.toLocaleTimeString("en-GB", { timeZone: "Asia/Karachi", hour: "2-digit", minute: "2-digit", hour12: false });
        },
      },
      crosshair: { mode: 1, vertLine: { color: "#3a4150", labelBackgroundColor: "#1f2530" }, horzLine: { color: "#3a4150", labelBackgroundColor: "#1f2530" } },
      localization: { timeFormatter: t => new Date(t * 1000).toLocaleString("en-GB", { timeZone: "Asia/Karachi" }) + " PKT" },
    });
    series = chart.addCandlestickSeries({ upColor: C.bull, downColor: C.bear, wickUpColor: C.bull, wickDownColor: C.bear,
      borderVisible: false, priceLineVisible: false });
    bidLine = series.createPriceLine({ price: 0, color: "#d1d4dc", lineWidth: 1, lineStyle: 2, axisLabelVisible: false, title: "Bid", lineVisible: false });
    // Events par bhi schedule; asli guarantee neeche wala frame loop (price-scale drag / kinetic scroll bhi pakarta hai)
    chart.timeScale().subscribeVisibleLogicalRangeChange(schedule);
    chart.subscribeCrosshairMove(schedule);
    new ResizeObserver(() => { if (box.clientWidth && box.clientHeight) chart.applyOptions({ width: box.clientWidth, height: box.clientHeight }); schedule(true); }).observe(box);
    const loop = () => { if (el("smc-chart-card").style.display !== "none") schedule(); requestAnimationFrame(loop); };
    requestAnimationFrame(loop);
  }

  // View ki "signature": jab bhi time ya price mapping badle overlay dobara banta hai (warna skip - sasta)
  function viewSig() {
    if (!chart || !data || !data.candles.length) return "";
    const lr = chart.timeScale().getVisibleLogicalRange(), c = data.candles[data.candles.length - 1];
    return [lr && lr.from.toFixed(3), lr && lr.to.toFixed(3), series.priceToCoordinate(c.close), series.priceToCoordinate(c.close + 10),
      el("smc-chart").clientWidth, el("smc-chart").clientHeight, chart.timeScale().width()].join("|");
  }
  function schedule(force) {
    if (force === true) lastSig = "";
    if (rafId) return;
    rafId = requestAnimationFrame(() => { rafId = 0; const s = viewSig(); if (s && s !== lastSig) { lastSig = s; drawOverlay(); } });
  }

  async function load() {
    if (!chart || loading) return;
    loading = true;
    try {
      const r = await fetch("/api/smc_chart?tf=" + encodeURIComponent(tf));
      const j = await r.json();
      if (!j.ok) { el("smc-plan-panel").textContent = "Data error: " + (j.error || r.status); return; }
      const prev = data; data = j; render(prev);
    } catch (e) { el("smc-plan-panel").textContent = "Fetch error: " + e; }
    finally { loading = false; }
  }
  window.__smcReload = load;
  window.__smcRange = () => chart && chart.timeScale().getVisibleLogicalRange();

  // Candles: pehli dafa setData + fit; baad mein sirf update() (user ka zoom/scroll wahi rehta hai)
  function setCandles(prev) {
    const cs = data.candles, ts = chart.timeScale();
    const sameSeries = prev && !firstLoadForTf && prev.tf === data.tf && prev.candles.length && cs.length &&
      cs[0].time >= prev.candles[0].time && cs[cs.length - 1].time >= prev.candles[prev.candles.length - 1].time;
    if (sameSeries) {
      const lastPrev = prev.candles[prev.candles.length - 1].time;
      const fresh = cs.filter(c => c.time >= lastPrev);
      if (fresh.length <= 50 && cs[0].time === prev.candles[0].time) {
        // LWC sirf aakhri (ya naye) bar ko update kar sakta hai; live bar aage ho to purane closed bar skip
        fresh.forEach(c => { if (c.time >= seriesLast) { series.update(c); seriesLast = c.time; } });
        return; }
      const lr = ts.getVisibleLogicalRange(), shift = cs.findIndex(c => c.time === prev.candles[0].time);
      series.setData(cs); seriesLast = cs[cs.length - 1].time; reapplyLive();
      if (lr) { const d = shift > 0 ? shift : -(prev.candles.findIndex(c => c.time === cs[0].time));
        ts.setVisibleLogicalRange({ from: lr.from + (Number.isFinite(d) ? d : 0), to: lr.to + (Number.isFinite(d) ? d : 0) }); }
      return;
    }
    series.setData(cs); seriesLast = cs[cs.length - 1].time; reapplyLive();
    ts.setVisibleLogicalRange({ from: Math.max(0, cs.length - 120), to: cs.length + 8 });   // sirf pehli dafa / TF change
    firstLoadForTf = false;
  }

  function reapplyLive() { (liveBars.length ? liveBars : (liveBar ? [liveBar] : [])).forEach(b => { if (b.time >= seriesLast) { series.update(b); seriesLast = b.time; } }); }

  // ---- Real-time forming candle (har ~1s) - full reload nahi; naya bar shuru ho to SMC overlays reload ----
  function chartVisible() { const c = el("smc-chart-card"); return !document.hidden && c && c.style.display !== "none"; }
  async function pollLive() {
    liveTimer = null;
    if (!chart || !data || !chartVisible() || liveBusy) { liveTimer = setTimeout(pollLive, livePollMs); return; }
    liveBusy = true; const myTf = tf;
    try {
      const r = await fetch("/api/live_bar?tf=" + encodeURIComponent(myTf), { cache: "no-store" });
      const j = await r.json();
      if (j.poll_ms) livePollMs = Math.max(250, j.poll_ms);
      if (j.ok && j.bar && myTf === tf && data && j.tf === data.tf) {
        const b = j.bar, newBar = b.time > seriesLast;
        // Web feed: delayed closed candles ke baad ke saare buckets (gap nahi), phir forming bar
        const list = (j.bars && j.bars.length) ? j.bars : [b];
        if (j.feed) { liveFeed = j.feed; setSub(); }
        if (b.time >= seriesLast) {           // purana bar kabhi nahi (LWC error)
          list.forEach(x => { if (x.time >= seriesLast) { series.update(x); seriesLast = x.time; } });
          liveBar = b; liveBars = list;
          if (j.bid != null) bidLine.applyOptions({ price: j.bid, lineVisible: true, axisLabelVisible: true });
          schedule();
          const lastClosed = data.candles.length ? data.candles[data.candles.length - 1].time : 0;
          if (newBar && liveBar && lastClosed && b.time > lastClosed + 1 && window.__liveSeenFirst) load();   // naya bar: overlays refresh
          window.__liveSeenFirst = true;
        }
      }
    } catch (e) { /* network glitch - agla poll */ }
    finally { liveBusy = false; liveTimer = setTimeout(pollLive, livePollMs); }
  }
  window.__smcLive = () => ({ liveBar, seriesLast });
  document.addEventListener("visibilitychange", () => { if (!document.hidden && !liveTimer && !liveBusy) pollLive(); });

  const recent = (arr, n) => (arr || []).slice(-n);
  const activePlans = () => { const ps = (data.plans || []).filter(p => p.entry); const ap = ps.filter(p => p.approved); return ap.length ? ap : ps.slice(0, 1); };

  function render(prev) {
    setCandles(prev);
    priceLines.forEach(p => series.removePriceLine(p)); priceLines = [];
    // Right axis par sirf trade plan (Entry/SL/TP) labels; baaki levels canvas par chhote left labels
    if (vis.plan) activePlans().forEach(p => {
      const add = (price, color, title, style, w) => { if (price == null) return;
        priceLines.push(series.createPriceLine({ price, color, lineWidth: w || 1, lineStyle: style, axisLabelVisible: true, title, lineVisible: true })); };
      add(p.entry, C.entry, "Entry", 0, 1); add(p.sl, C.sl, "SL", 0, 1); add(p.tp1, C.tp, "TP1", 2, 1); add(p.tp2, C.tp, "TP2", 1, 1);
    });
    const mk = [];
    if (vis.swings) recent(data.swings, LIM.swings).forEach(s => mk.push({ time: s.time, position: s.type === "high" ? "aboveBar" : "belowBar",
      color: "rgba(144,152,166,0.45)", shape: "circle", size: 0.1, text: "" }));
    if (vis.sweeps) recent(data.sweeps, LIM.sweeps).forEach(s => mk.push({ time: snap(s.time), position: s.side === "BUY" ? "belowBar" : "aboveBar",
      color: C.liq, shape: s.side === "BUY" ? "arrowUp" : "arrowDown", size: 0.6, text: s.side === "BUY" ? "SSL" : "BSL" }));
    if (vis.sesssw) recent(data.session_sweeps, 2).forEach(w => mk.push({ time: snap(w.time), position: w.level === "high" ? "aboveBar" : "belowBar",
      color: "#e6c84a", shape: w.level === "high" ? "arrowDown" : "arrowUp", size: 0.5, text: w.session.slice(0, 3) + (w.level === "high" ? "H" : "L") }));
    if (vis.trend) (data.trendlines || []).forEach(t => { if (t.broken && t.break_time) mk.push({ time: snap(t.break_time), position: t.kind === "resistance" ? "belowBar" : "aboveBar",
      color: "#c084fc", shape: "circle", size: 0.4, text: "" }); });
    const times = new Set(data.candles.map(c => c.time)), seen = new Set();
    // Ek candle + position par ek hi marker (pile-up nahi)
    series.setMarkers(mk.filter(m => times.has(m.time)).sort((a, b) => a.time - b.time)
      .filter(m => { const k = m.time + m.position + (m.text ? "t" : ""); if (seen.has(k)) return false; seen.add(k); return true; }));
    drawPanel(); schedule(true);
    subUpdated = new Date().toLocaleTimeString("en-GB", { timeZone: "Asia/Karachi" }); setSub();
  }
  let subUpdated = "";
  function setSub() {
    if (!data) return;
    let s = `${data.symbol} ${data.tf} | ${data.source} | updated ${subUpdated} PKT`;
    const f = liveFeed;
    if (f) {
      const parts = [];
      if (f.futures_delay_sec != null) parts.push(`candles: ${f.candles} ~${Math.round(f.futures_delay_sec / 60)} min delayed`);
      if (f.basis != null) parts.push(`basis ${f.basis >= 0 ? "+" : ""}${f.basis} (${f.basis_method})`);
      parts.push(f.spot_age_sec != null ? `spot ${f.spot_symbol} age ${f.spot_age_sec}s` : "spot quote NOT available");
      s += " | PAPER FEED: " + parts.join(" | ") + " - TradingView OANDA se thora farq normal hai";
    }
    el("smc-sub").textContent = s;
  }

  let planOpen = false;
  window.toggleSmcPlan = function () { planOpen = !planOpen; el("smc-plan-panel").classList.toggle("open", planOpen);
    el("smc-plan-btn").innerHTML = planOpen ? "Compact &#9652;" : "Details &#9662;"; };
  function short(p) {
    const z = p.zone ? `${p.zone.bottom}-${p.zone.top} ${p.zone.type}` : "zone nahi";
    const lv = p.entry ? ` | E ${p.entry} SL ${p.sl} TP1 ${p.tp1} TP2 ${p.tp2}` : "";
    const cf = p.confluence ? ` | Conf ${p.confluence.score}/${p.confluence.total}` : "";
    const st = String(p.status || "").split(":")[0];
    return `${p.approved ? "APPROVED " : ""}${p.side}: ${z}${lv}${cf} | ${st}`;
  }
  function drawPanel() {
    const P = el("smc-plan-panel");
    if (!data.plans.length) { P.textContent = data.plan_note || "Plan nahi"; return; }
    P.innerHTML = data.plans.map(p => `<span class="${p.side === "BUY" ? "buy" : "sell"}">${esc(short(p))}</span>`).join("\n") +
      "\n\n" + data.plans.map(p => `<span class="det">${esc(p.text)}` + (p.risk_note ? `\n  Risk: ${esc(p.risk_note)}` : "") +
      (p.confluence ? "\n  Confluence: " + p.confluence.factors.map(f => (f.ok ? "\u2713 " : "\u2717 ") + f.name).join(", ") : "") + "</span>").join("\n\n");
  }
  function esc(s) { return String(s ?? "").replace(/[&<>]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c])); }

  function tfSec() { return ({ M1: 60, M5: 300, M15: 900, H1: 3600, H4: 14400, D1: 86400 })[data.tf] || 900; }
  function idxAt(t) { const cs = data.candles; let lo = 0, hi = cs.length - 1; if (!cs.length || t < cs[0].time) return -1;
    while (lo < hi) { const m = (lo + hi + 1) >> 1; if (cs[m].time <= t) lo = m; else hi = m - 1; } return lo; }
  function snap(t) { const i = idxAt(t); return i < 0 ? data.candles[0].time : data.candles[i].time; }
  // Time -> x via LOGICAL index (off-screen candles ke liye bhi sahi; timeToCoordinate off-screen par null deta tha)
  function xAt(t) {
    if (t == null) return null;
    const i = idxAt(t), cs = data.candles; const ts = chart.timeScale();
    const frac = i < 0 ? (t - cs[0].time) / tfSec() : i + Math.min(1, (t - cs[i].time) / tfSec());
    const x = ts.logicalToCoordinate(frac);
    return x == null ? null : x;
  }

  function drawOverlay() {
    const cv = el("smc-overlay"), box = el("smc-chart");
    if (!cv || !chart || !data || !data.candles.length) return;
    const dpr = window.devicePixelRatio || 1, W = box.clientWidth, H = box.clientHeight;
    if (cv.width !== Math.round(W * dpr) || cv.height !== Math.round(H * dpr)) {
      cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr); cv.style.width = W + "px"; cv.style.height = H + "px"; }
    const g = cv.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, W, H);
    const ts = chart.timeScale(), right = ts.width(), paneH = H - (ts.height ? ts.height() : 28);
    const X = xAt, Y = p => (p == null ? null : series.priceToCoordinate(p));
    const placed = [];   // label collision boxes
    const label = (txt, x, y, color, opt = {}) => {
      g.font = FONT; const w = g.measureText(txt).width + 6, h = 13;
      let lx = Math.max(2, Math.min(x, right - w - 2)), ly = y;
      for (let k = 0; k < 6; k++) {
        const hit = placed.some(b => lx < b.x + b.w && lx + w > b.x && ly < b.y + b.h && ly + h > b.y);
        if (!hit) break; ly += (opt.up ? -1 : 1) * (h + 1); if (k === 5) return;
      }
      if (ly < 0 || ly + h > paneH) return;
      placed.push({ x: lx, y: ly, w, h });
      g.fillStyle = "rgba(11,14,20,0.78)"; g.fillRect(lx, ly, w, h);
      g.fillStyle = color; g.fillText(txt, lx + 3, ly + 10);
    };
    const rect = (t1, t2, top, bot, fill, stroke, txt) => {
      let x1 = X(t1); const x2r = t2 != null ? X(t2) : right, y1 = Y(top), y2 = Y(bot);
      if (y1 == null || y2 == null) return;
      if (x1 == null) x1 = 0; const x2 = Math.min(right, x2r == null ? right : x2r);
      if (x2 <= 0 || x1 >= right || x2 - x1 < 1) return;
      x1 = Math.max(0, x1);
      const yt = Math.min(y1, y2), hh = Math.max(1, Math.abs(y2 - y1));
      g.fillStyle = fill; g.fillRect(x1, yt, x2 - x1, hh);
      if (stroke) { g.strokeStyle = stroke; g.lineWidth = 1; g.beginPath(); g.moveTo(x1, yt + 0.5); g.lineTo(x2, yt + 0.5); g.moveTo(x1, yt + hh - 0.5); g.lineTo(x2, yt + hh - 0.5); g.stroke(); }
      if (txt && x2 - x1 > 30) label(txt, x1 + 2, yt + 1, stroke || C.text);
    };
    const hline = (p, color, txt, dash) => { const y = Y(p); if (y == null || y < 0 || y > paneH) return;
      g.strokeStyle = color; g.globalAlpha = 0.7; g.setLineDash(dash || [4, 4]); g.lineWidth = 1;
      g.beginPath(); g.moveTo(0, Math.round(y) + 0.5); g.lineTo(right, Math.round(y) + 0.5); g.stroke(); g.setLineDash([]); g.globalAlpha = 1;
      if (txt) label(txt, 4, y - 13, color, { up: true }); };

    g.save(); g.beginPath(); g.rect(0, 0, right, paneH); g.clip();   // sirf candle pane (price axis / time axis par kabhi nahi)
    if (vis.kz) (data.killzones || []).forEach(k => { const x1 = X(k.t1), x2 = X(k.t2); if (x1 == null || x2 == null || x2 < 0 || x1 > right) return;
      g.fillStyle = k.name === "ASIAN" ? "rgba(144,152,166,0.03)" : k.name === "LONDON" ? "rgba(76,141,255,0.04)" : "rgba(212,167,59,0.035)";
      g.fillRect(x1, 0, x2 - x1, paneH); if (x1 > -40) { g.fillStyle = "#4a5260"; g.font = FONT; g.fillText(k.name, Math.max(2, x1 + 4), 11); } });
    if (vis.pd && data.premium_discount) { const pdz = data.premium_discount, t0 = data.candles[Math.max(0, data.candles.length - 48)].time;
      rect(t0, null, pdz.high, pdz.mid, "rgba(239,68,68,0.03)", null, "Premium"); rect(t0, null, pdz.mid, pdz.low, "rgba(34,197,94,0.03)", null, "Discount"); hline(pdz.mid, C.pd, "EQ 50%", [2, 4]); }
    if (vis.htf) recent(data.htf, LIM.htf).forEach(h => rect(h.t1, null, h.top, h.bottom, h.side === "BUY" ? "rgba(34,197,94,0.06)" : "rgba(239,68,68,0.06)", h.side === "BUY" ? "rgba(34,197,94,0.35)" : "rgba(239,68,68,0.35)", h.tf + " " + h.type));
    const zoneSet = arr => { const a = arr || []; const act = a.filter(z => !z.mitigated); const mit = vis.mitigated ? a.filter(z => z.mitigated) : [];
      return [...recent(mit, 2), ...recent(act, LIM.zones)]; };
    if (vis.fvgs) zoneSet(data.fvgs).forEach(f => rect(f.t1, f.t2, f.top, f.bottom, f.mitigated ? C.mit : (f.side === "BUY" ? C.fvgB : C.fvgS),
      f.mitigated ? null : (f.side === "BUY" ? C.fvgBl : C.fvgSl), f.mitigated ? null : "FVG"));
    if (vis.fvgs) recent((data.ifvgs || []).filter(x => x.status !== "invalidated"), 4).forEach(f => rect(f.t1, f.t2, f.top, f.bottom, "rgba(245,158,11,0.08)", "rgba(245,158,11,0.45)", "IFVG"));
    if (vis.fvgs) recent(data.bprs, 3).forEach(b => rect(b.t1, b.t2, b.top, b.bottom, "rgba(56,189,248,0.10)", "rgba(56,189,248,0.5)", "BPR"));
    if (vis.obs) zoneSet(data.obs).forEach(o => rect(o.t1, o.t2, o.top, o.bottom, o.mitigated ? C.mit : (o.side === "BUY" ? C.obB : C.obS),
      o.mitigated ? null : (o.side === "BUY" ? C.obBl : C.obSl), o.mitigated ? null : (o.side === "BUY" ? "Bull OB" : "Bear OB")));
    if (vis.voids) recent(data.voids, 2).forEach(v => rect(v.t1, null, v.top, v.bottom, "rgba(168,85,247,0.08)", null, "Void"));
    if (vis.breaker) recent(data.breakers, 2).forEach(b => rect(b.t1, null, b.top, b.bottom, b.type === "BREAKER" ? "rgba(236,72,153,0.12)" : "rgba(20,184,166,0.12)", null, b.type === "BREAKER" ? "Breaker" : "Mitigation"));
    if (vis.ote && data.ote) { const o = data.ote; rect(o.t1, null, Math.max(o.ote_62, o.ote_79), Math.min(o.ote_62, o.ote_79), "rgba(56,189,248,0.08)", "rgba(56,189,248,0.35)", "OTE"); }
    if (vis.plan) activePlans().forEach(p => { if (p.zone) rect(data.candles[Math.max(0, data.candles.length - 30)].time, null, p.zone.top, p.zone.bottom, C.zone, "rgba(76,141,255,0.4)", p.side + " " + p.zone.type); });
    if (vis.structure) recent(data.structure, LIM.structure).forEach(e => { const x1 = X(e.t1), x2 = X(e.t2), y = Y(e.price);
      if (x1 == null || x2 == null || y == null || x2 < 0 || x1 > right) return;
      const col = e.side === "BUY" ? C.bull : C.bear; g.strokeStyle = col; g.globalAlpha = 0.85; g.setLineDash(e.kind === "CHoCH" ? [4, 3] : []); g.lineWidth = 1;
      g.beginPath(); g.moveTo(x1, Math.round(y) + 0.5); g.lineTo(x2, Math.round(y) + 0.5); g.stroke(); g.setLineDash([]); g.globalAlpha = 1;
      if (vis.labels !== false && (ts.options().barSpacing || 6) >= 5) label(e.kind, (x1 + x2) / 2 - 12, e.side === "BUY" ? y - 14 : y + 2, col, { up: e.side === "BUY" }); });
    if (vis.liq) (data.levels || []).filter(l => l.kind !== "eq").forEach(l => hline(l.price, C.liq, l.label, l.kind === "pw" ? [] : [4, 4]));
    if (vis.eq) (data.levels || []).filter(l => l.kind === "eq").forEach(l => hline(l.price, C.eq, l.label, [2, 3]));
    if (vis.opens) (data.opens || []).forEach(o => hline(o.price, "#9aa3b2", o.label, [1, 3]));
    if (vis.opens) (data.ndogs || []).forEach(n => rect(n.t1, null, n.top, n.bottom, "rgba(250,204,21,0.08)", "rgba(250,204,21,0.45)", n.type));
    if (vis.poc && data.poc) { hline(data.poc.poc, "#f472b6", "POC", []); hline(data.poc.vah, "#f9a8d4", "VAH"); hline(data.poc.val, "#f9a8d4", "VAL"); }
    if (vis.idm) recent(data.inducement, LIM.idm).forEach(d => hline(d.price, "#fb923c", "IDM" + (d.taken ? " x" : ""), [2, 3]));
    if (vis.ote && data.ote) hline(data.ote.ote_705, "#38bdf8", "OTE 70.5", [2, 3]);
    if (vis.sess) recent(data.session_levels, 3).forEach(l => { const x1 = X(l.start), x2 = X(l.end); [l.high, l.low].forEach(p => { const y = Y(p); if (x1 == null || y == null) return;
      g.strokeStyle = "rgba(163,163,163,0.6)"; g.beginPath(); g.moveTo(x1, y); g.lineTo(x2 ?? right, y); g.stroke(); label(l.session.slice(0, 3) + (p === l.high ? " H" : " L"), x1 + 2, y - 13, "#a3a3a3", { up: true }); }); });
    const seg = (t1, p1, t2, p2, color, dash, txt) => { const x1 = X(t1), x2 = X(t2), y1 = Y(p1), y2 = Y(p2); if ([x1, x2, y1, y2].some(v => v == null)) return;
      g.strokeStyle = color; g.globalAlpha = 0.8; g.lineWidth = 1.25; g.setLineDash(dash); g.beginPath(); g.moveTo(x1, y1); g.lineTo(x2, y2); g.stroke(); g.setLineDash([]); g.lineWidth = 1; g.globalAlpha = 1;
      if (txt && x2 > 0 && x2 < right) label(txt, x2 - 50, y2 - 14, color, { up: true }); };
    (data.trendlines || []).forEach(t => { const col = t.kind === "resistance" ? "#f87171" : "#4ade80";
      if (vis.trend) seg(t.t1, t.p1, t.t2, t.p2, col, t.broken ? [5, 4] : [], t.broken ? "TL x" : null);
      if (vis.channel && t.channel) seg(t.channel.t1, t.channel.p1, t.channel.t2, t.channel.p2, col, [2, 3], null); });
    g.restore();
  }

  document.addEventListener("DOMContentLoaded", () => {
    document.querySelectorAll("#smc-toggles input").forEach(i => { vis[i.dataset.k] = i.checked;
      i.addEventListener("change", () => { vis[i.dataset.k] = i.checked; if (data) render(data); }); });
    document.querySelectorAll("#smc-tf button").forEach(b => b.addEventListener("click", () => {
      document.querySelectorAll("#smc-tf button").forEach(x => x.classList.remove("active")); b.classList.add("active");
      tf = b.dataset.tf; firstLoadForTf = true; data = null; liveBar = null; liveBars = []; seriesLast = 0; window.__liveSeenFirst = false;
      bidLine && bidLine.applyOptions({ lineVisible: false, axisLabelVisible: false }); load(); }));
    liveTimer = setTimeout(pollLive, livePollMs);
    const sec = () => (typeof latestState !== "undefined" && latestState && latestState.scan_interval) || 60;
    const loop = () => { if (el("smc-chart-card").style.display !== "none") load(); timer = setTimeout(loop, sec() * 1000); };
    timer = setTimeout(loop, sec() * 1000);
  });
})();
