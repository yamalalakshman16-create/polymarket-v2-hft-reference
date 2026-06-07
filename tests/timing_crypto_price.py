"""
Robust openPrice timing test (v3).

Problem with v2: windows were processed sequentially, so by the time
the test reached window 1, window 1 had already been open for 60+
seconds. Only window 0's openPrice measurement was valid.

v3 fix: launch N parallel tasks, one per future window. Each task
sleeps until T-3s for its own window, then polls. This way every
window gets a fresh, pre-window-open start.

Also: separate process for closePrice (which we already know takes
~60s — confirmed in v2). The closePrice measurement is much simpler
because the test only needs to wait T+60s, not pre-window.

The script also includes a small, secondary rate-limit test that
matches the polling pattern (10 req/s) to make sure our measurements
aren't being throttled.
"""

import asyncio
import json
import time
from datetime import datetime, timezone
from typing import Optional
import aiohttp


# === CONFIG ===
SYMBOL = "BTC"
WINDOW_SECONDS = 300
NUM_WINDOWS = 5            # how many 5m windows to monitor for openPrice
POLL_INTERVAL_MS = 100     # 100ms = 10 req/s
PRE_OPEN_LEAD_S = 3.0      # start polling this many seconds before window opens
POST_OPEN_OBSERVE_S = 10.0 # continue polling this long after open to track stabilization
RATE_LIMIT_BURST = 30
OUTPUT_FILE = "/tmp/crypto_price_timing_v3.json"


def slot_params(symbol: str, window_ts: int, window_seconds: int) -> dict:
    variant = "fiveminute" if window_seconds == 300 else "fifteen"
    start_iso = datetime.fromtimestamp(window_ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    end_iso = datetime.fromtimestamp(window_ts + window_seconds, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    return {
        "symbol": symbol,
        "eventStartTime": start_iso,
        "endDate": end_iso,
        "variant": variant,
        "_t": str(int(time.time() * 1000)),  # cache buster
    }


async def fetch_crypto_price(session: aiohttp.ClientSession, window_ts: int) -> Optional[dict]:
    params = slot_params(SYMBOL, window_ts, WINDOW_SECONDS)
    try:
        async with session.get(
            "https://polymarket.com/api/crypto/crypto-price",
            params=params,
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=aiohttp.ClientTimeout(total=5),
        ) as r:
            if r.status == 200:
                return await r.json()
            return {"_error": f"HTTP {r.status}"}
    except Exception as e:
        return {"_error": str(e)}


async def monitor_one_window_open(session: aiohttp.ClientSession, window_idx: int, window_ts: int) -> dict:
    """Monitor one window for openPrice timing, with fresh pre-window polling.

    Returns: {
      "window_idx", "window_ts", "start_iso",
      "first_seen_offset_ms", "first_open_price",
      "stable_offset_ms", "stable_open_price",
      "all_polls": [(offset_ms, openPrice, closePrice, ...), ...]
    }
    """
    target_open_ms = window_ts * 1000
    start_iso = datetime.fromtimestamp(window_ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    print(f"[w{window_idx}] {start_iso}  starting...", flush=True)

    result = {
        "window_idx": window_idx,
        "window_ts": window_ts,
        "start_iso": start_iso,
        "first_seen_offset_ms": None,
        "first_open_price": None,
        "stable_offset_ms": None,
        "stable_open_price": None,
        "all_polls": [],
        "errors": 0,
    }

    # Wait until T-PRE_OPEN_LEAD_S
    secs_to_open = (target_open_ms / 1000) - time.time()
    sleep_s = secs_to_open - PRE_OPEN_LEAD_S
    if sleep_s > 0:
        print(f"[w{window_idx}]   pre-wait {sleep_s:.1f}s", flush=True)
        await asyncio.sleep(sleep_s)

    # Poll for PRE_OPEN_LEAD_S + POST_OPEN_OBSERVE_S seconds
    observe_until = (target_open_ms / 1000) + PRE_OPEN_LEAD_S + POST_OPEN_OBSERVE_S
    stable_value = None
    stable_since_ms = None

    while time.time() < observe_until:
        now_ms = int(time.time() * 1000)
        offset_ms = now_ms - target_open_ms
        data = await fetch_crypto_price(session, window_ts)

        poll_entry = {"offset_ms": offset_ms}
        if data is None or "_error" in (data or {}):
            poll_entry["error"] = (data or {}).get("_error", "no response")
            result["errors"] += 1
        else:
            poll_entry["openPrice"] = data.get("openPrice")
            poll_entry["closePrice"] = data.get("closePrice")
            poll_entry["completed"] = data.get("completed")
            poll_entry["incomplete"] = data.get("incomplete")
            result["all_polls"].append(poll_entry)

            # Capture first poll where openPrice is a valid (non-null, > 0) number
            if (result["first_seen_offset_ms"] is None
                and isinstance(data.get("openPrice"), (int, float))
                and data["openPrice"] > 0):
                result["first_seen_offset_ms"] = offset_ms
                result["first_open_price"] = data["openPrice"]
                print(f"[w{window_idx}]   FIRST openPrice at T+{offset_ms}ms  price={data['openPrice']}", flush=True)

            # Capture "stable" = same value for 3 consecutive polls
            if isinstance(data.get("openPrice"), (int, float)) and data["openPrice"] > 0:
                if stable_value is None or data["openPrice"] != stable_value:
                    stable_value = data["openPrice"]
                    stable_since_ms = offset_ms
                else:
                    # Same value as before
                    polls_ago = offset_ms - stable_since_ms
                    # ~300ms of stability is enough
                    if (offset_ms - stable_since_ms) >= 300 and result["stable_offset_ms"] is None:
                        result["stable_offset_ms"] = stable_since_ms
                        result["stable_open_price"] = stable_value
                        print(f"[w{window_idx}]   STABLE openPrice at T+{stable_since_ms}ms  price={stable_value}  (held for {offset_ms - stable_since_ms}ms)", flush=True)
        await asyncio.sleep(POLL_INTERVAL_MS / 1000)

    print(f"[w{window_idx}]   done. first={result['first_seen_offset_ms']}ms  stable={result['stable_offset_ms']}ms  polls={len(result['all_polls'])}  errors={result['errors']}", flush=True)
    return result


async def monitor_one_window_close(session: aiohttp.ClientSession, window_idx: int, window_ts: int) -> dict:
    """Monitor one window's closePrice timing.

    Strategy: wait until 5s past window close, then poll every 5s for 5 minutes.
    """
    target_close_ms = (window_ts + WINDOW_SECONDS) * 1000
    start_iso = datetime.fromtimestamp(window_ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    end_iso = datetime.fromtimestamp(window_ts + WINDOW_SECONDS, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    print(f"[close w{window_idx}] {start_iso} → {end_iso}  starting...", flush=True)

    result = {
        "window_idx": window_idx,
        "window_ts": window_ts,
        "start_iso": start_iso,
        "end_iso": end_iso,
        "first_seen_offset_ms": None,
        "first_close_price": None,
    }

    # Wait until 5s past close, then start polling
    wait_until = (target_close_ms / 1000) + 5
    while time.time() < wait_until:
        await asyncio.sleep(1)

    # Poll every 5s for up to 5 min
    deadline = time.time() + 300
    while time.time() < deadline:
        now_ms = int(time.time() * 1000)
        offset_ms = now_ms - target_close_ms
        data = await fetch_crypto_price(session, window_ts)
        if data and isinstance(data.get("closePrice"), (int, float)):
            result["first_seen_offset_ms"] = offset_ms
            result["first_close_price"] = data["closePrice"]
            print(f"[close w{window_idx}]   FIRST closePrice at T+{offset_ms}ms  price={data['closePrice']}", flush=True)
            return result
        await asyncio.sleep(5)

    print(f"[close w{window_idx}]   NOT FOUND in 5 min", flush=True)
    return result


async def rate_limit_test() -> dict:
    """Burst test to characterize rate limits."""
    print(f"\n[rate-limit] sending {RATE_LIMIT_BURST} concurrent requests...", flush=True)
    now = int(time.time())
    win = (now // WINDOW_SECONDS) * WINDOW_SECONDS
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
        t0 = time.perf_counter()
        results = await asyncio.gather(
            *[fetch_crypto_price(session, win) for _ in range(RATE_LIMIT_BURST)],
            return_exceptions=True,
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000
        ok = sum(1 for r in results if isinstance(r, dict) and r.get("openPrice") and "_error" not in r)
        fail = RATE_LIMIT_BURST - ok
        rate = RATE_LIMIT_BURST / (elapsed_ms / 1000) if elapsed_ms > 0 else 0
        return {
            "concurrent_requests": RATE_LIMIT_BURST,
            "successful": ok,
            "failed": fail,
            "total_time_ms": round(elapsed_ms, 1),
            "effective_rate_rps": round(rate, 1),
        }


async def main():
    print("="*80, flush=True)
    print("Polymarket crypto-price timing test v3 (parallel, ms precision)", flush=True)
    print("="*80, flush=True)
    print(f"Symbol: {SYMBOL}, Window: {WINDOW_SECONDS}s, Windows: {NUM_WINDOWS}", flush=True)
    print(f"Poll interval: {POLL_INTERVAL_MS}ms  (10 req/s)", flush=True)
    print(f"Pre-open lead: {PRE_OPEN_LEAD_S}s, post-open observe: {POST_OPEN_OBSERVE_S}s", flush=True)

    # Compute the N future windows
    now = int(time.time())
    next_open_ts = (now // WINDOW_SECONDS + 1) * WINDOW_SECONDS
    window_starts = [next_open_ts + i * WINDOW_SECONDS for i in range(NUM_WINDOWS)]
    print(f"Next window opens at: {datetime.fromtimestamp(next_open_ts, tz=timezone.utc).isoformat()}", flush=True)
    print(f"Will monitor: {[datetime.fromtimestamp(t, tz=timezone.utc).strftime('%H:%M:%S') for t in window_starts]}", flush=True)

    # Rate limit test (independent)
    rl = await rate_limit_test()

    # === OPEN TIMING ===
    # All N windows polled in parallel, each starting fresh at T-3s
    print(f"\n[open-timing] launching {NUM_WINDOWS} parallel tasks...", flush=True)
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
        open_tasks = [monitor_one_window_open(session, i, win_ts) for i, win_ts in enumerate(window_starts)]
        open_results = await asyncio.gather(*open_tasks)

    # === CLOSE TIMING ===
    # Wait for all windows to close, then probe each for closePrice timing
    # We can run these in parallel too (they all poll at 5s intervals, so 5+ windows
    # in parallel is fine — well under rate limit)
    print(f"\n[close-timing] waiting for windows to close, then probing for closePrice...", flush=True)
    last_close = max(window_starts) + WINDOW_SECONDS
    # Wait until 5s after the last window closes
    wait_until = last_close + 5
    while time.time() < wait_until:
        await asyncio.sleep(5)

    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
        close_tasks = [monitor_one_window_close(session, i, win_ts) for i, win_ts in enumerate(window_starts)]
        close_results = await asyncio.gather(*close_tasks)

    # === SUMMARY ===
    print("\n" + "="*80, flush=True)
    print("TIMING SUMMARY", flush=True)
    print("="*80, flush=True)

    # Open: only count windows where we actually started polling pre-window
    open_firsts = [r["first_seen_offset_ms"] for r in open_results if r["first_seen_offset_ms"] is not None]
    open_stables = [r["stable_offset_ms"] for r in open_results if r["stable_offset_ms"] is not None]

    print(f"\nopenPrice timing (ms after window START):", flush=True)
    print(f"  N valid first-seen samples: {len(open_firsts)} of {NUM_WINDOWS}", flush=True)
    if open_firsts:
        avg = sum(open_firsts) / len(open_firsts)
        print(f"  FIRST seen — Avg: {avg:.0f}ms  Min: {min(open_firsts)}ms  Max: {max(open_firsts)}ms", flush=True)
        print(f"  All values (ms): {open_firsts}", flush=True)
    if open_stables:
        avg = sum(open_stables) / len(open_stables)
        print(f"  STABLE (held 300ms) — Avg: {avg:.0f}ms  Min: {min(open_stables)}ms  Max: {max(open_stables)}ms", flush=True)
        print(f"  All values (ms): {open_stables}", flush=True)

    close_firsts = [r["first_seen_offset_ms"] for r in close_results if r["first_seen_offset_ms"] is not None]
    print(f"\nclosePrice timing (ms after window CLOSE = T+{WINDOW_SECONDS}s):", flush=True)
    print(f"  N valid samples: {len(close_firsts)} of {NUM_WINDOWS}", flush=True)
    if close_firsts:
        avg = sum(close_firsts) / len(close_firsts)
        print(f"  Avg: {avg:.0f}ms  Min: {min(close_firsts)}ms  Max: {max(close_firsts)}ms", flush=True)
        print(f"  All values (ms): {close_firsts}", flush=True)

    print(f"\nRate limit test: {rl['concurrent_requests']} concurrent → {rl['successful']} ok, {rl['failed']} fail in {rl['total_time_ms']}ms = {rl['effective_rate_rps']} rps", flush=True)

    # Save
    output = {
        "test_timestamp": datetime.now(tz=timezone.utc).isoformat(),
        "config": {
            "symbol": SYMBOL,
            "window_seconds": WINDOW_SECONDS,
            "poll_interval_ms": POLL_INTERVAL_MS,
            "pre_open_lead_s": PRE_OPEN_LEAD_S,
            "post_open_observe_s": POST_OPEN_OBSERVE_S,
            "num_windows": NUM_WINDOWS,
        },
        "summary": {
            "open_first_avg_ms": sum(open_firsts) / len(open_firsts) if open_firsts else None,
            "open_first_min_ms": min(open_firsts) if open_firsts else None,
            "open_first_max_ms": max(open_firsts) if open_firsts else None,
            "open_first_samples": open_firsts,
            "open_stable_avg_ms": sum(open_stables) / len(open_stables) if open_stables else None,
            "open_stable_min_ms": min(open_stables) if open_stables else None,
            "open_stable_max_ms": max(open_stables) if open_stables else None,
            "open_stable_samples": open_stables,
            "close_avg_ms": sum(close_firsts) / len(close_firsts) if close_firsts else None,
            "close_min_ms": min(close_firsts) if close_firsts else None,
            "close_max_ms": max(close_firsts) if close_firsts else None,
            "close_samples": close_firsts,
        },
        "open_results": open_results,
        "close_results": close_results,
        "rate_limit": rl,
    }
    with open(OUTPUT_FILE, "w") as f:
        json.dump(output, f, indent=2)
    print(f"\nSaved to {OUTPUT_FILE}", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
