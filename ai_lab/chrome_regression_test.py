"""
Real Chrome Browser Regression Suite for Gold Desk (:5045) & AI Control Center (:5046).
Uses Playwright with installed Google Chrome (`channel="chrome"`), captures console/page/network
errors, exercises all tabs, buttons, timeframes, overlays, viewports (1920x1080, 1366x768, 1024x768),
verifies non-blank canvases & non-overlapping grids, and saves screenshots to
`ai_lab/final_results/screenshots/`.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

AI_LAB_DIR = Path(__file__).resolve().parent
SHOTS_DIR = AI_LAB_DIR / "final_results" / "screenshots"
REPORT_JSON = AI_LAB_DIR / "final_results" / "chrome_regression_report.json"


def _canvas_non_blank(page, selector: str) -> dict:
    return page.evaluate(
        """(sel) => {
            const c = document.querySelector(sel);
            if (!c) return { exists: false, width: 0, height: 0, non_bg_pixels: 0 };
            const r = c.getBoundingClientRect();
            const w = c.width || 0, h = c.height || 0;
            if (w <= 0 || h <= 0) return { exists: true, width: w, height: h, cssW: r.width, cssH: r.height, non_bg_pixels: 0 };
            const ctx = c.getContext('2d');
            if (!ctx) return { exists: true, width: w, height: h, cssW: r.width, cssH: r.height, non_bg_pixels: -1 };
            const data = ctx.getImageData(0, 0, Math.min(w, 400), Math.min(h, 400)).data;
            let distinct = new Set();
            let nonDark = 0;
            for (let i = 0; i < data.length; i += 16) {
                const key = (data[i] >> 3) + ',' + (data[i+1] >> 3) + ',' + (data[i+2] >> 3) + ',' + (data[i+3] >> 3);
                distinct.add(key);
                if (data[i+3] > 0 && (data[i] > 20 || data[i+1] > 20 || data[i+2] > 25)) nonDark++;
            }
            return {
                exists: true,
                width: w,
                height: h,
                cssW: Math.round(r.width),
                cssH: Math.round(r.height),
                distinct_buckets: distinct.size,
                non_dark_samples: nonDark
            };
        }""",
        selector,
    )


def _check_layout(page, label: str) -> dict:
    return page.evaluate(
        """(label) => {
            const vw = window.innerWidth, vh = window.innerHeight;
            const docOverflowX = document.documentElement.scrollWidth > vw + 1;
            const rectOf = (sel) => {
                const el = document.querySelector(sel);
                if (!el) return null;
                const r = el.getBoundingClientRect();
                const cs = getComputedStyle(el);
                return {
                    visible: cs.display !== 'none' && cs.visibility !== 'hidden' && r.width > 0 && r.height > 0,
                    x: Math.round(r.left), y: Math.round(r.top),
                    right: Math.round(r.right), bottom: Math.round(r.bottom),
                    w: Math.round(r.width), h: Math.round(r.height),
                };
            };
            const hdrSym = rectOf('.hdr-sym');
            const hdrRight = rectOf('.hdr-right');
            const policy = rectOf('#policy-bar');
            const telemetry = rectOf('#telemetry-bar');
            const hdrOverlap = !!(hdrSym && hdrRight && hdrSym.right > hdrRight.x + 1);
            const hdrOverflowRight = !!(hdrRight && hdrRight.right > vw + 1);
            return {
                label,
                viewport: [vw, vh],
                docOverflowX,
                hdrOverlap,
                hdrOverflowRight,
                policyVisible: !!(policy && policy.visible),
                telemetryVisible: !!(telemetry && telemetry.visible),
                policyRect: policy,
                telemetryRect: telemetry,
                hdrSymRect: hdrSym,
                hdrRightRect: hdrRight,
            };
        }""",
        label,
    )


def run_suite() -> dict:
    SHOTS_DIR.mkdir(parents=True, exist_ok=True)
    report: dict = {
        "gold_desk_url": "http://127.0.0.1:5045",
        "ai_center_url": "http://127.0.0.1:5046",
        "checks": {},
        "layout_checks": [],
        "console_errors_local": [],
        "console_errors_3p": [],
        "page_errors": [],
        "network_errors_local": [],
        "network_errors_3p": [],
        "screenshots": [],
    }

    def _classify_url(url: str) -> bool:
        return url.startswith("http://127.0.0.1") or url.startswith("http://localhost")

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        context = browser.new_context(viewport={"width": 1920, "height": 1080})
        page = context.new_page()

        def on_console(msg):
            if msg.type == "error":
                loc = msg.location.get("url", "") if msg.location else ""
                entry = {"text": msg.text, "url": loc}
                if not loc or _classify_url(loc):
                    report["console_errors_local"].append(entry)
                else:
                    report["console_errors_3p"].append(entry)

        def on_pageerror(err):
            report["page_errors"].append(str(err))

        def on_response(resp):
            if resp.status >= 400:
                entry = {"status": resp.status, "url": resp.url}
                if _classify_url(resp.url):
                    report["network_errors_local"].append(entry)
                else:
                    report["network_errors_3p"].append(entry)

        page.on("console", on_console)
        page.on("pageerror", on_pageerror)
        page.on("response", on_response)
        page.on("dialog", lambda d: d.accept())

        # ---------------- GOLD DESK (:5045) ----------------
        page.goto("http://127.0.0.1:5045", wait_until="domcontentloaded", timeout=20000)
        page.wait_for_timeout(3500)

        # Header, Policy, Telemetry checks
        hdr_info = page.evaluate(
            """() => ({
                prodConfig: document.getElementById('badge-prod-config')?.textContent?.trim(),
                realMoney: document.getElementById('badge-real-money-lock')?.textContent?.trim(),
                provider: document.getElementById('tele-provider')?.textContent?.trim(),
                market: document.getElementById('tele-mkt-state')?.textContent?.trim(),
                quoteUtc: document.getElementById('tele-quote-utc')?.textContent?.trim(),
                closedM5: document.getElementById('tele-candle')?.textContent?.trim(),
                autoText: document.getElementById('auto-status-text')?.textContent?.trim(),
            })"""
        )
        report["checks"]["header_telemetry"] = hdr_info
        report["layout_checks"].append(_check_layout(page, "chart_tv_1920"))

        # Scan Now button
        page.click("#btn-scan-now")
        page.wait_for_timeout(1200)
        report["checks"]["scan_now_clicked"] = True

        # AUTO toggle ON then OFF
        page.click("#btn-auto-trade")
        page.wait_for_timeout(500)
        auto_mid = page.text_content("#auto-status-text")
        page.click("#btn-auto-trade")
        page.wait_for_timeout(500)
        auto_end = page.text_content("#auto-status-text")
        report["checks"]["auto_toggle"] = {"mid": auto_mid, "end": auto_end}

        # Switch to SMC Chart
        page.click("#tab-btn-smc")
        page.wait_for_timeout(2000)
        tf_results = {}
        for tf in ["1m", "5m", "15m", "1H", "4H", "D"]:
            page.click(f'#smc-tf button[data-tf="{tf}"]')
            page.wait_for_timeout(700)
            tf_results[tf] = _canvas_non_blank(page, "#smc-overlay")
        # Return to 15m
        page.click('#smc-tf button[data-tf="15m"]')
        page.wait_for_timeout(900)
        report["checks"]["smc_timeframes"] = tf_results

        # Lightweight Charts canvas check
        lwc_canvas = _canvas_non_blank(page, "#smc-chart canvas")
        report["checks"]["smc_lwc_canvas"] = lwc_canvas

        # Indicators popover
        page.click("#ind-btn")
        page.wait_for_timeout(300)
        pop_open = page.evaluate("document.getElementById('smc-toggles').classList.contains('open')")
        for k in ["channel", "pd", "poc"]:
            page.click(f'#smc-toggles input[data-k="{k}"]')
            page.wait_for_timeout(150)
        page.click("#ind-btn")
        page.wait_for_timeout(300)
        report["checks"]["smc_indicators_popover"] = {"opened": pop_open}

        # Details button
        page.click("#smc-plan-btn")
        page.wait_for_timeout(300)
        plan_visible = page.evaluate("getComputedStyle(document.getElementById('smc-plan-panel')).display !== 'none'")
        report["checks"]["smc_details_toggle"] = plan_visible
        # Close plan panel so chart screenshot is clean
        if plan_visible:
            page.click("#smc-plan-btn")
            page.wait_for_timeout(200)

        p1 = str(SHOTS_DIR / "01_main_smc_chart_1920.png")
        page.screenshot(path=p1)
        report["screenshots"].append(p1)

        # Bottom Dock tabs + collapse/expand
        dock_res = {}
        for dt in ["positions", "journal", "orderflow", "agent-comms", "logs"]:
            page.click(f'.dock-tab[data-dock="{dt}"]')
            page.wait_for_timeout(350)
            active = page.evaluate(f"document.getElementById('dock-{dt}').classList.contains('active')")
            extra = {}
            if dt == "orderflow":
                extra["of_profile"] = _canvas_non_blank(page, "#of-profile")
                extra["of_cvd"] = _canvas_non_blank(page, "#of-cvd")
            dock_res[dt] = {"active": active, **extra}
        page.click('.dock-tab[data-dock="positions"]')
        page.click("#dock-collapse")
        page.wait_for_timeout(250)
        collapsed = page.evaluate("document.querySelector('.term').classList.contains('dock-min')")
        page.click("#dock-collapse")
        page.wait_for_timeout(250)
        expanded = not page.evaluate("document.querySelector('.term').classList.contains('dock-min')")
        report["checks"]["dock"] = {"tabs": dock_res, "collapsed": collapsed, "re_expanded": expanded}

        # Agents / Diagnostics view
        page.click('.nav-btn[data-view="diag"]')
        page.wait_for_timeout(700)
        page.click("#tab-sell")
        page.wait_for_timeout(250)
        sell_txt = page.text_content("#audit-decision-text")
        page.click("#tab-buy")
        page.wait_for_timeout(250)
        buy_txt = page.text_content("#audit-decision-text")
        report["checks"]["diag_view"] = {"buy_banner": (buy_txt or "")[:120], "sell_banner": (sell_txt or "")[:120]}
        report["layout_checks"].append(_check_layout(page, "diag_1920"))
        p2 = str(SHOTS_DIR / "02_agents_diagnostics_1920.png")
        page.screenshot(path=p2)
        report["screenshots"].append(p2)

        # Floor view (Studio 1920x1080)
        page.click('.nav-btn[data-view="floor"]')
        page.wait_for_timeout(800)
        try:
            page.click('.fl-side-btn[data-side="BUY"]', timeout=5000)
        except Exception as exc:
            dbg = page.evaluate("""() => {
                const b = document.querySelector('.fl-side-btn[data-side="BUY"]');
                const r = b ? b.getBoundingClientRect() : null;
                const hit = r ? document.elementFromPoint(r.left + r.width/2, r.top + r.height/2) : null;
                return {
                    termClass: document.querySelector('.term')?.className,
                    activeView: document.querySelector('.view.active')?.id,
                    btnRect: r ? {x:r.left,y:r.top,w:r.width,h:r.height} : null,
                    hit: hit ? hit.outerHTML.slice(0, 180) : null,
                    scrollX: window.scrollX, scrollY: window.scrollY,
                    docScrollLeft: document.documentElement.scrollLeft,
                    docScrollTop: document.documentElement.scrollTop,
                    termScrollLeft: document.querySelector('.term')?.scrollLeft,
                };
            }""")
            page.screenshot(path=str(SHOTS_DIR / "DEBUG_floor_fail.png"))
            raise RuntimeError(f"Floor BUY click failed: {exc} | DEBUG={json.dumps(dbg)}")
        page.wait_for_timeout(250)
        page.click('.fl-side-btn[data-side="SELL"]')
        page.wait_for_timeout(250)
        # Click agent desks & landmark
        insp_updates = {}
        for eid in ["SENTINEL", "SCOUT", "COMMANDER"]:
            clicked = page.evaluate(
                """(id) => {
                    const node = document.querySelector(`[data-agent-id="${id}"], [data-id="${id}"]`);
                    if (node) { node.dispatchEvent(new MouseEvent('click', {bubbles:true})); return true; }
                    return false;
                }""",
                eid,
            )
            page.wait_for_timeout(200)
            insp_txt = page.text_content("#floor-inspector") or ""
            insp_updates[eid] = {"clicked": clicked, "inspector_len": len(insp_txt.strip()), "title": page.text_content(".fl-ins-title")}
        page.click('.fl-landmark-pill:has-text("Market Vault")')
        page.wait_for_timeout(200)
        insp_updates["VAULT"] = {
            "clicked": True,
            "inspector_len": len((page.text_content("#floor-inspector") or "").strip()),
            "title": page.text_content(".fl-ins-title"),
        }
        # Leave COMMANDER open for screenshot
        page.evaluate("""() => {
            const node = document.querySelector('[data-id="COMMANDER"]');
            if (node) node.dispatchEvent(new MouseEvent('click', {bubbles:true}));
        }""")
        page.wait_for_timeout(200)
        floor_layout_1920 = _check_layout(page, "floor_studio_1920")
        report["layout_checks"].append(floor_layout_1920)
        report["checks"]["floor"] = {"inspector": insp_updates}
        p3 = str(SHOTS_DIR / "03_floor_studio_1920.png")
        page.screenshot(path=p3)
        report["screenshots"].append(p3)

        # Floor Dark mode @ 1366x768
        page.click('.fl-theme-btn[data-theme="dark"]')
        page.set_viewport_size({"width": 1366, "height": 768})
        page.wait_for_timeout(600)
        report["layout_checks"].append(_check_layout(page, "floor_dark_1366"))
        p4 = str(SHOTS_DIR / "04_floor_dark_1366.png")
        page.screenshot(path=p4)
        report["screenshots"].append(p4)
        # Restore Studio light mode
        page.click('.fl-theme-btn[data-theme="light"]')
        page.set_viewport_size({"width": 1920, "height": 1080})
        page.wait_for_timeout(400)

        # Heatmap view @ 1920x1080
        page.click('.nav-btn[data-view="heatmap"]')
        page.wait_for_timeout(2500)
        hm_tfs = {}
        for tf in ["1m", "5m", "15m", "30m", "1h", "4h", "d"]:
            page.click(f'.hm-tf-btn[data-tf="{tf}"]')
            page.wait_for_timeout(700)
            hm_tfs[tf] = _canvas_non_blank(page, "#hm-canvas")
        page.click('.hm-tf-btn[data-tf="15m"]')
        page.wait_for_timeout(900)

        # Toggle all 7 layer checkboxes off and back on
        layer_names = ["heat", "spikes", "sweeps", "absorptions", "ema", "vwap", "walls"]
        for ln in layer_names:
            page.click(f'input[data-hm-layer="{ln}"]')
            page.wait_for_timeout(120)
            page.click(f'input[data-hm-layer="{ln}"]')
            page.wait_for_timeout(120)

        # Refresh button
        page.click('#view-heatmap button:has-text("Refresh")')
        page.wait_for_timeout(900)

        # Emergency Stop ON then OFF (must leave OFF!)
        page.click("#hm-estop-btn")
        page.wait_for_timeout(500)
        estop_mid = page.text_content("#hm-estop-btn")
        page.click("#hm-estop-btn")
        page.wait_for_timeout(500)
        estop_end = page.text_content("#hm-estop-btn")

        hm_upd = page.text_content("#hm-upd")
        report["checks"]["heatmap"] = {
            "timeframes": hm_tfs,
            "layers_toggled": layer_names,
            "estop": {"mid": estop_mid, "end": estop_end},
            "status_text": hm_upd,
        }
        report["layout_checks"].append(_check_layout(page, "heatmap_1920"))
        p5 = str(SHOTS_DIR / "05_heatmap_15m_1920.png")
        page.screenshot(path=p5)
        report["screenshots"].append(p5)

        # Heatmap @ 1366x768
        page.set_viewport_size({"width": 1366, "height": 768})
        page.wait_for_timeout(800)
        report["layout_checks"].append(_check_layout(page, "heatmap_1366"))
        p6 = str(SHOTS_DIR / "06_heatmap_1366.png")
        page.screenshot(path=p6)
        report["screenshots"].append(p6)

        # Settings view @ 1920x1080
        page.set_viewport_size({"width": 1920, "height": 1080})
        page.click('.nav-btn[data-view="settings"]')
        page.wait_for_timeout(500)
        settings_info = page.evaluate(
            """() => ({
                prodCfg: document.getElementById('settings-prod-config')?.textContent?.trim(),
                mode: document.getElementById('mode-selector')?.value,
                options: Array.from(document.getElementById('mode-selector')?.options || []).map(o => o.value),
            })"""
        )
        page.click('button:has-text("Test sound")')
        page.wait_for_timeout(200)
        page.click('button:has-text("Show demo signal")')
        page.wait_for_timeout(1200)
        demo_shown = page.evaluate("getComputedStyle(document.getElementById('signal-approved')).display !== 'none'")
        p7 = str(SHOTS_DIR / "07_settings_1920.png")
        page.screenshot(path=p7)
        report["screenshots"].append(p7)
        if demo_shown:
            page.click('button:has-text("Dismiss")')
            page.wait_for_timeout(300)
        # Restore Biquote mode and AUTO OFF after demo preview check
        page.evaluate("""async () => {
            await fetch('/api/set_mode', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({mode:'biquote'})});
            const st = await fetch('/api/status').then(r=>r.json());
            if (st.auto_execution) await fetch('/api/toggle_auto_exec', {method:'POST'});
        }""")
        page.wait_for_timeout(1000)
        report["checks"]["settings"] = {
            **settings_info,
            "demo_signal_card_shown_under_scalper_only": demo_shown,
            "note": "Under frozen SCALPER_ONLY policy, Track A bull_setup preview is non-actionable so signal-approved stays hidden.",
        }
        report["layout_checks"].append(_check_layout(page, "settings_1920"))

        # Responsive 1024x768 on SMC Chart
        page.click('.nav-btn[data-view="chart"]')
        page.set_viewport_size({"width": 1024, "height": 768})
        page.wait_for_timeout(900)
        report["layout_checks"].append(_check_layout(page, "smc_chart_1024"))
        p9 = str(SHOTS_DIR / "09_responsive_1024.png")
        page.screenshot(path=p9)
        report["screenshots"].append(p9)

        # ---------------- AI CONTROL CENTER (:5046) ----------------
        page.set_viewport_size({"width": 1920, "height": 1080})
        page.goto("http://127.0.0.1:5046", wait_until="domcontentloaded", timeout=20000)
        page.wait_for_function(
            "() => (document.getElementById('pill-updated')?.textContent || '').startsWith('Sync ')",
            timeout=15000,
        )
        page.wait_for_timeout(400)
        ai_info = page.evaluate(
            """() => {
                const cards = Array.from(document.querySelectorAll('.card'));
                const bodyText = document.body.innerText || '';
                return {
                    pillAi: document.getElementById('pill-ai')?.textContent?.trim(),
                    pillRam: document.getElementById('pill-ram')?.textContent?.trim(),
                    pillUpdated: document.getElementById('pill-updated')?.textContent?.trim(),
                    cardCount: cards.length,
                    hasUndefined: /\\bundefined\\b/i.test(bodyText),
                    hasNaN: /\\bNaN\\b/.test(bodyText),
                    overflow1920: document.documentElement.scrollWidth > window.innerWidth + 1,
                };
            }"""
        )
        p8 = str(SHOTS_DIR / "08_ai_control_center_1920.png")
        page.screenshot(path=p8)
        report["screenshots"].append(p8)

        page.set_viewport_size({"width": 1366, "height": 768})
        page.wait_for_timeout(500)
        ai_overflow_1366 = page.evaluate("document.documentElement.scrollWidth > window.innerWidth + 1")
        ai_info["overflow1366"] = ai_overflow_1366
        report["checks"]["ai_control_center"] = ai_info

        browser.close()

    REPORT_JSON.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    res = run_suite()
    print(json.dumps({
        "local_console_errors": res["console_errors_local"],
        "3p_console_errors_count": len(res["console_errors_3p"]),
        "page_errors": res["page_errors"],
        "local_network_errors": res["network_errors_local"],
        "layout_issues": [x for x in res["layout_checks"] if x["docOverflowX"] or x["hdrOverlap"] or x["hdrOverflowRight"] or not x["policyVisible"] or not x["telemetryVisible"]],
        "screenshots_count": len(res["screenshots"]),
        "ai_control_center": res["checks"]["ai_control_center"],
        "smc_lwc_canvas": res["checks"]["smc_lwc_canvas"],
        "heatmap_15m": res["checks"]["heatmap"]["timeframes"]["15m"],
        "floor_inspector": res["checks"]["floor"]["inspector"],
    }, indent=2))
