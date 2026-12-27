#!/bin/sh
set -eu
binary=$1
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
reject() {
  expected=$1
  operation=$2
  input=$3
  if printf '%s\n' "$input" | "$binary" "$operation" > "$tmp/out" 2> "$tmp/err"; then
    echo "Malformed input unexpectedly accepted" >&2
    exit 1
  fi
  test ! -s "$tmp/out"
  grep -Fxq "$expected" "$tmp/err"
}
reject operation_not_supported shell '1 1 2'
reject invalid_batch_input vector-add-i32 '0'
reject invalid_batch_input vector-add-i32 '4097'
reject invalid_batch_input vector-add-i32 '1 1000001 3'
reject invalid_batch_input vector-add-i32 '1 1.5 3'
reject invalid_batch_input vector-add-i32 '1 9'
reject invalid_batch_input vector-add-i32 '1 9 10 11'
reject invalid_batch_input vector-add-i32 '1 9999999999999999999999999999999999 1'
echo '8 native input-refusal checks passed (no GPU required)'
