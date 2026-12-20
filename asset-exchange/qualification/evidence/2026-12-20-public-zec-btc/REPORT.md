# ZEC/BTC sur réseaux publics de test — 20 décembre 2026

BTC Signet contre Zcash testnet (adresses transparentes), pièces gratuites sans valeur, commission 0. Programme `pairs/public_swap.py`, commit `c005078a`. Bitcoin Core 31.1.0 pour BTC, serveur public `testnet.zec.rocks` (lightwalletd v0.7.0) pour ZEC.

| Échange | Résultat | Transactions (bloc) |
|---|---|---|
| Règlement | Alice reçoit les ZEC, Bob reçoit les BTC | dépôts `3f2febbc…` (336051) et `c43ad516…` (4766293) ; encaissements `8bb9cd5b…` (4766298) et `e6547010…` (336055) |
| Remboursement, Bob absent | Alice reprend ses BTC après le verrou (336070) | dépôt `0867bfb8…` (336051) ; remboursement `5c6366fc…` (336071) |

Les deux transactions BTC finales sont confirmées par mempool.space (`*-btc-mempool-space.json`). Dans les fichiers JSON, `secretHash` est renommé `hashlock` (empreinte publique, fausse alerte du contrôle de secrets).

## Incident

Le serveur ZEC est resté injoignable environ 30 minutes (panne de recherche de noms sur le PC). L'échange a repris seul ensuite. L'incident a révélé un défaut du moteur, corrigé depuis : voir `../2026-12-20-one-chain-outage/REPORT.md`. Ces deux échanges publics ont donc tourné avec l'ancien moteur.

Le nœud Signet s'est aussi arrêté avant la dernière confirmation (disque du PC presque plein). Après son redémarrage, l'échange s'est terminé seul.

## Limites

- **Serveur tiers** : pour ZEC, il faut croire ce que ce serveur montre. Un nœud complet demandait environ 100 Go, trop pour ce PC. Les clés et les signatures sont restées locales.
- Remboursement du dépôt ZEC et hausse de frais non essayés sur réseau public.
- Un seul sens, un seul observateur par chaîne, un seul PC, aucune congestion réelle.
