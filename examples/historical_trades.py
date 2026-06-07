"""
Fetch a user's historical trade activity from on-chain OrderFilled events.

The V1 Polymarket subgraph (Goldsky) is dead post-V2. This script uses
eth_getLogs against the V2 CTF Exchange to backfill all trades for a
given wallet. It also works against the V2 NegRisk contract.

Usage:
  POLYGON_RPC_URL=https://polygon-mainnet.g.alchemy.com/v2/YOUR_KEY \\
    python historical_trades.py --wallet 0xWALLET --from-block 84902353
"""

import argparse
import asyncio
import csv
import json
import os
import sys
import time
from dataclasses import dataclass
from typing import AsyncIterator, Optional

# V2 contracts
CTF_EXCHANGE_V2 = "0xE111180000d2663C0091e4f400237545B87B996B"
NEGRISK_CTF_EXCHANGE_V2 = "0xe2222d279d744050d28e00520010520000310F59"
V2_GENESIS_BLOCK = 84_902_353  # 2026-03-31

# OrderFilled(bytes32,address,address,uint8,uint256,uint256,uint256,uint256,bytes32,bytes32)
ORDERFILLED_TOPIC = "0xd543adfd945773f1a62f74f0ee55a5e3b9b1a28262980ba90b1a89f2ea84d8ee"

DEFAULT_RPC = os.environ.get(
    "POLYGON_RPC_URL", "https://polygon-bor-rpc.publicnode.com"
)

# Block range per eth_getLogs call. Free-tier RPCs cap this; paid allow much more.
BLOCK_RANGE = int(os.environ.get("POLYGON_MAX_BLOCK_RANGE", "5"))

# Topic prefix for address filter (maker OR taker, padded to 32 bytes)
def addr_topic(addr: str) -> str:
    return "0x" + addr.lower().replace("0x", "").rjust(64, "0")


def decode_log(log: dict) -> dict:
    """Decode a V2 OrderFilled log into a flat row."""
    topics = log["topics"]
    order_hash = topics[1]
    maker = "0x" + topics[2].hex()[-40:]
    taker = "0x" + topics[3].hex()[-40:]
    data = log["data"]
    if isinstance(data, str):
        data = bytes.fromhex(data[2:]) if data.startswith("0x") else bytes.fromhex(data)
    # side, tokenId, makerAmount, takerAmount, fee, builder, metadata
    from eth_abi import decode as abi_decode
    side, token_id, maker_amt, taker_amt, fee, builder, metadata = abi_decode(
        ["uint8", "uint256", "uint256", "uint256", "uint256", "bytes32", "bytes32"], data
    )
    if side == 0:  # maker buys tokens
        maker_asset_id = "0"  # USDC
        taker_asset_id = str(token_id)
    else:  # maker sells tokens
        maker_asset_id = str(token_id)
        taker_asset_id = "0"
    return {
        "block_number": int(log["blockNumber"], 16) if isinstance(log["blockNumber"], str) else log["blockNumber"],
        "tx_hash": log["transactionHash"].hex() if isinstance(log["transactionHash"], bytes) else log["transactionHash"],
        "order_hash": order_hash.hex() if isinstance(order_hash, bytes) else order_hash,
        "maker": maker,
        "taker": taker,
        "maker_asset_id": maker_asset_id,
        "taker_asset_id": taker_asset_id,
        "maker_amount": str(maker_amt),
        "taker_amount": str(taker_amt),
        "fee_amount": str(fee),
        "builder": "0x" + builder.hex()[-40:] if builder else "",
    }


async def fetch_logs_for_wallet(rpc_url: str, wallet: str, from_block: int, to_block: int) -> AsyncIterator[dict]:
    """
    Yield OrderFilled logs where the wallet is either maker or taker, scanning
    [from_block, to_block] across both V2 contracts.
    """
    import aiohttp
    wallet_topic = addr_topic(wallet)
    headers = {"Content-Type": "application/json"}
    async with aiohttp.ClientSession() as session:
        for contract in [CTF_EXCHANGE_V2, NEGRISK_CTF_EXCHANGE_V2]:
            for addr_filter in [
                [ORDERFILLED_TOPIC, None, wallet_topic, None],
                [ORDERFILLED_TOPIC, None, None, wallet_topic],
            ]:
                start = from_block
                while start <= to_block:
                    end = min(start + BLOCK_RANGE - 1, to_block)
                    payload = {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "eth_getLogs",
                        "params": [{
                            "fromBlock": hex(start),
                            "toBlock": hex(end),
                            "address": contract,
                            "topics": addr_filter,
                        }],
                    }
                    try:
                        async with session.post(rpc_url, json=payload, headers=headers) as r:
                            data = await r.json()
                    except Exception as e:
                        print(f"[rpc] network error at {start}-{end}: {e}", file=sys.stderr)
                        await asyncio.sleep(2)
                        continue
                    if "error" in data:
                        msg = str(data["error"]).lower()
                        if "429" in msg or "too many" in msg:
                            print(f"[rpc] rate limited, sleeping 10s...", file=sys.stderr)
                            await asyncio.sleep(10)
                            continue
                        if "pruned" in msg or "history" in msg:
                            print(f"[rpc] archive not available for block {start}", file=sys.stderr)
                            return
                        print(f"[rpc] error: {data['error']}", file=sys.stderr)
                        break
                    for log in data.get("result", []):
                        yield log
                    start = end + 1


async def get_block_by_timestamp(rpc_url: str, ts: int) -> int:
    """Use polygon_getBlockByTime / eth_getBlockByNumber fallback."""
    # No direct API on most providers; we approximate with latest + timestamp.
    import aiohttp
    async with aiohttp.ClientSession() as session:
        async with session.post(rpc_url, json={
            "jsonrpc": "2.0", "id": 1, "method": "eth_blockNumber", "params": []
        }) as r:
            data = await r.json()
        latest = int(data["result"], 16)
        return latest


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wallet", required=True, help="0x... wallet address")
    ap.add_argument("--from-block", type=int, default=V2_GENESIS_BLOCK)
    ap.add_argument("--to-block", type=int, default=0, help="0 = latest")
    ap.add_argument("--out", default="trades.csv")
    ap.add_argument("--rpc", default=DEFAULT_RPC)
    args = ap.parse_args()

    if args.to_block == 0:
        args.to_block = await get_block_by_timestamp(args.rpc, int(time.time()))

    print(f"[init] wallet={args.wallet}")
    print(f"[init] scanning blocks {args.from_block} → {args.to_block} ({(args.to_block - args.from_block):,} blocks)")
    print(f"[init] RPC: {args.rpc}")
    print(f"[init] output: {args.out}")

    # Estimate progress
    n_rows = 0
    with open(args.out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow([
            "block_number", "tx_hash", "order_hash", "maker", "taker",
            "maker_asset_id", "taker_asset_id", "maker_amount", "taker_amount",
            "fee_amount", "builder",
        ])
        t0 = time.time()
        last_print = t0
        async for log in fetch_logs_for_wallet(args.rpc, args.wallet, args.from_block, args.to_block):
            row = decode_log(log)
            w.writerow([row[k] for k in [
                "block_number", "tx_hash", "order_hash", "maker", "taker",
                "maker_asset_id", "taker_asset_id", "maker_amount", "taker_amount",
                "fee_amount", "builder",
            ]])
            n_rows += 1
            if time.time() - last_print > 5:
                elapsed = time.time() - t0
                rate = n_rows / max(elapsed, 0.01)
                print(f"[progress] {n_rows} trades found in {elapsed:.0f}s ({rate:.1f}/s)")
                last_print = time.time()
    print(f"[done] {n_rows} trades written to {args.out}")


if __name__ == "__main__":
    asyncio.run(main())
