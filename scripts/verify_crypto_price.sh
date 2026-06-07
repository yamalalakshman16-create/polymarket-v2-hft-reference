#!/usr/bin/env bash
# Verify the canonical crypto-price endpoint for 5m/15m crypto markets.
# Run: bash scripts/verify_crypto_price.sh
set -e

PASS=0
FAIL=0

NOW=$(date +%s)
WIN5=$(( (NOW / 300) * 300 ))
WIN15=$(( (NOW / 900) * 900 ))
WIN5_PREV=$(( WIN5 - 300 ))  # 5 min ago, should be closed

start_iso() { date -u -d "@$1" +%Y-%m-%dT%H:%M:%S.000Z; }

check() {
    local name="$1"
    local expected="$2"
    local url="$3"
    local actual=$(curl -s -o /dev/null -w "%{http_code}" "$url" --max-time 10)
    if [ "$actual" = "$expected" ]; then
        echo "  PASS  $name  →  $actual"
        PASS=$((PASS+1))
    else
        echo "  FAIL  $name  expected=$expected  got=$actual"
        FAIL=$((FAIL+1))
    fi
}

print_open() {
    local url="$1"
    local resp=$(curl -s --max-time 10 "$url")
    local open=$(echo "$resp" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('openPrice', '?'))")
    local close=$(echo "$resp" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('closePrice', 'NONE'))")
    local completed=$(echo "$resp" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('completed', '?'))")
    echo "    openPrice=$open  closePrice=$close  completed=$completed"
}

echo "=== Crypto-price: current 5m window, all four symbols ==="
START=$(start_iso $WIN5)
END=$(start_iso $((WIN5 + 300)))
for SYM in BTC ETH SOL XRP; do
    URL="https://polymarket.com/api/crypto/crypto-price?symbol=${SYM}&eventStartTime=${START}&endDate=${END}&variant=fiveminute"
    check "5m ${SYM} current" 200 "$URL"
    print_open "$URL"
done

echo
echo "=== Crypto-price: closed 5m window (5 min ago) ==="
START_PREV=$(start_iso $WIN5_PREV)
END_PREV=$(start_iso $WIN5)
URL_PREV="https://polymarket.com/api/crypto/crypto-price?symbol=BTC&eventStartTime=${START_PREV}&endDate=${END_PREV}&variant=fiveminute"
check "5m BTC closed" 200 "$URL_PREV"
print_open "$URL_PREV"

echo
echo "=== Crypto-price: 15m variant ==="
END15=$(start_iso $((WIN5 + 900)))
URL_15M="https://polymarket.com/api/crypto/crypto-price?symbol=BTC&eventStartTime=${START}&endDate=${END15}&variant=fifteen"
check "15m BTC" 200 "$URL_15M"
print_open "$URL_15M"

echo
echo "=== Summary ==="
echo "  Passed: $PASS"
echo "  Failed: $FAIL"
if [ "$FAIL" -gt 0 ]; then
    exit 1
fi

echo
echo "=== Update timing (measured 2026-06-07) ==="
echo "  openPrice first-seen:  31ms avg (2-98ms range) after window start"
echo "  openPrice stable:      516ms avg (2-1361ms range) — 3/5 windows had a one-time update in first 1-2s"
echo "  closePrice:            64.2s avg (60-65s range) after window close"
echo "  Source: tests/timing_crypto_price.py"
