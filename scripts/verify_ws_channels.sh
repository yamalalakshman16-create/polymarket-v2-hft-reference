#!/usr/bin/env bash
# Re-verify every documented V2 WebSocket by connecting and sending a subscribe.
# Run: bash scripts/verify_ws_channels.sh
set -e

PYBIN="${PYBIN:-python3}"
ACTIVE_TOKEN="98022490269692409998126496127597032490334070080325855126491859374983463996227"

echo "=== Market Channel (Market Channel) ==="
$PYBIN - <<'PY'
import asyncio, json, websockets, sys

async def main():
    try:
        async with websockets.connect("wss://ws-subscriptions-clob.polymarket.com/ws/market",
                                       ping_interval=None) as ws:
            await ws.send(json.dumps({
                "assets_ids": ["98022490269692409998126496127597032490334070080325855126491859374983463996227"],
                "type": "market",
                "custom_feature_enabled": True,
            }))
            msg = await asyncio.wait_for(ws.recv(), timeout=8)
            d = json.loads(msg)
            print(f"  PASS  got first event: event_type={d.get('event_type','?')}")
    except Exception as e:
        print(f"  FAIL  {e}")
        sys.exit(1)

asyncio.run(main())
PY

echo
echo "=== RTDS Chainlink ==="
$PYBIN - <<'PY'
import asyncio, json, websockets, sys

async def main():
    try:
        async with websockets.connect("wss://ws-live-data.polymarket.com",
                                       ping_interval=None) as ws:
            await ws.send(json.dumps({
                "action": "subscribe",
                "subscriptions": [{
                    "topic": "crypto_prices_chainlink",
                    "type": "*",
                    "filters": json.dumps({"symbol": "btcusd"}),
                }],
            }))
            # First message is a snapshot
            msg = await asyncio.wait_for(ws.recv(), timeout=8)
            d = json.loads(msg)
            # Skip snapshot if any
            for _ in range(20):
                if d.get("topic") == "crypto_prices_chainlink" and d.get("type") == "update":
                    p = d["payload"]
                    print(f"  PASS  Chainlink BTCUSD tick: {p.get('value')} (full={p.get('full_accuracy_value')[:15]}...)")
                    return
                msg = await asyncio.wait_for(ws.recv(), timeout=8)
                d = json.loads(msg)
            print(f"  FAIL  no live tick in 20 messages: last={json.dumps(d)[:200]}")
            sys.exit(1)
    except Exception as e:
        print(f"  FAIL  {e}")
        sys.exit(1)

asyncio.run(main())
PY

echo
echo "=== All WebSocket channels verified. ==="
