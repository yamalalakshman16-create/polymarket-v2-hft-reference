"""
Polymarket V2 Market Channel WebSocket example.

Subscribes to the order book + price change stream for a given token,
and prints each event. Demonstrates the V2 message formats end-to-end.

Usage:
  python websocket_market_data.py --token 98022490269692409998126496127597032490334070080325855126491859374983463996227
"""

import argparse
import asyncio
import json
import websockets

WS_URL = "wss://ws-subscriptions-clob.polymarket.com/ws/market"


def subscribe_message(token_id: str, custom_features: bool = True) -> dict:
    return {
        "assets_ids": [token_id],
        "type": "market",
        "custom_feature_enabled": custom_features,
    }


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--token", required=True, help="CLOB token ID")
    ap.add_argument("--count", type=int, default=20, help="Stop after N events")
    ap.add_argument("--with-custom", action="store_true", default=True)
    args = ap.parse_args()

    print(f"[init] token={args.token[:20]}...")
    async with websockets.connect(WS_URL) as ws:
        await ws.send(json.dumps(subscribe_message(args.token, args.with_custom)))
        print(f"[init] subscribed")

        received = 0
        for _ in range(args.count):
            raw = await ws.recv()
            data = json.loads(raw)
            # First message may be a list (initial book snapshot for all subscribed assets)
            messages = data if isinstance(data, list) else [data]
            for d in messages:
                received += 1
                ev = d.get("event_type", "?")
                if ev == "book":
                    bids = d.get("bids", [])
                    asks = d.get("asks", [])
                    print(f"  [book] asset={d['asset_id'][:20]}... "
                          f"bids={len(bids)} asks={len(asks)} hash={d.get('hash','')[:10]}")
                elif ev == "price_change":
                    pcs = d.get("price_changes", [])
                    for pc in pcs:
                        print(f"  [pc]   asset={pc['asset_id'][:20]}... "
                              f"side={pc['side']} {pc['size']} @ ${pc['price']}")
                elif ev == "last_trade_price":
                    print(f"  [trade] asset={d['asset_id'][:20]}... "
                          f"side={d['side']} {d['size']} @ ${d['price']}")
                elif ev == "best_bid_ask":
                    print(f"  [bba]  asset={d['asset_id'][:20]}... "
                          f"bid=${d.get('best_bid')} ask=${d.get('best_ask')} "
                          f"spread=${d.get('spread')}")
                elif ev == "tick_size_change":
                    print(f"  [tick] asset={d['asset_id'][:20]}... "
                          f"old={d['old_tick_size']} new={d['new_tick_size']}")
                elif ev == "new_market":
                    print(f"  [new]  market={d.get('market', '')[:20]}... "
                          f"q={(d.get('question') or '')[:60]}")
                elif ev == "market_resolved":
                    print(f"  [res]  market={d.get('market', '')[:20]}... "
                          f"winner={d.get('winning_outcome')}")
                else:
                    print(f"  [?]  {json.dumps(d)[:200]}")
                if received >= args.count:
                    return


if __name__ == "__main__":
    asyncio.run(main())
