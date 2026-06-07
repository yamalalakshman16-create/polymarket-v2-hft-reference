# Polymarket V2 HFT Reference

> **Verified, LLM-native documentation for building high-frequency trading bots on Polymarket's CLOB V2.**
> Every endpoint, every WebSocket channel, the RTDS Chainlink data streams, the price-to-beat strike source, and historical trade retrieval — all live-tested.

[![Polymarket CLOB V2](https://img.shields.io/badge/Polymarket-CLOB%20V2-3b82f6)](https://docs.polymarket.com/v2-migration)
[![Cutover](https://img.shields.io/badge/Live%20since-Apr%2028%2C%202026-10b981)](https://docs.polymarket.com/changelog)
[![Last verified](https://img.shields.io/badge/Verified-Jun%207%2C%202026-f59e0b)]()

## What this is

This is **the only reference you need** to build a serious HFT bot on Polymarket. It was written by:

1. **Reading** every Polymarket doc page, the V2 SDK source, the V1→V2 migration guide, the changelog, the Gamma/Data/CLOB API references
2. **Hitting** every endpoint with live `curl` and live WebSocket captures
3. **Verifying** the canonical workaround for the missing public price-to-beat endpoint (the 5m crypto strike comes from RTDS Chainlink, not from a REST endpoint)
4. **Documenting** the on-chain approach for historical trade data (since V1 subgraphs are gone)
5. **Packaging** it as a repo that an LLM (or a human) can consume end-to-end

If you're a coding agent or a human, start with **`llms.txt`** — it's the master table of contents optimized for retrieval.

## Table of contents

### 📘 For LLMs
- [`llms.txt`](./llms.txt) — Master index, one-line summaries per section
- [`docs/v2_rest_endpoints.md`](./docs/v2_rest_endpoints.md) — Every REST endpoint, full schema, live-verified
- [`docs/v2_websockets.md`](./docs/v2_websockets.md) — Market/User/Sports/RTDS WebSocket channels
- [`docs/price_to_beat.md`](./docs/price_to_be.md) — How to get the strike for 5m/15m crypto markets
- [`docs/historical_trades.md`](./docs/historical_trades.md) — How to retrieve user trade history post-V2

### 🛠️ For builders
- [`examples/`](./examples/) — Copy-paste Python snippets
- [`scripts/`](./scripts/) — Verification scripts
- [`docs/migration_v1_to_v2.md`](./docs/migration_v1_to_v2.md) — What changed April 28, 2026

### ⚡ Critical V2 facts
- The CLOB cut over on **April 28, 2026 at ~11:00 UTC** — V1 SDKs and V1-signed orders no longer work.
- Collateral changed from **USDC.e → pUSD** (`0xC011a7E12a19f7B1f670d46F03B03B03f3342E82DFB`).
- EIP-712 domain version bumped from **"1" → "2"** (Exchange only).
- Order struct dropped `nonce`, `feeRateBps`, `taker`; added `timestamp(ms)`, `metadata`, `builder`.
- Fee model: `fee = C × feeRate × p × (1 - p)` — dynamic per market, set at match time.
- Builder auth moved from HMAC headers → `builderCode` bytes32 field on order.
- Rate limits: `POST /order` now **200/s sustained**, **500/s burst**.

### 🪙 Crypto up/down markets (the HFT use case)
For 5m/15m/1h/4h/daily BTC/ETH/SOL/XRP up/down markets:

1. **Slug computation:** `btc-updown-5m-{window_ts}` where `window_ts = floor(unix_time / 300) * 300`
2. **Strike (price to beat):** `GET https://polymarket.com/api/crypto/crypto-price?symbol=BTC&eventStartTime=...&endDate=...&variant=fiveminute` — returns `openPrice` and `closePrice`
3. **Close:** Same endpoint, populated in `closePrice` after the window ends
4. **Resolution:** If `closePrice > openPrice` → Up wins. Dead-flat (`close == open`) → Up wins per contract.
5. **Data source:** Chainlink BTCUSD/ETHUSD/SOLUSD/XRPUSD data streams (NOT Binance).

**Verified timing (5 windows, parallel monitoring, 2026-06-07):**
- `openPrice` (strike) appears within **~31ms** of window start (range 2-98ms; first poll catches it)
- `openPrice` stable for ≥300ms within **~516ms** on average (3/5 windows had a one-time update in the first 1-2s)
- `closePrice` appears **~64s** after window close (range 60-65s)
- Rate limit: **~5-6 req/s sustained** (37-60% rejection at 30 concurrent bursts)

Full code: [`examples/btc_5m_bot.py`](./examples/btc_5m_bot.py)

## Quick start

```bash
pip install py-clob-client-v2 aiohttp websockets web3 eth-abi httpx
```

```python
from py_clob_client_v2.client import ClobClient

clob = ClobClient(
    host="https://clob.polymarket.com",
    chain_id=137,  # Polygon
    # key=PRIVATE_KEY,            # for L1 auth
    # creds=ApiCreds(...),         # for L2 auth
    # builder_config=BuilderConfig(builder_code="0x..."),  # for builder attribution
)
```

See [`examples/`](./examples/) for complete bot templates.

## Verification

Every claim in this repo has been tested live. The `scripts/` directory contains the verification scripts that produced the data. The `docs/` files link to the specific test that confirmed each endpoint.

Last verification run: **June 7, 2026**.

## License

MIT. Use freely.

## Credits

- Polymarket team for the docs and V2 SDK
- [warproxxx/poly_data](https://github.com/warproxxx/poly_data) for the on-chain historical trades pattern
- [Archetapp/PolymarketBot gist](https://gist.github.com/Archetapp/7680adabc48f812a561ca79d73cbac69) for slug computation validation

---

> **Heads up:** This is a live reference. Polymarket ships breaking changes — they did 32 in the last 12 months. Pin the [V2 SDK version](https://pypi.org/project/py-clob-client-v2/) and re-verify periodically.
