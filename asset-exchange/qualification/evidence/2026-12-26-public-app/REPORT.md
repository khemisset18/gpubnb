# Échanges publics par l'application, et BTC/DOGE — 26 décembre 2026

Pièces de test sans valeur, commission 0. Une seule machine, deux utilisateurs simulés. Décision commerciale : toujours NON.

## BTC/ETH par l'application (`app-btc-eth.json`)

Application complète : carnet d'offres, coffre avec mot de passe, gardien, deux services publics par chaîne. Bitcoin Signet et Ethereum Sepolia, contrat EtherSwap `0x4cc716f4880394aba634d81f093114ef1b605da3`.

| Échange | Sens | Résultat | Durée |
|---|---|---|---|
| `04aca4f9` | A donne 0,0006 BTC, B donne 0,002 ETH | réglé des deux côtés | 1 h 23 |
| `5d950b87` | A donne 0,003 ETH, B donne 0,0006 BTC | réglé des deux côtés | 1 h 40 |

Les huit transactions sont relues sur deux services par chaîne (`checkedElsewhere`). Ce sont les services que l'application utilise aussi : ce n'est pas une source totalement étrangère à l'essai.

## BTC/SOL par l'application (`app-btc-sol.json`)

Bitcoin Signet et Solana Devnet, programme `9a9860869549a1c802d9a2c408e072043e4db8d18bb4f73b44cdf688df242a1e` (code maison, non audité).

| Échange | Sens | Résultat | Durée |
|---|---|---|---|
| `cd4218a3` | A donne 0,0006 BTC, B donne 0,02 SOL | réglé des deux côtés | 1 h 22 |
| `85b59bca` | A donne 0,02 SOL, B donne 0,0006 BTC | réglé des deux côtés | 1 h 34 |

Les huit transactions sont confirmées. Relecture : deux services pour chaque transaction BTC et pour un des deux comptes Solana ; un seul pour l'autre (`8AXDnB…`), le second service ayant refusé la demande (429). L'application et ses programmes ont été arrêtés et remplacés par une version corrigée pendant les deux échanges, dépôts déjà faits : ils ont repris seuls une fois les coffres rouverts.

## Remboursement BTC par le gardien (`guardian-refund-*`)

Dépôt de 0,0005 BTC sur Signet, offre contre ETH, puis les deux personnes éteintes. Le délai finissait au bloc 336814 ; le gardien a envoyé le remboursement déjà signé, inscrit au bloc 336818 (`d238846d…`), frais 300 satoshis, vers l'adresse prévue. Relu sur mempool.space et blockstream.info. Le PC s'est coupé avant que le gardien note la fin de son travail.

## BTC/DOGE par le moteur (`doge-*.jsonl`, `doge-results.json`)

Bitcoin Signet et Dogecoin Testnet, programme `pairs/public_swap.py`.

| Essai | Résultat |
|---|---|
| BTC vers DOGE | réglé des deux côtés |
| DOGE vers BTC | réglé des deux côtés |
| Remboursement BTC, Bob absent | remboursé, alors que Dogecoin ne répondait pas |
| Remboursement DOGE, Bob absent | remboursé le 26 décembre à 3 h 52 (`24623c73…`), vu seulement par le nœud ou service que l'essai utilise ; journal `doge-refund-doge.jsonl` |

Les transactions BTC des deux règlements sont confirmées par mempool.space et blockstream.info. La partie DOGE n'est confirmée que par notre nœud.

## Limites

- Un échange par sens. Aucune congestion, aucune panne provoquée pendant les échanges de l'application.
- Le premier essai avait échoué avant tout dépôt (limite de gaz trop basse sur Sepolia), corrigé dans `453469c0`.
- Le contrôle de secrets du dépôt lit `secretHash` comme une clé : il est renommé `hashlock` quand il apparaît.
