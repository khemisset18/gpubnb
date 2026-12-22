# PRL dans tous les sens et route PRL → BTC → XMR sur réseaux publics de test — 21 et 22 décembre 2026

Pièces gratuites sans valeur, commission 0. Pearl testnet2 (pearld 1.6.3), Bitcoin Signet (Bitcoin Core 31.1.0), Zcash testnet (serveur public lightwalletd `testnet.zec.rocks:443`), Monero Stagenet (nœud public `192.99.8.110:38089`). Échanges HTLC par `pairs/public_swap.py` (commits `b3be743c`, `113ecf54`, `dae628fa`), moteur `swap_engine.py` inchangé. Alice verrouille la première, sur la chaîne « longue » ; elle apporte 0,5 PRL, 0,01 ZEC ou 0,001 BTC selon le sens. Les sens BTC → PRL sont dans `2026-12-21-public-prl-btc`.

## Échanges directs

| Sens (Alice → Bob) | Échange | Résultat | Transactions (bloc) |
|---|---|---|---|
| PRL → BTC | Règlement | Alice et Bob payés | dépôts `9374aed4…` (PRL 174543) et `4b0c0695…` (BTC 336203) ; encaissements `40245abe…` (BTC 336205) et `fbfb0694…` (PRL 174558) |
| PRL → BTC | Remboursement, Bob absent | Alice reprend ses PRL | dépôt `cbb584d1…` (174382) ; remboursement `fd69d837…` (174512) |
| PRL → BTC | Règlement raté (veille du PC, voir incidents) | les deux remboursés, aucune perte | dépôts `3d22c924…` (PRL 174380) et `2baf2669…` (BTC 336185) ; remboursements `4db3452e…` (BTC 336194, Bob) et `2fa6523f…` (PRL 174560, Alice) |
| PRL → ZEC | Règlement | Alice et Bob payés | dépôts `fe48b3f6…` (PRL 174384) et `200f1aa1…` (ZEC 4769744) ; encaissements `c4534946…` (ZEC 4769746) et `87ff50af…` (PRL 174387) |
| PRL → ZEC | Remboursement, Bob absent | Alice reprend ses PRL | dépôt `5729bf0d…` (174387) ; remboursement `b0cd48ab…` (174469) |
| ZEC → PRL | Règlement | Alice et Bob payés | dépôts `9838d06a…` (ZEC 4769974) et `e4b739ed…` (PRL 174458) ; encaissements `8e73e372…` (PRL 174461) et `262ad140…` (ZEC 4769988) |
| ZEC → PRL | Remboursement, Bob absent | Alice reprend ses ZEC | dépôt `d02b25ed…` (4770223) ; remboursement `1da5aafe…` (4770705) |

Délais (blocs longue / courte) : PRL/BTC 180/10 et 130/7 ; PRL/ZEC 150/300 et 80/120 ; ZEC/PRL 816/40 et 480/20. Ils gardent l'ordre des deux remboursements avec les temps de bloc mesurés le 21/12 (Signet jusqu'à 3 fois plus lent que 10 minutes, Pearl plus rapide que prévu), au-delà de ce que suppose `safe_order` ; `test_public_swap.py` le vérifie.

Fichiers : un JSON par échange (conditions, résultat, transactions brutes, journal). Transactions BTC tirées de mempool.space (le nœud Signet n'a pas d'index complet) ; les encaissements BTC finaux sont gardés tels que mempool.space les montre (`*-mempool-space.json`). PRL n'est confirmé que par notre nœud, ZEC que par le serveur lightwalletd. `secretHash` est renommé `hashlock` (empreinte publique, fausse alerte du contrôle de secrets).

## Route PRL → BTC → XMR

Deux échanges enchaînés, `route-prl-btc-xmr.json` :

1. **PRL → BTC** : c'est le règlement ci-dessus. Alice reçoit 0,000997 BTC (`40245abe…:0`).
2. Cette pièce, et elle seule, passe dans le portefeuille BasicSwap d'Alice, frais pris dessus (`3b1e6723…`, 336209).
3. **BTC → XMR** par signatures adaptatrices (BasicSwap, comme `2026-12-21-public-xmr-btc`) : Alice offre 0,0009 BTC contre 0,0018 XMR. Son dépôt `c0cc9f6d…` (336214) est payé par la pièce précédente ; Bob dépose `0ddf0281…` (XMR 2277125), encaisse les BTC par `35bdd646…` (336216), Alice encaisse les XMR par `e898da80…` (XMR 2277177). Alice et Bob : `SWAP_COMPLETED`.

Le fichier vérifie que chaque transaction BTC dépense la précédente. Les deux transactions XMR sont confirmées par un autre nœud Stagenet public (`route-xmr-stagenet-xmr-tw.json`), l'encaissement BTC de Bob par mempool.space (`route-btc-mempool-space.json`).

Mode route ajouté à `xmr-swaps/gpubnb_public_xmr_swap.py` : `"route": {"from", "amount"}` dans la configuration, un seul échange, portefeuilles `route_*`. Le minimum de BasicSwap en réseau privé (0,001 BTC) est ramené à celui du réseau principal (0,0005 BTC) pour la route seulement : la première étape apporte moins de 0,001 BTC.

## Incidents

- **PC en veille** : il se mettait en veille environ 10 minutes après chaque réveil (chargeur qui ne chargeait pas, batterie vers 14-18 %). Le premier règlement PRL → BTC a été figé de 16 h 49 à 18 h 08 ; au réveil, Signet a reçu 6 blocs d'un coup et Alice n'avait plus le temps de révéler son secret sans risque. Elle ne l'a pas révélé ; Bob a repris ses BTC à son délai, Alice ses PRL au sien. C'est le comportement voulu. Le PC a ensuite été tenu éveillé pendant les tests.
- **Même pièce PRL prise par deux échanges** : deux échanges lancés ensemble ont choisi la même pièce de la clé de test ; le second dépôt ne pouvait jamais confirmer. Aucune perte. Corrigé par un registre de pièces réservées, sous verrou (`dae628fa`), et un test.
- **Remboursement PRL → BTC trop court** au premier essai (4 blocs BTC) : le moteur a refusé de verrouiller (« too late to lock safely »). Porté à 7 blocs, avec un test.
- **Route, premier essai** : BasicSwap a refusé l'offre de 0,0009 BTC (minimum 0,001 en réseau privé), avant tout dépôt. Corrigé comme dit plus haut.
- **Route, serveur Monero** : le nœud Stagenet public a coupé une connexion ; le programme s'est arrêté sur une simple ligne de journal, après l'encaissement des BTC par Bob et avant celui des XMR par Alice. Sans risque : dans ce protocole Alice n'a pas de délai pour encaisser. Le journal ne s'arrête plus sur cette erreur ; relancé, Alice a encaissé.
- Signet très lent (1 bloc en une heure par moments). Le PC a manqué de mémoire plusieurs fois ; seuls les outils de surveillance ont été arrêtés.

## Limites

- Un échange de chaque sorte, un seul nœud ou serveur par chaîne, un seul PC, aucune congestion réelle. ZEC et XMR passent par des serveurs tiers.
- Paires PRL/LTC et PRL/BCH non essayées (nœuds à resynchroniser, pièces de test à recevoir) ; PRL/DOGE impossible sur ce PC.
- La route est faite à la main : deux programmes lancés l'un après l'autre. Aucun service ne choisit ni n'enchaîne les routes, et si la seconde étape échoue, Alice garde des BTC au lieu de ses PRL.
- La clé Pearl est utilisée sans ajustement Taproot (« tweak »), comme en laboratoire : à revoir avant tout usage réel.
- Ni le sigle PRL ni l'adresse ne prouvent le réseau Pearl : seul le nom de réseau annoncé par le nœud est vérifié.
