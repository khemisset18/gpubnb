# Échange direct BCH ↔ XMR en laboratoire — 22 décembre 2026

BasicSwap au commit épinglé `ba9db2e5…`, Bitcoin Cash Node 29.2.0, Monero 0.18.5.4, réseau privé Regtest, pièces sans valeur. Aucune monnaie intermédiaire. Le côté BCH utilise un contrat (covenant) à la place de SegWit ; le protocole est celui de BasicSwap, non modifié.

| Cas | Blocs toutes les ~1 s | Blocs toutes les ~4 s |
|---|---|---|
| Échange complet BCH → XMR | réussi | — |
| Échange complet XMR → BCH | réussi | — |
| Alice (BCH) remboursée, Bob n'a pas déposé (`02_a`) | **échec** | réussi 2 fois sur 2 |
| Bob récupère, dépôt A abandonné, deux sens (`03_a`, `03_b`) | réussi | — |
| Bob récupère ses XMR, deux sens (`04_a`, `04_b`) | réussi | — |
| Les deux remboursés (`14`) | échec | réussi |
| Reprise de la surveillance après redémarrage (`15`) | échec | réussi |

`test_16` (réussi) concerne PART/BCH, pas XMR. Détail : `results.json`.

## Les trois échecs avec des blocs trop rapides

- **`02_a` : Alice a perdu ses BCH au profit de Bob, qui n'avait rien déposé.** Son logiciel attend 3 confirmations avant de réclamer le remboursement. Avec un bloc par seconde, le second délai est passé avant sa réclamation. Avec des blocs plus lents et les mêmes règles, elle est remboursée.
- `14` : les deux ont été remboursés ; un état intermédiaire attendu par le test manquait.
- `15` : la récupération a eu lieu avant que le test l'observe ; la reprise n'était donc pas vérifiée.

**Conséquence réelle :** Alice doit garder son logiciel allumé. Si elle est absente au-delà des deux délais, Bob peut prendre ses BCH. L'interface devra l'afficher avant l'échange, et les délais du réseau principal devront être vérifiés.

## Réglages du banc

- `xmr-swaps/bch_lab_slow_mining.py` : 300 s au lieu de 10 s pour créer des blocs. Avant ce réglage, les campagnes s'arrêtaient à la préparation : 400 blocs BTC en plus de 10 s sur ce disque.
- `xmr-swaps/bch_lab_slow_blocks.py` : pause de 4 s entre les blocs et attentes plus longues, seulement pour la dernière colonne.

Ces fichiers se chargent avec `pytest -p` (dossier dans `PYTHONPATH`) sur `tests/basicswap/test_bch_xmr.py`, avec `BITCOINCASH_BINDIR` vers les programmes de Bitcoin Cash Node. Chaque campagne a son propre réseau local et son propre `/tmp`.

## Limites

- Réseau public de test non essayé ; réorganisations BCH et XMR non essayées ; nœuds tués non essayés.
- Un seul PC. Signataire matériel non pris en charge par BasicSwap. Aucun audit indépendant.
