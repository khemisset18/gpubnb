#!/usr/bin/env sh
set -eu
# Loopback availability probe for the Selkies front end.
curl --noproxy '*' --max-time 5 -fsS -o /dev/null http://127.0.0.1:3000/
