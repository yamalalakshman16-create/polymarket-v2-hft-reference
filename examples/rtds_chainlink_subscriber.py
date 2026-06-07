"""
RTDS Chainlink subscriber.

Subscribes to all Chainlink crypto price ticks (btcusd, ethusd, solusd, xrpusd)
and prints them. Useful as a starting point for any bot that needs the
canonical reference price (which is what the 5m/15m up/down markets resolve to).

Run:  python rtds_chainlink_subscriber.py
Stop: Ctrl-C
"""

import asyncio
import json
import websockets

RTDS_URL = "wss://ws-live-data.polymarket.com"

# All symbols that have a Chainlink stream. Verified against the docs.
SYMBOLS = ["btc", "eth", "sol", "xrp"]


def subscribe_message(symbols):
    return {
        "action": "subscribe",
        "subscriptions": [
            {
                "topic": "crypto_prices_chainlink",
                "type": "*",
                "filters": json.dumps({"symbol": f"{s}usd"}),
            }
            for s in symbols
        ],
    }


async def main():
    async with websockets.connect(RTDS_URL) as ws:
        await ws.send(json.dumps(subscribe_message(SYMBOLS)))
        print(f"[init] Subscribed to {len(SYMBOLS)} symbols")
        # Skip the first empty message (subscription confirmation)
        try:
            await asyncio.wait_for(ws.recv(), timeout=1)
        except asyncio.TimeoutError:
            pass
        async for raw in ws:
            if not raw or not raw.strip():
                continue
            try:
                data = json.loads(raw)
            except (json.JSONDecodeError, TypeError):
                continue
            if data.get("topic") != "crypto_prices_chainlink":
                continue
            p = data.get("payload", {})
            if not p:
                continue
            sym = p.get("symbol")
            full = p.get("full_accuracy_value", "0")
            price = int(full) / 1e18
            ts = p.get("timestamp", 0)
            print(f"  {sym:8s}  {price:>15.6f}  ts={ts}")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
