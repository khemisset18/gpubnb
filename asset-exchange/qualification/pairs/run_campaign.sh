#!/usr/bin/env bash
# Run the whole HTLC campaign on real Regtest nodes, each job in its own loopback-only network namespace.
#
#   NODE=<node binary> run_campaign.sh <nodes.json> <output directory> [parallel jobs]
#
# /root is an empty tmpfs inside the namespace: pearld insists on creating a directory in its home.
# Run it from a clean checkout: the commit is written in every evidence file. No root, no public network.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
nodes=$(realpath "$1"); out=$(realpath -m "$2"); jobs=${3:-4}
[[ -z "$(git -C "$here" status --porcelain)" ]] || { echo 'the checkout has uncommitted changes' >&2; exit 2; }
GPUBNB_COMMIT=$(git -C "$here" rev-parse HEAD)
export GPUBNB_COMMIT NODE=${NODE:-node} here nodes out PYTHONDONTWRITEBYTECODE=1
mkdir -p "$out"

one() {
  read -r suite pair <<<"$1"
  name=$suite-${pair//:/-}
  case $suite in
    congestion) cmd=(congestion.py "$nodes" "$out/$name.jsonl" "$pair") ;;
    mutations) cmd=(mutations.py "$nodes" "$out/$name.jsonl" "$pair") ;;
    guardian) cmd=(qualify_guardian.py "$nodes" "$out/$name.jsonl" "$pair") ;;
    contracts) cmd=(qualify_contracts.py "$nodes" "$out/$name.jsonl" "$suite" "$pair") ;;
    *) cmd=(qualify_swaps.py "$nodes" "$out/$name.jsonl" "$suite" "$pair") ;;
  esac
  rm -f "$out/$name.jsonl"
  code=0
  (cd "$here" && unshare -Urnmpf --kill-child --mount-proc bash -c 'mount -t tmpfs tmpfs /root; ip link set lo up; exec python3 "$@"' lab "${cmd[@]}") >"$out/$name.log" 2>&1 || code=$?
  echo "$suite $pair exit=$code $(tail -n 1 "$out/$name.log" | cut -c1-160)"
}
export -f one

chains=(litecoin bitcoin dogecoin zcash bitcoin-cash pearl)
{
  for a in "${chains[@]}"; do
    echo "congestion $a"
    for b in "${chains[@]}"; do
      [[ $a == "$b" ]] || echo "pairs $a:$b"
    done
  done
  for ((i = 0; i < ${#chains[@]}; i++)); do
    for ((j = i + 1; j < ${#chains[@]}; j++)); do
      echo "crash ${chains[i]}:${chains[j]}"
      echo "faults ${chains[i]}:${chains[j]}"
      echo "blackout ${chains[i]}:${chains[j]}"
    done
  done
  # Ethereum and Solana (2026-12-25). Heavy: at most 3 jobs at once on 8 cores, ONLY='ethereum|solana'.
  # Settlement and refunds both ways; the rest with the account chain leading in every other pair.
  turn=0
  for a in "${chains[@]}" ethereum; do
    for b in ethereum solana; do
      [[ $a == "$b" ]] && continue
      echo "pairs $a:$b"; echo "pairs $b:$a"
      ((turn++ % 4 < 2)) && way=$a:$b || way=$b:$a
      for suite in crash faults blackout accounts; do echo "$suite $way"; done
    done
  done
  # Watchtower (2026-12-25): every pair in both directions.
  all=("${chains[@]}" ethereum solana)
  for a in "${all[@]}"; do for b in "${all[@]}"; do [[ $a == "$b" ]] || echo "guardian $a:$b"; done; done
  echo "contracts ethereum"
  echo "contracts solana"
  for b in litecoin bitcoin dogecoin; do echo "upgrade $b:zcash"; echo "upgrade zcash:$b"; done
  echo "mutations litecoin:bitcoin"
  echo "mutations litecoin:zcash"
} | grep -E "${ONLY:-.}" | xargs -P "$jobs" -I{} bash -c 'one "{}"' | tee "$out/summary.txt"
! grep -qv 'exit=0' "$out/summary.txt"
