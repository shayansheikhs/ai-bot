# BIQUOTE API VERIFICATION REPORT

- **Generated (UTC):** `2026-12-03T22:54:40Z`
- **Official Base URL:** `https://biquote.io`
- **Documentation Verified:** `https://biquote.io/docs/`, `https://biquote.io/swagger/v1/swagger.json`, `https://biquote.io/terms.html`

## 1. Access, Licensing & Operational Constraints (Verified From Live Docs & Terms)
- **Free Access & Auth:** Public read endpoints require **no API key, no signup, no paid subscription** (CORS open).
- **Rate Limits:** **15,000 requests/min per IP** on anonymous REST calls (fixed 1-minute window; HTTP `429` returns `Retry-After`, `X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-RateLimit-Reset`).
- **WebSocket Streaming:** SignalR Hub at `POST /hubs/tick/negotiate` -> `wss://biquote.io/hubs/tick` supports `Subscribe([symbols])` -> `ReceiveTick` + `ReceiveSubscriptionState`, and **is not counted against REST rate limits**.
- **Bot Scanning & Local Caching Legality (`terms.html`):** Explicitly permits using Biquote data in bots/dashboards, caching/storing OHLC bars and quotes internally, and deriving trading signals (prohibits reselling the raw feed or presenting indicative quotes as exchange-licensed rates).
- **Pakistan Accessibility:** Verified directly reachable over HTTPS/WSS from local workstation in Pakistan (`140–470 ms` REST latency).
- **Economic Calendar:** `GET /api/calendar`, `/api/calendar/upcoming`, `/api/calendar/countries`, `/api/calendar/{eventId}/history` available (`Nonfarm Payrolls`, `Unemployment Rate`, etc.).
- **Upstream Gold Source & Market Hours:** `XAUUSD` (`Exchange: OTC`, `Source: ScoreCM.com`). Stops quoting during daily maintenance/rollover breaks (~21:58–23:00 UTC) and weekends. Returns HTTP `200` with `marketState: "closed"` + `stale: true` (or HTTP `404` when `allowStale=false` and age > 5m). Symbol metadata reports `hasData: false` during closed period even while cached/last quotes & OHLC remain queryable.
- **Symbol Format Nuance:** `XAUUSD` returns HTTP `200`; `XAU_USD` returns HTTP `404` -> adapter normalizes `XAU_USD` / `XAU/USD` -> `XAUUSD`.

## 2. Executed Requests Summary
| Label | Method | Status | Latency (ms) | URL |
|---|---|---:|---:|---|
| `health` | `GET` | `200` | 567.36 | `https://biquote.io/health` |
| `xauusd_tick` | `GET` | `200` | 192.21 | `https://biquote.io/api/XAUUSD` |
| `xauusd_strict_live` | `GET` | `404` | 185.17 | `https://biquote.io/api/XAUUSD?allowStale=false` |
| `xau_usd_unnormalized` | `GET` | `404` | 157.06 | `https://biquote.io/api/XAU_USD` |
| `xauusd_symbol_meta` | `GET` | `200` | 186.15 | `https://biquote.io/api/symbols/XAUUSD` |
| `symbols_search_gold` | `GET` | `200` | 149.74 | `https://biquote.io/api/symbols/search?q=gold` |
| `active_symbols` | `GET` | `200` | 438.0 | `https://biquote.io/api/active` |
| `calendar_upcoming_high` | `GET` | `200` | 186.0 | `https://biquote.io/api/calendar/upcoming?limit=5&importance=high` |
| `xauusd_ohlc_5m_10` | `GET` | `200` | 141.61 | `https://biquote.io/api/XAUUSD/ohlc?interval=5m&limit=10` |
| `swagger_openapi` | `GET` | `200` | 164.2 | `https://biquote.io/swagger/v1/swagger.json` |
| `terms_of_use` | `GET` | `200` | 150.04 | `https://biquote.io/terms.html` |
| `signalr_negotiate` | `POST` | `200` | 154.5 | `https://biquote.io/hubs/tick/negotiate?negotiateVersion=1` |

## 3. Sanitized Endpoint Payloads
### `health` (`HTTP 200`)
```json
{
  "status": "healthy",
  "timestamp": "2026-12-03T22:54:33.219081Z",
  "redis": {
    "connected": true,
    "endpoints": [
      "Unspecified/redis:6379"
    ]
  },
  "signalR": {
    "connectionCount": 480,
    "topSymbolSubscriptions": {
      "XAUUSD": 325,
      "EURUSD": 218,
      "USDJPY": 206,
      "GBPUSD": 193,
      "AUDUSD": 168,
      "XAGUSD": 167,
      "USDCHF": 151,
      "USDCAD": 148,
      "NZDUSD": 127,
      "USOIL": 123
    }
  }
}
```

### `xauusd_tick` (`HTTP 200`)
```json
{
  "symbol": "XAUUSD",
  "bid": 3733.352,
  "ask": 3733.492,
  "last": 0.0,
  "volume": 0,
  "timestamp": "2026-12-03T21:57:55Z",
  "source": "ScoreCM.com",
  "exchange": "OTC",
  "high": 3778.072,
  "low": 3637.583,
  "direction": "DOWN",
  "dayDiffPercent": 3.8409,
  "description": "Gold vs US Dollar",
  "time": "2026.12.03 21:57:55",
  "spread": 0.14,
  "mid": 3733.422,
  "stale": true,
  "quoteAgeSeconds": 3398,
  "marketState": "closed",
  "lastQuoteAt": "2026-12-03T21:57:55Z"
}
```

### `xauusd_strict_live` (`HTTP 404`)
```json
{
  "message": "No tick data available for 'XAUUSD'"
}
```

### `xau_usd_unnormalized` (`HTTP 404`)
```json
{
  "message": "No tick data available for 'XAU_USD'"
}
```

### `xauusd_symbol_meta` (`HTTP 200`)
```json
{
  "name": "XAUUSD",
  "description": "Gold / US Dollar",
  "exchange": "OTC",
  "type": "Commodity",
  "digits": 2,
  "tickSize": 0.01,
  "tickValue": 1,
  "contractSize": 100,
  "currency": "USD",
  "source": "ScoreCM.com",
  "isActive": true,
  "hasData": false
}
```

### `calendar_upcoming_high` (`HTTP 200`)
```json
{
  "count": 5,
  "first_3": [
    {
      "id": "a:277614",
      "eventId": "a:840030015",
      "time": "2026-12-04T13:30:00Z",
      "period": "2026-11-01T00:00:00Z",
      "countryCode": "US",
      "currency": "USD",
      "name": "Unemployment Rate",
      "importance": "high",
      "type": "indicator",
      "sector": "jobs",
      "unit": "percent",
      "multiplier": "none",
      "digits": 1,
      "actual": null,
      "forecast": 4.1,
      "previous": 4.1,
      "revisedPrevious": null,
      "revision": 0,
      "timeMode": "exact",
      "sourceUrl": "https://www.bls.gov",
      "source": "biquote"
    },
    {
      "id": "a:277626",
      "eventId": "a:840030016",
      "time": "2026-12-04T13:30:00Z",
      "period": "2026-11-01T00:00:00Z",
      "countryCode": "US",
      "currency": "USD",
      "name": "Nonfarm Payrolls",
      "importance": "high",
      "type": "indicator",
      "sector": "jobs",
      "unit": "job",
      "multiplier": "thousands",
      "digits": 0,
      "actual": null,
      "forecast": 37,
      "previous": 165,
      "revisedPrevious": null,
      "revision": 0,
      "timeMode": "exact",
      "sourceUrl": "https://www.bls.gov",
      "source": "biquote"
    },
    {
      "id": "a:277650",
      "eventId": "a:840030018",
      "time": "2026-12-04T13:30:00Z",
      "period": "2026-11-01T00:00:00Z",
      "countryCode": "US",
   
```

### `xauusd_ohlc_5m_10` (`HTTP 200`)
```json
{
  "symbol": "XAUUSD",
  "interval": "5m",
  "bars_count": 11,
  "first_2": [
    {
      "openTime": "2026-12-03T21:55:00Z",
      "open": 3733.721,
      "high": 3734.285,
      "low": 3732.302,
      "close": 3733.739,
      "volume": 0,
      "tickVolume": 217,
      "isOpen": true
    },
    {
      "openTime": "2026-12-03T21:50:00Z",
      "open": 3732.441,
      "high": 3734.381,
      "low": 3731.443,
      "close": 3733.743,
      "volume": 0,
      "tickVolume": 429,
      "isOpen": false
    }
  ],
  "last_1": [
    {
      "openTime": "2026-12-03T21:05:00Z",
      "open": 3741.007,
      "high": 3742.781,
      "low": 3739.74,
      "close": 3740.54,
      "volume": 0,
      "tickVolume": 415,
      "isOpen": false
    }
  ]
}
```

### `signalr_negotiate` (`HTTP 200`)
```json
{
  "negotiateVersion": 1,
  "connectionId": "M8kbw7BFEWmm4ReMfAKzhw",
  "connectionToken": "6PVYzFspVcnw_h_TalXBsg",
  "availableTransports": [
    {
      "transport": "WebSockets",
      "transferFormats": [
        "Text",
        "Binary"
      ]
    },
    {
      "transport": "ServerSentEvents",
      "transferFormats": [
        "Text"
      ]
    },
    {
      "transport": "LongPolling",
      "transferFormats": [
        "Text",
        "Binary"
      ]
    }
  ]
}
```

## 4. Live SignalR WebSocket Verification
- **SignalR Connect & Subscribe Result:** `ok=True` | frames captured: `8`
```json
[
  {
    "type": 1,
    "target": "ReceiveTick",
    "arguments": [
      {
        "symbol": "BTCUSD",
        "bid": 53497.82,
        "ask": 53502.3,
        "last": 0.0,
        "volume": 0,
        "timestamp": "2026-12-03T22:54:35Z",
        "source": "Broker 1",
        "high": 59568.4,
        "low": 50721.92,
        "direction": "UP",
        "dayDiffPercent": -10.2821,
        "description": "Bitcoin vs US Dollar",
        "time": "2026.12.03 22:54:35",
        "exchange": "CRYPTO",
        "spread": 4.48,
        "mid": 53500.06
      }
    ]
  },
  {
    "type": 1,
    "target": "ReceiveTick",
    "arguments": [
      {
        "symbol": "XAUUSD",
        "bid": 3733.352,
        "ask": 3733.492,
        "last": 0.0,
        "volume": 0,
        "timestamp": "2026-12-03T21:57:55Z",
        "source": "ScoreCM.com",
        "high": 3778.072,
        "low": 3637.583,
        "direction": "DOWN",
        "dayDiffPercent": 3.8409,
        "description": "Gold vs US Dollar",
        "time": "2026.12.03 21:57:55",
        "exchange": "OTC",
        "spread": 0.14,
        "mid": 3733.422
      }
    ]
  },
  {
    "type": 1,
    "target": "ReceiveSubscriptionState",
    "arguments": [
      [
        {
          "symbol": "XAUUSD",
          "state": "closed",
          "quoteAgeSeconds": 3401,
          "seeded": true
        },
        {
          "symbol": "BTCUSD",
          "state": "open",
          "quoteAgeSeconds": 1,
          "seeded": true
        }
      ]
```
