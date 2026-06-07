# Polymarket V2 — Price-to-Beat (Strike Price) Reference

**Verified:** 2026-06-07
**Use case:** HFT bots on 5m/15m crypto up/down markets
**Critical:** This is the **only correct way** to get the strike price for short-window crypto markets. Read this carefully.

## TL;DR — Two endpoints, pick the right one

| Endpoint | Covers | Use for |
|---|---|---|
| `https://polymarket.com/api/crypto/crypto-price` | **5m / 15m crypto markets (BTC, ETH, SOL, XRP)** | HFT on crypto up/down |
| `https://polymarket.com/api/equity/price-to-beat/{slug}` | Daily/weekly markets (WTI, equities, ...) | Long-window events |

The `crypto-price` endpoint returns **both** the strike (`openPrice`) and the close (`closePrice`) in a single call. It is the canonical source for the 5m/15m crypto up/down markets.

## Primary endpoint: `crypto-price` (use this for 5m/15m crypto)

```
GET https://polymarket.com/api/crypto/crypto-price
```

### Query parameters

| Param | Type | Required | Description |
|---|---|---|---|
| `symbol` | string | yes | One of `BTC`, `ETH`, `SOL`, `XRP` |
| `eventStartTime` | ISO 8601 UTC | yes | Window start, e.g. `2026-06-07T01:00:00.000Z` |
| `endDate` | ISO 8601 UTC | yes | Window end, e.g. `2026-06-07T01:05:00.000Z` |
| `variant` | string | yes | `fiveminute` for 5m markets, `fifteen` for 15m markets |
| `_t` | int (ms) | no | Cache buster. Add `_t=<unix_ms>` to force fresh fetch. |

### Response schema

```json
{
  "openPrice": 60755.56699330064,    // ← THE STRIKE (price to beat)
  "closePrice": null,                  // null until window closes
  "timestamp": 1780794206292,          // server time when response was generated (ms)
  "completed": false,                  // true after window close + settlement
  "incomplete": true,                  // true while window is still open
  "cached": true                       // true if served from cache
}
```

| Field | Type | Description |
|---|---|---|
| `openPrice` | float | The price at window start — this is the **strike / price to beat** |
| `closePrice` | float \| null | The price at window end. `null` while the market is still open; populated after close. |
| `timestamp` | int (ms) | When the response was generated |
| `completed` | bool | `true` once the market has fully resolved |
| `incomplete` | bool | `true` while the market is still in its window |
| `cached` | bool | `true` if served from the server's cache (true for closed markets, often true for live ones) |

### Resolution rules
- `openPrice > closePrice` → **Down** wins (Up token = $0, Down token = $1)
- `openPrice < closePrice` → **Up** wins (Up token = $1, Down token = $0)
- `openPrice == closePrice` (dead flat) → **Up** wins per the on-chain contract

### Live verification examples (2026-06-07)

**Current open 5m BTC market** (window 01:00-01:05 UTC):
```
GET https://polymarket.com/api/crypto/crypto-price?symbol=BTC&eventStartTime=2026-06-07T01:00:00.000Z&endDate=2026-06-07T01:05:00.000Z&variant=fiveminute
```
Response:
```json
{"openPrice":60755.56699330064,"closePrice":null,"timestamp":1780794206292,"completed":false,"incomplete":true,"cached":true}
```

**Same 5m market, after close** (window 00:55-01:00 UTC):
```
GET https://polymarket.com/api/crypto/crypto-price?symbol=BTC&eventStartTime=2026-06-07T00:55:00.000Z&endDate=2026-06-07T01:00:00.000Z&variant=fiveminute
```
Response:
```json
{"openPrice":60771.52859117932,"closePrice":60755.56699330064,"timestamp":1780794226555,"completed":true,"incomplete":false,"cached":true}
```

In the closed market, the strike was 60771.52, the close was 60755.56 (BTC went down), so **Down won** that market.

**All four symbols work** (verified):
| Symbol | openPrice | Notes |
|---|---|---|
| BTC | 60755.56699330064 | Strike from Chainlink BTCUSD stream |
| ETH | 1564.367175 | Strike from Chainlink ETHUSD stream |
| SOL | 62.0816293740121 | Strike from Chainlink SOLUSD stream |
| XRP | 1.0887621320847674 | Strike from Chainlink XRPUSD stream |

**15m variant works** (verified):
```
GET .../crypto-price?symbol=BTC&eventStartTime=2026-06-07T01:00:00.000Z&endDate=2026-06-07T01:15:00.000Z&variant=fifteen
```
Returns the same schema. For 15m markets, the `variant` is `fifteen` (not `fifteenmin` or `15m`).

### Timestamp format

All of these formats work (verified):
- `2026-06-07T01:00:00.000Z` (with millis, Z)
- `2026-06-07T01:00:00Z` (no millis, Z)
- `2026-06-07T01:00:00+00:00` (RFC 3339 with offset)

Recommended: `YYYY-MM-DDTHH:MM:SS.000Z` for clarity.

### Python helper

```python
import time
import json
from datetime import datetime, timezone
import aiohttp

CRYPTO_PRICE_URL = "https://polymarket.com/api/crypto/crypto-price"

def slot_params(symbol: str, window_ts: int, window_seconds: int = 300) -> dict:
    """Build query params for the crypto-price endpoint.
    symbol: 'BTC' | 'ETH' | 'SOL' | 'XRP'
    window_ts: window start as Unix seconds
    window_seconds: 300 for 5m, 900 for 15m
    """
    variant = "fiveminute" if window_seconds == 300 else "fifteen"
    start_iso = datetime.fromtimestamp(window_ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    end_iso = datetime.fromtimestamp(window_ts + window_seconds, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    return {
        "symbol": symbol,
        "eventStartTime": start_iso,
        "endDate": end_iso,
        "variant": variant,
        "_t": str(int(time.time() * 1000)),  # cache buster
    }

async def get_strike(symbol: str, window_ts: int, window_seconds: int = 300) -> dict:
    """Fetch the open/close price for a window. Returns the full JSON dict.
    openPrice is the strike; closePrice is the close (null until window ends)."""
    params = slot_params(symbol, window_ts, window_seconds)
    async with aiohttp.ClientSession() as session:
        async with session.get(CRYPTO_PRICE_URL, params=params, headers={"User-Agent": "Mozilla/5.0"}) as r:
            r.raise_for_status()
            return await r.json()

# Example:
#   r = await get_strike("BTC", 1780794000)  # 5m window at 01:00 UTC
#   strike = r["openPrice"]
#   close = r["closePrice"]   # None while open
```

### Auth and rate limits
- **No auth required** — the endpoint is fully public.
- **Effective sustained rate: ~5-6 req/s** (measured twice: 30 concurrent requests → 19 successful in 5.14s (v2 test, 5.8 rps), and → 12 successful in 5.76s (v3 test, 5.2 rps). About 37-60% of bursts are rejected). Plan for **≤5 req/s sustained**; the `_t` cache buster helps when you need to force fresh fetches but counts against the rate limit.
- **Latency:** ~150-200ms (CDN-cached) to ~500ms (cold path).

### Update timing (measured 2026-06-07 across 5 live BTC 5m windows, parallel monitoring)

The endpoint is the canonical source for both the strike and the close, but each
value appears on a different schedule. This matters for sniping and for
post-window resolution checks.

| Value | When it first appears | Verification |
|---|---|---|
| `openPrice` (strike) | **~31ms average** (range 2-98ms) after the window boundary (T+0) | Measured across 5 parallel-monitored 5m windows. First-seen times: 11ms, 33ms, 98ms, 11ms, 2ms. **Average: 31ms.** The very first poll after window start returns the strike. |
| `openPrice` (stable for ≥300ms) | **~516ms average** (range 2-1361ms) | 3/5 windows showed a single intermediate tick that updated once in the first 1-2s (then held). 2/5 were stable on first poll. Average: 516ms. **Implication: if you fetch the strike in the first ~1s, it may still be settling; re-fetch after 2s for a stable value.** |
| `closePrice` | **~60-65 seconds** after the window close boundary (T+300s) | Measured in v2 across 5 sequential windows (no rate-limit contention): 59,961ms, 65,015ms, 65,451ms, 65,346ms, 65,236ms. **Average: 64,202ms (~64s).** A v3 parallel test confirmed ~63s on the first non-throttled sample. |

**Practical implications for HFT bots:**

- **For entry timing:** the strike is available essentially instantly when the
  window opens. The first poll at T+0 returns a usable value. To be safe,
  fetch the strike once at window start and re-fetch after ~2s if you want
  a settled value (3 out of 5 windows saw a one-time update in the first
  1-2 seconds as more Chainlink ticks confirmed the price).

- **For exit / resolution checks:** you **cannot** determine the outcome
  immediately at T+300s. You must wait at least 60 seconds past the close
  boundary. Plan your post-window logic accordingly:
  - At T+0 to T+300s: strike is set; close is null
  - At T+300s to T+360s: poll every 5-10s; the response will start
    returning a non-null `closePrice` somewhere in this window
  - At T+360s+: always returns the full data (closePrice, completed=true)

  ```python
  import asyncio
  import time
  from datetime import datetime, timezone
  import aiohttp

  async def wait_for_close(symbol: str, window_ts: int, max_wait_s: int = 180) -> dict:
      """Poll until closePrice is non-null, or until max_wait_s elapses.
      Use a single 5s-poll loop; do not parallel-poll — the endpoint is
      rate-limited to ~5-6 req/s and parallel probing will be throttled."""
      start_iso = datetime.fromtimestamp(window_ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
      end_iso = datetime.fromtimestamp(window_ts + 300, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
      params = {"symbol": symbol, "eventStartTime": start_iso, "endDate": end_iso, "variant": "fiveminute"}
      deadline = time.time() + max_wait_s
      async with aiohttp.ClientSession() as s:
          while time.time() < deadline:
              async with s.get("https://polymarket.com/api/crypto/crypto-price",
                              params=params, headers={"User-Agent": "Mozilla/5.0"}) as r:
                  data = await r.json()
              if data.get("closePrice") is not None:
                  return data
              await asyncio.sleep(5)  # 5s poll is fine; server takes ~60s to populate
      raise TimeoutError("closePrice not populated within max_wait_s")
  ```

- **For chainlink data verification:** if you want to confirm the strike before
  placing an order, subscribe to the RTDS Chainlink stream and verify the
  tick at the window boundary. But for the actual signed-by-Polymarket
  strike, the crypto-price endpoint is the canonical source.

### The data source
The `openPrice` and `closePrice` values come from the same Chainlink data streams that the on-chain CTF Exchange V2 contract uses to resolve the markets:
- BTC: `https://data.chain.link/streams/btc-usd`
- ETH: `https://data.chain.link/streams/eth-usd`
- SOL: `https://data.chain.link/streams/sol-usd`
- XRP: `https://data.chain.link/streams/xrp-usd`

This is **not** Binance data. Do not use Binance candle opens or closes as a substitute.

---

## Secondary endpoint: `price-to-beat` (use for daily/weekly markets only)

```
GET https://polymarket.com/api/equity/price-to-beat/{slug}
```

### When to use
- Daily crypto markets (e.g. `bitcoin-up-or-down-on-june-6-2026`)
- WTI/commodity markets
- Equity markets
- Any non-5m/15m market

### Schema
```json
{
  "slug": "wti-up-or-down-on-april-7-2026",
  "symbol": "WTI",
  "priceToBeat": 90.00999999999999,
  "timestamp": 1775509199950,
  "eventStartTime": "2026-04-07T13:30:00Z",
  "endDate": "2026-04-07T21:00:00Z",
  "cached": true
}
```

### Slug format
- Pattern: `{symbol}-up-or-down-on-{MMM}-{D}-{YYYY}` (human-readable)
- Example: `wti-up-or-down-on-april-7-2026`

### Known error responses
- `400 {"error":"Could not extract symbol from slug"}` — slug format not recognized
- `404 {"error":"Unknown finance symbol: SYMBOL"}` — symbol parsed but slug doesn't match a known market
- `404 {"error":"Price data not yet available — market close has not occurred"}` — slug recognized but data not yet generated (timing issue)

---

## Slug computation (for the 5m/15m markets)

The 5m and 15m crypto markets use a different slug pattern, computable from the clock:

```python
import time

def slug_for_5m_crypto(symbol: str, ts_unix: int = None) -> str:
    """Slug for a 5m crypto up/down market.
    symbol: 'btc', 'eth', 'sol', 'xrp'
    ts_unix: Unix seconds (defaults to now)
    """
    if ts_unix is None:
        ts_unix = int(time.time())
    window_ts = (ts_unix // 300) * 300  # floor to 5m boundary
    return f"{symbol}-updown-5m-{window_ts}"

def slug_for_15m_crypto(symbol: str, ts_unix: int = None) -> str:
    """15m variant — windows align to 900s boundaries."""
    if ts_unix is None:
        ts_unix = int(time.time())
    window_ts = (ts_unix // 900) * 900
    return f"{symbol}-updown-15m-{window_ts}"
```

### Verified slug format

| Slug | Question (decoded) | Window (UTC) |
|---|---|---|
| `btc-updown-5m-1780790700` | Bitcoin Up or Down - June 6, 8:05PM-8:10PM ET | 00:05-00:10 (Jun 7) |
| `btc-updown-5m-1766161800` | Bitcoin Up or Down - December 19, 11:30AM-11:35AM ET | 11:30-11:35 (Dec 19) |
| `eth-updown-5m-1766161800` | Ethereum Up or Down - December 19, 11:30AM-11:35AM ET | 11:30-11:35 (Dec 19) |
| `sol-updown-5m-1766162100` | Solana Up or Down - December 19, 11:35AM-11:40AM ET | 11:35-11:40 (Dec 19) |
| `xrp-updown-5m-1766162700` | XRP Up or Down - December 19, 11:45AM-11:50AM ET | 11:45-11:50 (Dec 19) |

### 15m, 1h, 4h, daily variants
- **15m:** `btc-updown-15m-{window_ts}` (window_ts = floor(t/900)*900)
- **1h:** `btc-updown-1h-{window_ts}` (window_ts = floor(t/3600)*3600)
- **4h:** `btc-updown-4h-{window_ts}` (window_ts = floor(t/14400)*14400)
- **Daily:** `bitcoin-up-or-down-on-{YYYY-MM-DD}` (the human-readable form, used for the `price-to-beat` endpoint)

---

## End-to-end HFT bot flow (5m BTC)

```python
import asyncio
import json
import time
from datetime import datetime, timezone
import aiohttp
from py_clob_client_v2.client import ClobClient

HOST = "https://clob.polymarket.com"
CHAIN_ID = 137
CRYPTO_PRICE_URL = "https://polymarket.com/api/crypto/crypto-price"
GAMMA_URL = "https://gamma-api.polymarket.com"

async def run_5m_btc_window(clob: ClobClient, symbol: str = "btc"):
    now = int(time.time())
    window_ts = (now // 300) * 300
    target_open_ms = window_ts * 1000
    target_close_ms = (window_ts + 300) * 1000
    slug = f"{symbol}-updown-5m-{window_ts}"

    # 1. Fetch market metadata to get Up/Down token IDs
    async with aiohttp.ClientSession() as s:
        async with s.get(f"{GAMMA_URL}/markets/slug/{slug}") as r:
            market = await r.json()
    tokens = json.loads(market.get("clobTokenIds", "[]"))
    up_token, down_token = tokens[0], tokens[1]

    # 2. Fetch the strike from the crypto-price endpoint
    #    This is the canonical source, not the gamma metadata
    start_iso = datetime.fromtimestamp(window_ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    end_iso = datetime.fromtimestamp(window_ts + 300, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    async with aiohttp.ClientSession() as s:
        async with s.get(CRYPTO_PRICE_URL, params={
            "symbol": symbol.upper(),
            "eventStartTime": start_iso,
            "endDate": end_iso,
            "variant": "fiveminute",
        }) as r:
            data = await r.json()
    strike = data["openPrice"]
    print(f"[{slug}] strike={strike}  source=chainlink-via-crypto-price-endpoint")

    # 3. Optional: subscribe to RTDS Chainlink for live ticks to time your entry
    #    (see examples/rtds_chainlink_subscriber.py)

    # 4. Place a market buy on the chosen side
    #    (your strategy decides based on strike + current price)
    #    token_id = up_token or down_token
    #    result = clob.create_and_post_market_order(token_id=..., amount=1.0, side="BUY", order_type="FOK")

    # 5. After the window closes, fetch the closePrice to confirm outcome
    await asyncio.sleep(305)
    async with aiohttp.ClientSession() as s:
        async with s.get(CRYPTO_PRICE_URL, params={
            "symbol": symbol.upper(),
            "eventStartTime": start_iso,
            "endDate": end_iso,
            "variant": "fiveminute",
        }) as r:
            result = await r.json()
    close = result["closePrice"]
    winner = "Up" if close > strike else "Down"
    print(f"[{slug}] close={close}  winner={winner}")
```

---

## Summary — pick the right endpoint

| Market type | Endpoint | Returns |
|---|---|---|
| 5m crypto (BTC, ETH, SOL, XRP) | `/api/crypto/crypto-price` with `variant=fiveminute` | `openPrice` (strike) + `closePrice` |
| 15m crypto | `/api/crypto/crypto-price` with `variant=fifteen` | `openPrice` + `closePrice` |
| 1h, 4h, daily crypto | `/api/equity/price-to-beat/{slug}` | `priceToBeat` (daily only) |
| WTI, equities, commodities | `/api/equity/price-to-beat/{slug}` | `priceToBeat` |

**Do not** use Binance candle opens as a strike — the markets resolve on Chainlink, not Binance. The `crypto-price` endpoint reads the same Chainlink data the on-chain contract uses.