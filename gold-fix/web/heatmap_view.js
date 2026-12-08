(function () {
  "use strict";

  let currentTf = "15m";
  let lastData = null;
  let timerId = null;

  const layers = {
    heat: true,
    spikes: true,
    sweeps: true,
    absorptions: true,
    ema: true,
    vwap: true,
    walls: true,
  };

  function $id(id) { return document.getElementById(id); }

  function isHeatmapActive() {
    const el = $id("view-heatmap");
    return !!(el && el.classList.contains("active"));
  }

  function heatColor(intensity) {
    const t = Math.max(0, Math.min(1, intensity || 0));
    if (t < 0.15) return "rgba(15, 23, 42, 0.12)";
    if (t < 0.35) return `rgba(88, 28, 135, ${0.14 + t * 0.4})`;
    if (t < 0.60) return `rgba(217, 119, 6, ${0.18 + t * 0.42})`;
    if (t < 0.82) return `rgba(245, 158, 11, ${0.26 + t * 0.45})`;
    return `rgba(253, 224, 71, ${0.35 + t * 0.45})`;
  }

  function drawLine(ctx, series, padL, plotW, yOf, candleCount, color, dashed) {
    if (!series || !series.length) return;
    ctx.save();
    ctx.strokeStyle = color;
    ctx.lineWidth = 1.5;
    if (dashed) ctx.setLineDash([5, 4]);
    ctx.beginPath();
    let started = false;
    const stepX = plotW / Math.max(candleCount, 1);
    for (let i = 0; i < series.length; i++) {
      const v = series[i];
      if (v == null || isNaN(v)) continue;
      const x = padL + (i + 0.5) * stepX;
      const y = yOf(v);
      if (!started) { ctx.moveTo(x, y); started = true; }
      else ctx.lineTo(x, y);
    }
    ctx.stroke();
    ctx.restore();
  }

  function renderCanvas(data) {
    const canvas = $id("hm-canvas");
    if (!canvas || !data || !data.ok || !data.candles || !data.candles.length) return;
    const wrap = canvas.parentElement;
    const w = wrap.clientWidth || 800;
    const h = wrap.clientHeight || 520;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.floor(w * dpr);
    canvas.height = Math.floor(h * dpr);
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    ctx.fillStyle = "#060911";
    ctx.fillRect(0, 0, w, h);

    const candles = data.candles;
    const n = candles.length;
    const padL = 12, padR = 92, padT = 36, padB = 26;
    const plotW = Math.max(100, w - padL - padR);
    const plotH = Math.max(100, h - padT - padB);
    const profW = 64;

    let pMin = data.price_min;
    let pMax = data.price_max;
    if (pMax <= pMin) pMax = pMin + 1;
    const pPad = (pMax - pMin) * 0.06;
    pMin -= pPad;
    pMax += pPad;
    const yOf = px => padT + ((pMax - px) / (pMax - pMin)) * plotH;

    // 1. Estimated Liquidity Heatmap & Neutral Broker Tick-Volume Profile (Zero fake buy/sell split)
    if (layers.heat && data.profile_buckets) {
      for (const b of data.profile_buckets) {
        const yTop = yOf(b.high);
        const yBot = yOf(b.low);
        const bh = Math.max(1.5, yBot - yTop);
        ctx.fillStyle = heatColor(b.intensity);
        ctx.fillRect(padL, yTop, plotW - profW, bh);

        const barW = Math.max(2, b.intensity * (profW - 6));
        const xBar = padL + plotW - barW;
        ctx.fillStyle = b.intensity >= 0.7 ? "rgba(251, 191, 36, 0.78)" : "rgba(56, 189, 248, 0.45)";
        ctx.fillRect(xBar, yTop + 0.5, barW, Math.max(1, bh - 1));
      }

      if (data.poc) {
        const yp = yOf(data.poc);
        ctx.save();
        ctx.strokeStyle = "rgba(253, 224, 71, 0.9)";
        ctx.lineWidth = 1.2;
        ctx.setLineDash([3, 3]);
        ctx.beginPath();
        ctx.moveTo(padL, yp);
        ctx.lineTo(padL + plotW, yp);
        ctx.stroke();
        ctx.fillStyle = "#fde047";
        ctx.font = "bold 10px monospace";
        ctx.fillText("Est. POC " + data.poc.toFixed(2), padL + 6, yp - 3);
        ctx.restore();
      }
    }

    // 2. Price Grid & Axis
    ctx.save();
    ctx.strokeStyle = "rgba(51, 65, 85, 0.25)";
    ctx.fillStyle = "#94a3b8";
    ctx.font = "11px monospace";
    for (let g = 0; g <= 6; g++) {
      const px = pMin + (g / 6) * (pMax - pMin);
      const y = yOf(px);
      ctx.beginPath();
      ctx.moveTo(padL, y);
      ctx.lineTo(padL + plotW, y);
      ctx.stroke();
      ctx.fillText(px.toFixed(2), padL + plotW + 6, y + 4);
    }
    ctx.restore();

    // 3. Price-Based Liquidity Walls
    if (layers.walls && data.liquidity_walls) {
      ctx.save();
      ctx.font = "10px sans-serif";
      const visibleWalls = data.liquidity_walls
        .filter(wl => wl.price >= pMin && wl.price <= pMax)
        .map(wl => ({ wl, y: yOf(wl.price) }))
        .sort((a, b) => a.y - b.y);
      let lastLabelY = -Infinity;
      const minLabelY = padT + 10;
      const maxLabelY = padT + plotH - 4;
      for (const { wl, y } of visibleWalls) {
        ctx.strokeStyle = wl.kind === "BUY_SIDE" ? "rgba(248, 113, 113, 0.7)"
          : wl.kind === "SELL_SIDE" ? "rgba(52, 211, 153, 0.7)"
          : "rgba(96, 165, 250, 0.65)";
        ctx.lineWidth = wl.strength === "HIGH" ? 1.3 : 1.0;
        ctx.setLineDash([6, 4]);
        ctx.beginPath();
        ctx.moveTo(padL, y);
        ctx.lineTo(padL + plotW - profW, y);
        ctx.stroke();
        ctx.fillStyle = ctx.strokeStyle;
        let labelY = Math.max(minLabelY, Math.min(maxLabelY, y - 3));
        if (labelY - lastLabelY < 12) {
          labelY = Math.min(maxLabelY, lastLabelY + 12);
        }
        lastLabelY = labelY;
        ctx.fillText(`${wl.label} ($${wl.price.toFixed(2)})`, padL + plotW - profW - 155, labelY);
      }
      ctx.restore();
    }

    // 4. Candlesticks
    const candleAreaW = plotW - profW;
    const stepX = candleAreaW / Math.max(n, 1);
    const bodyW = Math.max(2, stepX * 0.62);
    for (let i = 0; i < n; i++) {
      const c = candles[i];
      const cx = padL + (i + 0.5) * stepX;
      const bull = c.close >= c.open;
      const col = bull ? "#10b981" : "#ef4444";
      ctx.strokeStyle = col;
      ctx.fillStyle = col;
      ctx.lineWidth = 1.1;
      ctx.beginPath();
      ctx.moveTo(cx, yOf(c.high));
      ctx.lineTo(cx, yOf(c.low));
      ctx.stroke();
      const yO = yOf(c.open);
      const yC = yOf(c.close);
      const top = Math.min(yO, yC);
      const bh = Math.max(1.5, Math.abs(yC - yO));
      ctx.fillRect(cx - bodyW / 2, top, bodyW, bh);
    }

    // 5. Overlays
    if (layers.ema) {
      drawLine(ctx, data.ema20, padL, candleAreaW, yOf, n, "#22d3ee", false);
      drawLine(ctx, data.ema50, padL, candleAreaW, yOf, n, "#f59e0b", false);
    }
    if (layers.vwap) {
      drawLine(ctx, data.vwap, padL, candleAreaW, yOf, n, "#e879f9", true);
    }

    // 6. Broker Tick-Volume Anomaly Spikes (neutral amber circles, NO fake delta)
    const anom = (data.volume_analysis && data.volume_analysis.anomalies) || [];
    if (layers.spikes && anom.length) {
      for (const a of anom) {
        const cx = padL + (a.idx + 0.5) * stepX;
        const cy = yOf(a.price);
        const rad = Math.max(4, Math.min(13, 3 + a.rvol * 3));
        ctx.save();
        ctx.beginPath();
        ctx.arc(cx, cy, rad, 0, Math.PI * 2);
        ctx.fillStyle = "rgba(56, 189, 248, 0.25)";
        ctx.fill();
        ctx.strokeStyle = "#38bdf8";
        ctx.lineWidth = 1.1;
        ctx.stroke();
        ctx.restore();
      }
    }

    // 7. Price-Activity Absorption Rings (Gold dashed)
    if (layers.absorptions && data.absorptions) {
      for (const ab of data.absorptions) {
        const cx = padL + (ab.idx + 0.5) * stepX;
        const cy = yOf(ab.price);
        ctx.save();
        ctx.beginPath();
        ctx.arc(cx, cy, 11, 0, Math.PI * 2);
        ctx.strokeStyle = "#fde047";
        ctx.lineWidth = 2.0;
        ctx.stroke();
        ctx.fillStyle = "#fde047";
        ctx.font = "bold 9px sans-serif";
        ctx.fillText("ABS", cx + 12, cy + 3);
        ctx.restore();
      }
    }

    // 8. Contextual Sweep Markers
    if (layers.sweeps && data.sweeps) {
      for (const sw of data.sweeps) {
        const cx = padL + (sw.idx + 0.5) * stepX;
        const cy = yOf(sw.price);
        const isBuySide = sw.sweep_type.includes("Buy-Side");
        ctx.save();
        ctx.fillStyle = sw.outcome === "Breakout Acceptance" ? "#a855f7" : (isBuySide ? "#f87171" : "#34d399");
        ctx.font = "bold 10px sans-serif";
        ctx.textAlign = "center";
        ctx.fillText(isBuySide ? "▼ SWEEP" : "▲ SWEEP", cx, isBuySide ? cy - 8 : cy + 14);
        ctx.restore();
      }
    }

    // 9. Live Bid Line
    const livePx = (data.tick && data.tick.bid) ? data.tick.bid : candles[n - 1].close;
    if (livePx >= pMin && livePx <= pMax) {
      const yL = yOf(livePx);
      ctx.save();
      ctx.strokeStyle = "#38bdf8";
      ctx.lineWidth = 1;
      ctx.setLineDash([2, 2]);
      ctx.beginPath();
      ctx.moveTo(padL, yL);
      ctx.lineTo(padL + plotW, yL);
      ctx.stroke();
      ctx.fillStyle = "#0284c7";
      ctx.fillRect(padL + plotW + 2, yL - 9, padR - 4, 18);
      ctx.fillStyle = "#ffffff";
      ctx.font = "bold 11px monospace";
      ctx.fillText(livePx.toFixed(2), padL + plotW + 6, yL + 4);
      ctx.restore();
    }
  }

  function updateSidePanel(hm, fp, perf, adv, comex, health) {
    if (hm && hm.ok) {
      const va = hm.volume_analysis || {};
      const val = hm.validation || {};
      const ts = hm.trade_setup || {};
      const sa = hm.session_analysis || {};
      const mtf = hm.mtf_matrix || {};
      const sm = ts.entry_state_machine || hm.entry_state_machine || {};

      if ($id("hm-upd")) $id("hm-upd").textContent = `${hm.tf.toUpperCase()} · ${val.data_source || "OANDA/Feed"} · Spread $${val.spread ?? "--"}`;
      if ($id("hm-poc")) $id("hm-poc").textContent = "$" + (hm.poc || "--");
      if ($id("hm-rvol")) $id("hm-rvol").textContent = (va.rvol || "--") + "x (" + (va.anomaly_count || 0) + " spikes)" + (va.volume_estimated ? " [EST]" : "");
      if ($id("hm-vah")) $id("hm-vah").textContent = "$" + (hm.vah || "--");
      if ($id("hm-val")) $id("hm-val").textContent = "$" + (hm.val || "--");

      if ($id("hm-state-pill")) $id("hm-state-pill").textContent = sm.state || "IDLE";
      if ($id("hm-state-next")) $id("hm-state-next").textContent = sm.next_required || "--";

      // 5-Tier AI Decision Pill
      const dec = ts.final_decision || "WAIT FOR DATA";
      const decPill = $id("hm-dec-pill");
      if (decPill) {
        decPill.textContent = dec;
        decPill.className = "hm-dec-pill " + (dec.includes("BUY") ? "BUY" : dec.includes("SELL") ? "SELL" : dec.startsWith("WAIT") ? "WAIT" : "STOP");
      }
      if ($id("hm-conf")) $id("hm-conf").textContent = (ts.setup_confidence ?? 0) + "/100";
      if ($id("hm-bias")) $id("hm-bias").textContent = ts.market_bias || "--";
      if ($id("hm-zone")) $id("hm-zone").textContent = ts.liquidity_zone || "--";
      if ($id("hm-sweep")) $id("hm-sweep").textContent = ts.sweep_status || "--";
      if ($id("hm-abs")) $id("hm-abs").textContent = ts.absorption_status || "--";
      if ($id("hm-cvd-status")) $id("hm-cvd-status").textContent = ts.delta_cvd_status || "UNAVAILABLE";
      if ($id("hm-entry")) $id("hm-entry").textContent = ts.potential_entry_zone ? ("$" + ts.potential_entry_zone) : "--";
      if ($id("hm-sl")) $id("hm-sl").textContent = ts.stop_loss ? ("$" + ts.stop_loss) : "--";
      if ($id("hm-tp")) {
        const t1 = ts.take_profit_1 ? "$" + ts.take_profit_1 : "--";
        const t2 = ts.take_profit_2 ? "$" + ts.take_profit_2 : "--";
        $id("hm-tp").textContent = `${t1} / ${t2}`;
      }
      if ($id("hm-rr")) $id("hm-rr").textContent = ts.risk_to_reward ? (ts.risk_to_reward + "R") : "--";

      const evBox = $id("hm-evidence-list");
      if (evBox) {
        const sups = (ts.supporting_evidence || []).map(x => `<div class="hm-list-item sup">+ ${x}</div>`).join("");
        const miss = (ts.missing_confirmations || ts.conflicting_evidence || []).map(x => `<div class="hm-list-item con">- Missing: ${x}</div>`).join("");
        evBox.innerHTML = (sups + miss) || `<div class="hm-note">No directional conflict reported.</div>`;
      }

      // Multi-Timeframe Alignment Matrix
      if ($id("hm-mtf-sum")) $id("hm-mtf-sum").textContent = mtf.summary || "--";
      const mtfRow = $id("hm-mtf-row");
      if (mtfRow && mtf.timeframes) {
        mtfRow.innerHTML = mtf.timeframes.map(r => {
          const b = r.bias || "UNAVAILABLE";
          const st = r.available ? `${r.tf.toUpperCase()} ${b === "BULLISH" ? "▲" : b === "BEARISH" ? "▼" : "•"}` : `${r.tf.toUpperCase()} N/A`;
          return `<span class="hm-mtf-pill ${b}" title="${r.structure || ""}">${st}</span>`;
        }).join("");
      }

      // Session Analysis
      const sessBox = $id("hm-sess-list");
      if (sessBox && sa.sessions) {
        sessBox.innerHTML = Object.entries(sa.sessions).map(([k, v]) => {
          const rng = v.range != null ? `$${v.low}–$${v.high} (Rng $${v.range}, ${v.rel_tick_vol}x)` : "Pending / No bars";
          return `<div class="hm-list-item"><b>${k}:</b> ${rng}</div>`;
        }).join("");
      }
    }

    // Dedicated Footprint & Volume Nodes Panel
    if (fp) {
      if ($id("hm-fp-pill")) $id("hm-fp-pill").textContent = fp.true_footprint_available ? "L2 TAPE ACTIVE" : "OTC PROXY ONLY";
      if ($id("hm-fp-delta")) $id("hm-fp-delta").textContent = fp.true_footprint_available ? `${fp.delta}` : "Unavailable (No L2 Tape)";
      if ($id("hm-fp-note")) $id("hm-fp-note").textContent = fp.required_feed_note || fp.label || "";
      const nodeBox = $id("hm-fp-nodes");
      if (nodeBox && fp.ok) {
        const hvns = (fp.hvn || []).slice(0, 3).map(h => `$${h.mid} (${Math.round(h.intensity * 100)}%)`).join(", ") || "--";
        const lvns = (fp.lvn || []).slice(0, 3).map(l => `$${l.mid}`).join(", ") || "--";
        nodeBox.innerHTML =
          `<div class="hm-list-item sup"><b>HVN Walls:</b> ${hvns}</div>` +
          `<div class="hm-list-item"><b>LVN Gaps:</b> ${lvns}</div>` +
          `<div class="hm-list-item"><b>Vol Clusters:</b> ${(fp.volume_clusters || []).length} spikes (Total ${fp.total_volume} ticks)</div>`;
      }
    }

    if (perf && perf.overall) {
      const ov = perf.overall;
      const ds = perf.drift_status || "INSUFFICIENT_DATA";
      const pill = $id("hm-drift-pill");
      if (pill) {
        pill.textContent = ds;
        pill.className = "hm-drift-pill " + ds;
      }
      if ($id("hm-pf")) $id("hm-pf").textContent = ov.profit_factor;
      if ($id("hm-win")) $id("hm-win").textContent = ov.win_rate_pct + "%";
      if ($id("hm-exp")) $id("hm-exp").textContent = (ov.expectancy_r >= 0 ? "+" : "") + (ov.expectancy_r || 0) + "R";
      if ($id("hm-avgrr")) $id("hm-avgrr").textContent = (ov.avg_rr || 0) + "R";
      if ($id("hm-totr")) $id("hm-totr").textContent = (ov.total_r >= 0 ? "+" : "") + ov.total_r + "R";
      if ($id("hm-closed")) $id("hm-closed").textContent = ov.total_closed + (ov.sample_reliable ? " trades" : " (<30 small)");

      const psBox = $id("hm-perf-sess");
      if (psBox && perf.by_session) {
        psBox.innerHTML = Object.entries(perf.by_session).map(([k, v]) =>
          `<div class="hm-list-item"><b>${k}:</b> N=${v.n}, Win ${v.win_rate_pct}%, PF ${v.profit_factor}, Exp ${v.expectancy_r >= 0 ? "+" : ""}${v.expectancy_r}R</div>`
        ).join("") + (ov.sample_note ? `<div class="hm-note">${ov.sample_note}</div>` : "");
      }
    }

    // AI Explanation Panel
    const aiBox = $id("hm-ai-exp");
    if (aiBox && hm && hm.trade_setup && hm.trade_setup.ai_explanation) {
      const ex = hm.trade_setup.ai_explanation;
      const confList = (ex.confirmed || []).map(x => `<div class="hm-list-item sup"><b>CONFIRMED:</b> ${x}</div>`).join("");
      const missList = (ex.not_confirmed || []).slice(0, 3).map(x => `<div class="hm-list-item con"><b>MISSING:</b> ${x}</div>`).join("");
      aiBox.innerHTML =
        `<div class="hm-list-item"><b>BIAS:</b> ${ex.market_bias} · <b>DECISION:</b> ${ex.decision}</div>` +
        confList + missList +
        `<div class="hm-list-item"><b>INVALIDATION:</b> ${ex.invalidation}</div>` +
        `<div class="hm-list-item"><b>NEXT ACTION:</b> ${ex.next_action}</div>`;
    }

    // Advanced Desk Engine (Regime, Multi-TF ATR, Calendar, Execution Quality, Integrity, Kill Switch)
    if (adv && adv.ok) {
      const rg = adv.regime || {};
      const atr = adv.multi_tf_atr || {};
      const cal = adv.economic_calendar || {};
      const eq = adv.execution_quality || {};
      const sc = adv.safety_controls || {};

      const eBtn = $id("hm-estop-btn");
      if (eBtn) {
        const on = !!sc.emergency_stop;
        eBtn.classList.toggle("active", on);
        eBtn.textContent = on ? "EMERGENCY STOP: ON (RESUME)" : "Emergency Stop: OFF";
      }

      if ($id("hm-reg-pill")) $id("hm-reg-pill").textContent = rg.label || "--";
      const regBox = $id("hm-reg-box");
      if (regBox) {
        const atrRow = Object.entries(atr.timeframes || {}).map(([tf, d]) =>
          d.available ? `${tf.toUpperCase()}: $${d.atr_pts}` : `${tf.toUpperCase()}: N/A`
        ).join(" · ");
        regBox.innerHTML =
          `<div class="hm-list-item ${rg.block_recommended ? "con" : "sup"}"><b>${rg.regime}</b> (${(rg.reasons || []).join(", ")})</div>` +
          `<div class="hm-list-item"><b>Adaptation:</b> ${rg.adaptation_rule || "--"}</div>` +
          `<div class="hm-list-item"><b>Multi-TF ATR(14):</b> ${atrRow}</div>`;
      }

      if ($id("hm-cal-pill")) $id("hm-cal-pill").textContent = cal.status || "UNAVAILABLE";
      const calBox = $id("hm-cal-list");
      if (calBox) {
        const evs = cal.events || [];
        calBox.innerHTML = evs.length
          ? evs.slice(0, 4).map(ev => `<div class="hm-list-item ${ev.in_blackout_window ? "con" : ""}"><b>${ev.title}</b> (${ev.impact}) · ${ev.time_pkt} (${ev.minutes_until}m)</div>`).join("")
          : `<div class="hm-note">${cal.note || cal.status}</div>`;
      }

      const exBox = $id("hm-exec-box");
      if (exBox) {
        exBox.innerHTML = `<div class="hm-list-item"><b>${eq.connection_health}</b> · ${eq.mode} | Spread $${eq.current_spread ?? "--"} · Avg Slippage $${eq.avg_slippage} · Exec ${eq.executed_count} / Reject ${eq.rejected_count}</div>`;
      }

      const intBox = $id("hm-integrity-list");
      if (intBox && adv.data_integrity) {
        intBox.innerHTML = adv.data_integrity.map(item =>
          `<div class="hm-list-item"><span class="hm-tag ${item.classification}">${item.classification}</span> <b>${item.category}:</b> ${item.reliability} <span style="opacity:0.7;">(${item.timestamp})</span></div>`
        ).join("");
      }
    }

    // Phase 2 Optional COMEX GC Futures Order Flow Panel
    if (comex) {
      if ($id("hm-comex-pill")) $id("hm-comex-pill").textContent = comex.status || "UNAVAILABLE";
      const cBox = $id("hm-comex-box");
      if (cBox) {
        if (!comex.available) {
          cBox.innerHTML =
            `<div class="hm-list-item"><span class="hm-tag UNAVAILABLE">UNAVAILABLE</span> ${comex.reason || "Licensed CME COMEX GC Futures depth/tape required."}</div>` +
            `<div class="hm-note">Missing: Real L2 Heatmap, Bid/Ask Delta, CVD, Stacked Imbalances, Pulling/Stacking, Iceberg orders. Spot XAU $${comex.futures_to_spot_basis?.spot_price ?? "--"}.</div>`;
        } else {
          const basis = comex.futures_to_spot_basis || {};
          cBox.innerHTML =
            `<div class="hm-list-item sup"><b>${comex.feed_provider}:</b> BidVol ${comex.bid_executed_volume} / AskVol ${comex.ask_executed_volume} | Delta ${comex.volume_delta} | CVD ${comex.cvd}</div>` +
            `<div class="hm-list-item"><b>Basis (GC-Spot):</b> $${basis.basis_usd ?? "--"} (${basis.basis_bps ?? "--"} bps) | Large Trades: ${(comex.large_trades || []).length} | Icebergs: ${(comex.iceberg_candidates || []).length}</div>`;
        }
      }
    }

    // System Health & Phase 4 Risk Gate Status
    if (health && health.ok) {
      const eg = health.entry_gates || {};
      const rk = eg.risk || {};
      const feed = health.feed || {};
      const dbh = health.db_health || {};
      const wd = health.scanner_watchdog || {};
      const strm = health.stream_health || {};
      if ($id("hm-health-pill")) {
        $id("hm-health-pill").textContent = `${feed.source_class || feed.overall || "--"} · ${eg.allowed ? "GATES CLEAR" : "BLOCKED"}`;
      }
      const rgBox = $id("hm-risk-gate-box");
      if (rgBox) {
        const blkTxt = (eg.blocked_by || []).length ? `Blocked by: ${eg.blocked_by.join(", ")}` : "All entry gates clear";
        rgBox.innerHTML =
          `<div class="hm-list-item ${eg.allowed ? "sup" : "con"}"><b>Entry Gates (${health.strategy_version || "v4.1"}):</b> ${blkTxt} | Auto-Live: ${eg.auto_real_money_locked ? "LOCKED" : "CHECK"}</div>` +
          `<div class="hm-list-item"><b>Daily R:</b> ${rk.daily_realized_r ?? 0}R / -${rk.max_daily_loss_r ?? 3}R · <b>Weekly R:</b> ${rk.weekly_realized_r ?? 0}R / -${rk.max_weekly_loss_r ?? 5}R · <b>Open Exposure:</b> $${rk.open_exposure_usd ?? 0} / $${rk.max_exposure_usd ?? 30}</div>` +
          `<div class="hm-list-item"><b>DB:</b> ${dbh.healthy ? "HEALTHY" : "ERR"} (${dbh.signals_rows ?? 0} sigs, m${dbh.migrations_applied ?? 0}) · <b>Stream:</b> ${strm.mode || "POLL"} · <b>Scans:</b> ${wd.total_scans ?? 0}</div>`;
      }
    }
  }

  function updateStrategyCard(stratResp, btResp, ftResp, missedResp, diagResp) {
    const box = $id("hm-strat-box");
    const pill = $id("hm-strat-pill");
    if (box) {
      const sel = (stratResp && stratResp.selection) || {};
      const list = (stratResp && stratResp.strategies) || [];
      const prodCnt = list.filter(s => s.qualification_status === "PRODUCTION").length;
      const resCnt = list.filter(s => s.qualification_status === "RESEARCH").length;
      const disCnt = list.filter(s => s.qualification_status === "DISABLED_NO_DATA").length;
      if (pill) pill.textContent = `${prodCnt} PROD · ${resCnt} RES · ${disCnt} DIS`;
      const chosen = sel.selected ? `${sel.selected.name} (${sel.selected.id})` : `WAIT (${(sel.blocking_reasons || [])[0] || "No setup"})`;
      const ftRun = (ftResp && ftResp.runs && ftResp.runs[0]) ? `${ftResp.runs[0].status} (${ftResp.runs[0].trades_count || 0}t)` : "Not run (requires OANDA runtime)";
      const btAvail = (btResp && btResp.available && btResp.report && btResp.report.holdout) ? `Holdout PF ${btResp.report.holdout.pf} (${btResp.report.holdout.total_r}R)` : "Run research/full_historical_validation.py";
      box.innerHTML =
        `<div class="hm-list-item"><b>Selector:</b> ${chosen}</div>` +
        `<div class="hm-list-item"><b>Full Replay Holdout:</b> ${btAvail}</div>` +
        `<div class="hm-list-item"><b>Live Forward Test:</b> ${ftRun}</div>`;
    }

    const msBox = $id("hm-multi-strat-box");
    if (msBox && stratResp && stratResp.strategy_statuses) {
      msBox.innerHTML = Object.entries(stratResp.strategy_statuses).map(([name, st]) => {
        const cls = st.status === "APPROVED" ? "sup" : (st.status === "REJECTED" ? "con" : "");
        const rsn = (st.reasons || []).slice(0, 1).join("; ") || "--";
        return `<div class="hm-list-item ${cls}"><b>${name}</b> [${st.status}]: ${rsn}</div>`;
      }).join("");
    }

    const mBox = $id("hm-missed-box");
    const mPill = $id("hm-missed-pill");
    if (mBox && missedResp && missedResp.ok) {
      if (mPill) mPill.textContent = `Avoided ${missedResp.avoided_losers ?? 0} · Missed ${missedResp.missed_winners ?? 0}`;
      const prec = missedResp.filter_precision_pct != null ? `${missedResp.filter_precision_pct}% justified` : "Collecting outcomes";
      const items = (missedResp.recent_items || []).slice(0, 3).map(it =>
        `<div class="hm-list-item"><b>${it.side} ${it.strategy}</b> (${it.status}, MFE ${it.mfe_r}R / MAE ${it.mae_r}R): ${(it.rejection_reasons || []).slice(0, 1).join("")}</div>`
      ).join("");
      mBox.innerHTML =
        `<div class="hm-list-item"><b>Tracked:</b> ${missedResp.total_tracked} · <b>Filter Precision:</b> ${prec}</div>` +
        `<div class="hm-list-item"><b>Pending:</b> ${missedResp.pending_entry ?? 0} · <b>Expired Unfilled:</b> ${missedResp.expired_unfilled ?? 0} · <b>Ambiguous:</b> ${missedResp.ambiguous ?? 0} · <b>Pre-Invalid:</b> ${missedResp.invalidated_before_entry ?? 0}</div>` +
        (items || `<div class="hm-note">${missedResp.note}</div>`);
    }

    const dBox = $id("hm-diag-box");
    const dPill = $id("hm-diag-pill");
    if (dBox && diagResp && diagResp.ok) {
      if (dPill) dPill.textContent = `${diagResp.executable_running_count ?? 0} RUNNING · ${diagResp.qualified_production_count ?? 0} QUAL`;
      const execRows = (diagResp.strategies || []).filter(s => s.executable || s.qualification_status === "DISABLED_NO_DATA");
      dBox.innerHTML = execRows.slice(0, 10).map(s => {
        const badge = s.running ? (s.qualification_status === "PRODUCTION" ? "PROD·RUN" : "RES·RUN") : s.qualification_status;
        const hm = s.historical_metrics || {};
        const histTxt = (hm.n != null && hm.n > 0) ? `Hist N=${hm.n} PF=${hm.pf ?? "--"} (${s.historical_signal_freq_per_day ?? "--"}/d)` : "Hist: Pending/0";
        const liveTxt = `Live=${(s.live_metrics && s.live_metrics.journal_signals) ?? 0}`;
        const candTxt = s.current_candidate ? `<b>CAND ${s.current_candidate.side} @ ${s.current_candidate.entry}</b>` : `Stage=${s.confirmation_stage}`;
        return `<div class="hm-list-item"><b>${s.strategy_id}</b> v${s.version} [${badge}] · ${candTxt}<br/><span class="hm-note">${s.exact_rejection_reason} | ${histTxt} | ${liveTxt}</span></div>`;
      }).join("");
    }
  }

  // Each panel is independent: an optional feed or slow report must not blank the chart.
  let refreshGeneration = 0;
  let activeRefresh = null;
  let lastDataTf = null;
  async function refreshHeatmap() {
    const tf = currentTf;
    if (activeRefresh && activeRefresh.tf === tf) return;
    if (activeRefresh) activeRefresh.controller.abort();
    const controller = new AbortController();
    const generation = ++refreshGeneration;
    activeRefresh = { tf, controller };
    const errors = [];
    const current = () => generation === refreshGeneration && currentTf === tf;
    const showStatus = () => {
      if (!current() || !$id("hm-upd")) return;
      const label = lastDataTf === tf && lastData
        ? tf.toUpperCase() + " · " + (errors.includes("heatmap") ? "LAST SNAPSHOT (not refreshed) · " : "") + (lastData.validation?.data_source || "Feed")
        : tf.toUpperCase() + " · Loading / unavailable";
      $id("hm-upd").textContent = label + (errors.length ? " · Unavailable: " + errors.join(", ") : "");
    };
    async function get(url, label) {
      const req = new AbortController();
      const abort = () => req.abort();
      controller.signal.addEventListener("abort", abort, { once: true });
      const timeout = setTimeout(abort, 8000);
      try {
        const res = await fetch(url, { signal: req.signal });
        if (!res.ok) throw new Error("HTTP " + res.status);
        const value = await res.json();
        if (!value || typeof value !== "object") throw new Error("Invalid payload");
        return value;
      } catch (e) {
        if (current()) { errors.push(label); showStatus(); }
        return null;
      } finally {
        clearTimeout(timeout);
        controller.signal.removeEventListener("abort", abort);
      }
    }
    if (lastDataTf !== tf) {
      lastData = null;
      const canvas = $id("hm-canvas");
      if (canvas) canvas.getContext("2d").clearRect(0, 0, canvas.width, canvas.height);
    }
    showStatus();
    try {
      const chart = get("/api/heatmap?tf=" + encodeURIComponent(tf), "heatmap").then(hm => {
        if (!current()) return;
        if (hm?.ok && hm.candles?.length) {
          lastData = hm;
          lastDataTf = tf;
          renderCanvas(hm);
          updateSidePanel(hm, null, null, null, null, null);
        } else {
          if (!errors.includes("heatmap")) errors.push("heatmap");
        }
        showStatus();
      });
      const side = [
        ["/api/footprint?tf=" + encodeURIComponent(tf), "footprint", 1],
        ["/api/performance", "performance", 2],
        ["/api/advanced_desk", "advanced desk", 3],
        ["/api/comex_orderflow", "COMEX", 4],
        ["/api/system_health", "health", 5],
      ].map(([url, label, slot]) => get(url, label).then(data => {
        if (!current() || !data) return;
        const args = Array(6).fill(null);
        args[slot] = data;
        updateSidePanel(...args);
      }));
      const strategyUrls = ["/api/strategies", "/api/backtest_reports", "/api/forward_test", "/api/missed_opportunities", "/api/strategy_diagnostics"];
      const strategy = Promise.all(strategyUrls.map(url => get(url, url.split("/").pop()))).then(values => {
        if (current()) updateStrategyCard(...values);
      });
      const jobs = await Promise.allSettled([chart, ...side, strategy]);
      if (current() && jobs.some(job => job.status === "rejected")) errors.push("panel rendering");
      showStatus();
    } finally {
      if (current()) activeRefresh = null;
    }
  }

  window.toggleEmergencyStop = async function () {
    const eBtn = $id("hm-estop-btn");
    if (eBtn && eBtn.disabled) return;
    try {
      const currentlyOn = eBtn && eBtn.classList.contains("active");
      let payload = {};
      if (currentlyOn) {
        if (!window.confirm("Confirm safe recovery? Verify news/spread/limits are clear before resuming signals.")) {
          return;
        }
        payload = { enabled: false, confirm_recovery: true, reason: "Manual confirmed UI recovery" };
      } else {
        payload = { enabled: true, reason: "Manual Emergency Stop activated via UI" };
      }
      if (eBtn) eBtn.disabled = true;
      const res = await fetch("/api/emergency_stop", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (res.ok) {
        const d = await res.json().catch(() => null);
        const on = !!(d && d.safety_controls && d.safety_controls.emergency_stop);
        if (eBtn) {
          eBtn.classList.toggle("active", on);
          eBtn.textContent = on ? "EMERGENCY STOP: ON (RESUME)" : "Emergency Stop: OFF";
        }
        refreshHeatmap(true);
      }
    } catch (e) {
    } finally {
      if (eBtn) eBtn.disabled = false;
    }
  };

  function bindEvents() {
    document.querySelectorAll(".hm-tf-btn").forEach(btn => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".hm-tf-btn").forEach(b => b.classList.remove("active"));
        btn.classList.add("active");
        currentTf = btn.dataset.tf || "15m";
        refreshHeatmap();
      });
    });

    document.querySelectorAll("#view-heatmap input[data-hm-layer]").forEach(cb => {
      cb.addEventListener("change", () => {
        layers[cb.dataset.hmLayer] = cb.checked;
        if (lastData) renderCanvas(lastData);
      });
    });

    window.addEventListener("resize", () => {
      if (isHeatmapActive() && lastData) renderCanvas(lastData);
    });
  }

  function startLoop() {
    if (timerId) return;
    timerId = setInterval(() => {
      if (isHeatmapActive()) refreshHeatmap();
    }, 15000);
  }

  document.addEventListener("DOMContentLoaded", () => {
    bindEvents();
    startLoop();
  });

  window.renderHeatmapView = function (force) {
    if (force || !lastData) refreshHeatmap();
    else renderCanvas(lastData);
  };
})();
