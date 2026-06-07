"""
End-to-end BTC 5-Minute Up/Down sniper on Polymarket V2.

This script:
1. Computes the next 5m BTC window
2. Fetches the strike (openPrice) from the crypto-price endpoint
3. Optionally subscribes to the RTDS Chainlink stream for live ticks
4. Runs a trivial strategy (delta from strike) and places a market order
5. Fetches the closePrice to confirm the outcome

The strike comes from `https://polymarket.com/api/crypto/crypto-price` — this is
the canonical source for 5m/15m crypto markets, backed by Chainlink data
streams. See `docs/price_to_beat.md` for details.

Requirements:
  pip install py-clob-client-v2 aiohttp websockets
"""

import asyncio
import json
import os
import time
from datetime import datetime, timezone
import aiohttp
import websockets

# --- CONFIG ---
PRIVATE_KEY = os.getenv("POLY_PRIVATE_KEY", "0xYOUR_PRIVATE_KEY_HERE")
FUNDER_ADDRESS = os.getenv("POLY_FUNDER_ADDRESS", "0xYOUR_FUNDER_ADDRESS_HERE")
CHAIN_ID = 137
HOST = "https://clob.polymarket.com"
RTDS_URL = "wss://ws-live-data.polymarket.com"
CRYPTO_PRICE_URL = "https://polymarket.com/api/crypto/crypto-price"
GAMMA_URL = "https://gamma-api.polymarket.com"

SYMBOL = "btc"
SYMBOL_UPPER = "BTC"
WINDOW_SECONDS = 300  # 5m; use 900 for 15m
SNIPE_BEFORE_CLOSE_SECONDS = 10
BET_SIZE_USDC = 1.0
MIN_CONFIDENCE = 0.0  # always trade; raise to filter


def slot_params(symbol_upper: str, window_ts: int, window_seconds: int) -> dict:
    """Build the crypto-price endpoint query params."""
    variant = "fiveminute" if window_seconds == 300 else "fifteen"
    start_iso = datetime.fromtimestamp(window_ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    end_iso = datetime.fromtimestamp(window_ts + window_seconds, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    return {
        "symbol": symbol_upper,
        "eventStartTime": start_iso,
        "endDate": end_iso,
        "variant": variant,
        "_t": str(int(time.time() * 1000)),  # cache buster
    }


def slug_for_window(symbol: str, window_ts: int, window_seconds: int = 300) -> str:
    if window_seconds == 300:
        return f"{symbol}-updown-5m-{window_ts}"
    elif window_seconds == 900:
        return f"{symbol}-updown-15m-{window_ts}"
    else:
        return f"{symbol}-updown-{window_seconds // 60}m-{window_ts}"


def current_window_ts(now: int = None) -> int:
    if now is None:
        now = int(time.time())
    return (now // WINDOW_SECONDS) * WINDOW_SECONDS


async def fetch_strike(session: aiohttp.ClientSession, symbol_upper: str, window_ts: int, window_seconds: int) -> float:
    """Fetch the openPrice (strike) for a window from the crypto-price endpoint."""
    params = slot_params(symbol_upper, window_ts, window_seconds)
    async with session.get(CRYPTO_PRICE_URL, params=params, headers={"User-Agent": "Mozilla/5.0"}) as r:
        r.raise_for_status()
        data = await r.json()
    return data["openPrice"]


async def fetch_market_by_slug(session: aiohttp.ClientSession, slug: str) -> dict:
    """Fetch a market by its gamma slug."""
    url = f"{GAMMA_URL}/markets/slug/{slug}"
    async with session.get(url) as r:
        r.raise_for_status()
        return await r.json()


async def subscribe_chainlink(ws, symbol: str):
    """Subscribe to the RTDS Chainlink crypto_prices stream."""
    msg = {
        "action": "subscribe",
        "subscriptions": [
            {
                "topic": "crypto_prices_chainlink",
                "type": "*",
                "filters": json.dumps({"symbol": f"{symbol}usd"}),
            }
        ],
    }
    await ws.send(json.dumps(msg))


async def next_chainlink_tick_at_or_after(ws, target_ms: int):
    """Yield Chainlink ticks until one arrives at-or-after target_ms."""
    # Skip the initial empty subscription ack
    try:
        await asyncio.wait_for(ws.recv(), timeout=1)
    except asyncio.TimeoutError:
        pass
    while True:
        raw = await ws.recv()
        if not raw or not raw.strip():
            continue
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if data.get("topic") != "crypto_prices_chainlink":
            continue
        payload = data.get("payload", {})
        if not payload:
            continue
        ts = payload.get("timestamp", 0)
        if ts >= target_ms:
            full = payload.get("full_accuracy_value", "0")
            price = int(full) / 1e18
            yield price, ts


async def main():
    from py_clob_client_v2.client import ClobClient
    from py_clob_client_v2.clob_types import ApiCreds

    creds = ApiCreds(
        api_key=os.getenv("POLY_API_KEY", ""),
        api_secret=os.getenv("POLY_API_SECRET", ""),
        api_passphrase=os.getenv("POLY_API_PASSPHRASE", ""),
    )
    clob = ClobClient(host=HOST, chain_id=CHAIN_ID, key=PRIVATE_KEY, creds=creds,
                      signature_type=1, funder=FUNDER_ADDRESS)
    print(f"[init] ClobClient ready, address={clob.get_address()}")

    async with aiohttp.ClientSession() as session:
        async with websockets.connect(RTDS_URL) as ws:
            await subscribe_chainlink(ws, SYMBOL)
            print(f"[init] Subscribed to RTDS Chainlink for {SYMBOL.upper()}USD")

            while True:
                # 1. Compute the next window
                now = int(time.time())
                window_ts = current_window_ts(now) + WINDOW_SECONDS
                target_close_ms = (window_ts + WINDOW_SECONDS) * 1000
                slug = slug_for_window(SYMBOL, window_ts, WINDOW_SECONDS)
                iso = datetime.fromtimestamp(window_ts, tz=timezone.utc).isoformat()
                print(f"\n[window] {slug}  start={iso}")

                # 2. Fetch market metadata to get the Up/Down token IDs
                market = await fetch_market_by_slug(session, slug)
                if not market.get("enableOrderBook"):
                    print(f"[skip] {slug} doesn't have order book enabled")
                    await asyncio.sleep(WINDOW_SECONDS)
                    continue
                tokens = json.loads(market.get("clobTokenIds", "[]"))
                up_token, down_token = tokens[0], tokens[1]
                print(f"[tokens] Up={up_token[:20]}... Down={down_token[:20]}...")

                # 3. Wait for the window to start
                secs_to_start = window_ts - int(time.time())
                if secs_to_start > 0:
                    print(f"[wait] sleeping {secs_to_start}s for window to open...")
                    await asyncio.sleep(secs_to_start + 0.5)

                # 4. Fetch the strike from the crypto-price endpoint
                #    This is the canonical source for the price-to-beat
                strike = await fetch_strike(session, SYMBOL_UPPER, window_ts, WINDOW_SECONDS)
                print(f"[strike] {strike}  (from crypto-price endpoint)")

                # 5. Track live price from RTDS, snipe at T-N seconds
                latest = strike
                while True:
                    try:
                        raw = await ws.recv()
                    except Exception:
                        break
                    if not raw or not raw.strip():
                        continue
                    try:
                        data = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    if data.get("topic") != "crypto_prices_chainlink":
                        continue
                    payload = data.get("payload", {})
                    if not payload:
                        continue
                    ts = payload["timestamp"]
                    if ts >= target_close_ms:
                        latest = int(data["payload"]["full_accuracy_value"]) / 1e18
                        break
                    latest = int(data["payload"]["full_accuracy_value"]) / 1e18
                    secs_to_close = (target_close_ms / 1000) - (ts / 1000)
                    if secs_to_close <= SNIPE_BEFORE_CLOSE_SECONDS:
                        delta_pct = (latest - strike) / strike * 100
                        side = "Up" if delta_pct > 0 else "Down"
                        confidence = min(abs(delta_pct) / 0.10, 1.0)
                        print(f"[snipe] delta={delta_pct:+.4f}%  side={side}  confidence={confidence:.2f}")
                        if confidence >= MIN_CONFIDENCE:
                            token_id = up_token if side == "Up" else down_token
                            try:
                                order = clob.create_market_order(
                                    token_id=token_id,
                                    amount=BET_SIZE_USDC,
                                    side="BUY",
                                    order_type="FOK",
                                )
                                result = clob.post_order(order, "FOK")
                                print(f"[order] {result}")
                            except Exception as e:
                                print(f"[order] error: {e}")
                        break

                # 6. Wait for the window to close, then poll for the official closePrice.
                #    Per verified timing (2026-06-07): closePrice appears 60-65s after window close.
                #    Use a 5s poll loop. Do not parallel-poll — the endpoint rate-limits
                #    to ~5-6 req/s.
                target_close_s = target_close_ms / 1000
                secs_left = target_close_s - time.time()
                if secs_left > 0:
                    print(f"[wait] {secs_left:.0f}s until window close", flush=True)
                    await asyncio.sleep(secs_left)
                # Poll up to 5 min for closePrice to appear
                poll_deadline = time.time() + 300
                close = None
                while time.time() < poll_deadline:
                    try:
                        async with session.get(CRYPTO_PRICE_URL, params=slot_params(SYMBOL_UPPER, window_ts, WINDOW_SECONDS)) as r:
                            close_data = await r.json()
                        c = close_data.get("closePrice")
                        if c is not None:
                            close = c
                            break
                    except Exception as e:
                        print(f"[close-poll] error: {e}", flush=True)
                    await asyncio.sleep(5)
                if close is None:
                    print(f"[close] timeout — using last RTDS tick as fallback")
                    close = latest
                winner = "Up" if close > strike else "Down"
                print(f"[resolution] strike={strike}  close={close}  winner={winner}")
                await asyncio.sleep(1)


if __name__ == "__main__":
    asyncio.run(main())
