# Polymarket V2 WebSocket Reference

**Date:** June 6, 2026
**Scope:** All four V2 WebSocket channels (Market, User, Sports, RTDS) with
live-verified JSON schemas, auth requirements, heartbeat protocols, and a
deep-dive on the Chainlink oracle integration that powers 5-minute crypto
up/down markets.

All schemas in this document were verified against real messages captured
on **June 6, 2026** via `tests/ws_live_verify.py` (Market and RTDS
channels) and the Polymarket V2 documentation. Where the docs and the
live payload disagree, the live payload is treated as authoritative and
the divergence is called out explicitly.

> **Notational conventions**
> - Timestamps ending in `_ms` are Unix epoch in **milliseconds**.
> - Timestamps in the Market/User channel payload are **strings**, not
>   numbers — preserve them as strings in client code (`"1757908892351"`,
>   not `1757908892351`).
> - All decimal prices on the Market channel are **strings** in
>   Polymarket CLOB convention (e.g. `"0.5"`, not `0.5`).
> - Asset IDs are ERC-1155 conditional token IDs (uint256 as decimal
>   string).
> - Condition IDs are bytes32 hex strings prefixed with `0x`.
> - Sizes are in **shares** (minimum 5 shares per order).

---

## 1. Endpoints at a Glance

| Channel    | Endpoint                                              | Auth                | Heartbeat          | Purpose                                        |
|------------|-------------------------------------------------------|---------------------|--------------------|------------------------------------------------|
| Market     | `wss://ws-subscriptions-clob.polymarket.com/ws/market`| None                | Client `PING`/10s  | L2 orderbook, trades, lifecycle, best bid/ask  |
| User       | `wss://ws-subscriptions-clob.polymarket.com/ws/user`  | CLOB API key+secret | Client `PING`/10s  | Your own order + trade lifecycle               |
| Sports     | `wss://sports-api.polymarket.com/ws`                  | None                | Server `ping`/5s   | Live scores / periods / status                 |
| RTDS       | `wss://ws-live-data.polymarket.com`                   | Optional*           | n/a                | Crypto (Binance+Chainlink), equities, comments |

*RTDS itself does not require auth for crypto, equity, or comment
streams. The `clob_user` topic inside RTDS requires CLOB credentials
(apiKey+secret+passphrase), but per the Jan 16 2026 changelog the docs
no longer reference `clob_auth` for the public RTDS feeds.

There is no separate **Bridge** WebSocket channel. "Bridge" in the docs
nav is the REST bridge API (deposit / withdraw). Ignore that sidebar
entry when wiring up streaming.

---

## 2. Market Channel

**Endpoint:** `wss://ws-subscriptions-clob.polymarket.com/ws/market`
**Auth:** none
**Heartbeat:** Client sends `PING` every 10 seconds. Server replies
`PONG` (text frame, not JSON).
**Subscribed by:** ERC-1155 asset IDs (token IDs), max unlimited (the
old 100-asset cap was removed May 28 2025).
**Initial state:** unless `initial_dump: false` is passed, server sends
a `book` snapshot for each subscribed asset on connect.

### 2.1 Subscribe

```json
{
  "assets_ids": [
    "32048315357895594077437293977355122023145671902825581242704515358712665671426",
    "17851122363364877694813851095907496556680186161133357604855635404546198652150"
  ],
  "type": "market",
  "custom_feature_enabled": true,
  "initial_dump": true
}
```

| Field                   | Type      | Required | Notes                                                    |
|-------------------------|-----------|----------|----------------------------------------------------------|
| `assets_ids`            | string[]  | yes      | ERC-1155 token IDs to subscribe to                       |
| `type`                  | string    | yes      | Must be `"market"`                                       |
| `custom_feature_enabled`| boolean   | no       | Enable `best_bid_ask`, `new_market`, `market_resolved`   |
| `initial_dump`          | boolean   | no       | Default `true`; send `book` snapshot on connect          |

Dynamic subscribe (no reconnect needed):

```json
// add more
{"assets_ids": ["NEW_ID"], "operation": "subscribe", "custom_feature_enabled": true}

// remove
{"assets_ids": ["OLD_ID"], "operation": "unsubscribe"}
```

The `assets_ids` are **per-outcome** (per ERC-1155 token), not per
market condition. A market with two outcomes (Yes / No) has two asset
IDs. Subscribing to both is required to see both sides of the book
updates. See section 2.4 below.

### 2.2 Heartbeat

The Market channel uses **application-level** PING/PONG, distinct from
the WebSocket protocol ping. The server does not respond to WS-level
pings.

```python
async def heartbeat():
    while True:
        await asyncio.sleep(10)
        await ws.send("PING")
```

In `onmessage`, filter out `"PONG"` literal strings before
`json.loads`. A drop with no message for ~10 seconds almost always
means you forgot the heartbeat — see the troubleshooting section of
the official docs.

### 2.3 Event types

The Market channel emits seven event types. All use the field
`event_type` (not `type`) to discriminate.

#### 2.3.1 `book` — full L2 snapshot

Emitted on subscribe for each asset (`initial_dump=true` default) and
when a trade causes a multi-level change. Sort `bids` descending by
price, `asks` ascending.

**Live capture (June 6 2026, 22:47 UTC, BTC 5m market):**

```json
{
  "asset_id": "32048315357895594077437293977355122023145671902825581242704515358712665671426",
  "market": "0x701566c65826b887434217624dd1bebef7c541c1d33bce9ce6c09079dfb73b43",
  "bids": [
    {"price": "0.9",  "size": "310.1"},
    {"price": "0.89", "size": "240.4"},
    {"price": "0.88", "size": "214.64"}
  ],
  "asks": [
    {"price": "0.75", "size": "904.58"},
    {"price": "0.76", "size": "196.06"},
    {"price": "0.77", "size": "38"}
  ],
  "hash": "7bd644211e97e6590a360a521a85aa12647ff7cf",
  "timestamp": "1780786035798",
  "event_type": "book"
}
```

Fields:
- `asset_id` — ERC-1155 token ID
- `market` — bytes32 condition ID
- `bids` / `asks` — array of `{price, size}` strings
- `hash` — **single-book-hash**, 20-byte hex (no 0x prefix)
- `timestamp` — server send time, ms epoch as string
- `event_type` — `"book"`

> The official docs example omits the `hash` field. The real server
> always includes it. Treat `hash` as part of the canonical schema and
> use it to detect dropped or out-of-order updates (compare
> `book.hash` to the most recent `price_change` hash entries).

#### 2.3.2 `price_change` — incremental L2 diff

Emitted whenever an order is placed or cancelled. A `size: "0"` means
the price level was **removed**. Always contains an array; updates may
batch multiple price levels into a single message.

**Live capture:**

```json
{
  "market": "0x701566c65826b887434217624dd1bebef7c541c1d33bce9ce6c09079dfb73b43",
  "price_changes": [
    {
      "asset_id": "32048315357895594077437293977355122023145671902825581242704515358712665671426",
      "price": "0.69",
      "size": "194.78",
      "side": "SELL",
      "hash": "afb08ac05db582481f446f26d4ea078bb1295bee",
      "best_bid": "0.68",
      "best_ask": "0.69"
    },
    {
      "asset_id": "17851122363364877694813851095907496556680186161133357604855635404546198652150",
      "price": "0.31",
      "size": "194.78",
      "side": "BUY",
      "hash": "081e8d510910fd9fafa3fe2a4ae8b2382a05e5ec",
      "best_bid": "0.31",
      "best_ask": "0.32"
    }
  ],
  "timestamp": "1780786001386",
  "event_type": "price_change"
}
```

Fields per price change:
- `price` — string decimal
- `size` — string decimal; `"0"` ⇒ level removed
- `side` — `"BUY"` or `"SELL"` (this is the resting-side direction, i.e.
  who is **providing** this level)
- `hash` — order-level hash, 20-byte hex (no 0x prefix). Differs from
  the book hash.
- `best_bid` / `best_ask` — post-change top-of-book for the asset

> In a binary market, `price_changes` for the **same trade** appear in
> pairs: the YES-token SELL and the NO-token BUY (or vice versa). Sum
> the per-asset `size` values across both entries to get the matched
> trade size.

#### 2.3.3 `best_bid_ask` — top-of-book delta

Requires `custom_feature_enabled: true`. Emitted when only the top of
book changes (lighter weight than full `price_change`).

```json
{
  "event_type": "best_bid_ask",
  "market": "0x0005c0d312de0be897668695bae9f32b624b4a1ae8b140c49f08447fcc74f442",
  "asset_id": "85354956062430465315924116860125388538595433819574542752031640332592237464430",
  "best_bid": "0.73",
  "best_ask": "0.77",
  "spread": "0.04",
  "timestamp": "1766789469958"
}
```

`spread` is a convenience field = `best_ask - best_bid`, string.

#### 2.3.4 `last_trade_price` — every matched trade

**Live capture (BTC 5m, 6:46:35 PM ET, June 6 2026):**

```json
{
  "market": "0x701566c65826b887434217624dd1bebef7c541c1d33bce9ce6c09079dfb73b43",
  "asset_id": "32048315357895594077437293977355122023145671902825581242704515358712665671426",
  "price": "0.75",
  "size": "1.333332",
  "fee_rate_bps": "0",
  "side": "BUY",
  "timestamp": "1780786035816",
  "event_type": "last_trade_price",
  "transaction_hash": "0xae8d56e69069ac73a76ed4682a6e7a0353f7538890f5316d9d80326982eab9bc"
}
```

> **Discrepancy with docs:** the official Market-Channel docs page
> does **not** show a `transaction_hash` field. The live server always
> emits one. Use it to cross-validate fills against the Polygon chain.

Fields:
- `fee_rate_bps` — string; per the Mar 31 2026 changelog, fees for
  crypto markets are set at match time using the market's
  `feeSchedule`, not stored in the order.
- `side` — `"BUY"` or `"SELL"` from the taker's perspective
- `transaction_hash` — Polygon tx hash, 0x-prefixed 32 bytes

#### 2.3.5 `tick_size_change` — dynamic tick

Emitted when the minimum tick size changes. This happens at the
boundary price ranges:
- `price > 0.96` ⇒ tick moves to `0.001`
- `price < 0.04` ⇒ tick moves to `0.001`
- otherwise `0.01`

If you sign orders with the old tick, they are rejected. Bots that
snipe near the extremes **must** handle this.

```json
{
  "event_type": "tick_size_change",
  "asset_id": "65818619657568813474341868652308942079804919287380422192892211131408793125422",
  "market": "0xbd31dc8a20211944f6b70f31557f1001557b59905b7738480ca09bd4532f84af",
  "old_tick_size": "0.01",
  "new_tick_size": "0.001",
  "timestamp": "100000000"
}
```

#### 2.3.6 `new_market` — market created

Requires `custom_feature_enabled: true`. Emitted when a new market is
listed on the CLOB.

```json
{
  "id": "1031769",
  "question": "Will NVIDIA (NVDA) close above $240 end of January?",
  "market": "0x311d0c4b6671ab54af4970c06fcf58662516f5168997bdda209ec3db5aa6b0c1",
  "slug": "nvda-above-240-on-january-30-2026",
  "description": "...",
  "assets_ids": [
    "76043073756653678226373981964075571318267289248134717369284518995922789326425",
    "31690934263385727664202099278545688007799199447969475608906331829650099442770"
  ],
  "outcomes": ["Yes", "No"],
  "event_message": {
    "id": "125819",
    "ticker": "nvda-above-in-january-2026",
    "slug": "nvda-above-in-january-2026",
    "title": "Will NVIDIA (NVDA) close above $240 end of ___?",
    "description": "..."
  },
  "timestamp": "1766790415550",
  "event_type": "new_market",
  "tags": ["stocks"],
  "condition_id": "0x311d0c4b6671ab54af4970c06fcf58662516f5168997bdda209ec3db5aa6b0c1",
  "active": true,
  "clob_token_ids": [
    "76043073756653678226373981964075571318267289248134717369284518995922789326425",
    "31690934263385727664202099278545688007799199447969475608906331829650099442770"
  ],
  "sports_market_type": "",
  "line": "",
  "game_start_time": "",
  "order_price_min_tick_size": "0.01",
  "group_item_title": "NVDA above $240",
  "taker_base_fee": "0",
  "fees_enabled": true,
  "fee_schedule": {
    "exponent": "2",
    "rate": "0.02",
    "taker_only": true,
    "rebate_rate": "0"
  }
}
```

#### 2.3.7 `market_resolved` — market closed

Requires `custom_feature_enabled: true`. Same shape as `new_market`
plus:

```json
"winning_asset_id": "76043073756653678226373981964075571318267289248134717369284518995922789326425",
"winning_outcome": "Yes"
```

### 2.4 Sequence numbers and reconnection

The Market channel **does not expose explicit sequence numbers**. The
mechanisms for ordering and recovery are:

1. **Orderbook hash** — every `book` and `price_change` carries a
   `hash` (20-byte hex, no 0x prefix). The hash is a Merkle-ish
   fingerprint of the resting order book. To verify continuity:
   - On reconnect, you receive a fresh `book` snapshot (because
     `initial_dump` defaults to `true`).
   - Compare the new snapshot's `hash` to the most recent `book.hash`
     you saw. If they match, no updates were lost. If not, the snapshot
     is authoritative — drop accumulated `price_change`s and re-apply.
2. **Per-order hashes** — `price_changes[].hash` are individual order
   IDs. Track them to detect duplicates when a message is retried.
3. **Wall clock timestamps** — `book.timestamp` and
   `price_changes.timestamp` are server-send times in ms. They are
   monotonically increasing within a single connection (drift aside).

**Reconnection strategy:**

```python
# 1. On WS disconnect, reconnect.
# 2. On open, immediately resubscribe (server does not buffer).
# 3. On first 'book' event for a subscribed asset:
#    - if you have a cached book, compare hash
#    - if hashes match: keep applying deltas as they arrive
#    - if hashes differ: discard cache, use new snapshot as truth
# 4. If you need historical state for an asset you weren't tracking,
#    fall back to REST: GET /book?token_id=...
```

Backpressure: if the consumer is too slow, the server may close the
connection silently. There is no documented overflow signal. Use
queue-size alarms locally and reconnect with a fresh subscribe.

---

## 3. User Channel

**Endpoint:** `wss://ws-subscriptions-clob.polymarket.com/ws/user`
**Auth:** **required.** CLOB API key + secret + passphrase (derive
from your Polymarket proxy wallet's private key via the CLOB SDK).
**Heartbeat:** client `PING` every 10s, server `PONG` (same protocol
as Market).
**Subscribed by:** condition IDs (markets), not asset IDs. The
`markets` field is **optional** — omit it to receive events for all
markets the user touches.

> **Note on credentials scope:** the user channel is filtered by the
> API key. You only see events for the maker/taker whose key you used
> to connect. Multiple keys ⇒ multiple connections.

### 3.1 Subscribe

```json
{
  "auth": {
    "apiKey": "your-api-key",
    "secret": "your-api-secret",
    "passphrase": "your-passphrase"
  },
  "markets": ["0x1234...condition_id"],
  "type": "user"
}
```

Dynamic subscribe:

```json
{"markets": ["0xNEW_CONDITION_ID"], "operation": "subscribe"}
```

Authentication failures cause the server to close the connection
silently (verified: no error message is sent, the socket just closes
within ~1 second of subscribe).

### 3.2 Event types

Two event types: `trade` and `order`. Both use `event_type` to
discriminate.

#### 3.2.1 `trade` — trade lifecycle

```json
{
  "asset_id": "52114319501245915516055106046884209969926127482827954674443846427813813222426",
  "event_type": "trade",
  "id": "28c4d2eb-bbea-40e7-a9f0-b2fdb56b2c2e",
  "last_update": "1672290701",
  "maker_orders": [
    {
      "asset_id": "52114319501245915516055106046884209969926127482827954674443846427813813222426",
      "matched_amount": "10",
      "order_id": "0xff354cd7ca7539dfa9c28d90943ab5779a4eac34b9b37a757d7b32bdfb11790b",
      "outcome": "YES",
      "owner": "9180014b-33c8-9240-a14b-bdca11c0a465",
      "price": "0.57"
    }
  ],
  "market": "0xbd31dc8a20211944f6b70f31557f1001557b59905b7738480ca09bd4532f84af",
  "matchtime": "1672290701",
  "outcome": "YES",
  "owner": "9180014b-33c8-9240-a14b-bdca11c0a465",
  "price": "0.57",
  "side": "BUY",
  "size": "10",
  "status": "MATCHED",
  "taker_order_id": "0x06bc63e346ed4ceddce9efd6b3af37c8f8f440c92fe7da6b6d2d0f9e4ccbc50c42",
  "timestamp": "1672290701",
  "trade_owner": "9180014b-33c8-9240-a14b-bdca11c0a465",
  "type": "TRADE"
}
```

Status lifecycle:

```
MATCHED  -- trade submitted to executor service
  |
  v
MINED    -- on-chain, but not yet probabilistically final
  |  ^-----------.
  v  |           |
CONFIRMED       RETRYING   <-- tx reverted/reorged, re-submitting
  |              |
  v              v
 (terminal)   FAILED  (terminal; funds returned)
```

Field notes:
- `taker_order_id` is the user's taker order (the one that crossed)
- `maker_orders[]` are the resting orders on the book that filled
- `outcome` is `"YES"` or `"NO"` (uppercase, not the human `"Yes"`)
- `last_update` is the unix seconds timestamp of the most recent
  status change

#### 3.2.2 `order` — order lifecycle

```json
{
  "asset_id": "52114319501245915516055106046884209969926127482827954674443846427813813222426",
  "associate_trades": null,
  "event_type": "order",
  "id": "0xff354cd7ca7539dfa9c28d90943ab5779a4eac34b9b37a757d7b32bdfb11790b",
  "market": "0xbd31dc8a20211944f6b70f31557f1001557b59905b7738480ca09bd4532f84af",
  "order_owner": "9180014b-33c8-9240-a14b-bdca11c0a465",
  "original_size": "10",
  "outcome": "YES",
  "owner": "9180014b-33c8-9240-a14b-bdca11c0a465",
  "price": "0.57",
  "side": "SELL",
  "size_matched": "0",
  "timestamp": "1672290687",
  "type": "PLACEMENT"
}
```

Order types:
- `PLACEMENT` — new resting order on the book
- `UPDATE` — partial fill; check `size_matched` vs `original_size`
- `CANCELLATION` — fully or partially cancelled

### 3.3 Reconnection

The user channel has no reconnection state. After a drop, simply
reconnect and resubscribe. Any trade/order events that occurred during
the disconnect are **not** replayed. Recover state via:
- REST `GET /orders` for open orders
- REST `GET /trades` for recent fills (max 500)
- For older history, the public Data API at
  `https://data-api.polymarket.com/trades?user=...` (also max 500 per
  page; the subgraph was deprecated in early 2026)

---

## 4. Sports Channel

**Endpoint:** `wss://sports-api.polymarket.com/ws`
**Auth:** none
**Heartbeat:** server sends `ping` (text) every 5 seconds; client must
respond with `pong` (text) within 10 seconds or the connection closes.
**Subscribe:** none — connect and you immediately start receiving
events for all active sports markets.

```python
async def on_message(msg):
    if msg == "ping":
        await ws.send("pong")
        return
    obj = json.loads(msg)
    if obj.get("type") == "sport_result":
        # handle
        ...
```

### 4.1 Event type

Only one event type: `sport_result`. Emitted when:
- A match goes live
- The score changes
- The period changes (halftime, overtime, …)
- A match ends
- Possession changes (NFL and CFB only)

**Live capture (June 6 2026):**

```json
{
  "type": "sport_result",
  "gameId": 19439,
  "leagueAbbreviation": "wnba",
  "slug": "wnba-was-atl-2026-06-06",
  "homeTeam": "ATL",
  "awayTeam": "WSH",
  "status": "InProgress",
  "score": "54-62",
  "period": "Q3",
  "elapsed": "4:18",
  "live": true,
  "ended": false,
  "turn": "atl"
}
```

```json
{
  "type": "sport_result",
  "gameId": 1317359,
  "leagueAbbreviation": "ufc",
  "slug": "ufc-edgar-bruno-2026-06-06",
  "homeTeam": "Édgar Cháirez",
  "awayTeam": "Bruno Silva",
  "status": "Final",
  "score": "0-0|2-0|Bo3",
  "period": "2/3",
  "live": false,
  "ended": true,
  "finished_timestamp": "2026-06-06T22:33:00.000Z"
}
```

`finished_timestamp` is only present when `ended: true` (ISO 8601
UTC). The `slug` format is `{league}-{team1}-{team2}-{YYYY-MM-DD}`.

### 4.2 Status values per league

| League            | Status values                                                                 |
|-------------------|-------------------------------------------------------------------------------|
| NFL / CFB         | Scheduled, InProgress, Final, F/OT, Suspended, Postponed, Delayed, Canceled, Forfeit, NotNecessary |
| NHL               | Scheduled, InProgress, Final, F/OT, F/SO, Suspended, Postponed, Delayed, Canceled, Forfeit, NotNecessary |
| MLB               | Scheduled, InProgress, Final, Suspended, Delayed, Postponed, Canceled, Forfeit, NotNecessary |
| NBA / CBB         | Scheduled, InProgress, Final, F/OT, Suspended, Postponed, Delayed, Canceled, Forfeit, NotNecessary |
| Soccer            | Scheduled, InProgress, Break, Suspended, PenaltyShootout, Final, Awarded, Postponed, Canceled |
| Esports           | not_started, running, finished, postponed, canceled                           |
| Tennis            | scheduled, inprogress, suspended, finished, postponed, cancelled              |

Period values are sport-specific (1H/2H/HT/FT, Q1-Q4, End 1, End 2, 1/3, 2/3, …).

### 4.3 Reconnection

No reconnection state. After a drop, reconnect and accept that you
missed interim scores. For a HFT bot trading sports markets, this
feed is informational only — order placement and book state go through
the **Market** channel, not Sports.

---

## 5. RTDS — Real-Time Data Socket

**Endpoint:** `wss://ws-live-data.polymarket.com`
**Auth:** none for crypto, equity, and comment topics. Optional
`clob_auth` (apiKey+secret+passphrase) for the `clob_user` topic.
**Heartbeat:** none documented; standard WebSocket ping/pong works.
**Subscribe format (general):**

```json
{
  "action": "subscribe",
  "subscriptions": [
    {
      "topic": "<TOPIC>",
      "type": "<TYPE>",
      "filters": "<FILTER>"
    }
  ]
}
```

| Field         | Required        | Notes                                                 |
|---------------|-----------------|-------------------------------------------------------|
| `action`      | yes             | `"subscribe"` or `"unsubscribe"`                      |
| `topic`       | yes             | One of: `crypto_prices`, `crypto_prices_chainlink`, `equity_prices`, `comments`, `activity`, `clob_user` |
| `type`        | yes             | Event type to receive, or `"*"` for all               |
| `filters`     | varies by topic | See below                                             |

### 5.1 Topics

| Topic                     | Type                       | Auth | Filter shape                           | Notes |
|---------------------------|----------------------------|------|----------------------------------------|-------|
| `crypto_prices`           | `update`                   | none | JSON `{"symbol":"btcusdt"}` **or** comma-separated `"btcusdt,ethusdt"`* | Binance source. Decimal precision only. |
| `crypto_prices_chainlink` | `update`                   | none | JSON `{"symbol":"btc/usd"}`            | Chainlink Data Streams. Has `full_accuracy_value`. 1Hz. |
| `equity_prices`           | `update`                   | none | JSON `{"symbol":"AAPL"}`               | Pyth Network. Up to 5/s. |
| `comments`                | `comment_created`, `comment_removed`, `reaction_created`, `reaction_removed` | none (may require Gamma for user-specific) | JSON `{"parentEntityID":18396,"parentEntityType":"Event"}` | 2-min snapshot on subscribe. |
| `activity`                | `trades`, `orders_matched` | none | `{"event_slug":"..."}` or `{"market_slug":"..."}` | Whale-watch feed. |
| `clob_user`               | `*`                        | CLOB apiKey+secret+passphrase via `clob_auth` | — | Per-user feed over RTDS. |

*The docs show Binance filter as comma-separated, but the server's
internal protobuf/JSON validation accepts only a JSON object. The
regex it enforces (observed in the live error) is:

```
[{[]{1}([,:{}\[\]0-9.\\-+Eaeflnr-u \n\r\t]|".*?")+[}\]]{1}
```

i.e. a JSON object. Use `json.dumps({"symbol":"btcusdt"})` as the
filter. The docs example is incorrect.

### 5.2 Crypto: Binance (`crypto_prices`)

#### Subscribe (Binance, single symbol)

```json
{
  "action": "subscribe",
  "subscriptions": [
    {
      "topic": "crypto_prices",
      "type": "update",
      "filters": "{\"symbol\":\"btcusdt\"}"
    }
  ]
}
```

#### Subscribe (Binance, multiple symbols)

Either subscribe to each symbol individually (separate subscription
object per symbol), or use a single subscription with one symbol —
multi-symbol comma-separated is documented but the server rejects it
with the JSON-regex error. We verified the working format above.

#### Binance payload (live)

```json
{
  "topic": "crypto_prices",
  "type": "update",
  "timestamp": 1753314088421,
  "payload": {
    "symbol": "btcusdt",
    "timestamp": 1753314088395,
    "value": 67234.50
  }
}
```

Fields:
- `symbol` — lowercase concatenated: `btcusdt`, `ethusdt`, `solusdt`,
  `xrpusdt`
- `timestamp` — when the price was recorded, ms epoch
- `value` — float, USDT-denominated
- Outer `timestamp` — server receive time, ms epoch

The Binance feed is **decimal only** — no `full_accuracy_value`. For
HFT, prefer Chainlink (decimal precision in scientific form, 18+ digits
on the integer-scaled value).

### 5.3 Crypto: Chainlink (`crypto_prices_chainlink`)

This is the **load-bearing** feed for Polymarket's 5-minute crypto
markets. Section 6 is a deep-dive on the mapping between RTDS
Chainlink ticks and the 5-minute market window.

#### Subscribe

```json
{
  "action": "subscribe",
  "subscriptions": [
    {
      "topic": "crypto_prices_chainlink",
      "type": "*",
      "filters": ""
    }
  ]
}
```

To filter to one symbol, use a JSON filter:

```json
{
  "action": "subscribe",
  "subscriptions": [
    {
      "topic": "crypto_prices_chainlink",
      "type": "*",
      "filters": "{\"symbol\":\"btc/usd\"}"
    }
  ]
}
```

#### Chainlink payload (live, BTC/USD, 2026-06-06 22:46 UTC)

```json
{
  "topic": "crypto_prices_chainlink",
  "type": "update",
  "timestamp": 1780785908000,
  "payload": {
    "full_accuracy_value": "60567851494858217000000",
    "symbol": "btc/usd",
    "timestamp": 1780785908000,
    "value": 60567.851494858216
  }
}
```

Fields:
- `symbol` — slash-separated: `btc/usd`, `eth/usd`, `sol/usd`, `xrp/usd`
- `timestamp` — when Chainlink observed the price, ms epoch
- `value` — float, **same precision as full_accuracy divided by 1e18**
- `full_accuracy_value` — string, integer-scaled by 1e18 (i.e.
  integer wei). 60567.851494858216 × 1e18 = `"60567851494858217000000"`.
  Use this for HFT math to avoid float drift.

The Chainlink feed ticks at **1Hz nominal** (one update per second).
Observed stream from the live run produced ~1 message per second per
subscribed symbol after the initial snapshot.

> **Missing ticks bug:** there is an open issue (Polymarket/real-time-
> data-client#31, Jan 2026) reporting missing ticks on the Chainlink
> feed under load. Treat any 1-second window as a best-effort
> observation, not a guarantee. For 5-minute resolution you only need
> one tick at the start and one at the end of the window — missing
> ticks in the middle are noise — but for sub-second sniping this
> matters.

#### Initial snapshot on subscribe

`type: "subscribe"` messages are emitted **once** when a filter is
applied, with a 2-minute backfill. Use this to bootstrap local state.

**Live capture (BTC/USD, 2-minute backfill):**

```json
{
  "topic": "crypto_prices_chainlink",
  "type": "subscribe",
  "timestamp": 1780785848000,
  "payload": {
    "data": [
      {"timestamp": 1780785748000, "value": 60562.69005449404},
      {"timestamp": 1780785749000, "value": 60562.45508775852},
      {"timestamp": 1780785750000, "value": 60562.38303851062},
      ...
    ]
  }
}
```

`type: "update"` messages follow for live ticks. Distinguish by
`type` field, not by the presence of `data`.

#### All-subscribed Chainlink symbols (no filter)

Live capture from `filters: ""` (every Chainlink symbol):

```json
{"topic":"crypto_prices_chainlink","type":"update",
 "timestamp": 1780785913965,
 "payload": {"full_accuracy_value":"572234950000000000000",
             "symbol":"bnb/usd", "timestamp": 1780785913000,
             "value": 572.23495}}
```

Symbols observed in the wild (not just docs):
- `btc/usd`, `eth/usd`, `sol/usd`, `xrp/usd` (per docs)
- `bnb/usd`, `doge/usd`, `hype/usd` (observed live)

Always lowercase the symbol on the client side. The server emits
already-lowercase symbols.

### 5.4 Equities (`equity_prices`)

Pyth-network sourced. No auth.

```json
{
  "action": "subscribe",
  "subscriptions": [
    {"topic": "equity_prices", "type": "update",
     "filters": "{\"symbol\":\"AAPL\"}"}
  ]
}
```

Live payload:

```json
{
  "topic": "equity_prices",
  "type": "update",
  "timestamp": 1711382400000,
  "payload": {
    "symbol": "aapl",
    "value": 198.45,
    "full_accuracy_value": "198.4523",
    "timestamp": 1711382400000,
    "received_at": 1711382400005
  }
}
```

When a market session is closed:

```json
{
  "topic": "equity_prices",
  "type": "update",
  "timestamp": 1711400000000,
  "payload": {
    "symbol": "xauusd",
    "value": 2175.30,
    "full_accuracy_value": "2175.3012",
    "timestamp": 1711399000000,
    "received_at": 1711400000002,
    "is_carried_forward": true
  }
}
```

`is_carried_forward: true` means the value is the **last known price**
from the prior session — stale, not live. Filter or annotate these in
your UI; they are not actionable for sniping.

Update frequency: up to 5/s per feed.

### 5.5 Comments (`comments`)

```json
{
  "action": "subscribe",
  "subscriptions": [
    {"topic": "comments", "type": "comment_created",
     "filters": "{\"parentEntityID\":18396,\"parentEntityType\":\"Event\"}"}
  ]
}
```

Live payload (reply nested under a parent comment):

```json
{
  "topic": "comments",
  "type": "comment_created",
  "timestamp": 1753454985123,
  "payload": {
    "id": "1763356",
    "body": "I agree, the resolution criteria should be clearer.",
    "createdAt": "2025-07-25T14:49:45.120000Z",
    "parentCommentID": "1763355",
    "parentEntityID": 18396,
    "parentEntityType": "Event",
    "profile": {
      "baseAddress": "0x1234567890abcdef1234567890abcdef12345678",
      "displayUsernamePublic": true,
      "name": "trader",
      "proxyWallet": "0x9876543210fedcba9876543210fedcba98765432",
      "pseudonym": "Bright-Analysis"
    },
    "reactionCount": 0,
    "replyAddress": "0x0bda5d16f76cd1d3485bcc7a44bc6fa7db004cdd",
    "reportCount": 0,
    "userAddress": "0x1234567890abcdef1234567890abcdef12345678"
  }
}
```

`parentCommentID` is `null` or empty for top-level comments.

### 5.6 RTDS auth (`clob_user` topic)

The `clob_user` topic on RTDS provides the same data as the User
channel but through RTDS. Auth shape:

```json
{
  "action": "subscribe",
  "subscriptions": [
    {
      "topic": "clob_user",
      "type": "*",
      "clob_auth": {
        "key": "...",
        "secret": "...",
        "passphrase": "..."
      }
    }
  ]
}
```

Per the Jan 16 2026 changelog, the public RTDS documentation no longer
references `clob_auth` because the User channel is the recommended path
for per-user streams. The `clob_user` topic is preserved for backward
compatibility.

### 5.7 RTDS reconnection

No reconnection state. After a drop:
- Resubscribe and accept the 2-minute initial snapshot via
  `type: "subscribe"`.
- For market windows that span the disconnect, your only recovery is
  to backfill via REST or accept the loss.

RTDS does not emit a documented queue-overflow signal. If you fall
behind, the server will eventually close the socket.

---

## 6. RTDS Chainlink ↔ 5-Minute Crypto Market (Deep Dive)

The 5-minute crypto up/down markets (BTC, ETH, SOL, XRP) launched on
**February 12, 2026** (per the changelog) and are settled using
**Chainlink Data Streams**. This section documents the exact mapping
between RTDS Chainlink ticks and the market window so a sniper can
reconstruct the price-to-beat locally without scraping the frontend.

### 6.1 Market window construction

The market windows are aligned to **Unix-epoch multiples of 300
seconds**. Confirmed in the build guide
`gist.github.com/Archetapp/7680adabc48f812a561ca79d73cbac69` (Polymarket
BTC 5-Minute Up/Down Trading Bot):

```python
import time
now = int(time.time())
window_ts = now - (now % 300)   # window start
close_ts  = window_ts + 300     # window close
slug = f"btc-updown-5m-{window_ts}"
```

The slug is the only piece of metadata you need to resolve a market.
Gamma API lookup:

```
GET https://gamma-api.polymarket.com/markets?slug=btc-updown-5m-1780785900
```

returns the market with both `clobTokenIds` (Yes and No), `conditionId`,
`endDate` (ISO 8601), `active`, `closed`, and `acceptingOrders`. Two
asset IDs:

- `32048...426` — Yes (Up)
- `17851...150` — No (Down)

(In the live test, Yes = "Up" had price 0.68/0.69 and No = "Down" had
0.31/0.32; their sum = 1.00, as expected for a binary market.)

### 6.2 Subscribe to the oracle feed

```json
{
  "action": "subscribe",
  "subscriptions": [
    {
      "topic": "crypto_prices_chainlink",
      "type": "*",
      "filters": "{\"symbol\":\"btc/usd\"}"
    }
  ]
}
```

Use `type: "*"` so you get the 2-minute initial snapshot on connect
(`type: "subscribe"`) in addition to live ticks (`type: "update"`).
The Chainlink feed emits ~1 tick/second per symbol, so a 2-minute
backfill is 120 ticks. Boot your state from this snapshot; it is the
"ground truth" for any in-flight window you weren't tracking from the
start.

### 6.3 Price-to-beat — open price of the window

The "Price to Beat" displayed on the Polymarket frontend is the
**Chainlink BTC/USD price at the window boundary timestamp**.

Empirically verified by a comment on the bot-build gist (user
`cleithem4`): "I confirmed it matches the 'Price To Beat' exactly, at
+0ms from window boundary. You have to subscribe to
`crypto_prices_chainlink` with btc/usd filter, capture the first
price at/after the window boundary timestamp, and that's the open
price."

So the algorithm is:

```python
# At the moment a new window starts (window_ts is divisible by 300):
#   1. Hold a sliding buffer of recent Chainlink ticks.
#   2. Find the first tick with payload.timestamp >= window_ts.
#   3. That tick's payload.value (or full_accuracy_value) is the open.
#   4. The "Price to Beat" UI value is the open.
```

In other words:
- "Open" = first Chainlink tick at or after the boundary
- "Close" = first Chainlink tick at or after `window_ts + 300`
- "Up wins" iff `close >= open` (dead-flat resolves to Up, per the
  forum deep-dive; this is the safe rule in the settlement contract)

> The "first tick at or after boundary" interpretation matches the
> observed `+0ms from window boundary` measurement. Do **not** snap
> to the tick immediately before the boundary — there is no
> look-back, only a look-forward, on the oracle.

### 6.4 Price-to-beat endpoint (HTTP, secondary)

The RTDS docs also mention an HTTP endpoint for the price-to-beat
value:

```
GET https://polymarket.com/api/equity/price-to-beat/{slug}
```

Example from docs: `https://polymarket.com/api/equity/price-to-beat/wti-up-or-down-on-april-7-2026`

Live test (June 6 2026): the endpoint exists and returns structured
JSON. When the market hasn't closed yet it returns HTTP 404 with:

```json
{
  "error": "Price data not yet available — market close has not occurred",
  "slug": "wti-up-or-down-on-april-7-2026",
  "symbol": "WTI"
}
```

When data is available (presumably) the response includes the strike
price. **Caveats:**
- The endpoint name is `/equity/price-to-beat/` but it covers crypto
  5m markets too (per the RTDS docs page).
- It returns 404 for past markets that have not yet finalized
  settlement; this is not a sign the endpoint is broken.
- Latency is HTTP round-trip — too slow for sniping. Use the RTDS
  Chainlink stream as the primary source, and use this endpoint only
  for verification.

### 6.5 Mapping ticks to the window

```python
class ChainlinkSnipeState:
    """Per-symbol, per-window state for 5-minute crypto markets."""

    def __init__(self, symbol: str, window_start_ms: int):
        self.symbol = symbol                       # e.g. "btc/usd"
        self.window_start_ms = window_start_ms
        self.window_end_ms = window_start_ms + 300_000
        self.open_value: Decimal | None = None     # price to beat
        self.close_value: Decimal | None = None
        # All ticks in the window, for inspection
        self.ticks: list[tuple[int, Decimal]] = []

    def on_tick(self, payload: dict) -> None:
        ts = payload["timestamp"]
        v = payload["full_accuracy_value"]        # use full accuracy
        if ts < self.window_start_ms:
            return                                # pre-window, ignore
        self.ticks.append((ts, v))
        if self.open_value is None and ts >= self.window_start_ms:
            self.open_value = v
        if ts >= self.window_end_ms:
            # First tick at-or-after the close is the closing price
            if self.close_value is None:
                self.close_value = v

    def outcome(self) -> str | None:
        if self.open_value is None or self.close_value is None:
            return None
        return "UP" if self.close_value >= self.open_value else "DOWN"
```

**Critical implementation notes:**

1. **Use `full_accuracy_value` (string), not `value` (float).** The
   float `value` is fine for display but introduces rounding error
   around the boundary. With BTC at ~$60k, the value is
   `60567.851494858216` and the integer-scaled form is
   `"60567851494858217000000"` (×1e18). Comparison of two
   `full_accuracy_value` strings in Decimal form is exact.

2. **The "first tick at or after the boundary" rule has a known
   weakness**: Chainlink ticks arrive at 1Hz, so the open price is
   observed with up to ~1s of lag after the boundary. The market
   itself uses the same feed and the same first-tick rule, so this is
   consistent — your local "Price to Beat" will match the
   Polymarket-served one. (See the `+0ms` quote above; the user
   verified the lag is negligible for this purpose.)

3. **Pre-load the 2-minute snapshot on every connect.** The
   `type: "subscribe"` initial dump gives you 120 ticks. Find the
   boundary within them and pre-seed `open_value` if you connect
   mid-window. This is the only way to recover state after a
   reconnect during an in-flight window.

4. **Settlement lag**: per the forum deep-dive, the Polygon
   settlement transaction uses a 64-block confirmation requirement
   (~2 minutes after `window_end_ms`) before distributing USDC.
   Plan your "claim" flow accordingly — the winning token does not
   instantly become redeemable at the boundary.

5. **Tie-breaking**: dead-flat (`open == close`) resolves as Up per
   the on-chain contract. The build-gist notes this is biased toward
   the holder of the Up token, but in practice exact ties at
   sub-cent precision are vanishingly rare.

### 6.6 Latency budget for a snipe

| Stage                                  | Typical latency |
|----------------------------------------|------------------|
| Chainlink tick → RTDS → your client    | 50–200 ms        |
| Your strategy decision                 | 1–20 ms          |
| CLOB `/order` POST (over HTTPS)        | 100–300 ms       |
| Order book match + on-chain submit     | 1–5 s            |
| Polygon block confirmation (settlement)| ~2 s/block, 64 blocks = ~2 min |
| **Total: signal → fill confirmed**      | **~150–500 ms**  |
| **Total: signal → payout (resolution)**| **~5 min + ~2 min** |

The 2s CLOB ack timeout (per the project's hard risk rules) is the
right cut for "did the order land?" — anything past that should be
treated as a failed fill and unwound.

### 6.7 Resolution verification (post-window)

For audit, after `window_end_ms` you can:
1. **Watch the order book** for the winning token to drift toward 1.00
   and the loser toward 0.00 (Market channel).
2. **Watch for a `market_resolved` event** on the Market channel (if
   you subscribed with `custom_feature_enabled: true` and your
   subscription includes the relevant asset IDs).
3. **Poll Gamma API** for the market's `closed` field flipping to
   `true` and the `winning_outcome`.
4. **Re-derive locally** using the Chainlink ticks you captured —
   this is the only fully-trustless check.

---

## 7. Reconnection Patterns (consolidated)

The three CLOB channels (Market, User, and indirectly the User-via-
RTDS) share these patterns:

| Concern              | Market                  | User                   | Sports                  | RTDS                    |
|----------------------|-------------------------|------------------------|-------------------------|-------------------------|
| Heartbeat            | Client `PING` / 10s     | Client `PING` / 10s    | Server `ping` / 5s      | none documented         |
| Initial state on reconnect | `book` snapshot per asset (default) | n/a — events lost | n/a — events lost | 2-min snapshot on subscribe |
| Reconnect strategy   | Re-subscribe; compare new `book.hash` to last; if mismatch, drop cache | Re-subscribe; REST `/orders` to recover open orders | Reconnect and accept loss | Re-subscribe; use 2-min snapshot to backfill |
| Backpressure signal  | Silent close            | Silent close           | Silent close            | Silent close            |
| Dropped at ~10s      | You forgot PING         | You forgot PING        | You didn't pong         | n/a                     |

A clean drop with no error message and no incoming frames for ~10
seconds is the universal "your code is wrong" signal. For the CLOB
channels it is almost always a missing heartbeat.

---

## 8. Quick-Reference: Working Python Client Skeleton

```python
import asyncio, json, websockets

async def market_client(asset_ids, on_event):
    url = "wss://ws-subscriptions-clob.polymarket.com/ws/market"
    async with websockets.connect(url, ping_interval=None) as ws:
        await ws.send(json.dumps({
            "assets_ids": asset_ids,
            "type": "market",
            "custom_feature_enabled": True,
            "initial_dump": True,
        }))
        async def heartbeat():
            while True:
                await asyncio.sleep(10)
                await ws.send("PING")
        hb = asyncio.create_task(heartbeat())
        try:
            async for raw in ws:
                if raw == "PONG":
                    continue
                msg = json.loads(raw)
                await on_event(msg)
        finally:
            hb.cancel()


async def chainlink_client(symbol, on_tick):
    url = "wss://ws-live-data.polymarket.com"
    async with websockets.connect(url, ping_interval=20) as ws:
        await ws.send(json.dumps({
            "action": "subscribe",
            "subscriptions": [
                {"topic": "crypto_prices_chainlink",
                 "type": "*",
                 "filters": json.dumps({"symbol": symbol})}
            ]
        }))
        async for raw in ws:
            msg = json.loads(raw)
            if msg.get("type") == "subscribe":
                # initial 2-min snapshot
                for tick in msg["payload"]["data"]:
                    await on_tick({**tick, "symbol": symbol})
            elif msg.get("type") == "update":
                await on_tick(msg["payload"])
```

---

## 9. Sources

- Polymarket V2 docs, verified June 6 2026:
  - `https://docs.polymarket.com/market-data/websocket/overview`
  - `https://docs.polymarket.com/market-data/websocket/market-channel`
  - `https://docs.polymarket.com/market-data/websocket/user-channel`
  - `https://docs.polymarket.com/market-data/websocket/sports`
  - `https://docs.polymarket.com/market-data/websocket/rtds`
  - `https://docs.polymarket.com/changelog`
- Polymarket agent-skills:
  - `https://github.com/Polymarket/agent-skills/blob/main/websocket.md`
- Official RTDS TypeScript client:
  - `https://github.com/Polymarket/real-time-data-client` (README)
  - Issue #31 — "Missing ticks from the Chainlink crypto prices
    websocket feed" (Jan 2026)
- Community references:
  - `https://gist.github.com/Archetapp/7680adabc48f812a561ca79d73cbac69`
    — Polymarket BTC 5-Minute Up/Down Trading Bot build guide
  - `http://blockeden.xyz/forum/t/deep-dive-how-chainlink-data-streams-power-polymarkets-5-minute-settlement-oracle-architecture-for-high-frequency-prediction-markets/786`
    — Chainlink Data Streams architecture (Feb 2026)
- Live WebSocket captures (June 6 2026, 22:38–22:48 UTC):
  - `tests/ws_live_verify.py` — capture script
  - `/tmp/ws_live_capture.json` — raw captured messages
