# XMR/BTC sur réseaux publics de test — 20 et 21 décembre 2026

BTC Signet contre Monero Stagenet, pièces gratuites sans valeur, commission 0. Échange par signatures adaptatrices (BasicSwap, commit `ba9db2e5`, code d'échange non modifié). Programme `xmr-swaps/gpubnb_public_xmr_swap.py`. Bitcoin Core 31.1.0 pour BTC ; nœud public Stagenet `192.99.8.110:38089` pour XMR, portefeuilles `monero-wallet-rpc` 0.18.5.4 locaux. Alice apporte 0,0012 BTC, Bob 0,0024 XMR.

BasicSwap ne connaît ni Signet ni Stagenet. Il tourne dans son mode réseau privé, pour ses seuls messages Particl entre Alice et Bob ; seuls les formats d'adresse des deux monnaies sont remplacés. Le programme vérifie d'abord les deux réseaux (Signet par son bloc d'origine, Stagenet par le nœud) et refuse tout réseau principal.

| Échange | Résultat | Transactions (bloc) |
|---|---|---|
| Règlement | Alice et Bob : `SWAP_COMPLETED`. Bob reçoit les BTC, Alice les XMR | dépôt BTC `ccbfef4e…` (336083) ; dépôt XMR `0cf17a88…` (2276386) ; encaissement BTC par Bob `1a3a6f77…` (336085) ; encaissement XMR par Alice `210f2180…` (2276397) |
| Remboursement, Bob arrêté après le dépôt d'Alice | Alice : `XMR_SWAP_FAILED_REFUNDED` ; Bob : `XMR_SWAP_FAILED` | dépôt BTC `60b01d75…` (336083) ; transaction de remboursement après 8 blocs `17cc6b75…` (336092) ; retour des BTC à Alice `e7e04a35…` (336094) |

Les deux transactions BTC finales sont confirmées par mempool.space (`*-btc-mempool-space.json`). Les deux transactions XMR sont confirmées aux mêmes hauteurs par trois autres nœuds Stagenet publics (`stagenet.xmr-tw.org`, `node.monerodevs.org`, `node2.monerodevs.org`) ; la réponse du premier est gardée dans `xmr-stagenet-xmr-tw.json`. `settle.json` et `refund.json` sont les états vus par Alice et par Bob à la fin ; `public-log.jsonl` suit chaque changement d'état.

## Incidents

- **Portefeuille Monero non synchronisé** : BasicSwap refuse d'offrir tant que le portefeuille rattrape la chaîne par un serveur public. Le programme attend désormais.
- **Une seule pièce Monero** : chaque échange en demande une débloquée (10 blocs). La pièce de 0,01 XMR a été partagée en deux avant le départ, d'où 0,0024 XMR par échange au lieu de 0,0048.
- **Pièces BTC toutes prises** : Bitcoin Core a payé le premier dépôt avec les deux pièces d'Alice ; le second échange a attendu la monnaie rendue. Le programme réessaie au lieu de s'arrêter.
- **Serveur Monero lent** : plusieurs délais dépassés vers le nœud public (dépôt XMR de Bob, recherche de transactions). BasicSwap a réessayé seul ; aucun échange n'en a souffert.
- **Signet lent** : un bloc toutes les 20 à 30 minutes ce soir-là ; l'échange de remboursement a duré environ 3 h 30.
- Le PC a manqué de mémoire à plusieurs reprises ; seuls les outils de surveillance ont été arrêtés, pas les nœuds ni l'échange.

## Limites

- **Serveur tiers** : pour XMR, il faut croire ce que le nœud public montre. Les clés et les signatures sont restées locales.
- Le refus de Bob est simulé par BasicSwap (`BID_STOP_AFTER_COIN_A_LOCK`), pas par une vraie panne. La punition de Bob (deuxième délai) n'est pas essayée sur réseau public.
- Un seul sens (BTC offert contre XMR), un seul PC, un seul observateur par chaîne, aucune congestion réelle.
