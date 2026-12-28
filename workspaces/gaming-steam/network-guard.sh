#!/bin/sh
# Owns the network of one Gaming space. The space itself cannot change these rules.
# Internet is allowed; every private address (the owner's box, computers, Docker) is refused.
set -eu
nft -f - <<'RULES'
table inet gpubnb {
  chain input {
    type filter hook input priority 0; policy drop;
    iif lo accept
    ct state established,related accept
    tcp dport 3000 accept
  }
  chain output {
    type filter hook output priority 0; policy drop;
    oif lo accept
    ct state established,related accept
    meta nfproto ipv6 drop
    ip daddr { 0.0.0.0/8, 10.0.0.0/8, 100.64.0.0/10, 127.0.0.0/8, 169.254.0.0/16, 172.16.0.0/12, 192.0.0.0/24, 192.168.0.0/16, 198.18.0.0/15, 224.0.0.0/3 } drop
    tcp dport { 25, 465, 587 } drop
    accept
  }
  chain forward { type filter hook forward priority 0; policy drop; }
}
RULES
nft list chain inet gpubnb output | grep -q 192.168.0.0/16
touch /tmp/guard-ready
exec sleep infinity
