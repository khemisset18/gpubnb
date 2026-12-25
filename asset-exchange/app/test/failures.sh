#!/usr/bin/env bash
# One swap with one failure in the middle, between the two users of e2e.mjs. Only stops programs of the test directories.
#   failures.sh <scenario> <hub dir> <dir A> <port A> <dir B> <port B> <give> <amount> <want> <amount>
# kill      both computers lose power (kill -9 of everything but the nodes) as soon as A's deposit is seen, then restart
# absent-b  B's computer disappears right after A's deposit and never comes back in time: A must be refunded
# late-b    B's computer disappears once both deposits exist, the dangerous moment: A takes B's coins, the guardian must
#           take A's coins for B before B comes back
# pause-a   A's computer is off for a minute once both deposits exist: the swap must wait, then settle
set -u
HERE=$(cd "$(dirname "$0")" && pwd); S=$1; HUB=$2; A=$3; PA=$4; B=$5; PB=$6; shift 6
down() { pkill -9 -f "server.mjs $1 $2\$"; pkill -9 -f "vault.py $1/vault\$"; pkill -9 -f "wallet.py $1 $1/hub.json\$"; }
up() { setsid nohup node "$HERE/../agent/server.mjs" "$1" "$2" >> "$1.log" 2>&1 < /dev/null & }
expect=settle; [ "$S" = absent-b ] && expect=refund
node "$HERE/e2e.mjs" "$HUB" "$PA" "$PB" "$@" "$expect" > "$HUB/$S.log" 2>&1 & job=$!
saw() { for _ in $(seq "${2:-400}"); do grep -qE "$1" "$HUB/$S.log" && return 0; kill -0 $job 2>/dev/null || return 1; sleep 0.3; done; return 1; }
case $S in
  kill) saw 'A run running [a-z-]+:d' && down "$A" "$PA"; down "$B" "$PB"; sleep 4; up "$A" "$PA"; up "$B" "$PB";;
  absent-b) saw 'A run running [a-z-]+:d' && down "$B" "$PB"; saw 'A (run|sweep|done) .*/r' 9000; up "$B" "$PB";;
  late-b) saw 'B run running [a-z-]+:d[0-9]+ [a-z-]+:d' && down "$B" "$PB"; saw 'A run running [a-z-]+:d[0-9]+/c[0-9]+ '; up "$B" "$PB";;
  pause-a) saw 'B run running [a-z-]+:d[0-9]+ [a-z-]+:d' && down "$A" "$PA"; sleep 60; up "$A" "$PA";;
esac
wait $job; code=$?
echo "$S exit=$code"; tail -n "${TAIL:-6}" "$HUB/$S.log"
exit $code
