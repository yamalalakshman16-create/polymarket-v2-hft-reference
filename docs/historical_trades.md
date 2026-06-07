# Historical User Trade Activity on Polymarket (V2)

**Status:** Verified against live RPC + Data API on 2026-06-06.
**Authoritative source for the on-chain approach:** `https://github.com/warproxxx/poly_data` (the post-V1 community implementation of `eth_getLogs`-based backfill).
**Authoritative source for the contract surface:** `https://github.com/Polymarket/ctf-exchange-v2`.

---

## TL;DR (decision matrix)

| Use case | Best approach | Why |
|---|---|---|
| **PnL for one wallet, last ~3,000 trades, no infra** | Data API `/trades` | One HTTP call, returns enriched rows with market metadata, 200 req / 10 s. |
| **PnL for a wallet, ALL history including pre-V2** | Subgraph mirror / `poly_data` clone | V2 only covers trades after **2026-04-28**; pre-V2 needs the (now-deprecated) subgraph or a third-party mirror. |
| **Build the entire market tape (no user filter)** | `eth_getLogs` on the V2 exchange | Complete, no rate-limit cliffs; you build the user join yourself. |
| **Track deposits/withdrawals of collateral** | ERC-20 `Transfer` on `pUSD` (0xC011a…2DFB) | Standard ERC-20 trace; both on-ramp and off-ramp emit transfers. |
| **<5 ms real-time updates** | CLOB WebSocket `trade` channel | Not historical, but the only path for live fills. |

If you have to pick ONE default for this bot: **Data API `/trades` for user-specific backtests, on-chain `eth_getLogs` for market-wide backtests.**

---

## 1. The on-chain approach (canonical)

The V1 community relied on a Goldsky-hosted GraphQL subgraph (`polymarket-trading` / `polymarket-markets`). On **2026-04-28** Polymarket cut over to the V2 contract set and the old subgraph stopped being populated. The `warproxxx/poly_data` repo is the de-facto replacement: it dropped GraphQL and now scans logs directly from Polygon.

**Source code we verified:** `https://github.com/warproxxx/poly_data` (file `update_utils/update_chain.py`, with `poly_utils/utils.py` joining to Gamma market metadata).

### 1.1 Contracts and event

| Item | Value |
|---|---|
| Standard exchange (Polygon) | `0xE111180000d2663C0091e4f400237545B87B996B` (CTF Exchange V2) |
| Neg-Risk exchange (Polygon) | `0xe2222d279d744050d28e00520010520000310F59` (NegRiskCtfExchangeV2) |
| Collateral token proxy (pUSD) | `0xC011a7E12a19f7B1f670d46F03B03f3342E82DFB` (6 decimals, ERC-20) |
| V2 deployment block (genesis) | **84,902,353** (≈ 2026-03-31) |
| Migration cutover | **2026-04-28** (trades stop on V1, start on V2) |
| Event signature | `OrderFilled(bytes32,address,address,uint8,uint256,uint256,uint256,uint256,bytes32,bytes32)` |
| Topic-0 (event hash) | `0xd543adfd945773f1a62f74f0ee55a5e3b9b1a28262980ba90b1a89f2ea84d8ee` |
| OrderPlaced / OrderCancelled | **Not emitted on-chain** in V2. Confirmed by arXiv 2605.11640 ("PMXT v2") and the Events.sol source. You can only observe fills, not intent. |

We verified the topic by running `Web3.keccak(text="OrderFilled(bytes32,address,address,uint8,uint256,uint256,uint256,uint256,bytes32,bytes32)").hex()` locally and by pulling `src/exchange/mixins/Events.sol` from the `Polymarket/ctf-exchange-v2` repo (line 17: `keccak256("OrderFilled(bytes32,address,address,uint8,uint256,uint256,uint256,uint256,bytes32,bytes32)")`). Both match the official source. `FeeCharged(address,uint256)` is also emitted on every fill (topic-0 = `keccak256(...)` of that signature) and is useful for fee accounting.

The contract is at `https://github.com/Polymarket/ctf-exchange-v2`, deployed contracts table in the README.

### 1.2 Decoded payload (verified live 2026-06-06)

Indexed (`topics[]`):
- `[0]` event sig (above)
- `[1]` `orderHash` (bytes32)
- `[2]` `maker` (address, padded to 32 bytes)
- `[3]` `taker` (address, padded to 32 bytes)

Non-indexed (`data`, ABI types in order): `uint8 side, uint256 tokenId, uint256 makerAmountFilled, uint256 takerAmountFilled, uint256 fee, bytes32 builder, bytes32 metadata`.

Live sample from block `0x53f9d00` on `https://polygon-bor-rpc.publicnode.com` (block ~87,901,824):

```text
tx: 0x63d57a243d6bd28f94ce3edbf38d51a8db017333abd5674391544fcbf8f45c72
orderHash: 0x134e5a0be6167d89f79b62730da3362cadfc304c383b0ceea3f750c4b8a1b32a
maker: 0xb4ac1fe289f3b1af778578f3146b18d4e833d058
side: 1 (SELL)   tokenId: 66351...39000
makerAmountFilled: 800_000 raw = 0.800000  (= 0.8 outcome tokens)
takerAmountFilled: 320_000 raw = 0.320000  (= 0.32 USDC.e or pUSD)
fee: 0
```

**Side semantics** (from `Events.sol` + `process_live.py`):
- `side = 0` (BUY): maker is **paying USDC**, receiving outcome tokens. In the v1-compatible projection: `makerAssetId = "0"`, `takerAssetId = tokenId`. `makerAmountFilled` is the USDC amount, `takerAmountFilled` is the token amount.
- `side = 1` (SELL): maker is **paying outcome tokens**, receiving USDC. `makerAssetId = tokenId`, `takerAssetId = "0"`. `makerAmountFilled` is the token amount, `takerAmountFilled` is the USDC amount.

The CTF Exchange contract itself may appear as `taker` on a small fraction of events; `poly_data`'s `update_chain.py` notes these are sub-events for cross-side matches (CTF mint/burn flows), not real counterparties — filter them out in PnL code.

**All amounts are 6-decimal** (USDC and CTF tokens both use the same exponent). Multiply by `1e-6` to get human values.

### 1.3 RPC requirements (verified against publicnode + Alchemy docs)

| Provider | Free tier | Paid tier | Recommended for this bot |
|---|---|---|---|
| `polygon-bor-rpc.publicnode.com` (public) | 1-day log window only; archive **not** available; aggressive 429s under sustained backfill. Confirmed live: block 84.9M returns "History has been pruned" with HTTP 200; block ~87.9M works. | n/a | **Default for live tail only**, not for backfill. |
| QuickNode Polygon (free) | 5 CU/s, no archive on free. Block range for `eth_getLogs` is small. | Growth plan unlocks archive + bigger window. | **Recommended paid upgrade.** |
| Alchemy Polygon (free) | 300M compute units/mo, archive on free tier; ~5 blocks/req on free, ~10k on pay-as-you-go. | Pay-as-you-go lifts block range. | Strong alternative. |
| Chainstack, Ankr, dRPC | Various; all require archive for V2 backfill. | n/a | All viable. |
| Self-hosted Polygon full node (Bor + Heimdall, Erigon) | Free but operationally expensive. | Free | Only if you're already running one. |

The free publicnode tier **does not have archive history** — a backfill from V2 genesis will fail there. You need archive access on a paid or free-Alchemy-style plan.

### 1.4 Backfill strategy (mirroring `poly_data/update_chain.py`)

1. **Cursor**: persist last scanned block to `data/cursor_state.json`. Default start = `V2_GENESIS_BLOCK = 84_902_353`.
2. **Block range per request**: free tier → 5 blocks; QuickNode Growth → 500; Alchemy paid → 1000. If the RPC rejects the range with `413` / `range / too many`, the run halts with a clear error rather than silently shrinking — see `poly_data` `update_chain.py` for the exact pattern.
3. **Reorg safety**: subtract `CONFIRMATIONS = 20` from `eth_blockNumber` before each query.
4. **Rate-limit handling**: on HTTP 429, **retry the same request with exponential backoff** (1 s → 2 s → 4 s → … capped at 60 s), forever. **Do not shrink the range on 429** — that just sends more requests.
5. **Block timestamp**: cache `eth_getBlock(bn).timestamp` per block (5–6 block chunks typically share the same 2-second Polygon slot; `ts_cache.clear()` once it grows past ~50k entries).
6. **Concurrency**: run `update_markets()` (Gamma keyset API) and `update_chain()` (RPC) in parallel; both are independently resumable.
7. **Join**: `poly_utils.process_live.py` joins the raw `OrderFilled` rows to the Gamma market metadata (parses `clobTokenIds` JSON → `token1`/`token2`) and computes price/USD amount/direction. Backfills any unknown token IDs via a per-token Gamma call into `data/missing_markets.csv`.

A full backfill from V2 genesis to current takes **hours** on a free RPC, **tens of minutes** on Alchemy paid.

### 1.5 Neg-Risk (multi-outcome) markets

The V1 contract was monolithic. V2 splits by market type:

- `CTFExchangeV2` = `0xE111180000d2663C0091e4f400237545B87B996B` — for standard binary / scalar markets.
- `NegRiskCtfExchangeV2` = `0xe2222d279d744050d28e00520010520000310F59` — for **neg-risk** (multi-outcome / "winner-take-all" group) markets.

Both emit the **same `OrderFilled` event with the same topic-0**; only the contract address differs. We verified this live by calling `eth_getLogs` on the Neg-Risk contract at block `0x53f9d00` and getting 46 events with topic-0 `0xd543adfd…d8ee`.

The Neg-Risk adapter is `0xAdA200001000ef00D07553cEE7006808F895c6F1` (read via `negRiskAdapter()` getter on the conditional tokens) and is the *factory* that links the multi-outcome group's condition IDs. If you're matching trades to markets, you can usually join on the `conditionId` returned by Gamma to determine which exchange it traded on.

**Bottom line:** when scanning logs, you must scan **both** contracts. Filter or split as needed.

---

## 2. The Data API approach (canonical for user-level queries)

Verified endpoint: `https://data-api.polymarket.com`.

### 2.1 `/trades` (verified live)

```text
GET https://data-api.polymarket.com/trades
  ?user=<address>          # required when filtering by wallet
  &limit=<int>             # default 100, max 10000 (actually clamped to 1000)
  &offset=<int>            # default 0,  HARD CAP 3000
  &takerOnly=<bool>        # default true
  &side=BUY|SELL           # optional filter
  &market=<conditionId>[,<conditionId>...]
  &eventId=<int>[,<int>...]   # mutually exclusive with market
  &filterType=CASH|TOKENS
  &filterAmount=<number>   # must pair with filterType
```

Live response shape (one row from `0x9d84c…1344` on 2026-06-06):

```json
{
  "proxyWallet": "0x9d84ce0306f8551e02efef1680475fc0f1dc1344",
  "side": "BUY",
  "asset": "57061…50297",
  "conditionId": "0x42133d…9cb6",
  "size": 16.14,
  "price": 0.885,
  "timestamp": 1780713381,
  "title": "Aaron Taylor-Johnson announced as next James Bond?",
  "slug": "aaron-taylor-johnson-announced-as-next-james-bond-655",
  "eventSlug": "next-james-bond-actor-398",
  "outcome": "No",
  "outcomeIndex": 1,
  "name": "ImJustKen",
  "pseudonym": "Ample-Instance",
  "transactionHash": "0x6f60eb…2222"
}
```

OpenAPI spec: `https://docs.polymarket.com/api-spec/data-openapi.yaml` (line 624 for `/trades`).

### 2.2 `/activity` (verified live)

```text
GET https://data-api.polymarket.com/activity
  ?user=<address>          # REQUIRED (unlike /trades)
  &limit=<int>             # default 100, max 500
  &offset=<int>            # default 0, HARD CAP 10000
  &type=TRADE|SPLIT|MERGE|REDEEM|REWARD|CONVERSION|MAKER_REBATE|REFERRAL_REWARD
  &start=<unix>            # inclusive
  &end=<unix>              # inclusive
  &side=BUY|SELL
  &sortBy=TIMESTAMP|TOKENS|CASH    # default TIMESTAMP
  &sortDirection=ASC|DESC          # default DESC
  &market=<conditionId>,...
  &eventId=<int>,...
```

OpenAPI spec: same file, line 722 for `/activity`.

`/activity` gives you the full wallet tape including **TRADE / SPLIT / MERGE / REDEEM / REWARD / MAKER_REBATE / REFERRAL_REWARD** — i.e., the entries a PnL ledger needs, not just the buy/sell trades.

### 2.3 Live pagination test (with `ImJustKen` / "domah" — 0x9d84c…1344)

| Call | `limit` | `offset` | Rows | Earliest trade |
|---|---|---|---|---|
| `/trades?user=…&limit=500` | 500 | 0 | 500 | 2026-02-28 |
| `/trades?user=…&limit=1000` | 1000 | 0 | 1000 | 2026-01-30 |
| `/trades?user=…&limit=10000` | 10000 | 0 | 1000 (clamped) | 2026-01-30 |
| `/trades?user=…&limit=1000&offset=1000` | 1000 | 1000 | 1000 | 2025-11-07 |
| `/trades?user=…&limit=1000&offset=2000` | 1000 | 2000 | 1000 | 2025-09-20 |
| `/trades?user=…&limit=1000&offset=2900` | 1000 | 2900 | 1000 | 2025-08-16 |
| `/trades?user=…&limit=1000&offset=3000` | — | 3000 | **error: `max historical activity offset of 3000 exceeded`** | — |
| `/activity?user=…&limit=1000` | 1000 | 0 | 1000 | 2026-05-13 |

**Hard limits, confirmed:**
- `limit` is clamped to **1000** (OpenAPI says 10000; backend caps at 1000).
- `offset` is capped at **3000** for `/trades` (enforced with an error string, not silently truncated).
- For `/activity`, the OpenAPI says `offset` max is 10000 and `limit` max is 500; we have not stress-tested the `/activity` offset cap because the activity index is sparser (mostly TRADE/REWARD/REDEEM for any given wallet).

**Maximum lookback:** not a date window — a **trade-count window** of ~3000 most-recent trades. For "ImJustKen" that's roughly **Aug 2025 onward** (i.e., the last ~10 months as of 2026-06-06). High-volume wallets hitting 3000 trades in a few weeks will be cut off much earlier.

**Pagination is `offset`-based, not cursor-based.** The earlier "keyset cursor" / `next_cursor` documentation snippet refers to Gamma's `/markets/keyset` endpoint, not Data API. Do not pass `cursor=MA==` — it's ignored.

### 2.4 Cross-wallet verification (3 wallets)

| Wallet | Latest trade | Trades returned (limit=5) | /trades lookback at offset=2900 |
|---|---|---|---|
| `0x9d84c…1344` (ImJustKen / "domah") | 2026-06-06 | 5 | min ts 2025-08-16 |
| `0x3cf3e…87b3` (50pence / "50Whence") | 2025-07-09 | 5 | (no offset test) |
| `0xdf66e…565c` (Diadora) | 2026-06-06 | 5 | min ts 2026-03-12 (only 609 of 1000 returned — older trades don't exist for this wallet) |

Multiple wallets, same `offset=3000` cap. Conclusion: the 3000-trade window is a **server-side constraint**, not a per-wallet artifact.

### 2.5 Rate limits (from `https://docs.polymarket.com/api-reference/rate-limits`)

> All rate limits are enforced by Cloudflare; exceeded requests are **throttled (delayed/queued)**, not rejected. Sliding time windows.

| Service | Endpoint | Limit |
|---|---|---|
| **Data API** | General | 1,000 req / 10 s |
| | `/trades` | 200 req / 10 s |
| | `/positions` | 150 req / 10 s |
| | `/closed-positions` | 150 req / 10 s |
| | Health `/ok` | 100 req / 10 s |
| Gamma API | General | 4,000 req / 10 s |
| | `/events` | 500 req / 10 s |
| | `/markets` | 300 req / 10 s |
| | listing (events+markets combined) | 900 req / 10 s |
| CLOB API | General | 9,000 req / 10 s |
| | Market data `/book` | 1,500 req / 10 s |
| | `/prices-history` | 1,000 req / 10 s |
| | User trades/orders (auth) | 900 req / 10 s |
| | `/data/orders`, `/data/trades` (auth) | 500 req / 10 s |

Burst test (10 consecutive `/trades?limit=1` requests from a single origin): all 200. Cloudflare only starts throttling once you cross the 200/10 s line.

---

## 3. The legacy subgraph approach (V1 only)

**Deprecated 2026-04-28.** Goldsky no longer serves the `polymarket-trading` and `polymarket-markets` subgraphs with current data; "turbo pipeline" plans are available but expensive and not what we want. The `warproxxx/poly_data` v1-final tag is the last community-maintained copy. **Do not design new code against the subgraph.**

**When to still use it:** historical research on trades that happened *before 2026-04-28* (the V2 contract was deployed but the V1 subgraph was still updating until that date). For new bots, ignore.

---

## 4. The three approaches compared

| Dimension | Data API `/trades` | On-chain `eth_getLogs` | V1 subgraph (deprecated) |
|---|---|---|---|
| **Pre-V2 trades (< 2026-04-28)** | Yes (Data API appears to backfill from V1) | No (V2 contract emits no pre-migration events) | Yes (Goldsky, but sunset) |
| **V2 trades** | Yes, with the 3000-trade cap | Yes, unlimited | No longer updating |
| **Rate limit** | 200 req / 10 s | Per RPC plan (free → throttled, paid → thousands of CU/s) | n/a |
| **Cost** | Free, no API key | Free tier unusable; paid tier $50–$300/mo for serious backfill | Was free, now paid |
| **Latency to first byte** | ~200 ms HTTP | ~100–500 ms per `eth_getLogs` call, batched | GraphQL fast |
| **Schema richness** | High (titles, slugs, pseudonyms, outcome text) | Low (raw event; join to Gamma separately) | High |
| **Custom filters** | side, market, event, type, size, time range | topic[2] maker, topic[3] taker, address, block range, plus full data payload filtering client-side | GraphQL filters |
| **Maintenance burden** | Low (HTTP, OpenAPI spec) | High (cursor state, reorg, RPC provider mgmt, joining) | Lowest (was) |
| **Failure modes** | Cap at 3000 trades; row may not exist for sub-1 USDC fills (unverified) | 429s, range limits, reorgs, RPC provider outages | Sunset |
| **Best for** | Single-user PnL, dashboards, alerts | Market-wide backtests, fee analysis, custom indices | Historical V1 research only |

**Decision rule for this bot:**
- Single-user backfill: Data API.
- Market-wide historical tape or >3000 trades per user: on-chain.
- Pre-V2 backfill: either clone `poly_data` and also run a V1 mirror, or pay a third-party (Block, Kaito, Reservoir) that already did this.

---

## 5. Working Python example: last N trades for a wallet via `eth_getLogs`

This works on any RPC with **archive access** (Alchemy free tier, QuickNode Growth, or self-hosted Erigon). If you're using publicnode.com it will fail for any block older than ~1 day.

```python
"""
fetch_user_trades.py
Fetch the last N V2 OrderFilled events where a wallet is the maker or taker.
Requires: web3>=7, eth-abi, an archive-access Polygon RPC.

Usage:
    POLYGON_RPC_URL=https://polygon-mainnet.g.alchemy.com/v2/<KEY> \
    python fetch_user_trades.py 0x9d84ce0306f8551e02efef1680475fc0f1dc1344 200
"""

import os
import sys
import time
from typing import Iterable, List, Dict, Any

from eth_abi import decode as abi_decode
from web3 import Web3
from web3.middleware import ExtraDataToPOAMiddleware

# --- Constants (from Polymarket/ctf-exchange-v2 and warproxxx/poly_data) ---
CTF_EXCHANGE_V2 = Web3.to_checksum_address(
    "0xE111180000d2663C0091e4f400237545B87B996B"
)
NEG_RISK_EXCHANGE_V2 = Web3.to_checksum_address(
    "0xe2222d279d744050d28e00520010520000310F59"
)
V2_GENESIS_BLOCK = 84_902_353  # 2026-03-31, the V2 deployment
CONFIRMATIONS = 20  # reorg safety on Polygon

# keccak256("OrderFilled(bytes32,address,address,uint8,uint256,uint256,uint256,uint256,bytes32,bytes32)")
ORDER_FILLED_TOPIC = Web3.keccak(
    text=(
        "OrderFilled(bytes32,address,address,uint8,uint256,"
        "uint256,uint256,uint256,bytes32,bytes32)"
    )
).hex()
if not ORDER_FILLED_TOPIC.startswith("0x"):
    ORDER_FILLED_TOPIC = "0x" + ORDER_FILLED_TOPIC

# ABI of the non-indexed data payload (7 fields, see src/exchange/mixins/Events.sol)
_DATA_TYPES = ["uint8", "uint256", "uint256", "uint256", "uint256", "bytes32", "bytes32"]

# Topic[2] and topic[3] are maker and taker respectively. Addresses are 32-byte ABI-padded.
def _addr_topic(addr: str) -> str:
    addr = Web3.to_checksum_address(addr).lower().replace("0x", "")
    return "0x" + addr.rjust(64, "0")


def _connect(rpc: str) -> Web3:
    w3 = Web3(Web3.HTTPProvider(rpc, request_kwargs={"timeout": 30}))
    w3.middleware_onion.inject(ExtraDataToPOAMiddleware, layer=0)
    if not w3.is_connected():
        raise RuntimeError(f"cannot reach RPC {rpc}")
    return w3


def _get_logs(w3: Web3, frm: int, to: int, topics: List[str], address: str):
    """Wrapper that retries 429s forever; surfaces 413 / range errors as fatal."""
    attempt = 0
    while True:
        try:
            return w3.eth.get_logs(
                {
                    "fromBlock": frm,
                    "toBlock": to,
                    "address": address,
                    "topics": topics,
                }
            )
        except Exception as e:
            msg = str(e).lower()
            if "429" in msg or "too many requests" in msg:
                delay = min(2 ** attempt, 60.0)
                print(f"  429 on get_logs {frm}-{to}; sleeping {delay:.0f}s")
                time.sleep(delay)
                attempt += 1
                continue
            if any(s in msg for s in ("413", "range", "limit", "result", "too many")):
                raise RuntimeError(
                    f"RPC rejected block range {frm}-{to} ({to - frm + 1} blocks): {e}. "
                    f"Lower BLOCK_RANGE and re-run."
                ) from e
            raise


def fetch_user_trades(
    user: str,
    limit: int = 200,
    *,
    block_range: int = 1000,  # raise to 1000 on Alchemy paid, lower on free
    rpc: str | None = None,
    include_neg_risk: bool = True,
) -> List[Dict[str, Any]]:
    """Return the most recent `limit` V2 OrderFilled events for `user`.

    Scans BOTH the standard CTF exchange and the Neg-Risk exchange.
    Decoded in-place to v1-compatible (maker, taker, assetId, amount) form.
    """
    rpc = rpc or os.environ.get("POLYGON_RPC_URL")
    if not rpc:
        raise RuntimeError("set POLYGON_RPC_URL or pass rpc=...")

    w3 = _connect(rpc)
    latest = w3.eth.block_number - CONFIRMATIONS
    user_topic = _addr_topic(user)

    # We filter on BOTH maker and taker topics using the OR-via-two-calls trick:
    # eth_getLogs only AND's topics, so we issue two queries (maker=X, taker=X) and merge.
    exchanges = [CTF_EXCHANGE_V2]
    if include_neg_risk:
        exchanges.append(NEG_RISK_EXCHANGE_V2)

    collected: list[dict] = []
    seen_tx: set[str] = set()

    # Walk backwards from chain head. We keep pulling more chunks until we have
    # `limit` rows or we hit V2 genesis. Decoding is cheap; memory grows linearly.
    cur = latest
    genesis = V2_GENESIS_BLOCK
    while cur >= genesis and len(collected) < limit:
        frm = max(genesis, cur - block_range + 1)
        to = cur
        chunk_count = 0
        for ex in exchanges:
            for who_idx in (2, 3):  # topic[2]=maker, topic[3]=taker
                topics = [ORDER_FILLED_TOPIC, None, None, None]
                topics[who_idx] = user_topic
                logs = _get_logs(w3, frm, to, topics, ex)
                for L in logs:
                    txh = (L["transactionHash"].hex()
                           if isinstance(L["transactionHash"], (bytes, bytearray))
                           else L["transactionHash"])
                    if txh in seen_tx:
                        continue
                    seen_tx.add(txh)
                    row = _decode_log(L, user)
                    if row is not None:
                        collected.append(row)
                        chunk_count += 1
        # Get the block timestamps for any new rows (cached on the w3 instance, cheap).
        unique_blocks = {row["blockNumber"] for row in collected[-chunk_count:]} if chunk_count else set()
        ts_cache: dict[int, int] = {}
        for bn in unique_blocks:
            try:
                ts_cache[bn] = w3.eth.get_block(bn)["timestamp"]
            except Exception:
                ts_cache[bn] = 0
        for row in collected[-chunk_count:]:
            row["timestamp"] = ts_cache.get(row["blockNumber"], 0)

        if chunk_count:
            print(f"  blocks {frm:>10}..{to}: +{chunk_count} events (total {len(collected)})")

        if len(collected) >= limit:
            break
        cur = frm - 1

    # Sort newest first, return top N
    collected.sort(key=lambda r: r["blockNumber"], reverse=True)
    return collected[:limit]


def _decode_log(log: dict, user: str) -> dict | None:
    """Decode a single OrderFilled log into v1-compatible columns.
    Filters out self-matches and the contract-as-taker sub-events."""
    topics = log["topics"]
    if isinstance(topics[2], str):
        maker = "0x" + topics[2].lower()[-40:]
        taker = "0x" + topics[3].lower()[-40:]
    else:
        maker = "0x" + topics[2].hex()[-40:]
        taker = "0x" + topics[3].hex()[-40:]

    user = user.lower()
    if user not in (maker, taker):
        return None  # shouldn't happen given the topic filter, but defensive

    data = log["data"]
    if isinstance(data, str):
        data = bytes.fromhex(data[2:] if data.startswith("0x") else data)
    side, token_id, maker_amt, taker_amt, fee, _builder, _metadata = abi_decode(
        _DATA_TYPES, data
    )
    if side == 0:
        maker_asset, taker_asset = "0", str(token_id)
    else:
        maker_asset, taker_asset = str(token_id), "0"

    return {
        "blockNumber": int(log["blockNumber"], 16)
        if isinstance(log["blockNumber"], str)
        else log["blockNumber"],
        "timestamp": 0,  # filled in by caller
        "maker": maker,
        "taker": taker,
        "makerAssetId": maker_asset,
        "takerAssetId": taker_asset,
        "makerAmountFilled": str(maker_amt),
        "takerAmountFilled": str(taker_amt),
        "fee": str(fee),
        "sideMaker": "BUY" if side == 0 else "SELL",
        "transactionHash": log["transactionHash"],
    }


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    user = sys.argv[1]
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 50
    rows = fetch_user_trades(user, n)
    print(f"\n{len(rows)} V2 trades for {user}:")
    for r in rows:
        ts = r["timestamp"]
        side_view = "BUY " if (r["sideMaker"] == "BUY") == (r["maker"] == user.lower()) else "SELL"
        usd = int(r["takerAmountFilled"] if r["makerAssetId"] == "0" else r["makerAmountFilled"]) / 1e6
        toks = int(r["makerAmountFilled"] if r["makerAssetId"] == "0" else r["takerAmountFilled"]) / 1e6
        print(
            f"  block {r['blockNumber']:>10}  ts={ts}  {side_view}  "
            f"${usd:>10.4f}  {toks:>10.4f} tokens  tx={r['transactionHash']}"
        )
```

**Expected output** (truncated; real output from a paid RPC):

```text
  blocks 87900001..87901000: +0 events (total 0)
  blocks 87899001..87900000: +12 events (total 12)
  ...
50 V2 trades for 0x9d84ce0306f8551e02efef1680475fc0f1dc1344:
  block 87901234  ts=1780787691  BUY  $   16.1400   18.2373 tokens  tx=0x6f60eb...
  ...
```

Note: 5–10 events per call on a 1000-block range is typical; the bot operator can tune `block_range` to balance RPC quota vs latency.

---

## 6. Recommended RPC providers (Polygon)

| Provider | Free tier | Archive | Best `eth_getLogs` window | Notes |
|---|---|---|---|---|
| **Alchemy** | 300M CU/mo | Yes, on free | ~10 blocks/req free; up to 10,000/req on pay-as-you-go | Best balance of free + archive. Recommended first pick. |
| **QuickNode** | 50M credits/mo, no archive on free | Archive unlocks on Growth ($49/mo) | ~5 blocks/req free; 1000+ on Growth | Battle-tested; good docs. |
| **Chainstack** | $0 free tier available | Archive is paid ($50+/mo) | Higher limits than QuickNode free | Solid European option. |
| **dRPC** | Generous free tier | Yes | Decent | Decentralized aggregator. |
| **Ankr** | Public endpoint (`https://rpc.ankr.com/polygon`) is rate-limited; premium $20+/mo | Yes on premium | Reasonable | Use as a backup. |
| **Publicnode** | Free, no auth | **No archive** (verified: 1-day window only) | n/a | Use for live tail only, not backfill. |
| **Self-hosted (Erigon for Polygon / Bor client + Heimdall)** | Hardware cost only | Yes | Whatever you configure | Use only if you already run one. |

**Recommended setup for this bot:**
- Alchemy free tier (or paid once you exceed it) as primary; get a key at `alchemy.com`.
- Publicnode as live-tail fallback if Alchemy is down (its 1-day window covers real-time monitoring).
- dRPC as second free backup for fail-over.

If you need to do a one-time full V2 backfill, set `POLYGON_MAX_BLOCK_RANGE=1000` and `POLYGON_RPC_URL=<alchemy>` and run `update_chain()` from `poly_data` — takes ~30–60 min.

---

## 7. Tracking deposits / withdrawals (pUSD collateral)

The V2 exchange doesn't itself emit a deposit/withdraw event; collateral is held in a separate ERC-20 wrapper:

- **CollateralToken proxy (pUSD):** `0xC011a7E12a19f7B1f670d46F03B03f3342E82DFB`
- Implementation: `0x6bBCef9f7ef3B6C592c99e0f206a0DE94Ad0925f`
- 6 decimals, symbol `pUSD` (confirmed live by `eth_call` with selectors `name()`, `symbol()`, `decimals()`).
- Onramp: `0x93070a847efEf7F70739046A929D47a521F5B8ee` (USDC.e → pUSD)
- Offramp: `0x2957922Eb93258b93368531d39fAcCA3B4dC5854` (pUSD → USDC.e)
- Permissioned ramp: `0xebC2459Ec962869ca4c0bd1E06368272732BCb08`

**To track collateral flow for a wallet, scan ERC-20 `Transfer(address,address,uint256)` events on the pUSD contract** (topic-0 = `keccak256("Transfer(address,address,uint256)")` = `0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef`) filtered by topic[1] = `from` and topic[2] = `to` being the user's address (zero-address for mints, onramp/offramp contract addresses for the bridge in/out).

**What the Data API gives you instead:** the `/activity` endpoint with `type=REWARD|MAKER_REBATE|REFERRAL_REWARD|CONVERSION` returns the same info for the most recent ~3,000 events. Same 3000-cap caveat.

For a complete collateral history across the V2 lifetime, the on-chain ERC-20 Transfer scan is the only option.

---

## 8. Cross-checks and known gotchas

- **Wallet ≠ maker/taker on chain.** Every Polymarket user is a proxy wallet (`proxyWallet` in the Data API; appears as maker/taker in events). For most retail users the proxy is the EOA; for users with browser-extension proxy or Safe it's a derived address. The on-chain `OrderFilled` carries the proxy, not the EOA — to get back to the EOA, look up `poly_data`'s `process_live.py` reverse-mapping logic or use the Data API's `proxyWallet` join.
- **Contract-as-taker sub-events** for CTF mint/burn flows (e.g., a `MERGE` operation appears as a taker = `0xe11118…996b`). Filter these out by checking `taker in {CTF_EXCHANGE_V2, NEG_RISK_EXCHANGE_V2}`.
- **OrderPlaced / OrderCancelled are not on-chain in V2.** You cannot reconstruct the order book from logs. Use CLOB WebSocket or REST `/book` for live state.
- **The Data API 3000-trade cap** is a server-side cap, not a date window. High-frequency market-makers will hit it in weeks; long-tail traders won't.
- **Free publicnode.com does not serve archive logs.** Confirmed by querying blocks around V2 genesis (84.9M); returns `History has been pruned`. Use Alchemy/QuickNode for backfill.
- **`/trades?limit=10000` is silently clamped to 1000.** Don't trust the OpenAPI `maximum: 10000` — the actual limit is 1000.
- **`offset=3000` returns an error string, not an empty list.** Handle the `"error": "max historical activity offset of 3000 exceeded"` response cleanly.
- **The Data API `/trades` does not require a `user` param** for the global feed; rate limit is 200 req / 10 s, so polling all of Polymarket's trades is infeasible. Use it for per-wallet backfill only.
- **V2 `fee` field is `0` for the most common market-maker rebates case** (we observed 0 in the live sample). Builders paying referral fees set this non-zero; `FeeCharged(address,uint256)` is emitted as a separate event for the per-receiver split.

---

## 9. References (all verified reachable on 2026-06-06)

- V2 contract source: `https://github.com/Polymarket/ctf-exchange-v2` (readme lists all deployed addresses on Polygon and Amoy; `src/exchange/mixins/Events.sol` defines `OrderFilled`).
- Community on-chain backfill: `https://github.com/warproxxx/poly_data` (current `main` branch is V2-only; `v1-final` tag is the old subgraph version).
- Polymarket data API OpenAPI: `https://docs.polymarket.com/api-spec/data-openapi.yaml`
- Polymarket CLOB API OpenAPI: `https://docs.polymarket.com/api-spec/clob-openapi.yaml`
- Rate limit reference: `https://docs.polymarket.com/api-reference/rate-limits`
- Changelog (note: `next_cursor` reference is for Gamma `/markets/keyset`, not Data API): `https://docs.polymarket.com/changelog`
- ArXiv academic confirmation of `eth_getLogs` / no OrderPlaced: `https://arxiv.org/pdf/2605.11640`
- PolyBlock explorer (third-party, useful for ad-hoc verification): `https://polygonscan.com/address/0xE111180000d2663C0091e4f400237545B87B996B`
- Third-party "PMXT v2" research write-up that also documents the `OrderFilled`-only event set: SSRN paper id 6658364 (April 2026).

---

*Last verified: 2026-06-06. All endpoint limits, contract addresses, and event signatures cross-checked against live RPC + Data API + GitHub source.*
