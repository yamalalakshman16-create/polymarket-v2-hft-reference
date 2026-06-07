#!/usr/bin/env bash
# Re-verify every documented V2 endpoint with a live curl.
# Run: bash scripts/verify_endpoints.sh
set -e

PASS=0
FAIL=0

check() {
    local name="$1"
    local expected_status="$2"
    local url="$3"
    local actual=$(curl -s -o /dev/null -w "%{http_code}" "$url" --max-time 10)
    if [ "$actual" = "$expected_status" ]; then
        echo "  PASS  $name  →  $actual"
        PASS=$((PASS+1))
    else
        echo "  FAIL  $name  expected=$expected_status  got=$actual"
        FAIL=$((FAIL+1))
    fi
}

echo "=== Health ==="
check "CLOB /time"        200 "https://clob.polymarket.com/time"
check "CLOB /version"     200 "https://clob.polymarket.com/version"
check "CLOB /ok"          200 "https://clob.polymarket.com/ok"

echo
echo "=== Gamma ==="
check "Gamma /markets"            200 "https://gamma-api.polymarket.com/markets?limit=1"
check "Gamma /markets/keyset"     200 "https://gamma-api.polymarket.com/markets/keyset?limit=10"
check "Gamma /events"             200 "https://gamma-api.polymarket.com/events?limit=1"
check "Gamma /events/keyset"      200 "https://gamma-api.polymarket.com/events/keyset?limit=10"
check "Gamma /tags"               200 "https://gamma-api.polymarket.com/tags?limit=1"
check "Gamma /search"             401 "https://gamma-api.polymarket.com/search?q=btc"   # search needs auth, expected 401

echo
echo "=== Data ==="
check "Data /trades"              200 "https://data-api.polymarket.com/trades?limit=1"
check "Data /positions"           400 "https://data-api.polymarket.com/positions"          # needs user param, expected 400
check "Data /leaderboard"         200 "https://data-api.polymarket.com/v1/leaderboard"

echo
echo "=== CLOB market data (active token) ==="
TOKEN="98022490269692409998126496127597032490334070080325855126491859374983463996227"
check "CLOB /book"                200 "https://clob.polymarket.com/book?token_id=$TOKEN"
check "CLOB /midpoint"            200 "https://clob.polymarket.com/midpoint?token_id=$TOKEN"
check "CLOB /price"               200 "https://clob.polymarket.com/price?token_id=$TOKEN&side=BUY"
check "CLOB /tick-size"           200 "https://clob.polymarket.com/tick-size?token_id=$TOKEN"
check "CLOB /last-trade-price"    200 "https://clob.polymarket.com/last-trade-price?token_id=$TOKEN"
check "CLOB /fee-rate"            200 "https://clob.polymarket.com/fee-rate?token_id=$TOKEN"
check "CLOB /spread"              200 "https://clob.polymarket.com/spread?token_id=$TOKEN"

echo
echo "=== Price-to-beat (legacy, daily markets) ==="
# WTI may return 200 (if data available) or 404 (if "Price data not yet available")
# Both are valid responses; we just check that the endpoint is reachable.
WTI_STATUS=$(curl -s -o /dev/null -w "%{http_code}" --max-time 10 "https://polymarket.com/api/equity/price-to-beat/wti-up-or-down-on-april-7-2026")
if [ "$WTI_STATUS" = "200" ] || [ "$WTI_STATUS" = "404" ]; then
    echo "  PASS  P2B wti (daily market)  →  $WTI_STATUS (endpoint reachable)"
    PASS=$((PASS+1))
else
    echo "  FAIL  P2B wti (daily market)  →  $WTI_STATUS (unexpected)"
    FAIL=$((FAIL+1))
fi

echo
echo "=== Crypto-price (canonical, 5m/15m crypto markets) ==="
NOW=$(date +%s)
WIN5=$(( (NOW / 300) * 300 ))
START_ISO=$(date -u -d "@${WIN5}" +%Y-%m-%dT%H:%M:%S.000Z)
END_ISO=$(date -u -d "@$((WIN5 + 300))" +%Y-%m-%dT%H:%M:%S.000Z)
END15_ISO=$(date -u -d "@$((WIN5 + 900))" +%Y-%m-%dT%H:%M:%S.000Z)
check "crypto-price BTC 5m"   200 "https://polymarket.com/api/crypto/crypto-price?symbol=BTC&eventStartTime=${START_ISO}&endDate=${END_ISO}&variant=fiveminute"
check "crypto-price ETH 5m"   200 "https://polymarket.com/api/crypto/crypto-price?symbol=ETH&eventStartTime=${START_ISO}&endDate=${END_ISO}&variant=fiveminute"
check "crypto-price SOL 5m"   200 "https://polymarket.com/api/crypto/crypto-price?symbol=SOL&eventStartTime=${START_ISO}&endDate=${END_ISO}&variant=fiveminute"
check "crypto-price XRP 5m"   200 "https://polymarket.com/api/crypto/crypto-price?symbol=XRP&eventStartTime=${START_ISO}&endDate=${END_ISO}&variant=fiveminute"
check "crypto-price BTC 15m"  200 "https://polymarket.com/api/crypto/crypto-price?symbol=BTC&eventStartTime=${START_ISO}&endDate=${END15_ISO}&variant=fifteen"

echo
echo "=== Summary ==="
echo "  Passed: $PASS"
echo "  Failed: $FAIL"
if [ "$FAIL" -gt 0 ]; then
    exit 1
fi
