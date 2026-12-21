# PRL/BTC sur réseaux publics de test — 21 décembre 2026

BTC Signet contre Pearl testnet2, pièces gratuites sans valeur, commission 0. Programme `pairs/public_swap.py` (Pearl ajouté dans ce commit), moteur `swap_engine.py` inchangé depuis `98382bc7`. Nœuds : Bitcoin Core 31.1.0 et pearld 1.6.3. Alice apporte 0,001 BTC, Bob 0,5 PRL pris sur une clé de test, comme pour Zcash : pearld n'a pas de portefeuille. Verrou PRL : chemin de script Taproot, comme en laboratoire. Le programme refuse tout nœud Pearl qui n'annonce pas `testnet2`.

| Échange | Résultat | Transactions (bloc) |
|---|---|---|
| Règlement | Alice reçoit les PRL, Bob reçoit les BTC | dépôts `8aa5664b…` (336129) et `a266f3a3…` (174141) ; encaissements `38d840e3…` (174144) et `7811f460…` (336131) |
| Remboursement, Bob absent | Alice reprend ses BTC après le verrou (336148), frais relevés une fois | dépôt `0093bdd8…` (336129) ; remboursement `3f74f027…` (336157) |

Les deux transactions BTC finales sont confirmées par mempool.space (`*-btc-mempool-space.json`) ; les transactions BTC des fichiers JSON viennent aussi de mempool.space, le nœud Signet n'ayant pas d'index complet. La partie PRL n'est confirmée que par notre nœud. Dans les fichiers JSON, `secretHash` est renommé `hashlock` (empreinte publique, fausse alerte du contrôle de secrets).

Délais : 40 blocs PRL pour le règlement, 20 pour le remboursement, contre 34 et 20 blocs BTC. Les deux respectent la règle du moteur (le remboursement de Bob s'ouvre au moins 30 minutes avant celui d'Alice, avec des blocs irréguliers).

## Incidents

- **Nœuds figés environ 2 heures** (vers 9 h 22 – 11 h 33, heure de Paris), sans doute PC en veille. Au réveil, le nœud Signet a rattrapé 11 blocs en 2 secondes ; Alice a envoyé son remboursement une seconde après le dernier, puis l'a renvoyé avec des frais plus hauts 46 secondes après (remplacement par les frais). C'est la version aux frais relevés qui est confirmée. Aucune perte : le délai d'Alice est le plus long.
- **Transaction minée encore en attente dans pearld** : l'encaissement PRL d'Alice est dans le bloc 174144, mais pearld la garde dans sa file d'attente et `getrawtransaction` la rend sans bloc. Le moteur, qui lit les blocs, l'a bien vue confirmée ; un outil qui se fierait à `getrawtransaction` la croirait en attente. Le bloc est noté dans `settle.json` (`note`).
- Le PC a manqué de mémoire à plusieurs reprises ; seuls les outils de surveillance ont été arrêtés.

## Limites

- Un échange de chaque sorte, un seul sens, un seul nœud par chaîne, un seul PC, aucune congestion réelle.
- Remboursement du dépôt PRL non essayé sur réseau public.
- La clé Pearl est utilisée sans ajustement Taproot (« tweak »), comme en laboratoire : à revoir avant tout usage réel.
- Ni le sigle PRL ni l'adresse ne prouvent le réseau Pearl : seul le nom de réseau annoncé par le nœud est vérifié.
