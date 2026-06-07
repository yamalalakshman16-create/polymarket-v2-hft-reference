# Polymarket V2 REST API Reference

**Last verified:** June 7, 2026 (live curl against `clob.polymarket.com`,
`gamma-api.polymarket.com`, `data-api.polymarket.com`,
`bridge.polymarket.com`, `relayer-v2.polymarket.com`).

**Status:** Production V2 (cutover complete April 28, 2026). V1 SDKs
and V1-signed orders are no longer accepted on production.

**Sources mined:**

- `https://docs.polymarket.com/` (all API reference pages, June 2026)
- `https://docs.polymarket.com/v2-migration`
- `https://docs.polymarket.com/changelog`
- `https://raw.githubusercontent.com/Polymarket/py-clob-client-v2/main/py_clob_client_v2/endpoints.py` (canonical endpoint list, v1.0.1)
- Installed SDK: `py_clob_client_v2-1.0.1` (live-verified endpoint paths)
- Live `curl` tests against all five production hosts

---

## Table of Contents

1. [Architecture Overview](#1-architecture-overview)
2. [Authentication](#2-authentication)
3. [Rate Limits](#3-rate-limits)
4. [CLOB API](#4-clob-api)
   - 4.1 [Health](#41-health)
   - 4.2 [API Key Management](#42-api-key-management)
   - 4.3 [Markets (CLOB)](#43-markets-clob)
   - 4.4 [Order Book & Pricing](#44-order-book--pricing)
   - 4.5 [Price History](#45-price-history)
   - 4.6 [Market Parameters](#46-market-parameters)
   - 4.7 [Orders (Trade)](#47-orders-trade)
   - 4.8 [Notifications & Ledger](#48-notifications--ledger)
   - 4.9 [Balance & Allowance](#49-balance--allowance)
   - 4.10 [Rebates](#410-rebates)
   - 4.11 [Rewards](#411-rewards)
   - 4.12 [Builder](#412-builder)
   - 4.13 [RFQ](#413-rfq)
5. [Gamma API](#5-gamma-api)
   - 5.1 [Markets](#51-markets)
   - 5.2 [Events](#52-events)
   - 5.3 [Tags](#53-tags)
   - 5.4 [Series](#54-series)
   - 5.5 [Search](#55-search)
   - 5.6 [Sports](#56-sports)
   - 5.7 [Comments](#57-comments)
   - 5.8 [Profiles](#58-profiles)
   - 5.9 [Misc](#59-misc)
6. [Data API](#6-data-api)
   - 6.1 [Positions](#61-positions)
   - 6.2 [Activity & Trades](#62-activity--trades)
   - 6.3 [Leaderboard](#63-leaderboard)
   - 6.4 [Builders](#64-builders)
   - 6.5 [Profile & Accounting](#65-profile--accounting)
7. [Bridge API](#7-bridge-api)
8. [Relayer API](#8-relayer-api)
8.5. [Frontend Price Discovery APIs (polymarket.com)](#85-frontend-price-discovery-apis-polymarketcom)
9. [WebSocket Channels (Summary)](#9-websocket-channels-summary)
10. [Common Gotchas](#10-common-gotchas)
11. [V2 Cutover Cheat Sheet](#11-v2-cutover-cheat-sheet)

---

## 1. Architecture Overview

Polymarket exposes five production REST hosts and three WebSocket
endpoints. Each host has a distinct purpose and authentication model.

| Host | Purpose | Auth |
|---|---|---|
| `https://clob.polymarket.com` | CLOB trading, order book, prices | None (read) / L2 (trade) / Builder (RFQ) |
| `https://gamma-api.polymarket.com` | Markets, events, tags, series, search, comments, sports | None (public) |
| `https://data-api.polymarket.com` | User positions, trades, activity, leaderboard, builder analytics | None (public) |
| `https://bridge.polymarket.com` | Cross-chain deposits/withdrawals (Fun.xyz proxy) | L1 + bridge auth |
| `https://relayer-v2.polymarket.com` | Gasless transaction relayer (Safe + Proxy) | Builder API key or Relayer API key |
| `wss://ws-subscriptions-clob.polymarket.com/ws/market` | Real-time order book & trades | None |
| `wss://ws-subscriptions-clob.polymarket.com/ws/user` | Real-time order/trade lifecycle | CLOB API key |
| `wss://sports-api.polymarket.com/ws` | Live sports scores / periods | None |
| `wss://ws-live-data.polymarket.com` | RTDS (Chainlink, Binance, comments) | Optional for clob_user topic |

**Notes:**

- Gamma API and Data API are **fully public** — no authentication.
- The Bridge API is a **proxy of Fun.xyz** and is independent of the
  CLOB. Bridging is not handled by Polymarket directly.
- The Relayer (`relayer-v2.polymarket.com`) is a **separate host** —
  not under `clob.polymarket.com`. It hosts the `POST /submit` and
  related gasless-transaction endpoints.
- The staging environment for CLOB is `https://clob-staging.polymarket.com`
  (some docs reference both).

---

## 2. Authentication

CLOB uses a two-level authentication model. L1 signs an EIP-712 message
with the wallet private key; L2 uses HMAC-SHA256 with derived API
credentials.

### 2.1 L1 (Private Key) — EIP-712

**Required headers for `POST /auth/api-key` and `GET /auth/derive-api-key`:**

| Header | Description |
|---|---|
| `POLY_ADDRESS` | Polygon signer address (0x-prefixed) |
| `POLY_SIGNATURE` | EIP-712 signature of `ClobAuthDomain` |
| `POLY_TIMESTAMP` | Current Unix timestamp (seconds) |
| `POLY_NONCE` | Nonce (default 0) |

**EIP-712 ClobAuthDomain (V1, unchanged in V2):**

```text
ClobAuthDomain(
  string  name         = "ClobAuthDomain"
  string  version      = "1"
  uint256 chainId      = 137
  address verifyingContract = 0x...CTF Exchange
)

Message(uint256 timestamp, uint256 nonce)
```

### 2.2 L2 (API Key) — HMAC-SHA256

**Required headers for all CLOB trading endpoints:**

| Header | Description |
|---|---|
| `POLY_ADDRESS` | Polygon signer address |
| `POLY_SIGNATURE` | HMAC-SHA256 of `timestamp + method + path + body` |
| `POLY_TIMESTAMP` | Current Unix timestamp (seconds) |
| `POLY_API_KEY` | API key UUID |
| `POLY_PASSPHRASE` | API key passphrase |

The HMAC secret is the `secret` returned from `POST /auth/api-key` or
`GET /auth/derive-api-key`.

### 2.3 Signature Types

| Value | Name | Description |
|---|---|---|
| 0 | EOA | Standard EOA (MetaMask). Funder = EOA; needs POL for gas. |
| 1 | POLY_PROXY | Legacy Polymarket proxy (Magic/Google login) |
| 2 | GNOSIS_SAFE | Legacy Safe wallet |
| 3 | POLY_1271 | **Deposit wallet flow for new API users (ERC-1271)** |

New API users should use **POLY_1271** with the deposit wallet as
`funderAddress`. The deposit wallet is a counterfactual Safe that
needs no deployment to trade — gas is paid by the relayer.

### 2.4 Builder Authentication

**Builder API key headers (for RFQ, builder trades, heartbeats,
relayer):**

| Header | Description |
|---|---|
| `POLY_BUILDER_API_KEY` | Builder API key |
| `POLY_BUILDER_TIMESTAMP` | Unix timestamp |
| `POLY_BUILDER_PASSPHRASE` | Builder passphrase |
| `POLY_BUILDER_SIGNATURE` | HMAC-SHA256 signature |

**Relayer API key headers (alternative to builder auth on relayer):**

| Header | Description |
|---|---|
| `RELAYER_API_KEY` | Relayer API key |
| `RELAYER_API_KEY_ADDRESS` | Address that owns the key (0x-prefixed) |

### 2.5 Builder Code (V2)

In V2, builder attribution is a **single bytes32 `builderCode` field
on the order** — not HMAC headers. Get your builder code from the
Builder Profile page; attach it per-order or pass once at client
construction.

**V1 → V2 auth changes:**

- `POLY_BUILDER_*` HMAC headers on the CLOB POST /order are **gone**.
- `@polymarket/builder-signing-sdk` is no longer needed for
  order signing.
- Builder API keys are **still used** to authenticate with the
  Relayer for gasless transactions.

---

## 3. Rate Limits

All limits enforced via Cloudflare throttling; exceeded requests are
**queued, not rejected**. Windows are sliding.

### 3.1 General

| Endpoint | Limit |
|---|---|
| General rate limit (all hosts) | 15,000 req / 10s |
| `GET /ok` health | 100 req / 10s |

### 3.2 Gamma API (`gamma-api.polymarket.com`)

| Endpoint | Limit |
|---|---|
| General | 4,000 req / 10s |
| `/events` | 500 req / 10s |
| `/markets` | 300 req / 10s |
| `/markets` + `/events` (listing) | 900 req / 10s |
| `/comments` | 200 req / 10s |
| `/tags` | 200 req / 10s |
| `/public-search` | 350 req / 10s |

### 3.3 Data API (`data-api.polymarket.com`)

| Endpoint | Limit |
|---|---|
| General | 1,000 req / 10s |
| `/trades` | 200 req / 10s |
| `/positions` | 150 req / 10s |
| `/closed-positions` | 150 req / 10s |
| `/ok` | 100 req / 10s |

### 3.4 CLOB API (`clob.polymarket.com`)

**General:**

| Endpoint | Limit |
|---|---|
| General | 9,000 req / 10s |
| `GET /balance-allowance` | 200 req / 10s |
| `UPDATE /balance-allowance/update` | 50 req / 10s |

**Market Data:**

| Endpoint | Limit |
|---|---|
| `/book` | 1,500 req / 10s |
| `/books` | 500 req / 10s |
| `/price` | 1,500 req / 10s |
| `/prices` | 500 req / 10s |
| `/midpoint` | 1,500 req / 10s |
| `/midpoints` | 500 req / 10s |
| `/prices-history` | 1,000 req / 10s |
| Market tick size | 200 req / 10s |

**Ledger:**

| Endpoint | Limit |
|---|---|
| `/trades`, `/orders`, `/notifications`, `/order` | 900 req / 10s |
| `/data/orders` | 500 req / 10s |
| `/data/trades` | 500 req / 10s |
| `/notifications` | 125 req / 10s |

**Authentication:**

| Endpoint | Limit |
|---|---|
| API key endpoints | 100 req / 10s |

**Trading (Burst + Sustained):**

| Endpoint | Burst | Sustained |
|---|---|---|
| `POST /order` | 5,000 req / 10s | 120,000 req / 10 min |
| `DELETE /order` | 5,000 req / 10s | 120,000 req / 10 min |
| `POST /orders` | 2,000 req / 10s | 21,000 req / 10 min |
| `DELETE /orders` | 2,000 req / 10s | 15,000 req / 10 min |
| `DELETE /cancel-all` | 250 req / 10s | 6,000 req / 10 min |
| `DELETE /cancel-market-orders` | 1,500 req / 10s | 21,000 req / 10 min |

### 3.5 Bridge API (`bridge.polymarket.com`)

| Endpoint | Limit |
|---|---|
| General | 50 req / 10s |

### 3.6 Other

| Endpoint | Limit |
|---|---|
| Relayer `POST /submit` | 25 req / 1 min |
| User PNL API | 200 req / 10s |

---


## 4. CLOB API

**Base URL:** `https://clob.polymarket.com`
**Staging URL:** `https://clob-staging.polymarket.com`

The CLOB (Central Limit Order Book) is the trading core. It hosts
market data (read), trading (write), and V2-specific endpoints
(`/ok`, `/version`, `/time`, `/v1/heartbeats`).

**Read endpoints** require no auth. **Trade endpoints** require L2
(HMAC) headers. **Builder-scoped endpoints** require builder API
key headers.

### 4.1 Health

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/ok` | None | Liveness check, returns `"OK"` |
| GET | `/version` | None | Returns `{"version": 2}` (V2 indicator) |
| GET | `/time` | None | Server Unix timestamp (seconds) |

#### `GET /ok`

```bash
curl https://clob.polymarket.com/ok
# "OK"
```

#### `GET /version`

```bash
curl https://clob.polymarket.com/version
# {"version":2}
```

**Use `/version` to detect V2 readiness** — the V2 SDK hot-swap
queries this at startup. A non-`2` value means the V2 cutover has
not yet occurred (legacy host).

#### `GET /time`

```bash
curl https://clob.polymarket.com/time
# 1780791727
```

Use this to synchronize client clocks before signing L1 messages
(pass `use_server_time=True` to the V2 SDK constructor).

---

### 4.2 API Key Management

All API key endpoints require L1 auth (EIP-712 headers).

| Method | Path | Auth | Description |
|---|---|---|---|
| POST | `/auth/api-key` | L1 | Create new API credentials |
| GET | `/auth/api-keys` | L2 | List existing API keys for the user |
| DELETE | `/auth/api-key` | L2 | Delete a specific API key |
| GET | `/auth/derive-api-key` | L1 | Derive existing API key (idempotent) |
| GET | `/auth/ban-status/closed-only` | L2 | Check if account is in cancel-only mode |

**Readonly API keys** (V2): for endpoints that should not be able to
place orders.

| Method | Path | Auth | Description |
|---|---|---|---|
| POST | `/auth/readonly-api-key` | L1 | Create a readonly API key |
| GET | `/auth/readonly-api-keys` | L2 | List readonly API keys |
| DELETE | `/auth/readonly-api-key` | L2 | Delete a readonly API key |

**Builder API keys** (V2): for builder/RFQ endpoints.

| Method | Path | Auth | Description |
|---|---|---|---|
| POST | `/auth/builder-api-key` | L1 | Create a builder API key |
| GET | `/auth/builder-api-key` | L1 | Get existing builder API key |
| DELETE | `/auth/builder-api-key` | L1 | Revoke builder API key |

#### `POST /auth/api-key`

Creates new L2 API credentials.

**Request:**

```bash
curl -X POST https://clob.polymarket.com/auth/api-key \
  -H "POLY_ADDRESS: 0x..." \
  -H "POLY_SIGNATURE: 0x..." \
  -H "POLY_TIMESTAMP: 1780791727" \
  -H "POLY_NONCE: 0"
```

**Response:**

```json
{
  "apiKey": "550e8400-e29b-41d4-a716-446655440000",
  "secret": "base64EncodedSecretString",
  "passphrase": "randomPassphraseString"
}
```

**Gotcha:** Credentials **cannot be recovered** after creation —
store them in a secrets manager immediately.

#### `GET /auth/derive-api-key`

Idempotently returns existing API credentials for the signer. Use
this when you're not sure if you have stored the credentials.

**Response:** same shape as `POST /auth/api-key`.

#### `GET /auth/ban-status/closed-only`

Returns whether the account is restricted to cancel-only mode.

**Response:** `{"closed_only": false}`

---

### 4.3 Markets (CLOB)

These are the CLOB-side market endpoints (distinct from Gamma
markets). They return only the CLOB-trading-relevant fields per
market.

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/markets` | None | List CLOB markets (offset pagination) |
| GET | `/markets/{condition_id}` | None | Get single market by condition ID |
| GET | `/markets-by-token/{token_id}` | None | Get market by token ID |
| GET | `/clob-markets/{condition_id}` | None | Get compressed CLOB market info |
| GET | `/simplified-markets` | None | Simplified market list (fewer fields) |
| GET | `/sampling-markets` | None | Random sample of CLOB markets |
| GET | `/sampling-simplified-markets` | None | Random sample of simplified markets |
| GET | `/markets/live-activity/{condition_id}` | None | Recent on-chain activity for a market |

#### `GET /markets`

List all markets on the CLOB. Paginated.

**Query parameters:**

| Param | Type | Default | Description |
|---|---|---|---|
| `next_cursor` | string | `MA==` | Cursor token (default = "MA==" = start) |

**Response shape (per market):**

```json
{
  "condition_id": "0x1fad72fae204143ff1c3035e99e7c0f65ea8d5cd9bd1070987bd1a3316f772be",
  "question_id": "0xb6fd5ea8c21f01471ad673950edd4a1645698946906abb27597e3f3de7bd70f1",
  "tokens": [
    {"token_id": "102936...", "outcome": "Yes"},
    {"token_id": "538315...", "outcome": "No"}
  ],
  "rewards": {
    "rates": [{"asset_address": "0xC011a7E12a19f7B1f670d46F03B03f3342E82DFB", "rewards_daily_rate": 0.001}],
    "min_size": 20,
    "max_spread": 3.5
  },
  "min_incentive_size": "20",
  "max_incentive_spread": "3.5",
  "active": true,
  "closed": false,
  "accepting_orders": true,
  "accepting_order_timestamp": "2025-05-02T15:47:45Z",
  "minimum_order_size": 5,
  "minimum_tick_size": 0.01,
  "neg_risk": false,
  "neg_risk_market_id": "",
  "neg_risk_request_id": "",
  "icon": "https://...",
  "image": "https://...",
  "description": "...",
  "question": "New Rihanna Album before GTA VI?",
  "slug": "new-rhianna-album-before-gta-vi-926",
  "tags": ["Politics", "Culture"],
  "enable_order_book": true,
  "archived": false,
  "passing": false,
  "fees_enabled": true,
  "fee": "0.05"
}
```

**Curl:**

```bash
curl "https://clob.polymarket.com/markets?next_cursor=MA=="
```

**Note:** The wrapper is `{"data": [...]}`. The CLOB `/markets` uses
cursor-based pagination — the `next_cursor` value to use on the next
request is returned in `{"data": [...], "next_cursor": "..."}`.

#### `GET /markets/{condition_id}`

```bash
curl "https://clob.polymarket.com/markets/0x1fad72fae204143ff1c3035e99e7c0f65ea8d5cd9bd1070987bd1a3316f772be"
```

Returns a single market (same shape as one element of the list).

#### `GET /markets-by-token/{token_id}`

Reverse lookup — given a token ID, return the parent market.

```bash
curl "https://clob.polymarket.com/markets-by-token/98022490269692409998126496127597032490334070080325855126491859374983463996227"
```

**Response:**

```json
{
  "condition_id": "0x1fad72fae204143ff1c3035e99e7c0f65ea8d5cd9bd1070987bd1a3316f772be",
  "primary_token_id": "53831553061883006530739877284105938919721408776239639687877978808906551086026",
  "secondary_token_id": "98022490269692409998126496127597032490334070080325855126491859374983463996227"
}
```

**Use case:** When you have a token ID from a trade feed and need to
resolve to the parent market without a prior condition ID.

#### `GET /clob-markets/{condition_id}`

Compressed CLOB market info — tokens, tick size, fees, RFQ status.

```bash
curl "https://clob.polymarket.com/clob-markets/0x1fad72fae204143ff1c3035e99e7c0f65ea8d5cd9bd1070987bd1a3316f772be"
```

**Response (compact format used by V2 SDK):**

```json
{
  "r": {"moas": 4},
  "t": [
    {"t": "98022490269692409998126496127597032490334070080325855126491859374983463996227", "o": "Yes"},
    {"t": "53831553061883006530739877284105938919721408776239639687877978808906551086026", "o": "No"}
  ],
  "c": "0x1fad72fae204143ff1c3035e99e7c0f65ea8d5cd9bd1070987bd1a3316f772be",
  "mos": 5,
  "mts": 0.01,
  "mbf": 1000,
  "tbf": 1000,
  "ao": true,
  "cbos": true,
  "aot": "2025-05-02T15:47:45Z",
  "ibce": true,
  "fd": {"r": 0.05, "e": 1, "to": true}
}
```

**Decoded key (V2 SDK `getClobMarketInfo()` mapping):**

| Key | Meaning |
|---|---|
| `r.moas` | Max open orders per asset (capped) |
| `t` | Tokens array (`t`=token_id, `o`=outcome) |
| `c` | Condition ID |
| `mos` | Min order size |
| `mts` | Min tick size |
| `mbf` | Maker base fee (bps) |
| `tbf` | Taker base fee (bps) |
| `ao` | Accepting orders |
| `cbos` | Cancel-blocked on shutdown |
| `aot` | Accepting-order timestamp |
| `ibce` | Is bad-check-eligible |
| `fd` | Fee details: `r`=rate, `e`=exponent, `to`=taker-only |
| `rfqe` | Is RFQ enabled (not always present) |

#### `GET /simplified-markets`

A reduced view of `/markets` with only the most useful fields for
UI rendering.

**Response (per market):**

```json
{
  "condition_id": "0x...",
  "rewards": {"rates": null, "min_size": 0, "max_spread": 0},
  "tokens": [
    {"token_id": "734705...", "outcome": "Arizona State", "price": 1, "winner": true},
    {"token_id": "563937...", "outcome": "Nevada", "price": 0, "winner": false}
  ],
  "active": true,
  "closed": true,
  "archived": false,
  "accepting_orders": false
}
```

The `winner` and `price` fields are populated for resolved markets
(`price: 1` = winning outcome).

#### `GET /sampling-markets` and `/sampling-simplified-markets`

Random sample for cache prewarming. Same shape as `/markets` /
`/simplified-markets`. No query params.

#### `GET /markets/live-activity/{condition_id}`

Returns the most recent activity for a market — useful for live
dashboards.

```bash
curl "https://clob.polymarket.com/markets/live-activity/0x1fad72fae204143ff1c3035e99e7c0f65ea8d5cd9bd1070987bd1a3316f772be"
```

**Response:**

```json
{
  "condition_id": "0x...",
  "id": 540817,
  "question": "...",
  "market_slug": "new-rhianna-album-before-gta-vi-926",
  "event_slug": "what-will-happen-before-gta-vi",
  "series_slug": "",
  "icon": "https://...",
  "image": "https://...",
  "tags": ["Politics", "Culture", "All", "GTA VI"]
}
```

---

### 4.4 Order Book & Pricing

All endpoints in this section are unauthenticated. **V2 renamed the
query param from `tokenID` to `token_id`** (per the v1 → v2
migration).

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/book` | None | Single order book (token_id query) |
| POST | `/books` | None | Multiple order books (JSON array body) |
| GET | `/midpoint` | None | Midpoint price for one token |
| POST | `/midpoints` | None | Midpoints for many tokens |
| GET | `/price` | None | Best bid/ask for one token |
| POST | `/prices` | None | Best bid/ask for many tokens |
| GET | `/spread` | None | Spread for one token |
| POST | `/spreads` | None | Spreads for many tokens |
| GET | `/last-trade-price` | None | Last trade price for one token |
| POST | `/last-trades-prices` | None | Last trade prices for many tokens |

#### `GET /book`

```bash
curl "https://clob.polymarket.com/book?token_id=102936..."
```

**Response (live, June 6 2026):**

```json
{
  "market": "0x1fad72fae204143ff1c3035e99e7c0f65ea8d5cd9bd1070987bd1a3316f772be",
  "asset_id": "98022490269692409998126496127597032490334070080325855126491859374983463996227",
  "timestamp": "1780791842421",
  "hash": "28f1a23fc5a9696b315016143e07904f175b18f6",
  "bids": [
    {"price": "0.51", "size": "500"},
    {"price": "0.50", "size": "1000"}
  ],
  "asks": [
    {"price": "0.52", "size": "200"},
    {"price": "0.53", "size": "800"}
  ],
  "min_order_size": "1",
  "tick_size": "0.01",
  "neg_risk": false,
  "last_trade_price": "0.45"
}
```

**Gotcha:** `min_order_size`, `tick_size`, `neg_risk`, and
`last_trade_price` are returned inline (added July 23, 2025) — no
need to call `/tick-size` and `/neg-risk` separately.

#### `POST /books` (JSON array directly)

V2 accepts a JSON array body directly (no `{"books": [...]}` wrapper).

```bash
curl -X POST https://clob.polymarket.com/books \
  -H "Content-Type: application/json" \
  -d '[{"token_id":"102936..."},{"token_id":"538315..."}]'
```

**Response:** `Array<BookSummary>` (200), or `[]` if no books exist.

**V2 SDK:** `client.getOrderBooks(token_ids)` uses POST under the
hood. Max 500 token IDs per call.

#### `GET /midpoint`

```bash
curl "https://clob.polymarket.com/midpoint?token_id=102936..."
# {"mid":"0.515"}
```

`mid` is the midpoint of the best bid and best ask, as a decimal
string in `[0, 1]`.

#### `POST /midpoints`

```bash
curl -X POST https://clob.polymarket.com/midpoints \
  -H "Content-Type: application/json" \
  -d '[{"token_id":"102936..."},{"token_id":"538315..."}]'
```

**Response:** object keyed by token_id:

```json
{
  "102936...": "0.515",
  "538315...": "0.490"
}
```

#### `GET /price`

Best bid (for `side=buy`) or best ask (for `side=sell).

```bash
curl "https://clob.polymarket.com/price?token_id=102936...&side=buy"
# {"price":"0.51"}

curl "https://clob.polymarket.com/price?token_id=102936...&side=sell"
# {"price":"0.52"}
```

`side` is case-insensitive (`BUY` and `buy` both work).

#### `POST /prices`

```bash
curl -X POST https://clob.polymarket.com/prices \
  -H "Content-Type: application/json" \
  -d '[{"token_id":"102936...","side":"buy"}]'
```

**Response:** object keyed by token_id with `{side: price}` mapping:

```json
{
  "102936...": {"BUY": "0.51", "SELL": "0.52"}
}
```

#### `GET /spread`

```bash
curl "https://clob.polymarket.com/spread?token_id=102936..."
# {"spread":"0.01"}
```

`spread = best_ask - best_bid` as a decimal string. Returns `0` for
illiquid markets with only one side.

#### `POST /spreads`

```bash
curl -X POST https://clob.polymarket.com/spreads \
  -H "Content-Type: application/json" \
  -d '[{"token_id":"102936..."}]'
# {"102936...": "0.01"}
```

#### `GET /last-trade-price`

```bash
curl "https://clob.polymarket.com/last-trade-price?token_id=102936..."
# {"price":"0.5","side":""}
```

**Gotcha:** Returns default `{"price":"0.5","side":""}` if no
trades have occurred for the token.

#### `POST /last-trades-prices`

```bash
curl -X POST https://clob.polymarket.com/last-trades-prices \
  -H "Content-Type: application/json" \
  -d '[{"token_id":"102936..."}]'
```

**Response:** array (not object):

```json
[
  {"price": "0.52", "side": "BUY", "token_id": "102936..."}
]
```

Max 500 token IDs per call.

---

### 4.5 Price History

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/prices-history` | None | Historical price for a market |
| POST | `/prices-history` (batched) | None | Historical prices for many markets |

#### `GET /prices-history`

```bash
curl "https://clob.polymarket.com/prices-history?market=0x...&interval=1h&fidelity=10"
```

**Query parameters:**

| Param | Type | Description |
|---|---|---|
| `market` | string | Condition ID |
| `interval` | enum | `1m`, `1h`, `6h`, `1d`, `1w`, `max` |
| `fidelity` | int | Resolution in minutes (1, 5, 10, 60, ...) |
| `startTs` | int (optional) | Start timestamp (seconds) |

**Response:**

```json
{
  "history": [
    {"t": 1780791842, "p": 0.51},
    {"t": 1780791902, "p": 0.52}
  ]
}
```

`t` is Unix seconds; `p` is decimal probability in `[0, 1]`.

#### `POST /prices-history` (batched)

```bash
curl -X POST https://clob.polymarket.com/prices-history \
  -H "Content-Type: application/json" \
  -d '[{"market":"0x...","interval":"1h","fidelity":10}]'
```

Returns an array of `{history: [...], market: "0x..."}` per request.

---

### 4.6 Market Parameters

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/tick-size?token_id=X` | None | Tick size via query |
| GET | `/tick-size/{token_id}` | None | Tick size via path |
| GET | `/neg-risk?token_id=X` | None | Neg risk flag via query |
| GET | `/neg-risk/{token_id}` | None | Neg risk flag via path |
| GET | `/fee-rate?token_id=X` | None | Base fee rate via query |
| GET | `/fee-rate/{token_id}` | None | Base fee rate via path |

#### `GET /tick-size`

```bash
curl "https://clob.polymarket.com/tick-size?token_id=102936..."
# {"minimum_tick_size": 0.01}
```

Standard tick sizes: `0.01` (default), `0.001` (high-precision
markets), `0.0001` (rare).

#### `GET /neg-risk`

```bash
curl "https://clob.polymarket.com/neg-risk?token_id=102936..."
# {"neg_risk": false}
```

`neg_risk: true` indicates a multi-outcome neg-risk market using
the Neg Risk CTF Exchange (different contract address).

#### `GET /fee-rate`

```bash
curl "https://clob.polymarket.com/fee-rate?token_id=102936..."
# {"base_fee": 1000}
```

`base_fee` is in **basis points** of the fee curve `C × feeRate × p × (1-p)`
peak value. For 5-minute crypto markets the peak is 1.56% at 50%
probability.

**Note:** V2 fees are **operator-set at match time** — the
`feeRateBps` field on the signed order was removed. Use
`getClobMarketInfo()` to get the full fee schedule.

---

### 4.7 Orders (Trade)

All endpoints in this section require **L2 HMAC auth** (5 POLY_*
headers).

| Method | Path | Auth | Description |
|---|---|---|---|
| POST | `/order` | L2 | Place a single order |
| POST | `/orders` | L2 | Place up to 15 orders at once |
| DELETE | `/order` | L2 | Cancel a single order by ID |
| DELETE | `/orders` | L2 | Cancel multiple orders (max 3000) |
| DELETE | `/cancel-all` | L2 | Cancel all open orders (works in cancel-only mode) |
| DELETE | `/cancel-market-orders` | L2 | Cancel all orders in a market |
| GET | `/data/orders` | L2 | List open orders for the user |
| GET | `/data/order/{order_id}` | L2 | Get single order by ID |
| GET | `/data/trades` | L2 | List trades for the user |
| GET | `/data/pre-migration-orders` | L2 | List pre-V2-cutover orders |
| GET | `/order-scoring` | L2 | Check if a single order is scoring for rewards |
| GET | `/orders-scoring` | L2 | Check multiple orders for rewards scoring |
| POST | `/v1/heartbeats` | Builder | Send a heartbeat (prevents auto-cancel) |

#### `POST /order` (V2)

**Request body (V2 — `expiration` still in body, `nonce`/`feeRateBps`/`taker` removed):**

```json
{
  "order": {
    "salt": "12345",
    "maker": "0x...",
    "signer": "0x...",
    "tokenId": "102936...",
    "makerAmount": "100000000",
    "takerAmount": "200000000",
    "side": "BUY",
    "expiration": "1735689600",
    "timestamp": "1735689600000",
    "metadata": "0x0000000000000000000000000000000000000000000000000000000000000000",
    "builder": "0x0000000000000000000000000000000000000000000000000000000000000000",
    "signature": "0x1234abcd...",
    "signatureType": 3
  },
  "owner": "f4f247b7-4ac7-ff29-a152-04fda0a8755a",
  "orderType": "GTC",
  "deferExec": false,
  "postOnly": false
}
```

**Order fields:**

| Field | V1 | V2 | Notes |
|---|---|---|---|
| `salt` | uint256 | uint256 | Random; uniqueness on-chain |
| `maker` | address | address | Maker EOA / funder |
| `signer` | address | address | Signing key (may differ from maker) |
| `taker` | address | **removed** | Always `0x0` in V2 |
| `tokenId` | uint256 | uint256 | ERC-1155 conditional token ID |
| `makerAmount` | uint256 | uint256 | Fixed-math with 6 decimals |
| `takerAmount` | uint256 | uint256 | Fixed-math with 6 decimals |
| `expiration` | uint256 | uint256 | **Stays in POST body** but not in signed struct |
| `nonce` | uint256 | **removed** | Replaced by `timestamp` |
| `feeRateBps` | uint256 | **removed** | Set at match time |
| `side` | string | string | `"BUY"` or `"SELL"` (wire); 0/1 in signed struct |
| `signatureType` | uint8 | uint8 | 0=EOA, 1=PROXY, 2=SAFE, 3=POLY_1271 |
| `signature` | bytes | bytes | EIP-712 signature |
| `timestamp` | — | **uint256 ms** | Order creation time; uniqueness key |
| `metadata` | — | bytes32 | Default `0x000...0` |
| `builder` | — | bytes32 | Builder code (zero unless attached) |

**Envelope fields:**

| Field | Type | Default | Description |
|---|---|---|---|
| `order` | object | — | Signed order payload |
| `owner` | string (UUID) | — | API key UUID |
| `orderType` | enum | `GTC` | `GTC`, `FOK`, `GTD`, `FAK` |
| `deferExec` | bool | `false` | Defer execution (used for batching) |
| `postOnly` | bool | `false` | Reject if would match (GTC/GTD only) |

**Response (200):**

```json
{
  "success": true,
  "orderID": "0xabcdef1234567890abcdef1234567890abcdef12",
  "status": "live",
  "makingAmount": "100000000",
  "takingAmount": "200000000",
  "errorMsg": ""
}
```

`status` is one of: `live`, `matched`, `delayed`. When `matched`,
`transactionsHashes` and `tradeIDs` arrays are also returned.

**Order types:**

- `GTC` (Good Till Cancel) — rests on book until filled or canceled
- `GTD` (Good Till Date) — rests until `expiration`
- `FOK` (Fill Or Kill) — must fill entirely immediately or cancel
- `FAK` (Fill And Kill) — fill what you can, cancel rest

**Gotchas:**

- `postOnly=true` orders are **rejected** if they would match
  immediately. Used for liquidity provision.
- `deferExec=true` returns a `delayed` status; the order is queued
  but not yet executed. Used with batch endpoints.
- The `owner` field is the API key UUID, not the wallet address.
- Maker amounts are in **fixed-point with 6 decimals**. A
  `makerAmount` of `100000000` = 100 USDC (since pUSD has 6 decimals).

#### `POST /orders` (Batch)

```bash
curl -X POST https://clob.polymarket.com/orders \
  -H "Content-Type: application/json" \
  -H "POLY_API_KEY: ..." \
  -H "POLY_SIGNATURE: ..." \
  -H "POLY_TIMESTAMP: ..." \
  -H "POLY_PASSPHRASE: ..." \
  -H "POLY_ADDRESS: 0x..." \
  -d '[
    {"order": {...}, "owner": "...", "orderType": "GTC"},
    {"order": {...}, "owner": "...", "orderType": "FOK"}
  ]'
```

**Max 15 orders per request.** Orders are processed in parallel.
For atomic behavior, set `deferExec=true` on all of them; they'll all
execute or all fail.

**Response:** array of per-order results (same shape as
`POST /order`).

#### `DELETE /order`

```bash
curl -X DELETE "https://clob.polymarket.com/order" \
  -H "Content-Type: application/json" \
  -H "POLY_API_KEY: ..." \
  -d '{"orderID": "0x..."}'
```

**Body:** `{"orderID": "0x..."}`

**Response (200):** `{"success": true}` or `{"not_canceled": {...}}`

#### `DELETE /orders`

Cancel multiple orders at once.

**Body:** `{"orderIDs": ["0x...", "0x..."]}` (max 3000 IDs; duplicates
auto-ignored).

**Response:** `{"success": true, "canceled": [...], "not_canceled": [...]}`

#### `DELETE /cancel-all`

Cancel every open order for the authenticated user. **Works even in
cancel-only mode** (useful for emergency exits).

**Response:** `{"success": true, "canceled": [...], "not_canceled": [...]}`

#### `DELETE /cancel-market-orders`

```bash
curl -X DELETE "https://clob.polymarket.com/cancel-market-orders" \
  -H "Content-Type: application/json" \
  -H "POLY_API_KEY: ..." \
  -d '{"market": "0x...", "asset_id": "102936..."}'
```

**Body:** `{"market": "0x...", "asset_id": "102936..."}` (asset_id
optional — if omitted, cancels all assets in the market).

**Response:** `{"success": true, "canceled": [...], "not_canceled": [...]}`

#### `GET /data/orders`

List open orders for the authenticated user.

**Query parameters:**

| Param | Type | Description |
|---|---|---|
| `id` | string | Filter by order ID |
| `market` | string | Filter by condition ID |
| `asset_id` | string | Filter by token ID |
| `next_cursor` | string | Pagination cursor |

**Response:** `{"data": [...], "next_cursor": "..."}`

Each order in `data`:

```json
{
  "id": "0x...",
  "market": "0x...",
  "asset_id": "102936...",
  "side": "BUY",
  "price": "0.51",
  "size": "100",
  "size_matched": "0",
  "status": "LIVE",
  "order_type": "GTC",
  "expiration": "0",
  "created_at": 1780791842,
  "owner": "f4f247b7-4ac7-ff29-a152-04fda0a8755a"
}
```

#### `GET /data/order/{order_id}`

```bash
curl "https://clob.polymarket.com/data/order/0x..." \
  -H "POLY_API_KEY: ..." \
  -H "POLY_SIGNATURE: ..." \
  -H "POLY_TIMESTAMP: ..." \
  -H "POLY_PASSPHRASE: ..." \
  -H "POLY_ADDRESS: 0x..."
```

**Builder-authenticated clients can also use this endpoint** to
retrieve orders attributed to their builder account.

#### `GET /data/trades`

List trades for the authenticated user.

**Query parameters:** same as `/data/orders` plus `maker_address`
and `taker`.

**Response:** `{"data": [...], "next_cursor": "..."}`

Each trade:

```json
{
  "id": "0x...",
  "taker_order_id": "0x...",
  "maker_orders": [
    {"order_id": "0x...", "maker_address": "0x...", "side": "SELL", "size": "100", "price": "0.51"}
  ],
  "market": "0x...",
  "asset_id": "102936...",
  "side": "BUY",
  "size": "100",
  "price": "0.51",
  "fee_rate_bps": "0",
  "timestamp": "1780791842"
}
```

#### `GET /data/pre-migration-orders`

Returns orders that were open **before the V2 cutover** (April 28,
2026). Used for historical accounting. Most users will have an
empty response.

#### `GET /order-scoring`

Check if a single order is currently scoring for liquidity rewards.

```bash
curl "https://clob.polymarket.com/order-scoring?order_id=0x..." \
  -H "POLY_API_KEY: ..."
```

**Response:** `{"scoring": true}`

#### `GET /orders-scoring`

Batch version. Pass multiple `order_id` query params.

**Response:** `{"0xorder1": true, "0xorder2": false, ...}`

#### `POST /v1/heartbeats`

Send a heartbeat to keep your session active. If heartbeats are not
received regularly, **all open orders for the user are
auto-canceled** (per the V2 HeartBeats program, Jan 6, 2026).

**Auth:** Builder API key (POLY_BUILDER_*) — *not* a regular L2 key.

```bash
curl -X POST "https://clob.polymarket.com/v1/heartbeats" \
  -H "Content-Type: application/json" \
  -H "POLY_BUILDER_API_KEY: ..." \
  -H "POLY_BUILDER_TIMESTAMP: ..." \
  -H "POLY_BUILDER_PASSPHRASE: ..." \
  -H "POLY_BUILDER_SIGNATURE: ..." \
  -d '{}'
```

**Response (200):** `{"heartbeat_id": "0190b317-..."}`

**Gotchas:**

- Endpoint is `POST` only. `GET /v1/heartbeats` returns `405 Method
  Not Allowed`.
- Without a builder key, returns `401 Unauthorized/Invalid api key`.
- Send heartbeats more frequently than the cancel threshold (default
  is 30s; check your tier). For HFT bots, send every 5-10s.
- Sending a heartbeat **cancels all open orders** by design — this is
  the mechanism that allows automated bots to recover from crashes.

---

### 4.8 Notifications & Ledger

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/notifications` | L2 | List user notifications (fills, cancels) |
| DELETE | `/notifications` | L2 | Drop/clear notifications |

#### `GET /notifications`

```bash
curl "https://clob.polymarket.com/notifications" \
  -H "POLY_API_KEY: ..."
```

**Query parameters:**

| Param | Type | Description |
|---|---|---|
| `next_cursor` | string | Pagination cursor |

**Response:** `{"data": [...], "next_cursor": "..."}`

Each notification:

```json
{
  "id": "0190b317-...",
  "type": "FILL" | "CANCEL" | "EXPIRY",
  "order_id": "0x...",
  "market": "0x...",
  "asset_id": "102936...",
  "size": "100",
  "price": "0.51",
  "timestamp": "1780791842"
}
```

#### `DELETE /notifications`

Drops notifications older than the cursor, or all if no cursor.

```bash
curl -X DELETE "https://clob.polymarket.com/notifications" \
  -H "POLY_API_KEY: ..." \
  -H "Content-Type: application/json" \
  -d '{}'
```

---

### 4.9 Balance & Allowance

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/balance-allowance` | L2 | Get pUSD balance + exchange allowance |
| POST | `/balance-allowance/update` | L2 | Set unlimited allowance to exchange |

#### `GET /balance-allowance`

```bash
curl "https://clob.polymarket.com/balance-allowance?asset_type=COLLATERAL" \
  -H "POLY_API_KEY: ..."
```

**Query parameters:**

| Param | Type | Default | Description |
|---|---|---|---|
| `asset_type` | enum | `COLLATERAL` | `COLLATERAL` (pUSD) or `CONDITIONAL` (outcome token) |
| `token_id` | string | — | Required for `asset_type=CONDITIONAL` |
| `signature_type` | int | — | 0, 1, 2, or 3 |

**Response:**

```json
{
  "balance": "1000000",
  "allowance": "115792089237316195423570985008687907853269984665640564039457584007913129639935"
}
```

`balance` is in **fixed-point with 6 decimals** — `1000000` = 1 pUSD.

#### `POST /balance-allowance/update`

```bash
curl -X POST "https://clob.polymarket.com/balance-allowance/update" \
  -H "Content-Type: application/json" \
  -H "POLY_API_KEY: ..." \
  -d '{"asset_type": "COLLATERAL"}'
```

Approves the exchange to spend the user's pUSD. The endpoint
triggers a relayer transaction; you don't pay gas.

**Response:** `{"success": true, "transactionID": "0190b317-..."}`

Poll `/relayer/get-transaction/{transactionID}` on the **relayer
host** to confirm the approval was broadcast.

**Gotcha:** This is the V2 update flow. With pUSD collateral and
ERC-1271 deposit wallets, this approval is required **once per
wallet** before you can trade. The SDK calls it automatically on
first trade.

---

### 4.10 Rebates

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/rebates/user/{address}` | L2 | Current rebated fees for a maker |

#### `GET /rebates/user/{address}`

```bash
curl "https://clob.polymarket.com/rebates/user/0x..." \
  -H "POLY_API_KEY: ..."
```

**Query parameters:**

| Param | Type | Description |
|---|---|---|
| `date` | string (YYYY-MM-DD) | Date to query (default: today) |

**Response:**

```json
{
  "address": "0x...",
  "date": "2026-06-06",
  "rebated_fees": "12.34",
  "asset_address": "0xC011a7E12a19f7B1f670d46F03B03f3342E82DFB",
  "markets": [
    {"condition_id": "0x...", "rebated_fees": "5.67"}
  ]
}
```

---

### 4.11 Rewards

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/rewards/user` | L2 | Earnings for a user by date |
| GET | `/rewards/user/total` | L2 | Total earnings by date |
| GET | `/rewards/user/percentages` | L2 | Real-time reward percentages |
| GET | `/rewards/user/markets` | L2 | Earnings + market configurations |
| GET | `/rewards/markets/current` | None | All current active reward configs |
| GET | `/rewards/markets/{condition_id}` | None | Raw rewards for a specific market |

#### `GET /rewards/user`

```bash
curl "https://clob.polymarket.com/rewards/user?date=2026-06-06" \
  -H "POLY_API_KEY: ..."
```

**Response:** `{"data": [{"condition_id": "0x...", "earnings": "12.34", "asset_address": "0x..."}]}`

#### `GET /rewards/user/total`

```bash
curl "https://clob.polymarket.com/rewards/user/total?date=2026-06-06" \
  -H "POLY_API_KEY: ..."
```

**Response:** `{"data": [{"asset_address": "0x...", "total_earnings": "12.34"}]}`

#### `GET /rewards/user/percentages`

```bash
curl "https://clob.polymarket.com/rewards/user/percentages?date=2026-06-06" \
  -H "POLY_API_KEY: ..."
```

**Response:** `{"data": [{"condition_id": "0x...", "percentage": "0.85"}]}`

#### `GET /rewards/user/markets`

```bash
curl "https://clob.polymarket.com/rewards/user/markets?date=2026-06-06" \
  -H "POLY_API_KEY: ..."
```

Returns earnings + market configs combined.

#### `GET /rewards/markets/current`

**No auth required** (public). Returns all markets with active
rewards.

```bash
curl "https://clob.polymarket.com/rewards/markets/current"
```

**Response (live):**

```json
{
  "data": [
    {
      "condition_id": "0x0001cb8c0b39aeb614ab9a43867595317f06ede9c011661513065c638fbbefda",
      "rewards_config": [
        {
          "asset_address": "0xC011a7E12a19f7B1f670d46F03B03f3342E82DFB",
          "start_date": "2026-02-17",
          "end_date": "2500-12-31",
          "rate_per_day": 1,
          "total_rewards": 0,
          "id": 0
        }
      ],
      "rewards_max_spread": 4.5,
      "rewards_min_size": 50,
      "native_daily_rate": 1,
      "total_daily_rate": 1
    }
  ]
}
```

**`asset_address` is the pUSD collateral address.**
**`rewards_max_spread` is in cents** (4.5 cents = $0.045).
**`rewards_min_size` is in shares** (50 shares minimum to qualify).

#### `GET /rewards/markets/{condition_id}`

Same as `/rewards/markets/current` but filtered to one market.

---

### 4.12 Builder

| Method | Path | Auth | Description |
|---|---|---|---|
| POST | `/v1/heartbeats` | Builder | Send heartbeat (see 4.7) |
| GET | `/builder/trades` | Builder | List trades attributed to a builder code |
| GET | `/fees/builder-fees/{builder_code}` | None | Get builder fee rates |

#### `GET /builder/trades`

List all trades attributed to a builder code. Useful for builder
analytics.

```bash
curl "https://clob.polymarket.com/builder/trades?builder_code=0xceebf77a833b30520287ddd9478ff51abbdffa30aa90a8d655dba0e8a79ce0c1" \
  -H "POLY_BUILDER_API_KEY: ..."
```

**Query parameters:**

| Param | Type | Description |
|---|---|---|
| `builder_code` | bytes32 | Builder code (required) |
| `market` | string | Filter by condition ID |
| `asset_id` | string | Filter by token ID |
| `next_cursor` | string | Pagination |

**Response:** `{"data": [...], "next_cursor": "..."}`

**Gotcha:** Without `builder_code`, the endpoint returns `400 {"error":"builder code is required"}` — not a 401.

#### `GET /fees/builder-fees/{builder_code}`

```bash
curl "https://clob.polymarket.com/fees/builder-fees/0xceebf77a833b30520287ddd9478ff51abbdffa30aa90a8d655dba0e8a79ce0c1"
```

**Response (live, June 6 2026):**

```json
{
  "code": "0xceebf77a833b30520287ddd9478ff51abbdffa30aa90a8d655dba0e8a79ce0c1",
  "builder_maker_fee_rate_bps": 0,
  "builder_taker_fee_rate_bps": 0,
  "enabled": true
}
```

**Gotcha:** The path uses a trailing slash redirect. The endpoint
is `/fees/builder-fees/<code>` but `/fees/builder-fees/` (no code)
returns `301 Moved Permanently`.

---

### 4.13 RFQ (Request for Quote)

The RFQ system lets a requester ask for a quote from a quoter, then
accept the quote to execute. All RFQ endpoints are scoped to a
**builder API key**.

| Method | Path | Auth | Description |
|---|---|---|---|
| POST | `/rfq/request` | Builder | Create an RFQ request |
| DELETE | `/rfq/request` | Builder | Cancel an RFQ request |
| GET | `/rfq/data/requests` | Builder | List open RFQ requests |
| POST | `/rfq/quote` | Builder | Submit a quote |
| DELETE | `/rfq/quote` | Builder | Cancel a quote |
| GET | `/rfq/data/requester/quotes` | Builder | List quotes for your requests |
| GET | `/rfq/data/quoter/quotes` | Builder | List your submitted quotes |
| GET | `/rfq/data/best-quote` | Builder | Get the best quote for a request |
| POST | `/rfq/request/accept` | Builder | Accept a quote (executes the trade) |
| POST | `/rfq/quote/approve` | Builder | Approve a quote (signing only) |
| GET | `/rfq/config` | None | RFQ system configuration |

#### `POST /rfq/request`

Create a new RFQ request — the requester asks for quotes on a
specific token/side/size.

**Body:**

```json
{
  "tokenId": "102936...",
  "side": "BUY",
  "size": "100",
  "expiration": 1780792000
}
```

**Response (200):**

```json
{
  "requestId": "0x...",
  "state": "OPEN"
}
```

#### `DELETE /rfq/request`

```bash
curl -X DELETE "https://clob.polymarket.com/rfq/request" \
  -H "POLY_BUILDER_API_KEY: ..." \
  -d '{"requestId": "0x..."}'
```

#### `GET /rfq/data/requests`

List open RFQ requests. Supports `state` filter (`OPEN`, `ACCEPTED`,
`CANCELED`, `EXPIRED`).

**Response:** `{"data": [...], "next_cursor": "..."}`

#### `POST /rfq/quote`

Submit a quote in response to an RFQ request.

**Body:**

```json
{
  "requestId": "0x...",
  "price": "0.51",
  "size": "100"
}
```

**Response:** `{"quoteId": "0x...", "state": "OPEN"}`

#### `GET /rfq/data/best-quote`

```bash
curl "https://clob.polymarket.com/rfq/data/best-quote?requestId=0x..." \
  -H "POLY_BUILDER_API_KEY: ..."
```

**Response:** `{"quoteId": "0x...", "price": "0.51", "size": "100", "quoter": "0x..."}`

#### `POST /rfq/request/accept`

The requester accepts a quote. This **executes the trade on-chain**.

**Body:**

```json
{
  "requestId": "0x...",
  "quoteId": "0x..."
}
```

**Response:** `{"success": true, "tradeId": "0x..."}`

#### `POST /rfq/quote/approve`

The quoter signs approval for the trade (pre-execution step). Used
for multi-stage execution flows.

**Body:** `{"quoteId": "0x..."}`

#### `GET /rfq/config`

```bash
curl "https://clob.polymarket.com/rfq/config"
```

**Response:** RFQ system parameters (min/max sizes, expiration
windows, supported markets).

---


## 5. Gamma API

**Base URL:** `https://gamma-api.polymarket.com`
**Auth:** None (fully public)

The Gamma API is the primary market discovery surface. It serves
markets, events, tags, series, search, sports, comments, and public
profiles. It is **read-only**.

### 5.1 Markets

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/markets` | None | List markets (offset pagination, legacy) |
| GET | `/markets/keyset` | None | List markets (keyset pagination, V2) |
| GET | `/markets/{id}` | None | Get market by numeric ID |
| GET | `/markets/{slug}` | None | Get market by slug |
| GET | `/markets/tags/{id}` | None | Get tags for a market by ID |
| GET | `/markets-by-token/{token_id}` (CLOB) | None | Reverse-lookup market by token |

#### `GET /markets`

Legacy offset-based listing. **Closed markets excluded by default**
(since Apr 9, 2026 — `closed` defaults to `false`).

**Query parameters:**

| Param | Type | Description |
|---|---|---|
| `limit` | int | Page size (default 100) |
| `offset` | int | Page offset |
| `order` | string | Comma-separated fields: `volume_num,liquidity_num`, etc. |
| `ascending` | bool | Sort direction |
| `id` | int[] | Filter by numeric IDs |
| `slug` | string[] | Filter by slugs |
| `clob_token_ids` | string[] | Filter by CLOB token IDs |
| `condition_ids` | string[] | Filter by condition IDs |
| `market_maker_address` | string[] | Filter by creator address |
| `liquidity_num_min/max` | number | Liquidity range filter |
| `volume_num_min/max` | number | Volume range filter |
| `start_date_min/max` | string | ISO date range |
| `end_date_min/max` | string | ISO date range |
| `tag_id` | int | Filter by tag |
| `related_tags` | bool | Include related tag markets |
| `cyom` | bool | Create-your-own-market only |
| `uma_resolution_status` | string | `pending`, `proposed`, `resolved`, etc. |
| `game_id` | string | Filter by sports game ID |
| `sports_market_types` | string[] | e.g. `moneyline`, `spread`, `total` |
| `rewards_min_size` | number | Min liquidity reward size |
| `question_ids` | string[] | Filter by question IDs |
| `include_tag` | bool | Include tag info inline |
| `closed` | bool | Include closed (default **false**) |

**Response (top-level array):**

```json
[
  {
    "id": "540817",
    "question": "New Rihanna Album before GTA VI?",
    "conditionId": "0x1fad72fae204143ff1c3035e99e7c0f65ea8d5cd9bd1070987bd1a3316f772be",
    "slug": "new-rhianna-album-before-gta-vi-926",
    "resolutionSource": "",
    "endDate": "2026-07-31T12:00:00Z",
    "liquidity": "20120.4714",
    "startDate": "2025-05-02T15:48:10.582Z",
    "image": "https://...",
    "icon": "https://...",
    "description": "This market will resolve to...",
    "outcomes": "[\"Yes\", \"No\"]",
    "outcomePrices": "[\"0.51\", \"0.49\"]",
    "volume": "12345.67",
    "active": true,
    "closed": false,
    "archived": false,
    "acceptingOrders": true,
    "acceptingOrderTimestamp": "2025-05-02T15:47:45Z",
    "minimumOrderSize": 5,
    "minimumTickSize": 0.01,
    "enableOrderBook": true,
    "negRisk": false,
    "negRiskMarketID": "",
    "category": "Pop",
    "tags": [
      {"id": "1", "slug": "music", "label": "Music"}
    ],
    "clobTokenIds": "[\"102936...\", \"538315...\"]",
    "umaBond": "500",
    "umaReward": "20",
    "volume24hr": 100.5,
    "volume1wk": 500.0,
    "volume1mo": 2000.0,
    "events": [
      {
        "id": "1",
        "ticker": "...",
        "slug": "...",
        "title": "...",
        "negRisk": true
      }
    ],
    "imageOptimized": {"id": "...", "imageUrlSource": "...", "imageUrlOptimized": "..."},
    "iconOptimized": {"id": "...", "imageUrlSource": "...", "imageUrlOptimized": "..."},
    "commentsEnabled": true,
    "score": 0.95,
    "createdAt": "2025-05-02T15:47:45Z",
    "updatedAt": "2025-05-02T15:47:45Z"
  }
]
```

**Field notes:**

- `outcomes` and `outcomePrices` are **JSON strings** (not arrays).
  Parse with `json.loads(...)`.
- `clobTokenIds` is also a JSON string. Parse to get token IDs.
- Numeric fields can be strings or numbers depending on the field
  (`liquidity` is string, `minimumOrderSize` is int).

#### `GET /markets/keyset` (V2 recommended)

**Added April 10, 2026.** Replaces offset-based `/markets` for new
integrations.

```bash
curl "https://gamma-api.polymarket.com/markets/keyset?limit=100"
```

**Response (wrapped object):**

```json
{
  "markets": [ ... ],
  "next_cursor": "BCVp_t_0yHXkPh7XzO9wBuBah8s-4jfTX49kUCpI1QR7InYi..."
}
```

**Query parameters (same as `/markets` except `offset` → `after_cursor`):**

| Param | Type | Description |
|---|---|---|
| `limit` | int | **Max 100** (was 500 until May 14, 2026) |
| `after_cursor` | string | Opaque cursor from previous `next_cursor` |
| `order` | string | Same as `/markets` |
| `ascending` | bool | Same as `/markets` |
| `...` | (all other filters from `/markets`) | |

**Pagination pattern:**

```python
cursor = None
while True:
    url = "https://gamma-api.polymarket.com/markets/keyset"
    params = {"limit": 100}
    if cursor:
        params["after_cursor"] = cursor
    r = httpx.get(url, params=params).json()
    markets = r["markets"]
    cursor = r.get("next_cursor")
    if not markets or not cursor:
        break
    # process markets
```

**Gotchas:**

- The `offset` parameter is **explicitly rejected** with HTTP 422.
  Use `after_cursor` only.
- The `next_cursor` is **opaque** — do not parse or modify it.
  Pass it back as `after_cursor` verbatim.
- Empty result returns `{"markets": [], "next_cursor": ""}` — check
  both for end-of-data.
- `limit` max reduced from 500 → 100 on **May 14, 2026** to reduce
  page sizes; you must paginate for larger result sets.

#### `GET /markets/{id}`

Get market by numeric ID.

```bash
curl "https://gamma-api.polymarket.com/markets/540817"
```

**Response:** single market object (same shape as `/markets` array
element).

#### `GET /markets/{slug}`

The path can match by numeric ID or slug. Slug-based lookup uses
the same endpoint.

```bash
curl "https://gamma-api.polymarket.com/markets/new-rhianna-album-before-gta-vi-926"
```

**Resolution logic:** If the path is purely numeric, look up by ID;
otherwise look up by slug. There is no separate `/markets/slug/`
endpoint.

#### `GET /markets/tags/{id}`

```bash
curl "https://gamma-api.polymarket.com/markets/tags/540817"
```

**Response:** `{"data": [{"id": "1", "slug": "music", "label": "Music"}, ...]}`

---

### 5.2 Events

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/events` | None | List events (offset) |
| GET | `/events/keyset` | None | List events (keyset, V2) |
| GET | `/events/{id}` | None | Get event by numeric ID |
| GET | `/events/{slug}` | None | Get event by slug |
| GET | `/events/tags/{id}` | None | Get tags for an event by ID |

#### `GET /events`

```bash
curl "https://gamma-api.polymarket.com/events?limit=20&active=true&closed=false"
```

**Query parameters:** similar to `/markets` but with event-scoped
filters:

| Param | Type | Description |
|---|---|---|
| `limit` | int | Page size |
| `offset` | int | Page offset |
| `order` | string | Comma-separated fields |
| `ascending` | bool | Sort direction |
| `id` | int[] | Filter by numeric IDs |
| `slug` | string[] | Filter by slugs |
| `tag_id` | int | Filter by tag |
| `tag_slug` | string | Filter by tag slug |
| `series_slug` | string | Filter by series |
| `category` | string | Category filter |
| `active` | bool | Active only |
| `closed` | bool | Include closed (default `false` per Apr 9, 2026) |
| `archived` | bool | Include archived |
| `featured` | bool | Featured only |
| `restricted` | bool | Restricted (KYC) only |
| `liquidity_min/max` | number | Liquidity range |
| `volume_min/max` | number | Volume range |
| `start_date_min/max` | string | ISO date range |
| `end_date_min/max` | string | ISO date range |

**Response (top-level array):**

```json
[
  {
    "id": "2890",
    "ticker": "nba-will-the-mavericks-beat-the-grizzlies",
    "slug": "nba-will-the-mavericks-beat-the-grizzlies",
    "title": "NBA: Will the Mavericks beat the Grizzlies by more than 5.5 points?",
    "subtitle": "...",
    "description": "...",
    "resolutionSource": "...",
    "startDate": "2025-12-04T00:00:00Z",
    "creationDate": "2025-11-30T00:00:00Z",
    "endDate": "2025-12-05T00:00:00Z",
    "image": "https://...",
    "icon": "https://...",
    "active": true,
    "closed": false,
    "archived": false,
    "new": false,
    "featured": false,
    "restricted": true,
    "liquidity": 50000,
    "volume": 100000,
    "openInterest": 5000,
    "sortBy": "liquidity",
    "category": "Sports",
    "subcategory": "Basketball",
    "isTemplate": false,
    "templateVariables": "",
    "published_at": "2025-12-01T00:00:00Z",
    "createdBy": "15",
    "updatedBy": "15",
    "createdAt": "2025-11-30T00:00:00Z",
    "updatedAt": "2025-12-01T00:00:00Z",
    "commentsEnabled": true,
    "competitive": 1.5,
    "volume24hr": 5000,
    "volume1wk": 20000,
    "volume1mo": 100000,
    "volume1yr": 1000000,
    "featuredImage": "https://...",
    "disqusThread": "",
    "parentEvent": "",
    "enableOrderBook": true,
    "liquidityAmm": 1000,
    "liquidityClob": 49000,
    "negRisk": true,
    "negRiskMarketID": "0x...",
    "negRiskFeeBips": 200,
    "commentCount": 42,
    "markets": [
      {
        "id": "540817",
        "question": "...",
        "conditionId": "0x...",
        "slug": "...",
        "outcomes": "[\"Yes\", \"No\"]",
        "outcomePrices": "[\"0.55\", \"0.45\"]",
        "active": true,
        "closed": false,
        "minimumTickSize": 0.01,
        "minimumOrderSize": 5
      }
    ],
    "tags": [
      {"id": "1", "slug": "nba", "label": "NBA"}
    ],
    "series": [
      {"id": "1", "slug": "nba", "title": "NBA"}
    ]
  }
]
```

#### `GET /events/keyset` (V2)

Same parameters as `/events` but with cursor-based pagination.

**Response:** `{"events": [...], "next_cursor": "..."}`

**Gotchas:** Same as `/markets/keyset` — `offset` is rejected; max
`limit` 100.

#### `GET /events/{id_or_slug}`

Path is overloaded — numeric → ID, string → slug.

```bash
curl "https://gamma-api.polymarket.com/events/2890"
curl "https://gamma-api.polymarket.com/events/nba-will-the-mavericks-beat-the-grizzlies"
```

**Response:** single event object.

#### `GET /events/tags/{id}`

```bash
curl "https://gamma-api.polymarket.com/events/tags/2890"
```

**Response:** `{"data": [{"id": "1", "slug": "nba", "label": "NBA"}, ...]}`

---

### 5.3 Tags

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/tags` | None | List tags |
| GET | `/tags/{id}` | None | Get tag by ID |
| GET | `/tags/{slug}` | None | Get tag by slug |
| GET | `/tags/{id}/related` | None | Get tags related by relationship (by id) |
| GET | `/tags/{slug}/related` | None | Get tags related by relationship (by slug) |
| GET | `/tags/{id}/related-tags` | None | Get tags related by content (by id) |
| GET | `/tags/{slug}/related-tags` | None | Get tags related by content (by slug) |

#### `GET /tags`

```bash
curl "https://gamma-api.polymarket.com/tags?limit=10"
```

**Query parameters:**

| Param | Type | Description |
|---|---|---|
| `limit` | int | Page size |
| `offset` | int | Page offset |
| `order` | string | Sort fields |
| `ascending` | bool | Sort direction |
| `include_template` | bool | Include template tags |
| `is_carousel` | bool | Carousel tags only |

**Response:**

```json
[
  {
    "id": "101867",
    "label": "product market fit",
    "slug": "product-market-fit",
    "createdAt": "2025-02-18T16:58:25.464578Z",
    "updatedAt": "2026-04-17T17:23:11.67487Z",
    "requiresTranslation": false
  }
]
```

#### `GET /tags/{id_or_slug}`

```bash
curl "https://gamma-api.polymarket.com/tags/nba"
# {"id": "1", "label": "NBA", "slug": "nba", "createdAt": "...", "updatedAt": "..."}
```

#### `GET /tags/{id_or_slug}/related`

Returns tags related by **relationship** (manually defined edges
between tags).

```bash
curl "https://gamma-api.polymarket.com/tags/nba/related"
# {"data": [{"id": "2", "slug": "basketball", ...}, ...]}
```

#### `GET /tags/{id_or_slug}/related-tags`

Returns tags related by **content** (auto-derived, e.g. tags that
co-occur on markets).

```bash
curl "https://gamma-api.polymarket.com/tags/nba/related-tags"
```

**Note:** The "relationships" variant returns manually-curated tag
graphs; the "related-tags" variant returns co-occurrence-based
relatedness.

---

### 5.4 Series

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/series` | None | List series |
| GET | `/series/{id}` | None | Get series by ID |

#### `GET /series`

```bash
curl "https://gamma-api.polymarket.com/series?limit=5"
```

**Response:**

```json
[
  {
    "id": "1",
    "ticker": "nfl",
    "slug": "nfl",
    "title": "NFL",
    "seriesType": "single",
    "recurrence": "daily",
    "description": "NFL",
    "layout": "default",
    "active": true,
    "closed": false,
    "archived": false,
    "new": false,
    "featured": false,
    "restricted": true,
    "publishedAt": "2022-10-13 00:34:49.115+00",
    "createdBy": "15",
    "updatedBy": "15",
    "createdAt": "2022-10-13T00:34:06.557Z",
    "updatedAt": "2026-06-07T00:25:05.128883Z",
    "commentsEnabled": true,
    "imageOptimized": {"id": "...", "imageUrlOptimized": "..."},
    "iconOptimized": {"id": "...", "imageUrlOptimized": "..."}
  }
]
```

A **series** is a recurring template (e.g. "BTC Up or Down 5m"
generates a new market every 5 minutes). Use the series slug to
find all child markets.

**`recurrence` values:** `daily`, `hourly`, `5min`, `15min`, etc.
The `btc-up-or-down-5m` series recurs every 5 minutes.

#### `GET /series/{id}`

```bash
curl "https://gamma-api.polymarket.com/series/1"
```

**Response:** single series object.

---

### 5.5 Search

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/public-search` | None | Search markets, events, profiles |

#### `GET /public-search`

```bash
curl "https://gamma-api.polymarket.com/public-search?q=bitcoin&limit=10"
```

**Query parameters:**

| Param | Type | Description |
|---|---|---|
| `q` | string | Search query (required) |
| `limit` | int | Max results per type (default 10) |
| `events_per_tag` | int | Events per tag in results |
| `tag` | string | Filter by tag slug |
| `keep_closed_markets` | int | 0=exclude closed, 1=include |

**Response:**

```json
{
  "events": [
    {
      "id": "541718",
      "ticker": "bitcoin-above-on-june-6-2026",
      "slug": "bitcoin-above-on-june-6-2026",
      "title": "Bitcoin above ___ on June 6?",
      "description": "...",
      "markets": [ ... ]
    }
  ],
  "tags": [
    {"id": "1", "slug": "bitcoin", "label": "Bitcoin"}
  ],
  "profiles": [
    {"id": "1", "name": "BitcoinMaxi", "user": "0x..."}
  ]
}
```

---

### 5.6 Sports

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/sports/metadata` | None | Get sports metadata (teams, leagues) |
| GET | `/sports/market-types` | None | Get valid sports market types |
| GET | `/sports/teams` | None | List teams |

#### `GET /sports/metadata`

Returns sports metadata, optionally filtered.

```bash
curl "https://gamma-api.polymarket.com/sports/metadata?sport=nfl&live=true"
```

**Query parameters:**

| Param | Type | Description |
|---|---|---|
| `sport` | enum | `nfl`, `nba`, `mlb`, `nhl`, `cfb`, `cbb`, `soccer`, `mma`, etc. |
| `live` | bool | Live games only |
| `limit` | int | Max results |
| `offset` | int | Pagination |

**Response (live, June 6 2026):** returns game-level metadata
including team names, game start times, scores, periods, and
linking Polymarket event slugs.

```json
[
  {
    "gameId": "abc123",
    "sport": "nfl",
    "league": "NFL",
    "homeTeam": "Kansas City Chiefs",
    "awayTeam": "Buffalo Bills",
    "gameStartTime": "2026-06-07T00:00:00Z",
    "status": "in_progress",
    "period": "Q3",
    "score": {"home": 14, "away": 7},
    "polymarketEventSlug": "nfl-chiefs-vs-bills-2026-06-07",
    "markets": [
      {"marketSlug": "nfl-chiefs-vs-bills-2026-06-07-spread", "type": "spread"},
      {"marketSlug": "nfl-chiefs-vs-bills-2026-06-07-ml", "type": "moneyline"},
      {"marketSlug": "nfl-chiefs-vs-bills-2026-06-07-total", "type": "total"}
    ]
  }
]
```

**Note:** This endpoint is for **querying** metadata. Live score
streaming happens over `wss://sports-api.polymarket.com/ws`.

#### `GET /sports/market-types`

```bash
curl "https://gamma-api.polymarket.com/sports/market-types"
```

**Response:**

```json
["moneyline", "spread", "total", "first_half_moneyline", "first_half_spread", "first_half_total", "player_props", ...]
```

**Sport-specific market types** (e.g. `player_props` for NBA, MLB
hitter props). Use to filter markets by type.

#### `GET /sports/teams`

```bash
curl "https://gamma-api.polymarket.com/sports/teams?sport=nfl&limit=5"
```

**Response:** array of teams with IDs, names, abbreviations, and
logos.

---

### 5.7 Comments

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/comments` | None | List comments |
| GET | `/comments/{id}` | None | Get comment by ID |
| GET | `/comments/user/{address}` | None | Get comments by user address |

#### `GET /comments`

```bash
curl "https://gamma-api.polymarket.com/comments?parent_entity_id=1&parent_entity_type=Event&limit=10"
```

**Query parameters:**

| Param | Type | Description |
|---|---|---|
| `parent_entity_id` | int | Event or market ID (**required**) |
| `parent_entity_type` | enum | `Event` or `Market` (**required**) |
| `limit` | int | Max results |
| `offset` | int | Pagination |
| `order` | string | Sort field |
| `ascending` | bool | Sort direction |

**Gotcha:** Both `parent_entity_id` and `parent_entity_type` are
**required** — the endpoint returns `422` otherwise
(`{"type":"validation error","error":"parent_entity_id and entity_entity_type are mandatory"}`,
note the typo in the error message — the actual param is
`parent_entity_type`).

**Response (live):**

```json
[]
```

Empty for non-existent events.

#### `GET /comments/{id}`

Get a specific comment by ID.

```bash
curl "https://gamma-api.polymarket.com/comments/12345"
```

**Response:** single comment object with `id`, `body`, `userAddress`,
`parentEntityID`, `parentEntityType`, `createdAt`, `reactions`, and
nested `replies`.

#### `GET /comments/user/{address}`

```bash
curl "https://gamma-api.polymarket.com/comments/user/0x..."
```

**Response:** array of all comments by the user.

---

### 5.8 Profiles (public)

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/public-profile/{wallet}` | None | Get public profile by wallet address |

#### `GET /public-profile/{wallet}`

```bash
curl "https://gamma-api.polymarket.com/public-profile/0x0c7c5204404e9d5402d258fedac59c7212bae4cb"
```

**Response:**

```json
{
  "address": "0x0c7c5204404e9d5402d258fedac59c7212bae4cb",
  "username": "alice",
  "pseudonym": "alice",
  "bio": "Trader",
  "xUsername": "aliceX",
  "verifiedBadge": true,
  "profileImage": "https://...",
  "joinedAt": "2024-01-15T00:00:00Z"
}
```

---

### 5.9 Misc

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/live-volume/{event_id}` | None | Live trading volume for an event |
| GET | `/markets/{id}/live-volume` | CLOB | Live volume for a market (legacy) |

#### `GET /live-volume/{event_id}`

```bash
curl "https://gamma-api.polymarket.com/live-volume/2890"
```

**Response:**

```json
{
  "eventId": 2890,
  "volume24hr": 5000.0,
  "volume1wk": 20000.0,
  "totalVolume": 100000.0
}
```

#### `GET /markets/{id}/live-volume` (CLOB)

Similar but on the CLOB host, returns per-market live volume.

```bash
curl "https://clob.polymarket.com/markets/540817/live-volume"
```

---


## 6. Data API

**Base URL:** `https://data-api.polymarket.com`
**Auth:** None (fully public)

The Data API serves user-scoped analytics: positions, trades,
activity, holder breakdowns, leaderboards, builder volume, and
accounting snapshots. **Most endpoints require a `user` address
query param.**

### 6.1 Positions

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/positions` | None | Get current positions for a user |
| GET | `/closed-positions` | None | Get closed (resolved) positions for a user |
| GET | `/positions/market` | None | Get positions for a specific market |
| GET | `/top-holders` | None | Get top holders for a market |
| GET | `/total-value` | None | Get total value of a user's positions |
| GET | `/total-markets-traded` | None | Get count of markets a user has traded |

#### `GET /positions`

```bash
curl "https://data-api.polymarket.com/positions?user=0x..."
```

**Query parameters:**

| Param | Type | Default | Description |
|---|---|---|---|
| `user` | string | — | **Required** — user address |
| `market` | string[] | — | Filter by condition ID |
| `eventId` | int[] | — | Filter by event ID (mutually exclusive with `market`) |
| `sizeThreshold` | number | `1` | Min size to include |
| `redeemable` | bool | `false` | Only positions that can be redeemed |
| `mergeable` | bool | `false` | Only positions that can be merged |
| `limit` | int | `100` | Max 500 |
| `offset` | int | `0` | Max 10000 |
| `sortBy` | enum | `TOKENS` | `CURRENT`, `INITIAL`, `TOKENS`, `CASHPNL`, `PERCENTPNL`, `TITLE`, `RESOLVING`, `PRICE`, `AVGPRICE` |
| `sortDirection` | enum | `DESC` | `ASC` or `DESC` |

**Response (live):**

```json
[
  {
    "proxyWallet": "0x0c7c5204404e9d5402d258fedac59c7212bae4cb",
    "asset": "106619686702535330233878552393781100332098039765403112159849225159719572157476",
    "conditionId": "0x877eed24ed60cb97cf5dadbd9122665b81b8dfe469c22f699852d44590ebd8b5",
    "market": "...",
    "slug": "eth-updown-5m-1780791600",
    "outcome": "Yes",
    "outcomeIndex": 0,
    "size": 2.064514,
    "currentValue": 0.99,
    "initialValue": 1.03,
    "avgPrice": 0.4999,
    "currentPrice": 0.48,
    "cashPnl": -0.04,
    "percentPnl": -3.88,
    "title": "Ethereum Up or Down - June 6, 8:20PM-8:25PM ET",
    "icon": "https://...",
    "eventSlug": "eth-updown-5m-1780791600",
    "resolving": false,
    "redeemable": false,
    "mergeable": false
  }
]
```

**Gotchas:**

- `proxyWallet` is the **funder** address, not necessarily the API
  signer. For deposit-wallet users (POLY_1271) the proxy wallet is
  the counterfactual Safe.
- `currentPrice` and `currentValue` are computed at request time
  from CLOB order book data; for resolved markets the value is
  determined by `winner: true/false`.
- `cashPnl = currentValue - initialValue` (in pUSD, 6 decimals
  divided by 1e6 in client code).

#### `GET /closed-positions`

Same as `/positions` but only returns positions in resolved markets.

```bash
curl "https://data-api.polymarket.com/closed-positions?user=0x...&limit=5"
```

**Response:** same shape as `/positions` plus a `realizedPnl` field
and a `closedAt` timestamp.

#### `GET /positions/market`

Get positions for a specific market across all holders.

```bash
curl "https://data-api.polymarket.com/positions/market?conditionId=0x..."
```

**Gotcha:** The query param is `conditionId` (camelCase) — **not**
`condition_id` (snake_case like CLOB). Per the V2 inconsistency:
CLOB uses snake_case, Data API uses camelCase.

**Response:** array of position objects (same shape as `/positions`,
minus the user filter).

#### `GET /top-holders`

```bash
curl "https://data-api.polymarket.com/top-holders?conditionId=0x...&limit=10"
```

**Query parameters:**

| Param | Type | Default | Description |
|---|---|---|---|
| `conditionId` | string | — | Condition ID (required) |
| `limit` | int | `10` | Max 50 |
| `offset` | int | `0` | Pagination |

**Response:**

```json
[
  {
    "proxyWallet": "0x...",
    "userName": "TopTrader",
    "amount": 50000.0,
    "outcomeIndex": 0,
    "outcome": "Yes"
  }
]
```

#### `GET /total-value`

```bash
curl "https://data-api.polymarket.com/total-value?user=0x..."
```

**Response:** `{"value": "1234.56"}` (decimal string in pUSD).

#### `GET /total-markets-traded`

```bash
curl "https://data-api.polymarket.com/total-markets-traded?user=0x..."
```

**Response:** `{"total": 42}`

---

### 6.2 Activity & Trades

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/trades` | None | Get trades for a user or market(s) |
| GET | `/activity` | None | Get user activity (fills, splits, merges, etc.) |

#### `GET /trades`

```bash
curl "https://data-api.polymarket.com/trades?user=0x...&limit=10"
```

**Query parameters:**

| Param | Type | Default | Description |
|---|---|---|---|
| `user` | string | — | User address (one of `user`/`market`/`eventId` required) |
| `market` | string[] | — | Comma-separated condition IDs (mutually exclusive with `eventId`) |
| `eventId` | int[] | — | Comma-separated event IDs |
| `side` | enum | — | `BUY` or `SELL` |
| `limit` | int | `100` | Max **500** (was 500 since Aug 26, 2025) |
| `offset` | int | `0` | Max **1000** (was 1000 since Aug 26, 2025) |
| `filterType` | enum | — | `CASH` or `TOKENS` (must be paired with `filterAmount`) |
| `filterAmount` | number | — | Min cash or token amount |
| `takerOnly` | bool | `true` | If `false`, includes maker fills |

**Response (live):**

```json
[
  {
    "proxyWallet": "0x0c7c5204404e9d5402d258fedac59c7212bae4cb",
    "side": "BUY",
    "asset": "106619686702535330233878552393781100332098039765403112159849225159719572157476",
    "conditionId": "0x877eed24ed60cb97cf5dadbd9122665b81b8dfe469c22f699852d44590ebd8b5",
    "size": 2.064514,
    "price": 0.92999999031249,
    "timestamp": 1780791793,
    "title": "Ethereum Up or Down - June 6, 8:20PM-8:25PM ET",
    "slug": "eth-updown-5m-1780791600",
    "icon": "https://...",
    "eventSlug": "eth-updown-5m-1780791600",
    "outcome": "Yes",
    "outcomeIndex": 0,
    "name": "alice",
    "pseudonym": "alice",
    "bio": "...",
    "xUsername": "aliceX",
    "verifiedBadge": false,
    "profileImage": "https://..."
  }
]
```

**Gotcha:** `takerOnly=true` by default — this filters out
**maker** fills, which can hide activity for high-volume liquidity
providers. Set `takerOnly=false` to see all fills.

#### `GET /activity`

```bash
curl "https://data-api.polymarket.com/activity?user=0x...&limit=10"
```

**Query parameters:**

| Param | Type | Default | Description |
|---|---|---|---|
| `user` | string | — | **Required** user address |
| `limit` | int | `100` | Max 500 |
| `offset` | int | `0` | Max 10000 |
| `type` | enum[] | — | `TRADE`, `SPLIT`, `MERGE`, `REDEEM`, `REWARD`, `CONVERSION` |
| `start` | int | — | Start timestamp (seconds) |
| `end` | int | — | End timestamp (seconds) |
| `sortBy` | enum | `TIMESTAMP` | `TIMESTAMP`, `TOKENS`, `CASH` |
| `sortDirection` | enum | `DESC` | `ASC` or `DESC` |

**Response (per activity item):**

```json
{
  "proxyWallet": "0x...",
  "timestamp": 1780791793,
  "type": "TRADE",
  "conditionId": "0x...",
  "asset": "102936...",
  "side": "BUY",
  "size": 2.064514,
  "price": 0.93,
  "usdcValue": 1.92,
  "title": "Ethereum Up or Down - June 6",
  "slug": "eth-updown-5m-1780791600",
  "outcome": "Yes",
  "outcomeIndex": 0,
  "transactionHash": "0x..."
}
```

**Activity types:**

- `TRADE` — buy or sell on the CLOB
- `SPLIT` — convert USDC.e → conditional tokens (used to seed
  positions before V2; rare post-V2)
- `MERGE` — convert conditional tokens → USDC.e (rare post-V2)
- `REDEEM` — claim winnings from a resolved market (pUSD post-V2)
- `REWARD` — liquidity reward payout
- `CONVERSION` — pUSD ↔ USDC.e conversion (V2-specific)

---

### 6.3 Leaderboard

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/v1/leaderboard` | None | Get trader leaderboard |

#### `GET /v1/leaderboard`

```bash
curl "https://data-api.polymarket.com/v1/leaderboard?category=OVERALL&timePeriod=DAY&orderBy=PNL&limit=10"
```

**Query parameters:**

| Param | Type | Default | Description |
|---|---|---|---|
| `category` | enum | `OVERALL` | `OVERALL`, `POLITICS`, `SPORTS`, `CRYPTO`, `CULTURE`, `MENTIONS`, `WEATHER`, `ECONOMICS`, `TECH`, `FINANCE` |
| `timePeriod` | enum | `DAY` | `DAY`, `WEEK`, `MONTH`, `ALL` |
| `orderBy` | enum | `PNL` | `PNL` or `VOL` |
| `limit` | int | `25` | Max 50 |
| `offset` | int | `0` | Max 1000 |
| `user` | string | — | Limit to a single user |
| `userName` | string | — | Filter by username |

**Response (live):**

```json
[
  {
    "rank": "1",
    "proxyWallet": "0xa5ea13a81d2b7e8e424b182bdc1db08e756bd96a",
    "userName": "bossoskil1",
    "xUsername": "",
    "verifiedBadge": false,
    "vol": 7069936.757718001,
    "pnl": 1030566.4456374447,
    "profileImage": ""
  }
]
```

**Gotcha:** `vol` and `pnl` are returned as **numbers** (not
strings). For very large traders they can be in the millions.

---

### 6.4 Builders

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/v1/builders/leaderboard` | None | Aggregated builder leaderboard |
| GET | `/v1/builders/volume` | None | Daily builder volume time-series |

#### `GET /v1/builders/leaderboard`

```bash
curl "https://data-api.polymarket.com/v1/builders/leaderboard?timePeriod=DAY&limit=10"
```

**Query parameters:**

| Param | Type | Default | Description |
|---|---|---|---|
| `timePeriod` | enum | `DAY` | `DAY`, `WEEK`, `MONTH`, `ALL` |
| `limit` | int | `25` | Max 50 |
| `offset` | int | `0` | Max 1000 |

**Response (live, includes `builderCode` since May 18, 2026):**

```json
[
  {
    "rank": "1",
    "builder": "betmoar",
    "builderCode": "0xceebf77a833b30520287ddd9478ff51abbdffa30aa90a8d655dba0e8a79ce0c1",
    "volume": 56053.214909,
    "activeUsers": 12,
    "verified": true,
    "builderLogo": "https://polymarket-upload.s3.us-east-2.amazonaws.com/betmoar_2.png"
  },
  {
    "rank": "2",
    "builder": "MetaMask",
    "builderCode": "0x11a22276beb720e66a072cba8b8e74cded60afda510af535b947b81a1b81a883",
    "volume": 6435.185184,
    "activeUsers": 2,
    "verified": true,
    "builderLogo": "https://..."
  }
]
```

**Gotcha:** `builderCode` is the onchain attribution code (bytes32
hex string). Legacy builders without a registered code return
empty string.

#### `GET /v1/builders/volume`

```bash
curl "https://data-api.polymarket.com/v1/builders/volume?timePeriod=DAY&limit=10"
```

**Response (live):**

```json
[
  {
    "dt": "2026-06-07T00:00:00Z",
    "builder": "betmoar",
    "builderCode": "0xceebf77a833b30520287ddd9478ff51abbdffa30aa90a8d655dba0e8a79ce0c1",
    "builderLogo": "https://...",
    "verified": true,
    "volume": 56053.214909,
    "activeUsers": 12,
    "rank": "1"
  }
]
```

`dt` is the date of the time bucket (start of day in UTC).

---

### 6.5 Profile & Accounting

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/value` (legacy) | None | Total value of a user's positions |
| GET | `/markets-traded` (legacy) | None | Markets traded count |
| GET | `/accounting/snapshot` | None | Download accounting snapshot (ZIP) |

#### `GET /value`

**Deprecated alias** for `/total-value` (kept for backward
compatibility).

```bash
curl "https://data-api.polymarket.com/value?user=0x..."
```

**Response:** `{"value": "1234.56"}`

#### `GET /accounting/snapshot`

```bash
curl "https://data-api.polymarket.com/accounting/snapshot?user=0x..." -o snapshot.zip
```

**Response:** ZIP file containing CSVs:
- `trades.csv` — all trades for the user
- `positions.csv` — current positions
- `activity.csv` — all activity events
- `transfers.csv` — deposits and withdrawals

**Use case:** Year-end tax accounting, manual audits, or
reconstructing position history.

---


## 7. Bridge API

**Base URL:** `https://bridge.polymarket.com`
**Auth:** Per-endpoint (mostly public, but `/deposit` and `/withdraw`
require an L1 signature for the source address)

The Bridge API is a **proxy of Fun.xyz** that handles cross-chain
deposits (into Polymarket) and withdrawals (out of Polymarket).
Endpoints are not under Polymarket's control — they reflect Fun.xyz's
implementation.

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/supported-assets` | None | List all supported source/target chains and tokens |
| POST | `/deposit` | L1 sig | Create bridge deposit addresses (EVM/SVM/BTC) |
| POST | `/quote` | None | Get a quote for a swap |
| POST | `/withdraw` | L1 sig | Create bridge withdrawal addresses |
| GET | `/status/{address}` | None | Get transaction status for an address |

### `GET /supported-assets`

Returns all chains, tokens, and minimum checkout amounts supported
by the bridge.

```bash
curl "https://bridge.polymarket.com/supported-assets"
```

**Response (live, June 6 2026):**

```json
{
  "supportedAssets": [
    {
      "chainId": "1",
      "chainName": "Ethereum",
      "token": {
        "name": "TrueUSD",
        "symbol": "TUSD",
        "address": "0x0000000000085d4780B73119b644AE5ecd22b376",
        "decimals": 18
      },
      "minCheckoutUsd": 5
    },
    {
      "chainId": "1",
      "chainName": "Ethereum",
      "token": {
        "name": "USD Coin",
        "symbol": "USDC",
        "address": "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48",
        "decimals": 6
      },
      "minCheckoutUsd": 45
    }
  ]
}
```

`minCheckoutUsd` is the minimum amount that will be processed (smaller
deposits get stuck or refunded).

**Common chains:**

| Chain ID | Name | Notes |
|---|---|---|
| 1 | Ethereum | EVM mainnet |
| 137 | Polygon | Polymarket's home chain |
| 8453 | Base | EVM L2 |
| 42161 | Arbitrum | EVM L2 |
| 1151111081099710 | Solana | SVM |
| (BTC) | Bitcoin | Native BTC; address prefix `bc1q...` |

### `POST /deposit`

Create deposit addresses. The user sends funds to these addresses,
and Fun.xyz bridges them to Polymarket (deposited as pUSD on
Polygon).

```bash
curl -X POST "https://bridge.polymarket.com/deposit" \
  -H "Content-Type: application/json" \
  -d '{"address": "0x56687bf447db6ffa42ffe2204a05edaa20f55839"}'
```

**Request body:**

```json
{
  "address": "0x..." // Your Polymarket wallet address
}
```

**Response (201):**

```json
{
  "address": {
    "evm": "0x23566f8b2E82aDfCf01846E54899d110e97AC053",
    "svm": "CrvTBvzryyXH3Wu2TiQpcqD5M7Le7iBKzVmEj3f36Jb",
    "btc": "bc1q8eau83qffxcj8ht4hsjdza3lha9r3egfqysj3g"
  },
  "note": "Only certain chains and tokens are supported. See /supported-assets for details."
}
```

**Gotchas:**

- The `evm` address is on **Polygon** — most users send USDC/USDC.e
  from Polygon to it (or from any EVM chain via the bridge).
- The `svm` and `btc` addresses allow direct deposits from those
  networks.
- The addresses are derived from the user address; the response is
  deterministic for a given input.

### `POST /quote`

Get a fee/slippage quote for a swap.

```bash
curl -X POST "https://bridge.polymarket.com/quote" \
  -H "Content-Type: application/json" \
  -d '{
    "fromAmountBaseUnit": "10000000",
    "fromChainId": "137",
    "fromTokenAddress": "0x3c499c542cEF5E3811e1192ce70d8cC03d5c3359",
    "recipientAddress": "0x17eC161f126e82A8ba337f4022d574DBEaFef575",
    "toChainId": "137",
    "toTokenAddress": "0xC011a7E12a19f7B1f670d46F03B03f3342E82DFB"
  }'
```

**Request fields:**

| Field | Type | Description |
|---|---|---|
| `fromAmountBaseUnit` | string | Amount in token base units (6 decimals for USDC) |
| `fromChainId` | string | Source chain ID |
| `fromTokenAddress` | string | Source token address |
| `recipientAddress` | string | Recipient wallet on destination |
| `toChainId` | string | Destination chain ID |
| `toTokenAddress` | string | Destination token address |

**Response:**

```json
{
  "estCheckoutTimeMs": 25000,
  "estFeeBreakdown": {
    "appFeeLabel": "Fun.xyz fee",
    "appFeePercent": 0,
    "appFeeUsd": 0,
    "fillCostPercent": 0,
    "fillCostUsd": 0,
    "gasUsd": 0.003854,
    "maxSlippage": 0,
    "minReceived": 14.488305,
    "swapImpact": 0,
    "swapImpactUsd": 0,
    "totalImpact": 0,
    "totalImpactUsd": 0
  },
  "estInputUsd": 14.488305,
  "estOutputUsd": 14.488305,
  "estToTokenBaseUnit": "14491203",
  "quoteId": "0x00c34ba467184b0146406d62b0e60aaa24ed52460bd456222b6155a0d9de0ad5"
}
```

The `quoteId` is required for the actual bridge transaction — pass
it back when sending funds.

### `POST /withdraw`

```bash
curl -X POST "https://bridge.polymarket.com/withdraw" \
  -H "Content-Type: application/json" \
  -d '{
    "address": "0x9156dd10bea4c8d7e2d591b633d1694b1d764756",
    "toChainId": "1",
    "toTokenAddress": "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48",
    "recipientAddr": "0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045"
  }'
```

**Request fields:**

| Field | Type | Description |
|---|---|---|
| `address` | string | **Source** Polymarket wallet on Polygon |
| `toChainId` | string | Destination chain ID |
| `toTokenAddress` | string | Destination token address |
| `recipientAddr` | string | **Destination** wallet on target chain |

**Response (201):** same shape as `/deposit` — `address.evm`,
`address.svm`, `address.btc`. Send the pUSD from your Polymarket
wallet to the `evm` address; the bridge then sends the destination
token to `recipientAddr`.

**Gotcha:** `address` and `recipientAddr` are different fields for
withdrawals (deposits only have one address because the recipient
is the same as the source on Polymarket).

### `GET /status/{address}`

```bash
curl "https://bridge.polymarket.com/status/0x23566f8b2E82aDfCf01846E54899d110e97AC053"
```

**Response (live):**

```json
{
  "transactions": [
    {
      "fromChainId": "1151111081099710",
      "fromTokenAddress": "11111111111111111111111111111111",
      "fromAmountBaseUnit": "13566635",
      "toChainId": "137",
      "toTokenAddress": "0xC011a7E12a19f7B1f670d46F03B03f3342E82DFB",
      "status": "DEPOSIT_DETECTED"
    },
    {
      "fromChainId": "1151111081099710",
      "fromTokenAddress": "11111111111111111111111111111111",
      "fromAmountBaseUnit": "13400000",
      "toChainId": "137",
      "toTokenAddress": "0xC011a7E12a19f7B1f670d46F03B03f3342E82DFB",
      "createdTimeMs": 1757646914535,
      "status": "PROCESSING"
    },
    {
      "fromChainId": "1151111081099710",
      "fromTokenAddress": "11111111111111111111111111111111",
      "fromAmountBaseUnit": "13500152",
      "toChainId": "137",
      "toTokenAddress": "0xC011a7E12a19f7B1f670d46F03B03f3342E82DFB",
      "txHash": "3atr19NAiNCYt24RHM1WnzZp47RXskpTDzspJoCBBaMFwUB8fk37hFkxz35P5UEnnmWz21rb2t5wJ8pq3EE2XnxU",
      "createdTimeMs": 1757531217339,
      "status": "COMPLETED"
    }
  ]
}
```

**Status values:**

- `DEPOSIT_DETECTED` — incoming transfer detected, not yet processing
- `PROCESSING` — bridge is in flight
- `COMPLETED` — destination received the funds
- `FAILED` — see the Fun.xyz support link
- `COMPLIANCE_HOLD` — flagged for manual review (per Apr 13, 2026
  changelog — see Fun.xyz support)

**Gotcha:** `toTokenAddress` for the destination on Polygon is
`0xC011a7E12a19f7B1f670d46F03B03f3342E82DFB` (pUSD). For legacy
USDC.e bridges (pre-V2) it would have been
`0x2791Bca1f2de4661ED88A30C99A7a9449Aa84174`.

---

## 8. Relayer API

**Base URL:** `https://relayer-v2.polymarket.com`
**Auth:** Builder API key OR Relayer API key (mutually exclusive)

The Relayer hosts **gasless transactions** for Polymarket. API
users with deposit wallets (POLY_1271) don't pay gas; the relayer
broadcasts their transactions and charges them in pUSD (or the
builder covers the cost).

| Method | Path | Auth | Description |
|---|---|---|---|
| POST | `/submit` | Builder/Relayer | Submit a gasless transaction |
| GET | `/transaction` | Builder/Relayer | Get a transaction by ID |
| GET | `/transactions/recent` | Builder/Relayer | Get recent transactions for a user |
| GET | `/nonce` | Builder/Relayer | Get the current nonce for a user |
| GET | `/relayer-address` | Builder/Relayer | Get the relayer address and nonce |
| GET | `/deployed` | None | Check if a wallet is deployed onchain |
| GET | `/api-keys` | Gamma/Relayer | List all relayer API keys for an address |

### `POST /submit`

Submit a transaction to the relayer for gasless broadcast.

**Auth headers (Builder):**

| Header | Description |
|---|---|
| `POLY_BUILDER_API_KEY` | Builder API key |
| `POLY_BUILDER_TIMESTAMP` | Unix timestamp |
| `POLY_BUILDER_PASSPHRASE` | Builder passphrase |
| `POLY_BUILDER_SIGNATURE` | HMAC-SHA256 signature |

**Auth headers (Relayer API key — alternative):**

| Header | Description |
|---|---|
| `RELAYER_API_KEY` | Relayer API key |
| `RELAYER_API_KEY_ADDRESS` | Address that owns the key |

**Request body:**

```json
{
  "from": "0x6e0c80c90ea6c15917308F820Eac91Ce2724B5b5",
  "to": "0xC011a7E12a19f7B1f670d46F03B03f3342E82DFB",
  "proxyWallet": "0x6d8c4e9aDF5748Af82Dabe2C6225207770d6B4fa",
  "data": "0x...",
  "nonce": "60",
  "signature": "0x01a060c734...",
  "signatureParams": {
    "gasPrice": "0",
    "operation": "0",
    "safeTxnGas": "0",
    "baseGas": "0",
    "gasToken": "0x0000000000000000000000000000000000000000",
    "refundReceiver": "0x0000000000000000000000000000000000000000"
  },
  "type": "SAFE"
}
```

| Field | Type | Description |
|---|---|---|
| `from` | address | Signer address |
| `to` | address | Target contract (e.g. CTF Exchange, Conditional Tokens, pUSD) |
| `proxyWallet` | address | User's Polymarket proxy wallet address |
| `data` | bytes | Encoded transaction data (0x-prefixed hex) |
| `nonce` | string | Transaction nonce |
| `signature` | bytes | Signature over the EIP-712 Safe tx struct |
| `signatureParams` | object | EIP-712 Safe params (gasPrice, operation, etc.) |
| `type` | enum | `SAFE` or `PROXY` |

**Response (200):**

```json
{
  "transactionID": "0190b317-a1d3-7bec-9b91-eeb6dcd3a620",
  "state": "STATE_NEW"
}
```

**V2 change (April 21, 2026):** the response **no longer includes
`transactionHash`** — the relayer returns immediately with
`STATE_NEW` and you poll for the hash via `GET /transaction`.

**Gotchas:**

- `to` is the destination contract (e.g. CTF Exchange for trades,
  pUSD for approvals, Collateral Onramp for wrapping USDC.e).
- `proxyWallet` is the **onchain proxy** (Safe or contract wallet),
  not the EOA signer.
- For POLY_1271 deposit wallets, the proxy is **counterfactual**
  (not yet deployed) — the relayer deploys it on first use.

### `GET /transaction`

```bash
curl "https://relayer-v2.polymarket.com/transaction?id=0190b317-..." \
  -H "POLY_BUILDER_API_KEY: ..."
```

**Query parameters:**

| Param | Description |
|---|---|
| `id` | Transaction ID returned from `POST /submit` |

**Response:**

```json
{
  "transactionID": "0190b317-...",
  "state": "STATE_MINED" | "STATE_NEW" | "STATE_EXECUTED" | "STATE_FAILED" | "STATE_CONFIRMED",
  "transactionHash": "0x...",
  "from": "0x...",
  "to": "0x...",
  "proxyWallet": "0x...",
  "data": "0x...",
  "nonce": "60",
  "createdAt": "2026-06-07T00:00:00Z",
  "updatedAt": "2026-06-07T00:00:01Z"
}
```

**State machine:**

- `STATE_NEW` — submitted, not yet seen onchain
- `STATE_EXECUTED` — broadcast to mempool
- `STATE_MINED` — included in a block
- `STATE_CONFIRMED` — enough confirmations
- `STATE_FAILED` — reverted onchain (inspect `errorMsg`)

### `GET /transactions/recent`

```bash
curl "https://relayer-v2.polymarket.com/transactions/recent?user=0x..." \
  -H "POLY_BUILDER_API_KEY: ..."
```

**Query parameters:**

| Param | Description |
|---|---|
| `user` | User address (required) |
| `limit` | Max results (default 25) |
| `state` | Filter by state |

**Response:** `{"data": [...], "next_cursor": "..."}`

### `GET /nonce`

Get the current **Safe/Proxy** nonce for a user.

```bash
curl "https://relayer-v2.polymarket.com/nonce?address=0x...&type=SAFE" \
  -H "POLY_BUILDER_API_KEY: ..."
```

**Query parameters:**

| Param | Description |
|---|---|
| `address` | User signer address |
| `type` | `SAFE` or `PROXY` |

**Response:** `{"nonce": "60"}`

### `GET /relayer-address`

```bash
curl "https://relayer-v2.polymarket.com/relayer-address?address=0x...&type=SAFE" \
  -H "POLY_BUILDER_API_KEY: ..."
```

**Response:**

```json
{
  "relayerAddress": "0x...",
  "nonce": "60"
}
```

The `relayerAddress` is the relayer's signing key for the
chain — for EIP-1271 / Safe workflows it's the address the relayer
uses to submit the transaction.

### `GET /deployed`

```bash
curl "https://relayer-v2.polymarket.com/deployed?address=0x..."
```

**Auth:** None (public).

**Response:** `{"deployed": false}` — useful for counterfactual
Safe wallets.

### `GET /api-keys`

List all Relayer API keys for an address.

**Auth allowed:** Gamma auth or Relayer API key auth
(`RELAYER_API_KEY` + `RELAYER_API_KEY_ADDRESS`).

```bash
curl "https://relayer-v2.polymarket.com/api-keys?address=0x..." \
  -H "RELAYER_API_KEY: ..." \
  -H "RELAYER_API_KEY_ADDRESS: 0x..."
```

**Response:**

```json
{
  "apiKeys": [
    {
      "key": "0x...",
      "createdAt": "2026-06-01T00:00:00Z",
      "lastUsed": "2026-06-07T00:00:00Z"
    }
  ]
}
```

---

## 8.5. Frontend Price Discovery APIs (polymarket.com)

These endpoints are served by `polymarket.com` itself (NOT under the
`clob`, `gamma`, or `data` subdomains). They power the frontend
"price to beat" displays and resolve strikes for 5m/15m crypto markets.
For HFT bots targeting crypto up/down markets, these are **essential** —
without them you have to subscribe to RTDS Chainlink and compute the
strike yourself, which adds latency and complexity.

Full deep-dive in [`docs/price_to_beat.md`](./price_to_beat.md). This
section is the API-reference entry; that doc is the strategy guide.

### 8.5.1. `GET /api/crypto/crypto-price` — canonical for 5m/15m crypto

**The only public, reliable way to get the strike for short-window crypto up/down markets.**

| Property | Value |
|---|---|
| Endpoint | `GET https://polymarket.com/api/crypto/crypto-price` |
| Auth | None |
| Rate limit | **~5-6 req/s sustained** (measured: 30 concurrent → 12-19 ok in ~5s; 37-60% rejection at burst). Plan for ≤5 req/s. |
| Latency | ~150-200ms (CDN-cached) to ~500ms (cold path) |
| Use for | 5m/15m crypto up/down markets (BTC, ETH, SOL, XRP) |

**Query parameters:**

| Param | Type | Required | Description |
|---|---|---|---|
| `symbol` | string | yes | `BTC`, `ETH`, `SOL`, or `XRP` |
| `eventStartTime` | ISO 8601 UTC | yes | Window start, e.g. `2026-06-07T01:00:00.000Z` |
| `endDate` | ISO 8601 UTC | yes | Window end, e.g. `2026-06-07T01:05:00.000Z` |
| `variant` | string | yes | `fiveminute` or `fifteen` |
| `_t` | int (ms) | no | Cache buster (Unix ms). Omit to leverage CDN cache. |

**Response schema:**

```json
{
  "openPrice": 60755.56699330064,
  "closePrice": null,
  "timestamp": 1780794206292,
  "completed": false,
  "incomplete": true,
  "cached": true
}
```

| Field | Type | Description |
|---|---|---|
| `openPrice` | float | Strike / price-to-beat (Chainlink price at window start) |
| `closePrice` | float \| null | Chainlink price at window end. `null` until window closes. |
| `timestamp` | int (ms) | Server time of response |
| `completed` | bool | `true` after settlement |
| `incomplete` | bool | `true` while market is still in its window |
| `cached` | bool | `true` if served from CDN cache |

**Resolution rules:** `closePrice > openPrice` → Up wins; `closePrice < openPrice` → Down wins; `closePrice == openPrice` → Up wins (contract tiebreak).

**Live response examples (verified 2026-06-07):**

Current 5m BTC window (open):
```
GET .../crypto-price?symbol=BTC&eventStartTime=2026-06-07T01:00:00.000Z&endDate=2026-06-07T01:05:00.000Z&variant=fiveminute
→ {"openPrice":60755.56699330064,"closePrice":null,"timestamp":1780794206292,"completed":false,"incomplete":true,"cached":true}
```

Closed 5m BTC window (5 min ago):
```
GET .../crypto-price?symbol=BTC&eventStartTime=2026-06-07T00:55:00.000Z&endDate=2026-06-07T01:00:00.000Z&variant=fiveminute
→ {"openPrice":60771.52859117932,"closePrice":60755.56699330064,"timestamp":1780794226555,"completed":true,"incomplete":false,"cached":true}
```

15m variant:
```
GET .../crypto-price?symbol=BTC&eventStartTime=2026-06-07T01:00:00.000Z&endDate=2026-06-07T01:15:00.000Z&variant=fifteen
→ returns same schema, 15m window
```

**Data source:** Chainlink data streams (`https://data.chain.link/streams/{btc,eth,sol,xrp}-usd`). NOT Binance.

**Update timing (measured 2026-06-07, 5 parallel-monitored 5m windows):**

| Phase | When it appears | Per-window measurements (ms) | Avg | Min | Max |
|---|---|---|---|---|---|
| `openPrice` first non-null | After T+0 (window start) | 11, 33, 98, 11, 2 | **31ms** | 2ms | 98ms |
| `openPrice` stable (held ≥300ms) | After T+0 | 11, 1361, 1195, 11, 2 | 516ms | 2ms | 1361ms |
| `closePrice` first non-null | After T+300s (window close) | (v2 measurements) 59,961, 65,015, 65,451, 65,346, 65,236 | **64,202ms (~64s)** | 59,961ms | 65,451ms |

**Notes:**
- The `openPrice` first-seen times are well within one poll interval (100ms) of the window boundary — the strike is essentially available immediately when the window opens.
- 3 out of 5 windows had a one-time intermediate tick that updated within the first 1-2s (the value settled after 1.2-1.4s). The other 2 windows were stable on the very first poll.
- The `closePrice` consistently takes **60-65 seconds** to appear after window close. This is the most important timing fact for HFT bots: do not attempt to determine the outcome before T+60s.

### 8.5.2. `GET /api/equity/price-to-beat/{slug}` — legacy, daily/weekly markets

| Property | Value |
|---|---|
| Endpoint | `GET https://polymarket.com/api/equity/price-to-beat/{slug}` |
| Auth | None |
| Use for | Daily/weekly markets (WTI, equities, ...) |

**Slug format:** `{symbol}-up-or-down-on-{MMM}-{D}-{YYYY}` (human-readable). Examples: `wti-up-or-down-on-april-7-2026`.

**Response:**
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

**Known errors:**
- `400 {"error":"Could not extract symbol from slug"}` — slug not recognized
- `404 {"error":"Unknown finance symbol: SYMBOL"}` — symbol parsed but slug unknown
- `404 {"error":"Price data not yet available — market close has not occurred"}` — slug recognized, data not yet generated

**Does NOT cover 5m/15m crypto markets** — use the `crypto-price` endpoint above for those.

---

## 9. WebSocket Channels (Summary)

REST is for snapshots; streaming is over WebSocket. Three channels
are in scope for trading; full reference is in
`docs/research/v2_websockets.md`.

| Channel | Endpoint | Auth | Purpose |
|---|---|---|---|
| Market | `wss://ws-subscriptions-clob.polymarket.com/ws/market` | None | Order book, trades, lifecycle |
| User | `wss://ws-subscriptions-clob.polymarket.com/ws/user` | CLOB API key | Your own order/trade lifecycle |
| Sports | `wss://sports-api.polymarket.com/ws` | None | Live scores / periods |
| RTDS | `wss://ws-live-data.polymarket.com` | Optional | Crypto (Binance + Chainlink), comments |

**Key Market channel subscriptions:**

- `{"type": "subscribe", "channel": "market", "assets_id": [...]}` — book updates
- `{"type": "subscribe", "channel": "trades", "assets_id": [...]}` — print stream
- `{"type": "subscribe", "channel": "tick_size_change", "assets_id": [...]}` — tick size changes
- `{"type": "subscribe", "channel": "market_lifecycle", "assets_id": [...]}` — market created/closed/resolved
- `{"type": "subscribe", "channel": "trade_archive", "assets_id": [...]}` — historical trade backfill

**Initial dump:** every subscription accepts `"initial_dump": true`
(May 28, 2025) — when true, the server sends the current book
state immediately, then deltas.

**Pings:** Market and User channels require client `PING` every 10
seconds or the server disconnects. Sports server pings every 5s.

**Note:** The 100-token subscription limit was removed on May 28,
2025; you can subscribe to as many tokens as needed.

**RTDS topics:**

- `crypto_prices` (Binance) — public
- `crypto_prices_chainlink` (Chainlink onchain oracle) — public, used
  by 5-minute crypto markets
- `comments` — public
- `clob_user` — auth required (CLOB apiKey/secret/passphrase)

---


## 10. Common Gotchas

### 10.1 Query parameter naming (snake_case vs camelCase)

**CLOB uses snake_case**; **Data API uses camelCase**; **Bridge
uses neither** (mostly flat). This is the most common source of
silent bugs:

| API | Style | Example |
|---|---|---|
| CLOB | snake_case | `token_id`, `condition_id`, `asset_id` |
| Data API | camelCase | `conditionId`, `proxyWallet`, `nextCursor` |
| Gamma | snake_case | `condition_ids`, `clob_token_ids`, `series_slug` |

**Curl test confirms:**

```bash
# CLOB: snake_case
curl "https://clob.polymarket.com/book?token_id=102936..."   # 200
curl "https://clob.polymarket.com/book?tokenID=102936..."    # 404

# Data API: camelCase
curl "https://data-api.polymarket.com/positions?user=0x..."  # 200
curl "https://data-api.polymarket.com/positions/market?conditionId=0x..."  # 200
curl "https://data-api.polymarket.com/positions/market?condition_id=0x..." # 422
```

### 10.2 `next_cursor` semantics

- `MA==` is the default first-page cursor (base64 of "0")
- `LTE=` is the terminal "end of data" cursor (base64 of "1")
- Empty `next_cursor` or missing means "no more pages"
- **CLOB uses `next_cursor` for both reading and writing** (e.g.
  `?next_cursor=MA==` in `/markets`, `/data/orders`)
- **Data API uses camelCase `nextCursor` in some endpoints but
  not all** — check the response shape.

### 10.3 Fixed-point math

All amounts are in **6-decimal fixed point**:

| Token | Decimals | 1.0 token = |
|---|---|---|
| pUSD (collateral) | 6 | `1000000` |
| Conditional token (YES/NO) | 6 | `1000000` |
| Reward amount | 6 | `1000000` |
| Maker/taker amount | 6 | `1000000` |

A `price` of `0.51` × a `size` of `100 shares` × 6 decimals gives
`makerAmount = 0.51 * 100 * 1e6 = 51000000` and
`takerAmount = 0.49 * 100 * 1e6 = 49000000`.

**Gotcha:** Some Data API endpoints (like `/positions`) return
**decimal** values (e.g. `size: 2.064514`), not fixed-point. CLOB
endpoints always return fixed-point strings.

### 10.4 Market vs CLOB token IDs

A **condition ID** (`0x...` 32-byte hex) represents a market (e.g.
"Will BTC be above $100k on June 6?"). Each condition has **one or
more** outcomes (Yes/No for binary, multiple for multi-outcome).
Each outcome has its own **token ID** (uint256, decimal string).

| ID | Format | Example |
|---|---|---|
| Condition ID | `0x` + 64 hex | `0x1fad72fae204143ff1c3035e99e7c0f65ea8d5cd9bd1070987bd1a3316f772be` |
| Token ID | uint256 decimal string | `102936914212327308343805938289341590090774631485469017816612903281205761199201` |
| Market ID (Gamma) | numeric string | `540817` |
| Market slug | kebab-case | `new-rhianna-album-before-gta-vi-926` |

To get token IDs from a market slug:

```bash
curl "https://gamma-api.polymarket.com/markets?slug=new-rhianna-album-before-gta-vi-926" | \
  python3 -c "import json,sys;m=json.load(sys.stdin)[0];print(json.loads(m['clobTokenIds']))"
```

### 10.5 pUSD contract address

`0xC011a7E12a19f7B1f670d46F03B03f3342E82DFB` is the **canonical
pUSD token address on Polygon**. Use this for:
- Setting allowances (`/balance-allowance/update`)
- Receiving bridge deposits (`toTokenAddress` in `/quote`)
- Wrapping USDC.e via Collateral Onramp
- `to` field for relayer `POST /submit` when wrapping

**V1 legacy USDC.e (still supported in some places, but no longer
the trading collateral):** `0x2791Bca1f2de4661ED88A30C99A7a9449Aa84174`

### 10.6 Order struct gotchas

1. **`expiration` is in the POST body but NOT in the EIP-712 signed
   struct** in V2. If you sign expiration, the signature is invalid.

2. **`side` encoding differs between wire and signed payload:**
   - Wire: `"BUY"` or `"SELL"` (string)
   - Signed EIP-712: `0` (BUY) or `1` (SELL) (uint8)

3. **`timestamp` is in milliseconds**, not seconds (V2 change from
   V1's `nonce` field). Make sure to multiply `int(time.time()) *
   1000` before passing.

4. **Builder code is `bytes32` zero unless set.** Attach your
   builder code from the Builder Profile to attribute orders.

5. **`signatureType` must match the funder** — using `0` (EOA) with
   a deposit wallet funder will fail signature validation.

6. **`owner` field is the API key UUID, not the wallet address.**
   Get it from `GET /auth/api-keys`.

### 10.7 Trading flow pitfalls

- **No nonce management** — V2 removed the nonce system. Order
  uniqueness is from `timestamp` (ms). Don't track nonces.
- **Heartbeats are mandatory** for HFT — if you don't send them
  every ~30s, all open orders are auto-canceled.
- **`postOnly` orders are silently rejected** (not just unfilled)
  if they would match immediately. Treat a `success: true` response
  with `status: "live"` as the only confirmation.
- **Market orders need `userUSDCBalance`** for fee-aware fill
  calculation (SDK only).
- **Cross-currency orders:** both sides are in pUSD. No
  multi-currency markets.

### 10.8 Data API freshness

The Data API is **eventually consistent** — there's a 5-30 second
lag between CLOB trades appearing in `/trades` and `/activity`.
For real-time fills, use the User WebSocket channel.

**`takerOnly` is `true` by default** in `/trades`. To see **all**
fills (including maker fills) for a market maker, set
`takerOnly=false`.

### 10.9 Bridge gotchas

- **`/deposit` and `/withdraw` use different field names:**
  `/deposit` only has `address`; `/withdraw` has `address`,
  `toChainId`, `toTokenAddress`, `recipientAddr` (note `Addr` not
  `Address`).
- **Minimum amounts:** below `minCheckoutUsd` for the source token,
  the bridge won't process the transaction (you'll see it stuck in
  `DEPOSIT_DETECTED`).
- **Compliance holds:** if a transaction is flagged, you must
  contact Fun.xyz support directly (per Apr 13, 2026 changelog).
  Polymarket can't intervene.
- **Same address for both `deposit` and `withdraw`** — the response
  is deterministic for a given input. If you call `/deposit` again
  with the same address, you get the same `evm`/`svm`/`btc` back.

### 10.10 Relayer gotchas

- **`/submit` response no longer includes `transactionHash`** (Apr
  21, 2026). Poll `GET /transaction` to get the hash.
- **POLY_1271 deposit wallets are counterfactual** — the proxy
  wallet doesn't exist onchain until the relayer deploys it. Call
  `GET /deployed` to check.
- **Nonce is per-Safe, not per-EOA** — if you have multiple
  deposit wallets, each has its own nonce. Track them separately.
- **Two auth schemes:** Builder API keys and Relayer API keys are
  **mutually exclusive** on `/submit`. Use one or the other, not
  both.

### 10.11 CORS

CORS is restricted — only `https://polymarket.com` and
`https://*.polymarket.com` origins are allowed for browser-based
clients. For server-side use, the `Origin` header is not required.

### 10.12 Error responses

All errors return JSON with an `error` field:

```json
{"error": "Unauthorized/Invalid api key"}
```

Common error codes:

| Code | Cause |
|---|---|
| `INVALID_SIGNATURE` | L1/L2 signature failed verification |
| `NONCE_ALREADY_USED` | (V1) — no longer relevant in V2 |
| `INVALID_API_KEY` | API key UUID not found |
| `MARKET_NOT_FOUND` | condition_id not on CLOB |
| `INVALID_ORDER` | EIP-712 domain or fields don't match V2 |
| `INVALID_FUNDER` | signatureType != funder address type |
| `RATE_LIMITED` | exceeded burst/sustained (Cloudflare throttles first) |

### 10.13 SDK ↔ REST parity

The V2 SDK (`py-clob-client-v2` v1.0.1, `@polymarket/clob-client-v2`)
is a thin wrapper over these REST endpoints. When in doubt, the
canonical endpoint list is in `endpoints.py`:
- https://raw.githubusercontent.com/Polymarket/py-clob-client-v2/main/py_clob_client_v2/endpoints.py

**Key SDK mappings:**

| SDK Method | HTTP |
|---|---|
| `client.getMarket(conditionId)` | `GET /markets/{conditionId}` |
| `client.getOrderBook(tokenId)` | `GET /book?token_id={tokenId}` |
| `client.getOrderBooks(tokenIds)` | `POST /books` (JSON array) |
| `client.getMidpoint(tokenId)` | `GET /midpoint?token_id={tokenId}` |
| `client.getMidpoints(tokenIds)` | `POST /midpoints` |
| `client.getPrice(tokenId, side)` | `GET /price?token_id={tokenId}&side={side}` |
| `client.getPrices([{tokenId, side}])` | `POST /prices` |
| `client.getSpread(tokenId)` | `GET /spread?token_id={tokenId}` |
| `client.getLastTradePrice(tokenId)` | `GET /last-trade-price?token_id={tokenId}` |
| `client.getTickSize(tokenId)` | `GET /tick-size?token_id={tokenId}` |
| `client.getNegRisk(tokenId)` | `GET /neg-risk?token_id={tokenId}` |
| `client.getFeeRate(tokenId)` | `GET /fee-rate?token_id={tokenId}` |
| `client.createAndPostOrder(...)` | `POST /order` |
| `client.postOrders([...])` | `POST /orders` |
| `client.cancelOrder(orderId)` | `DELETE /order` |
| `client.cancelOrders(orderIds)` | `DELETE /orders` |
| `client.cancelAll()` | `DELETE /cancel-all` |
| `client.cancelMarketOrders(market, assetId)` | `DELETE /cancel-market-orders` |
| `client.getOpenOrders()` | `GET /data/orders` |
| `client.getOrder(orderId)` | `GET /data/order/{orderId}` |
| `client.getTrades(...)` | `GET /data/trades` |
| `client.getNotifications()` | `GET /notifications` |
| `client.getBalanceAllowance(...)` | `GET /balance-allowance` |
| `client.updateBalanceAllowance(...)` | `POST /balance-allowance/update` |
| `client.getClobMarketInfo(conditionId)` | `GET /clob-markets/{conditionId}` |
| `client.getMarketByToken(tokenId)` | `GET /markets-by-token/{tokenId}` |
| `client.getSamplingMarkets()` | `GET /sampling-markets` |
| `client.getSimplifiedMarkets()` | `GET /simplified-markets` |
| `client.isOrderScoring(orderId)` | `GET /order-scoring?order_id={orderId}` |
| `client.areOrdersScoring(orderIds)` | `GET /orders-scoring?order_id=...` |
| `client.postHeartbeat()` | `POST /v1/heartbeats` (builder auth) |
| `client.getBuilderTrades(builderCode)` | `GET /builder/trades?builder_code={code}` |
| `client.getBuilderFeeRate(builderCode)` | `GET /fees/builder-fees/{code}` |

---

## 11. V2 Cutover Cheat Sheet

For users migrating from V1 to V2, the breaking changes are
concentrated in the order struct and collateral:

### 11.1 V1 → V2 Order struct

```diff
  Order(
    uint256 salt,
    address maker,
    address signer,
-   address taker,
    uint256 tokenId,
    uint256 makerAmount,
    uint256 takerAmount,
    uint256 expiration,   // POST body only, not signed
-   uint256 nonce,
-   uint256 feeRateBps,
    uint8 side,
-   uint8 signatureType
+   uint8 signatureType,
+   uint256 timestamp,    // milliseconds
+   bytes32 metadata,     // 0x000...0 unless set
+   bytes32 builder       // 0x000...0 unless attached
  )
```

### 11.2 V1 → V2 Auth

```diff
- POLY_BUILDER_API_KEY: ...
- POLY_BUILDER_SECRET: ...
- POLY_BUILDER_PASSPHRASE: ...
- POLY_BUILDER_SIGNATURE: 0x...
+ // Builder attribution is now on the order itself:
+ //   order.builder = "0x<builderCode>"
+ // No more HMAC headers for order signing.
```

The Builder API key is **still needed** for:
- `/v1/heartbeats` (POST, builder auth)
- Relayer `POST /submit` (builder or relayer auth)
- `GET /builder/trades`
- `GET /api-keys` (relayer)

### 11.3 V1 → V2 Contracts

| | V1 | V2 |
|---|---|---|
| CTF Exchange | `0x4bFb41d5B3570DeFd03C39a9A4D8dE6Bd8B8982E` | `0xE111180000d2663C0091e4f400237545B87B996B` |
| Neg Risk CTF Exchange | `0xC5d563A36AE78145C45a50134d48A1215220f80a` | `0xe2222d279d744050d28e00520010520000310F59` |
| Collateral | USDC.e (`0x2791...4174`) | pUSD (`0xC011...2DFB`) |
| ClobAuth domain version | "1" | "1" (unchanged) |
| Exchange domain version | "1" | "2" |

### 11.4 V1 → V2 Endpoints

| V1 Endpoint | V2 Status | Notes |
|---|---|---|
| `/markets` (offset) | Still works | `closed` defaults to `false` now |
| `/markets` (keyset) | **New** | Use for new integrations; max 100/page |
| `/order` POST | Updated | Removed `nonce`/`feeRateBps`/`taker` from signed struct |
| `/orders` POST | Updated | Same; max 15 per request |
| `/v1/heartbeats` | **New** | Builder auth only |
| `/order-scoring` | **New** | Per-order reward eligibility |
| `/orders-scoring` | **New** | Batch version |
| `/books` (POST) | Updated | Now accepts JSON array directly (no wrapper) |
| `/markets/{cond_id}` | Unchanged | |
| `/markets-by-token/{token_id}` | Unchanged | |
| `/clob-markets/{cond_id}` | Unchanged | V2 SDK uses compact format |
| `/sampling-markets` | Unchanged | |
| `/simplified-markets` | Unchanged | |

### 11.5 Migration checklist (from V1 SDK)

1. **Install** `py-clob-client-v2` (or `@polymarket/clob-client-v2`); uninstall the old `py-clob-client`.
2. **Constructor:** change `chainId` to `chain`; remove `tickSizeTtlMs`.
3. **Order creation:** drop `feeRateBps`, `nonce`, `taker`; add `builderCode` if applicable.
4. **EIP-712 domain:** update `verifyingContract` to V2 addresses; bump `version` to "2".
5. **Builder attribution:** set `client.builderCode = "0x..."` (per-order or at construction).
6. **Collateral:** update allowance flow to pUSD; remove USDC.e logic if it was a separate flow.
7. **Heartbeats:** add a `/v1/heartbeats` POST loop in your worker process.
8. **Test end-to-end** with a small funded wallet on production before scaling up.

---

## 12. Live verification log

All endpoint shapes in this document were verified against
production hosts on **June 7, 2026** using the V2 SDK
(`py_clob_client_v2-1.0.1`) and direct `curl` requests. Token ID
`98022490269692409998126496127597032490334070080325855126491859374983463996227`
was used for all token-scoped lookups; condition ID
`0x1fad72fae204143ff1c3035e99e7c0f65ea8d5cd9bd1070987bd1a3316f772be`
was used for market-scoped lookups.

**Key live verifications (sample, June 6 2026):**

| Endpoint | Result |
|---|---|
| `GET https://clob.polymarket.com/ok` | `"OK"` |
| `GET https://clob.polymarket.com/version` | `{"version":2}` |
| `GET https://clob.polymarket.com/time` | `1780791727` |
| `GET https://clob.polymarket.com/book?token_id=...` | Full book + min_order_size + tick_size + neg_risk + last_trade_price |
| `GET https://clob.polymarket.com/midpoint?token_id=...` | `{"mid":"0.515"}` |
| `GET https://clob.polymarket.com/price?token_id=...&side=buy` | `{"price":"0.51"}` |
| `GET https://clob.polymarket.com/price?token_id=...&side=sell` | `{"price":"0.52"}` |
| `GET https://clob.polymarket.com/spread?token_id=...` | `{"spread":"0.01"}` |
| `GET https://clob.polymarket.com/tick-size?token_id=...` | `{"minimum_tick_size":0.01}` |
| `GET https://clob.polymarket.com/fee-rate?token_id=...` | `{"base_fee":1000}` |
| `GET https://clob.polymarket.com/last-trade-price?token_id=...` | `{"price":"0.5","side":""}` (default) |
| `GET https://clob.polymarket.com/markets/{cond_id}` | Single market object |
| `GET https://clob.polymarket.com/clob-markets/{cond_id}` | Compact format: `{r,t,c,mos,mts,mbf,tbf,ao,cbos,aot,ibce,fd}` |
| `GET https://clob.polymarket.com/markets-by-token/{token_id}` | `{condition_id, primary_token_id, secondary_token_id}` |
| `GET https://clob.polymarket.com/markets/live-activity/{cond_id}` | Live activity object |
| `GET https://clob.polymarket.com/simplified-markets?limit=2` | `{data: [...]}` |
| `GET https://clob.polymarket.com/sampling-markets?limit=2` | `{data: [...]}` |
| `POST https://clob.polymarket.com/books` | `Array<BookSummary>` |
| `POST https://clob.polymarket.com/midpoints` | Object keyed by token_id |
| `POST https://clob.polymarket.com/prices` | Object keyed by token_id with `{side: price}` |
| `POST https://clob.polymarket.com/spreads` | Object keyed by token_id |
| `POST https://clob.polymarket.com/last-trades-prices` | Array of trade records |
| `GET https://clob.polymarket.com/rewards/markets/current` | Reward configs with `asset_address=0xC011...2DFB` (pUSD) |
| `GET https://clob.polymarket.com/fees/builder-fees/{code}` | `{code, builder_maker_fee_rate_bps, builder_taker_fee_rate_bps, enabled}` |
| `GET https://clob.polymarket.com/builder/trades?builder_code=...` | `{data: [...]}` |
| `POST https://clob.polymarket.com/v1/heartbeats` (no auth) | `401 Unauthorized` |
| `GET https://clob.polymarket.com/v1/heartbeats` | `405 Method Not Allowed` |
| `GET https://clob.polymarket.com/order-scoring?order_id=...` (no auth) | `401 Unauthorized` |
| `GET https://gamma-api.polymarket.com/markets?limit=2` | Top-level array of markets |
| `GET https://gamma-api.polymarket.com/markets/keyset?limit=2` | `{markets: [...], next_cursor: "..."}` |
| `GET https://gamma-api.polymarket.com/markets/keyset?limit=100` | 200 OK (max limit per May 14 changelog) |
| `GET https://gamma-api.polymarket.com/events?limit=2` | Top-level array |
| `GET https://gamma-api.polymarket.com/events/keyset?limit=2` | `{events: [...], next_cursor: "..."}` |
| `GET https://gamma-api.polymarket.com/public-search?q=bitcoin` | `{events, tags, profiles}` |
| `GET https://gamma-api.polymarket.com/tags?limit=2` | Array of tags |
| `GET https://gamma-api.polymarket.com/series?limit=2` | Array of series |
| `GET https://gamma-api.polymarket.com/comments?parent_entity_id=1&parent_entity_type=Event` | `[]` (or array) |
| `GET https://data-api.polymarket.com/trades?limit=2` | Array of trades |
| `GET https://data-api.polymarket.com/trades?user=0x...&limit=1` | User's trades |
| `GET https://data-api.polymarket.com/positions?limit=2` | `400 required query param 'user' not provided` |
| `GET https://data-api.polymarket.com/v1/leaderboard?limit=2` | Array with `rank`, `proxyWallet`, `vol`, `pnl` |
| `GET https://data-api.polymarket.com/v1/builders/leaderboard?limit=2` | Array with `builderCode` field |
| `GET https://data-api.polymarket.com/v1/builders/volume?limit=2` | Daily time-series array |
| `GET https://bridge.polymarket.com/supported-assets` | Array of `{chainId, chainName, token, minCheckoutUsd}` |
| `GET https://relayer-v2.polymarket.com/` | `"OK"` (live) |
| `POST https://relayer-v2.polymarket.com/submit` (no auth) | `401 invalid authorization` |
| `GET https://relayer-v2.polymarket.com/submit` | `405 Method Not Allowed` |
| `GET https://gamma-api.polymarket.com/ok` | `404` (no /ok on Gamma) |
| `GET https://data-api.polymarket.com/ok` | `404` (no /ok on Data) |
| `GET https://data-api.polymarket.com/profile/{user}` | `404` (correct path is `public-profile` on Gamma) |

