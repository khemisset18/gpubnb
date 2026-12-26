#!/usr/bin/env bash
# Everything behind the Windows buttons. TEST MODE, coins without value.
#   run.sh essai: two people on this PC, public test networks (Signet, Sepolia, Devnet)
#   run.sh pc1 | stop | check          private networks, this PC only: no link to another computer, it would not be encrypted
# Data in ~/gpubnb-echange: code (a copy), hub (networks, PC 1 only), user (account and wallet), logs.
set -u
umask 077
SRC=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
HOME_DIR=${GPUBNB_ECHANGE:-$HOME/gpubnb-echange}
CODE=$HOME_DIR/code; HUB=$HOME_DIR/hub; ME=$HOME_DIR/user; LOGS=$HOME_DIR/logs
APP=$CODE/asset-exchange/app
GATE=${GPUBNB_GATE:-7400}; PAGE=${GPUBNB_PAGE:-7411}
NODES=${GPUBNB_NODES:-$HOME/gpubnb-exchange-finish/ethsol/nodes.json}
export PYTHONDONTWRITEBYTECODE=1

list() { # files of the application: no evidence, no test data, nothing personal
  (cd "$1" && find asset-exchange/app asset-exchange/core/src asset-exchange/wallet-agent asset-exchange/qualification/pairs \
    asset-exchange/qualification/litecoin asset-exchange/qualification/account-chains asset-exchange/package.json apps/web/exchange.html apps/web/exchange.js apps/web/exchange.css apps/web/styles.css apps/web/i18n.js apps/web/i18n.css apps/web/locales \
    -type f \( -name '*.py' -o -name '*.mjs' -o -name '*.json' -o -name '*.sh' -o -name '*.html' -o -name '*.css' -o -name '*.js' -o -name '*.cmd' -o -name '*.so' \) \
    ! -path '*/evidence/*' ! -path '*/node_modules/*' ! -path '*/__pycache__/*')
}
install_code() {
  mkdir -p "$HOME_DIR" "$LOGS" "$ME"
  rm -rf "$CODE.new"; mkdir -p "$CODE.new"
  (cd "$SRC" && list "$SRC" | tar cf - -T -) | tar xf - -C "$CODE.new" || { echo "Copie du programme impossible."; exit 1; }
  rm -rf "$CODE"; mv "$CODE.new" "$CODE"
}
find_node() {
  mkdir -p "$HOME_DIR"
  for n in "$SRC/node" "$HOME_DIR/node" "$HOME"/gpubnb-exchange-tools/node-*/bin/node "$(command -v node || true)"; do
    [ -f "$n" ] || continue
    [ "$n" = "$SRC/node" ] && { cmp -s "$n" "$HOME_DIR/node" || cp "$n" "$HOME_DIR/node"; chmod 700 "$HOME_DIR/node"; n=$HOME_DIR/node; }
    [ -x "$n" ] && { NODE=$n; return; }
  done
  echo "Programme Node introuvable : le dossier est incomplet."; exit 1
}
need_tools() {
  for t in python3 openssl tar pkill; do command -v $t > /dev/null || { echo "Il manque $t dans Ubuntu : sudo apt install python3 openssl procps"; exit 1; }; done
  python3 -c 'import cryptography' 2> /dev/null || { echo "Il manque python3-cryptography dans Ubuntu : sudo apt install python3-cryptography"; exit 1; }
  python3 -c 'import hashlib; hashlib.new("KECCAK-256")' 2> /dev/null || { echo "Cette version d'Ubuntu est trop ancienne pour l'echange : il faut OpenSSL 3.2 ou plus (Ubuntu 26.04)."; exit 1; }
}
pids() { # exact programs of this installation only
  pgrep -f "$APP/(hub/gateway|agent/server).mjs" ; pgrep -f "^python3 $APP/hub/watch.py" ; pgrep -f "$APP/agent/(vault|wallet).py"; }
hub_pid() { pgrep -f "^python3 $APP/hub/nodes.py" | head -1; }
stop_all() {
  echo "Arrêt en cours, les échanges sont enregistrés…"
  local p; p=$(pids); [ -n "$p" ] && kill $p 2> /dev/null
  p=$(hub_pid); [ -n "$p" ] && kill "$p" 2> /dev/null
  for _ in $(seq 60); do [ -z "$(hub_pid)$(pids)" ] && { echo "Arrêté."; return; }; sleep 0.5; done
  echo "Un programme refuse de s'arrêter. Redémarrez Windows : rien ne sera perdu."
}
wait_for() { for _ in $(seq "$2"); do grep -q '^ready' "$1" 2> /dev/null && return 0; grep -q Traceback "$1" 2> /dev/null && return 1; sleep 1; done; return 1; }
open_page() { [ -n "${GPUBNB_NO_BROWSER:-}" ] || (cd /mnt/c && cmd.exe /c start "" "http://127.0.0.1:$PAGE/") > /dev/null 2>&1; }
link_file() { # <hub directory> <port> <file>: who the guardian is, for a new wallet or one of an earlier version
  grep -q '"guardian"' "$3" 2> /dev/null || printf '{"host":"127.0.0.1","port":%s,"token":"%s","guardian":"%s"}' "$2" "$(cat "$1/token")" "$(cat "$1/guardian.pub")" > "$3"
}

start_agent() {
  : > "$LOGS/agent.log"
  "$NODE" "$APP/agent/server.mjs" "$ME" "$PAGE" >> "$LOGS/agent.log" 2>&1 &
  wait_for "$LOGS/agent.log" 20 || { echo "La page n'a pas démarré :"; tail -n 5 "$LOGS/agent.log"; stop_all; exit 1; }
}
stay() {
  trap 'stop_all; exit 0' INT TERM HUP
  echo; echo "Page de l'échange : http://127.0.0.1:$PAGE/"
  echo "LAISSEZ CETTE FENÊTRE OUVERTE. Pour arrêter : ARRETER, ou Ctrl+C ici."
  open_page
  while sleep 5; do [ -n "$(pids)" ] || { echo "Arrêté."; exit 0; }; done
}
pc1() {
  need_tools; find_node
  [ -n "$(pids)$(hub_pid)" ] && { echo "Déjà démarré."; open_page; exit 0; }
  [ -f "$NODES" ] || { echo "Les réseaux d'essai ne sont pas installés sur ce PC. "; exit 1; }
  install_code; mkdir -p "$HUB" "$HOME/lt"
  echo "Démarrage des 8 réseaux d'essai, environ une minute…"
  : > "$LOGS/hub.log"
  # A network namespace with a loopback only: these nodes cannot reach any real network.
  TMPDIR=$HOME/lt setsid unshare -Urnmpf --kill-child --mount-proc bash -c 'mount -t tmpfs tmpfs /root; ip link set lo up; exec python3 "$@"' \
    lab "$APP/hub/nodes.py" "$NODES" "$HUB" >> "$LOGS/hub.log" 2>&1 < /dev/null &
  wait_for "$LOGS/hub.log" 240 || { echo "Les réseaux n'ont pas démarré :"; tail -n 5 "$LOGS/hub.log"; stop_all; exit 1; }
  : > "$LOGS/gateway.log"
  "$NODE" "$APP/hub/gateway.mjs" "$HUB" "$GATE" >> "$LOGS/gateway.log" 2>&1 &
  wait_for "$LOGS/gateway.log" 20 || { tail -n 5 "$LOGS/gateway.log"; stop_all; exit 1; }
  link_file "$HUB" "$GATE" "$ME/hub.json"
  start_agent; stay
}
essai() { # both people of a swap on this PC, one page each, through the public test networks
  export GPUBNB_NETWORKS=public-test
  local two="$HOME_DIR/essai" u port
  need_tools; find_node
  if [ -n "$(pids)$(hub_pid)" ]; then echo "Déjà démarré."; PAGE=7421 open_page; exit 0; fi
  install_code; mkdir -p "$two/hub" "$two/a" "$two/b"
  : > "$LOGS/gardien.log"; : > "$LOGS/carnet.log"
  python3 "$APP/hub/watch.py" "$two/hub" >> "$LOGS/gardien.log" 2>&1 &
  wait_for "$LOGS/gardien.log" 40 || { echo "Le gardien n'a pas démarré :"; tail -n 5 "$LOGS/gardien.log"; stop_all; exit 1; }
  echo "Le gardien paie lui-même les frais ETH et SOL. Envoyez-lui des pièces de test (0,02 ETH et 0,05 SOL suffisent)."
  echo "Sans elles, aucun dépôt ETH ou SOL ne part :"; grep '^fees' "$LOGS/gardien.log" | sed 's/^fees /  /'
  "$NODE" "$APP/hub/gateway.mjs" "$two/hub" 7420 >> "$LOGS/carnet.log" 2>&1 &
  wait_for "$LOGS/carnet.log" 20 || { echo "Le carnet n'a pas démarré :"; tail -n 5 "$LOGS/carnet.log"; stop_all; exit 1; }
  for u in "a 7421" "b 7422"; do
    port=${u#* }; u=${u% *}
    link_file "$two/hub" 7420 "$two/$u/hub.json"
    : > "$LOGS/personne-$u.log"
    "$NODE" "$APP/agent/server.mjs" "$two/$u" "$port" >> "$LOGS/personne-$u.log" 2>&1 &
    wait_for "$LOGS/personne-$u.log" 20 || { echo "La page n'a pas démarré :"; tail -n 5 "$LOGS/personne-$u.log"; stop_all; exit 1; }
  done
  echo; echo "Première personne : http://127.0.0.1:7421/"; echo "Deuxième personne : http://127.0.0.1:7422/"
  PAGE=7422 open_page; PAGE=7421; stay
}
check() {
  echo "=== GPUbnb, diagnostic $(date '+%d/%m/%Y %H:%M') ==="
  free -m | awk 'NR==2 {print "Mémoire libre : " $7 " Mo sur " $2}'
  df -h "$HOME" | awk 'NR==2 {print "Disque libre  : " $4}'
  [ -n "$(hub_pid)" ] && echo "Réseaux       : en marche" || echo "Réseaux       : réseaux privés arrêtés (normal pour un essai public)"
  [ -n "$(pids)" ] && echo "Échange       : en marche" || echo "Échange       : arrêté"
  if [ -n "$(pids)" ]; then
    find_node
    for PAGE in "$PAGE" 7421 7422; do pgrep -f "$APP/agent/server.mjs .* $PAGE\$" > /dev/null || continue; echo "Page $PAGE"
    "$NODE" -e 'fetch(process.argv[1]).then((r)=>r.json()).then((s)=>{console.log("Compte        :",s.account?.name??"à créer");console.log("Carnet        :",s.hub.ok?"relié":s.hub.problem);
      for(const [c,n] of Object.entries(s.networks??{}))console.log("  "+c.padEnd(13),n.nodes.map((x)=>x.ok?"bloc "+x.height:"NE RÉPOND PAS").join(" / "),n.problem??"");
      for(const x of (s.swaps??[]).filter((x)=>x.phase!=="done"))console.log("  échange",x.id.slice(0,8),x.phase,x.state,x.error??"")}).catch((e)=>console.log("Page          : ne répond pas",e.message))' "http://127.0.0.1:$PAGE/api/state"; done
  fi
  for f in "$LOGS"/*.log; do [ -s "$f" ] && { echo "--- $(basename "$f")"; tail -n 6 "$f" | cut -c1-300; }; done
}
case ${1:-} in
  pc1) [ -z "${2:-}" ] || { echo "Refusé : la liaison avec un autre ordinateur ne serait pas chiffrée."; exit 2; }; pc1;;
  pc2) echo "Refusé : la liaison avec un autre ordinateur ne serait pas chiffrée."; exit 2;;
  essai) essai;; stop) stop_all;; check) check;;
  files) list "$SRC";;
  *) sed -n 2,5p "${BASH_SOURCE[0]}"; exit 2;;
esac
