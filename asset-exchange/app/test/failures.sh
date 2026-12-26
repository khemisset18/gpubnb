#!/usr/bin/env bash
# One swap with one failure in the middle, between the two users of e2e.mjs. Only stops programs of the test directories.
#   failures.sh <scenario> <hub dir> <dir A> <port A> <dir B> <port B> <give> <amount> <want> <amount>
# kill      both computers lose power (kill -9 of everything but the nodes) as soon as A's deposit is seen, then restart
# absent-b  B's computer disappears right after A's deposit and never comes back in time: A must be refunded
# late-b    B's computer disappears once both deposits exist, the dangerous moment: A takes B's coins, the guardian must
#           take A's coins for B before B comes back
# pause-a   A's computer is off for a minute once both deposits exist: the swap must wait, then settle
# absent-a  A's computer disappears in the second her deposit is signed and sent, before she can see it on the chain:
#           the guardian must already know enough to give her coins back while she is away (Ethereum or Solana given)
# guard     the second guardian (GUARD2: its directory) is dead when the swap starts: B must not deposit. It comes back: B
#           deposits. Then B's computer AND the first guardian disappear: the second guardian alone must pay B
set -u
HERE=$(cd "$(dirname "$0")" && pwd); S=$1; HUB=$2; A=$3; PA=$4; B=$5; PB=$6; shift 6
touch "$HUB/$S.start"
newer() { find "$1" -name "$2" -newer "$HUB/$S.start" -exec grep -l "$3" {} + 2>/dev/null | grep -q .; }
down() { pkill -9 -f "server.mjs $1 $2\$"; pkill -9 -f "vault.py $1/vault\$"; pkill -9 -f "wallet.py $1 $1/hub.json\$"; }
guard2() { setsid nohup python3 "$HERE/../hub/watch.py" "$GUARD2" "$HUB/hub.sock" >> "$GUARD2.log" 2>&1 < /dev/null & }
up() { setsid nohup node "$HERE/../agent/server.mjs" "$1" "$2" >> "$1.log" 2>&1 < /dev/null & }
expect=settle; case $S in absent-a|absent-b) expect=refund;; esac
node "$HERE/e2e.mjs" "$HUB" "$PA" "$PB" "$@" "$expect" > "$HUB/$S.log" 2>&1 & job=$!
saw() { for _ in $(seq "${2:-400}"); do grep -qE "$1" "$HUB/$S.log" && return 0; kill -0 $job 2>/dev/null || return 1; sleep 0.3; done; return 1; }
case $S in
  guard) pkill -9 -f "watch.py $GUARD2 $HUB/hub.sock\$"
    saw 'B run running [a-z-]+:d.* waiting for the guardian.*does not answer' 3000 || { echo "FAIL: B never waited for the second guardian"; tail -n 5 "$HUB/$S.log"; kill $job 2>/dev/null; guard2; exit 1; }
    sleep 40
    grep -qE 'B run running [a-z-]+:d[0-9]+ [a-z-]+:d' "$HUB/$S.log" && { echo "FAIL: B deposited without the second guardian"; kill $job; exit 1; }
    echo "B waits: no deposit while one guardian is dead"; guard2
    saw 'B run running [a-z-]+:d[0-9]+ [a-z-]+:d' 1500 && echo "B deposited once both guardians had proved it"
    touch "$HUB/guardian.off"; down "$B" "$PB"
    until newer "$GUARD2/guards" actions.log 'claim long.*True'; do kill -0 $job 2>/dev/null || break; sleep 2; done
    newer "$GUARD2/guards" actions.log 'claim long.*True' && echo "B still off, first guardian dead: paid by the second one"
    rm -f "$HUB/guardian.off"; up "$B" "$PB";;
  kill) saw 'A run running [a-z-]+:d' && down "$A" "$PA"; down "$B" "$PB"; sleep 4; up "$A" "$PA"; up "$B" "$PB";;
  absent-b) saw 'A run running [a-z-]+:d' && down "$B" "$PB"; saw 'A (run|sweep|done) .*/r' 9000; up "$B" "$PB";;
  absent-a) until newer "$A/swaps" journal.jsonl '"FUND"'; do kill -0 $job 2>/dev/null || break; sleep 0.05; done; down "$A" "$PA"
    until newer "$HUB/guards" actions.log 'refund long.*True'; do kill -0 $job 2>/dev/null || break; sleep 2; done
    newer "$HUB/guards" actions.log 'refund long.*True' && echo "A still off: refunded by the guardian"; up "$A" "$PA";;
  late-b) saw 'B run running [a-z-]+:d[0-9]+ [a-z-]+:d' && down "$B" "$PB"; saw 'A run running [a-z-]+:d[0-9]+/c[0-9]+ '; up "$B" "$PB";;
  pause-a) saw 'B run running [a-z-]+:d[0-9]+ [a-z-]+:d' && down "$A" "$PA"; sleep 60; up "$A" "$PA";;
esac
wait $job; code=$?
echo "$S exit=$code"; tail -n "${TAIL:-6}" "$HUB/$S.log"
exit $code
