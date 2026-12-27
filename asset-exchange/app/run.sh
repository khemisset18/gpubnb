#!/usr/bin/env bash
# Everything behind the Windows buttons. Coins without value, except with "reel".
#   run.sh essai: two people on this PC, public test networks (Signet, Sepolia, Devnet)
#   run.sh reel: the same two people, REAL networks and REAL coins, in test. Asks once to accept the risk
#   run.sh pc1                         laboratory on this PC only: private networks, one person
#   run.sh pc1 labo|public <address>   first of two computers: its book, its guardian, and with "labo" the private networks
#   run.sh pc2 labo|public <address>   second one: its own guardian too. The link is encrypted (link.mjs)
#   run.sh stop | check
# Data in ~/gpubnb-echange: code (a copy), hub (networks, PC 1 only), user (account and wallet), logs.
set -u
umask 077
SRC=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
HOME_DIR=${GPUBNB_ECHANGE:-$HOME/gpubnb-echange}
CODE=$HOME_DIR/code; HUB=$HOME_DIR/hub; ME=$HOME_DIR/user; LOGS=$HOME_DIR/logs
APP=$CODE/asset-exchange/app
GATE=${GPUBNB_GATE:-7400}; REMOTE=${GPUBNB_REMOTE:-7442}; BRIDGE=${GPUBNB_BRIDGE:-7443}; PAGE=${GPUBNB_PAGE:-7411}
NODES=${GPUBNB_NODES:-$HOME/gpubnb-exchange-finish/ethsol/nodes.json}
export PYTHONDONTWRITEBYTECODE=1

list() { # files of the application: no evidence, no test data, nothing personal
  (cd "$1" && find asset-exchange/app asset-exchange/core/src asset-exchange/wallet-agent asset-exchange/qualification/pairs \
    asset-exchange/qualification/litecoin asset-exchange/qualification/account-chains asset-exchange/package.json apps/web/exchange.html apps/web/exchange.js apps/web/exchange-wallets.js apps/web/exchange-qr.js apps/web/exchange.css apps/web/styles.css apps/web/i18n.js apps/web/i18n.css apps/web/locales \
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
  for t in python3 openssl tar pkill curl; do command -v $t > /dev/null || { echo "Il manque $t dans Ubuntu : sudo apt install python3 openssl procps"; exit 1; }; done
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

backup_dir() { # a copy of the closed backup file in the Windows documents: Ubuntu can be lost alone
  [ -z "${GPUBNB_BACKUP_DIR:-}" ] && [ -z "${GPUBNB_NO_BROWSER:-}" ] || return 0
  local d; d=$(cd /mnt/c 2> /dev/null && cmd.exe /c 'echo %USERPROFILE%' 2> /dev/null | tr -d '\r') && d=$(wslpath "$d" 2> /dev/null) || return 0
  [ -d "$d/Documents" ] && mkdir -p "$d/Documents/GPUbnb-Sauvegarde" && export GPUBNB_BACKUP_DIR=$d/Documents/GPUbnb-Sauvegarde
}
start_agent() {
  backup_dir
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
start_guardian() { # <what it reads the laboratory through, or nothing>
  : > "$LOGS/gardien.log"
  python3 "$APP/hub/watch.py" "$HUB" "$@" >> "$LOGS/gardien.log" 2>&1 &
  wait_for "$LOGS/gardien.log" 60 || { echo "Le gardien n'a pas démarré :"; tail -n 5 "$LOGS/gardien.log"; stop_all; exit 1; }
  [ "${GPUBNB_NETWORKS:-lab}" = lab ] && return
  echo "Le gardien paie lui-même les frais ETH et SOL. Envoyez-lui des pièces de test (0,02 ETH et 0,05 SOL suffisent) :"
  grep '^fees' "$LOGS/gardien.log" | sed 's/^fees /  /'
}
start_gateway() {
  : > "$LOGS/gateway.log"
  "$NODE" "$APP/hub/gateway.mjs" "$HUB" "$GATE" "$@" >> "$LOGS/gateway.log" 2>&1 &
  wait_for "$LOGS/gateway.log" 20 || { tail -n 5 "$LOGS/gateway.log"; stop_all; exit 1; }
}
network() { # <labo|public>: each choice has its own wallet, book and guardian
  case $1 in labo) ;; public) export GPUBNB_NETWORKS=public-test; HUB=$HOME_DIR/deux-pc/hub; ME=$HOME_DIR/deux-pc/user;; *) echo "labo ou public"; exit 2;; esac
}
show_code() { # <for whom> <address> <what to do with it>
  local code; code=$("$NODE" "$APP/link-cli.mjs" code "$HUB" "$1" "$2" "$BRIDGE") || { stop_all; exit 1; }
  echo; echo "$3"; echo; echo "$code"; echo
  echo "Ce code est un secret entre vos deux ordinateurs : ne le publiez pas."
}
pc2() {
  need_tools; find_node; network "$1"
  [ -n "$(pids)$(hub_pid)" ] && { echo "Déjà démarré."; open_page; exit 0; }
  install_code; mkdir -p "$HUB" "$ME"
  if [ -f "$HUB/link.json" ]; then echo "Appuyez sur Entrée. Si l'adresse du PC 1 a changé, collez son nouveau code :"; else echo "Collez ici le code affiché par le PC 1, puis Entrée :"; fi
  local code; read -r code || true
  if [ -n "$code" ] || [ ! -f "$HUB/link.json" ]; then printf %s "$code" | "$NODE" "$APP/link-cli.mjs" join "$HUB" "$HUB/link.json" || exit 1; fi
  if [ "$1" = labo ]; then start_guardian "$HUB/link.json"; else start_guardian; fi
  start_gateway --remote "$REMOTE"
  "$NODE" "$APP/link-cli.mjs" both "$HUB" "$GATE" "$ME" || { stop_all; exit 1; }
  show_code pc1 "$2" "CODE DU GARDIEN DU PC 2. Sur le PC 1 : page de l'échange, onglet Réseaux, Gardiens, « Ajouter ce gardien » :"
  start_agent; stay
}
pc1() {
  need_tools; find_node; network "${1:-labo}"
  [ -n "$(pids)$(hub_pid)" ] && { echo "Déjà démarré."; open_page; exit 0; }
  if [ "${1:-labo}" = public ]; then
    install_code; mkdir -p "$HUB" "$ME"; start_guardian
    pc1_ready "$2"
  fi
  [ -f "$NODES" ] || { echo "Les réseaux d'essai ne sont pas installés sur ce PC. "; exit 1; }
  install_code; mkdir -p "$HUB" "$HOME/lt"
  echo "Démarrage des 8 réseaux d'essai, environ une minute…"
  : > "$LOGS/hub.log"
  # A network namespace with a loopback only: these nodes cannot reach any real network.
  TMPDIR=$HOME/lt setsid unshare -Urnmpf --kill-child --mount-proc bash -c 'mount -t tmpfs tmpfs /root; ip link set lo up; exec python3 "$@"' \
    lab "$APP/hub/nodes.py" "$NODES" "$HUB" >> "$LOGS/hub.log" 2>&1 < /dev/null &
  wait_for "$LOGS/hub.log" 240 || { echo "Les réseaux n'ont pas démarré :"; tail -n 5 "$LOGS/hub.log"; stop_all; exit 1; }
  pc1_ready "${2:-}"
}
pc1_ready() { # <address for the other computer, or nothing>
  if [ -n "$1" ]; then start_gateway --remote "$REMOTE"; else start_gateway; fi
  link_file "$HUB" "$GATE" "$ME/hub.json"
  [ -z "$1" ] || show_code pc2 "$1" "CODE POUR LE PC 2, à coller dans sa fenêtre noire :"
  start_agent; stay
}
accept_risk() { # written once, by the user's own answer: here, or in the window of GPUbnb Host (GPUBNB_ACCEPT)
  local file=$HOME_DIR/reel/accepte answer=${GPUBNB_ACCEPT:-}
  if [ ! -f "$file" ]; then
    echo "EN TEST, ARGENT RÉEL. Ce programme n'a pas encore été vérifié par un expert indépendant."
    echo "Vous pouvez perdre tout ce que vous y mettez. Quelques euros au plus."
    [ -n "$answer" ] || { echo "Pour accepter, tapez OUI puis Entrée :"; read -r answer || true; }
    [ "$answer" = OUI ] || { echo "Rien n'a été démarré."; exit 1; }
    mkdir -p "$HOME_DIR/reel"; date '+%Y-%m-%d %H:%M:%S' > "$file"
  fi
  export GPUBNB_NETWORKS=main-private GPUBNB_REAL_FUNDS=I-accept-to-lose-them
}
essai() { # essai: both people of a swap on this PC, one page each. reel: one person, and the book shared by everybody
  local two="$HOME_DIR/$1" u port first=7421; local -a people=("a 7421" "b 7422")
  [ "$1" = reel ] && { people=("a $PAGE"); first=$PAGE; }
  if [ "$1" = reel ]; then accept_risk; else export GPUBNB_NETWORKS=public-test; fi
  need_tools; find_node
  if [ -n "$(pids)$(hub_pid)" ]; then echo "Déjà démarré."; PAGE=$first open_page; exit 0; fi
  install_code; mkdir -p "$two/hub" "$two/a"
  : > "$LOGS/gardien.log"; : > "$LOGS/carnet.log"
  python3 "$APP/hub/watch.py" "$two/hub" >> "$LOGS/gardien.log" 2>&1 &
  wait_for "$LOGS/gardien.log" 40 || { echo "Le gardien n'a pas démarré :"; tail -n 5 "$LOGS/gardien.log"; stop_all; exit 1; }
  if grep -q '^fees' "$LOGS/gardien.log"; then
    if [ "$1" = reel ]; then echo "Le gardien paie lui-même les frais ETH et SOL, avec de VRAIES pièces (0,003 ETH et 0,02 SOL suffisent). Il ne les rend pas."
    else echo "Le gardien paie lui-même les frais ETH et SOL. Envoyez-lui des pièces de test (0,02 ETH et 0,05 SOL suffisent)."; fi
    echo "Sans elles, aucun dépôt ETH ou SOL ne part :"; grep '^fees' "$LOGS/gardien.log" | sed 's/^fees /  /'
  fi
  "$NODE" "$APP/hub/gateway.mjs" "$two/hub" 7420 >> "$LOGS/carnet.log" 2>&1 &
  wait_for "$LOGS/carnet.log" 20 || { echo "Le carnet n'a pas démarré :"; tail -n 5 "$LOGS/carnet.log"; stop_all; exit 1; }
  for u in "${people[@]}"; do
    port=${u#* }; u=${u% *}; mkdir -p "$two/$u"
    link_file "$two/hub" 7420 "$two/$u/hub.json"
    : > "$LOGS/personne-$u.log"
    "$NODE" "$APP/agent/server.mjs" "$two/$u" "$port" >> "$LOGS/personne-$u.log" 2>&1 &
    wait_for "$LOGS/personne-$u.log" 20 || { echo "La page n'a pas démarré :"; tail -n 5 "$LOGS/personne-$u.log"; stop_all; exit 1; }
  done
  if [ "$1" = reel ]; then echo "Carnet d'offres commun, sur Internet : l'autre personne démarre la même chose sur son ordinateur."; stay; fi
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
  pc1) [ $# = 1 ] || [ $# = 3 ] || { echo "pc1 labo|public <adresse>"; exit 2; }; shift; pc1 "$@";;
  pc2) [ $# = 3 ] || { echo "pc2 labo|public <adresse>"; exit 2; }; shift; pc2 "$@";;
  essai|reel) essai "$1";; stop) stop_all;; check) check;;
  files) list "$SRC";;
  *) sed -n 2,6p "${BASH_SOURCE[0]}"; exit 2;;
esac
