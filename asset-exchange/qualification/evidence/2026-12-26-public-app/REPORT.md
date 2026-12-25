# Échanges publics par l'application, et BTC/DOGE — 26 décembre 2026

Pièces de test sans valeur, commission 0. Une seule machine, deux utilisateurs simulés. Décision commerciale : toujours NON.

## BTC/ETH par l'application (`app-btc-eth.json`)

Application complète : carnet d'offres, coffre avec mot de passe, gardien, deux services publics par chaîne. Bitcoin Signet et Ethereum Sepolia, contrat EtherSwap `0x4cc716f4880394aba634d81f093114ef1b605da3`.

| Échange | Sens | Résultat | Durée |
|---|---|---|---|
| `04aca4f9` | A donne 0,0006 BTC, B donne 0,002 ETH | réglé des deux côtés | 1 h 23 |
| `5d950b87` | A donne 0,003 ETH, B donne 0,0006 BTC | réglé des deux côtés | 1 h 40 |

Les huit transactions sont relues sur deux services par chaîne (`checkedElsewhere`). Ce sont les services que l'application utilise aussi : ce n'est pas une source totalement étrangère à l'essai.

## BTC/DOGE par le moteur (`doge-*.jsonl`, `doge-results.json`)

Bitcoin Signet et Dogecoin Testnet, programme `pairs/public_swap.py`.

| Essai | Résultat |
|---|---|
| BTC vers DOGE | réglé des deux côtés |
| DOGE vers BTC | réglé des deux côtés |
| Remboursement BTC, Bob absent | remboursé, alors que Dogecoin ne répondait pas |
| Remboursement DOGE | **en cours** le 26 décembre à 0 h 35 ; absent de ce dossier |

Les transactions BTC des deux règlements sont confirmées par mempool.space et blockstream.info. La partie DOGE n'est confirmée que par notre nœud.

## Limites

- Un échange par sens. Aucune congestion, aucune panne provoquée pendant les échanges de l'application.
- Le premier essai avait échoué avant tout dépôt (limite de gaz trop basse sur Sepolia), corrigé dans `453469c0`.
- Le contrôle de secrets du dépôt lit `secretHash` comme une clé : il est renommé `hashlock` quand il apparaît.
