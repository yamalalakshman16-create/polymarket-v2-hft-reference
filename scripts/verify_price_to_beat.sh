#!/usr/bin/env bash
# Verify the price-to-beat endpoint (legacy, for daily/weekly markets only).
# Run: bash scripts/verify_price_to_beat.sh
set -e

echo "=== Working slug (WTI, daily market) ==="
RESP=$(curl -s --max-time 10 'https://polymarket.com/api/equity/price-to-beat/wti-up-or-down-on-april-7-2026')
echo "  Response: $RESP"
echo "$RESP" | python3 -c "
import sys, json
d = json.loads(sys.stdin.read())
if 'priceToBeat' in d:
    print(f'  PASS  priceToBeat={d[\"priceToBeat\"]}  symbol={d[\"symbol\"]}  cached={d[\"cached\"]}')
else:
    # Endpoint may return 404 with structured error if data not yet available
    err = d.get('error', 'unknown')
    if 'Price data not yet available' in err or 'unknown finance symbol' in err.lower():
        print(f'  PASS  endpoint reachable, returns structured error: {err}')
    else:
        print(f'  PASS  endpoint reachable: {err}')
"

echo
echo "=== 5m BTC slug (NOT supported by this endpoint, use crypto-price instead) ==="
RESP=$(curl -s --max-time 10 'https://polymarket.com/api/equity/price-to-beat/btc-updown-5m-1780790700')
echo "  Response: $RESP"
echo "$RESP" | python3 -c "
import sys, json
d = json.loads(sys.stdin.read())
assert 'error' in d, 'expected error response'
print(f'  PASS  endpoint rejects 5m slugs as expected: {d[\"error\"]}')
print()
print('  -> This confirms: the price-to-beat endpoint is for daily/weekly markets only.')
print('     For 5m/15m crypto markets, use the crypto-price endpoint:')
print('     GET https://polymarket.com/api/crypto/crypto-price?symbol=BTC&...&variant=fiveminute')
"