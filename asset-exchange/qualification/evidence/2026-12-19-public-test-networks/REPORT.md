# Échanges sur réseaux publics de test — 19 et 20 décembre 2026

BTC Signet contre BCH testnet4, pièces gratuites sans valeur, commission 0. Programme `pairs/public_swap.py`, commit `9f63b4c9`. Nœuds : Bitcoin Core 31.1.0 et Bitcoin Cash Node 29.2.0. Le moteur `swap_engine.py` est celui du laboratoire, sans changement.

| Échange | Résultat | Durée | Transactions (bloc) |
|---|---|---|---|
| Règlement | Alice reçoit les BCH, Bob reçoit les BTC | 1 h 05 | dépôts `44bbc0f3…` (335941) et `4b6947b0…` (337390) ; encaissements `bafaafd3…` (337392) et `2559b18d…` (335945) |
| Remboursement, Bob absent | Alice reprend ses BTC après le verrou (335960) | 2 h 52 au plus | dépôt `a304a391…` ; remboursement `bdb538bc…` (335961) |

Les transactions complètes, les conditions et le journal sont dans `settle.json` et `refund.json`. Les deux transactions BTC finales sont aussi confirmées par mempool.space (`*-mempool-space.json`).

Avant le départ, `pairs/rehearse_public_swap.py` a réussi 4 fois sur 4 en Regtest, dont 2 avec le programme tué en plein milieu.

Dans ces deux fichiers, le champ `secretHash` des conditions est renommé `hashlock` : le contrôle de secrets du dépôt prenait cette empreinte publique pour une clé. Sa valeur est inchangée, et elle figure dans les transactions.

## Limites

- Une seule paire et un seul sens, un échange de chaque sorte.
- Un seul nœud par chaîne, partagé par les deux parties, sur un seul PC.
- Aucune congestion réelle : les frais du premier palier ont suffi.
- La partie BCH n'est confirmée que par notre nœud.
- Remboursement du dépôt BCH non essayé sur réseau public.
- LTC, DOGE, ZEC, PRL et XMR non essayés sur réseau public.
