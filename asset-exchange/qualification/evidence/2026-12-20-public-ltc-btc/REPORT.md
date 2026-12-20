# LTC/BTC sur réseaux publics de test — 20 décembre 2026

BTC Signet contre Litecoin testnet, pièces gratuites sans valeur, commission 0. Programme `pairs/public_swap.py`, commit `8f91bf45`. Nœuds : Bitcoin Core 31.1.0 et Litecoin Core 0.21.5.8. Moteur `swap_engine.py` inchangé.

| Échange | Résultat | Transactions (bloc) |
|---|---|---|
| Règlement | Alice reçoit les LTC, Bob reçoit les BTC | dépôts `ba73bb87…` (335982) et `8a783b11…` (5158709) ; encaissements `0d21f406…` (5158711) et `77a48673…` (335986) |
| Remboursement, Bob absent | Alice reprend ses BTC après le verrou (335985) | dépôt `e532c923…` (335982) ; remboursement `19d0a423…` (335986) |

Les deux transactions BTC finales sont confirmées par mempool.space (`btc-*-mempool-space.json`). La partie LTC n'est confirmée que par notre nœud. Dans les fichiers JSON, `secretHash` est renommé `hashlock` (empreinte publique, fausse alerte du contrôle de secrets).

## Défaut trouvé : délai trop court

Le remboursement était prévu 20 blocs après le départ. Il s'est ouvert 4 blocs après la hauteur réelle.

- **Cause** : le nœud Signet venait de redémarrer. Les conditions ont été signées sur son ancienne hauteur (335965), 8 secondes avant qu'il rattrape 16 blocs (335981).
- **Effet** : le contrat a respecté sa date, aucun fonds perdu. Mais le délai de sécurité entre les deux remboursements n'était plus garanti.
- **Portée** : avec un seul nœud, le moteur ne peut pas voir ce retard. Avec plusieurs nœuds, il refuse s'ils sont en désaccord, mais pas s'ils ont tous le même retard.
- **Correction** : `public_swap.py` refuse de signer des conditions ou de déposer sans bloc récent. Testé dans `test_public_swap.py`, répétitions LTC et ZEC 8 sur 8. Cet échange public n'a pas été refait.
- **Reste à faire** : le même contrôle dans le moteur avant tout usage réel.

## Limites

- Un échange de chaque sorte, un seul sens, un seul nœud par chaîne, un seul PC, aucune congestion réelle.
- Remboursement du dépôt LTC et hausse de frais non essayés sur réseau public.

## DOGE

Non essayé : son réseau de test compte plus de 68 millions de blocs. Le nœud occupait 3 Go de mémoire pour 7 millions d'en-têtes, trop pour ce PC.
