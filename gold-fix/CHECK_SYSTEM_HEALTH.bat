@echo off
setlocal EnableDelayedExpansion
title Gold Desk System Health Check
cd /d "%~dp0"
echo ============================================================
echo   GOLD DESK SYSTEM HEALTH CHECK
echo ============================================================
python -c "import urllib.request, json; h=json.loads(urllib.request.urlopen('http://127.0.0.1:5045/api/system_health', timeout=5).read().decode()); st=json.loads(urllib.request.urlopen('http://127.0.0.1:5045/api/status', timeout=5).read().decode()); pt=h.get('provider_telemetry') or st.get('provider_telemetry') or {}; print(json.dumps({'ok': h.get('ok'), 'production_config': h.get('production_config'), 'strategy_version': h.get('strategy_version'), 'frozen': h.get('strategy_version_frozen'), 'environment_label': st.get('environment_label'), 'feed': h.get('feed'), 'provider_telemetry': {'provider': pt.get('provider'), 'symbol': pt.get('symbol'), 'bid': pt.get('bid'), 'ask': pt.get('ask'), 'spread': pt.get('spread'), 'quote_age_sec': pt.get('quote_age_sec'), 'market_state': pt.get('market_state'), 'transport_mode': pt.get('transport_mode'), 'connection_status': pt.get('connection_status'), 'data_quality_ok': pt.get('data_quality_ok')}, 'entry_gates': {'allowed': (h.get('entry_gates') or {}).get('allowed'), 'blocked_by': (h.get('entry_gates') or {}).get('blocked_by'), 'auto_real_money_locked': (h.get('entry_gates') or {}).get('auto_real_money_locked')}, 'scanner_watchdog': h.get('scanner_watchdog')}, indent=2))"
if !ERRORLEVEL! NEQ 0 (
    echo [WARN] Dashboard server not reachable at http://127.0.0.1:5045
    exit /b 1
)
exit /b 0
