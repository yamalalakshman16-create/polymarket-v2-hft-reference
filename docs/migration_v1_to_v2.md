# Polymarket V1 → V2 Migration Reference

**Cutover date:** April 28, 2026 at ~11:00 UTC
**Status:** V1 is dead. V1 SDKs and V1-signed orders return 400/401 on production.

This is a condensed version of the [official migration guide](https://docs.polymarket.com/v2-migration) with verified V2 specifics.

## TL;DR

| What | V1 | V2 |
|---|---|---|
| SDK | `py-clob-client` | `py-clob-client-v2` |
| Constructor | `ClobClient(host, chain_id, signer, creds, sig_type, funder, ...)` | `ClobClient(host=..., chain_id=137, ...)` (kwargs) |
| Order nonce | required | REMOVED |
| Order feeRateBps | signed into order | REMOVED — set at match time |
| Order taker | required | REMOVED |
| Order expiration | in signed struct | in POST body only |
| Order timestamp | not present | required (ms) |
| Order metadata | not present | bytes32 |
| Order builder | not present | bytes32 (zero unless builder code) |
| EIP-712 domain | version "1" | version "2" (Exchange only) |
| Builder auth | POLY_BUILDER_* HMAC headers | `builderCode` bytes32 in order |
| Collateral | USDC.e | pUSD |
| V2 Exchange | n/a | `0xE111180000d2663C0091e4f400237545B87B996B` |
| V2 NegRisk Exchange | n/a | `0xe2222d279d744050d28e00520010520000310F59` |
| Fee model | pre-baked | dynamic per market, `C × feeRate × p × (1-p)` |

## Migration steps

### 1. Install V2 SDK

```bash
pip uninstall py-clob-client
pip install py-clob-client-v2
```

### 2. Update the constructor

**V1 (broken on production):**
```python
from py_clob_client.client import ClobClient

client = ClobClient(
    "https://clob.polymarket.com",
    137,                              # chain_id positional
    PRIVATE_KEY,                      # signer positional
    creds,                            # creds positional
    1,                                # signature_type positional
    funder_address,
    use_server_time=True,
)
```

**V2 (correct):**
```python
from py_clob_client_v2.client import ClobClient

client = ClobClient(
    host="https://clob.polymarket.com",
    chain_id=137,                     # kwarg, not positional
    key=PRIVATE_KEY,                  # kwarg
    creds=creds,                      # kwarg
    signature_type=1,                 # kwarg
    funder=funder_address,            # kwarg
)
```

> **Heads up:** The V2 docs page says `chain` but the actual V2 SDK (1.0.1) still uses `chain_id`. The kwarg name in the SDK is the source of truth, not the docs. Verified by inspecting `py_clob_client_v2/client.py`.

### 3. Update order fields

**V1:**
```python
order = {
    "tokenID": "102936...",
    "price": 0.55,
    "size": 100,
    "side": "BUY",
    "feeRateBps": 100,    # REMOVED in V2
    "nonce": 12345,        # REMOVED in V2
    "taker": "0xabc...",   # REMOVED in V2
    "expiration": 1714000000,
}
```

**V2:**
```python
order_args = OrderArgs(
    token_id="102936...",
    price=0.55,
    size=100,
    side=Side.BUY,
    expiration=1714000000,
    # No nonce, no feeRateBps, no taker
)
# SDK auto-fills timestamp (ms) and metadata (zero bytes32)
# Pass builderCode per-order or via BuilderConfig in constructor
```

### 4. Update EIP-712 domain

**V1:**
```python
EIP712_DOMAIN = {
    "name": "Polymarket CTF Exchange",
    "version": "1",
    "chainId": 137,
    "verifyingContract": "0x4bFb41d5B3570DeFd03C39a9A4D8dE6Bd8B8982E",
}
```

**V2:**
```python
EIP712_DOMAIN = {
    "name": "Polymarket CTF Exchange",
    "version": "2",  # bumped
    "chainId": 137,
    "verifyingContract": "0xE111180000d2663C0091e4f400237545B87B996B",  # V2
}
# For Neg Risk markets:
# verifyingContract: "0xe2222d279d744050d28e00520010520000310F59"
```

> ClobAuthDomain (used for L1 API auth) stays at version "1". Only Exchange domain changed.

### 5. Update HTTP headers

**V1 (broken):**
```
POLY_BUILDER_API_KEY: ...
POLY_BUILDER_SECRET: ...
POLY_BUILDER_PASSPHRASE: ...
POLY_BUILDER_SIGNATURE: 0x...
```

**V2:**
```
POLY_ADDRESS: 0x...
POLY_SIGNATURE: 0x...
POLY_TIMESTAMP: 1713398400
POLY_API_KEY: ...
POLY_PASSPHRASE: ...
```
(No more builder headers — `builderCode` is in the order body.)

### 6. Wrap your collateral (USDC.e → pUSD)

If you hold USDC.e (the old collateral), wrap it to pUSD before trading. The frontend does this automatically; API-only traders call the Collateral Onramp contract's `wrap()` function.

- **pUSD token:** `0xC011a7E12a19f7B1f670d46F03B03f3342E82DFB` (6 decimals, ERC-20)

### 7. Test with a small funded wallet

Use a small funded wallet on production to verify:
- Market discovery
- Order signing (V2)
- Order placement
- Cancellation
- Settlement

## What broke at cutover (and is permanent)

- All V1-era resting orders were wiped at the cutover. Any pre-cutover positions need to be re-placed with V2 signing.
- The V1 SDK will return version mismatch errors if you try to use it against production.
- The subgraph-based historical trade API is gone. Use `eth_getLogs` on V2 contract (see `docs/historical_trades.md`).

## What improved

- **Rate limits:** POST /order went from 50/s burst to **500/s burst**, sustained 200/s. POST /orders batch went from 50/s to **200/s burst**.
- **Cancellation:** DELETE /cancel-market-orders also bumped to 200/s burst.
- **REST redesign:** New `/markets/keyset` and `/events/keyset` endpoints with cursor pagination.
- **Heartbeats:** New `/v1/heartbeats` endpoint for connection monitoring and order cancellation.
- **Health endpoints:** New `/ok` and `/version` endpoints.
- **Builder program:** Single `builderCode` field replaces 4 HMAC headers — simpler integration.
- **Order batching:** 5 → 15 orders per batch.

## Reference links

- [Official V2 migration guide](https://docs.polymarket.com/v2-migration)
- [V2 changelog](https://docs.polymarket.com/changelog)
- [V2 SDK Python](https://github.com/Polymarket/py-clob-client-v2)
- [V2 SDK TypeScript](https://github.com/Polymarket/clob-client-v2)
- [V2 contracts on Polygon](https://docs.polymarket.com/contracts)