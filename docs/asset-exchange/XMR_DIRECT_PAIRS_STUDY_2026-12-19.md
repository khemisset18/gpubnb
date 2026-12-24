# Échange direct XMR/DOGE et ZEC/XMR : étude du 19 décembre 2026

> **Remplacée le 24 décembre 2026** par `DIRECT_PAIRS_2026-12-24.md` : ZEC/XMR est réalisée en laboratoire sans cryptographie nouvelle, et les routes par LTC sont désactivées par défaut.

**Conclusion.** XMR/DOGE reste bloqué. ZEC/XMR est possible en théorie, mais aucun logiciel libre lu ne le fait et l'écrire demanderait une cryptographie nouvelle suivie d'un audit. Les deux paires gardent la route en deux échanges par LTC (`core/src/swap-routes.mjs`).

## Ce que demande un échange avec Monero

Monero n'a ni script, ni verrou de temps. L'autre chaîne porte donc toute la sécurité :

1. un verrou 2-sur-2 ;
2. un remboursement **signé d'avance** par les deux parties, avant que le verrou soit envoyé ;
3. des signatures adaptatrices : dépenser révèle la moitié de clé Monero qui manque à l'autre.

Le point 2 impose que l'identifiant du verrou ne change plus après la signature du remboursement.

## XMR/DOGE : bloqué

- Dogecoin n'a pas SegWit. L'identifiant d'une transaction y dépend des signatures, donc il peut changer avant confirmation. Le remboursement signé d'avance pointerait alors vers une transaction inexistante.
- BasicSwap, au commit épinglé `ba9db2e55f6a409ef571fa3f7b10481e51039fd7` (le plus récent au 19 décembre), refuse la paire (`basicswap/basicswap.py`, ligne 4135). Il classe DOGE, comme XMR, dans `scriptless_coins` (`chainparams.py`, ligne 58), et il faut au moins une monnaie qui n'y soit pas.
- Le HTLC de LTC/DOGE n'a pas ce défaut : le remboursement y est signé **après** confirmation, par une seule partie.

Ce refus est une protection. Elle n'a pas été contournée.

## ZEC/XMR : possible en théorie, non implémenté

| Besoin | Zcash transparent | Constat |
|---|---|---|
| Identifiant stable | Oui en V5 (ZIP 244) | Vérifié : `legs.v5_txid` ne dépend pas des signatures et donne l'identifiant de Zebra |
| Verrou 2-sur-2 | Oui en P2SH | Déjà montré (#429) |
| Remboursement signé d'avance | Fragile | Une signature est liée à la mise à niveau réseau en cours. Essai sur Zebra 8.0.1 : un remboursement signé sous NU7 est refusé après NU8 (« incorrect consensus branch id ») |
| Accélérer un remboursement bloqué | Non | Essai sur Zebra 8.0.1 : une seconde dépense payant dix fois plus est refusée. Le montant des frais est figé à la signature |
| Verrou de temps relatif | **Non** | BasicSwap s'appuie dessus (`OP_CHECKSEQUENCEVERIFY`, `interface/btc/btc.py`). Essai sur Zebra 8.0.1 : une sortie verrouillée 100 blocs de cette façon est dépensée au bloc suivant (`node_policies.py`). Il faudrait tout réécrire avec des verrous absolus |
| Logiciel existant | Non | Aucune interface Zcash dans BasicSwap |

La mise à niveau réseau est le point le plus grave. Dans un HTLC, la partie remboursée signe seule et peut signer à nouveau : c'est ce que fait `swap_engine.py`, et le scénario `upgrade` le prouve. Dans un 2-sur-2, il faut l'accord de l'autre partie, qui peut refuser. Il faudrait donc signer d'avance pour la version en cours **et** la suivante, et refuser tout échange qui traverse une mise à niveau inconnue.

## Contrôles de la route en deux échanges

| Contrôle | Où |
|---|---|
| Chaque étape doit être testée en laboratoire au minimum | `planRoute`, `minStatus` |
| La route est annoncée non atomique de bout en bout | `atomicEndToEnd: false` |
| Le risque est décrit : l'utilisateur détient des LTC entre les deux échanges, dans son propre portefeuille | `userExposure` |
| Aucune route inventée si une étape manque | `kind: "NONE"` |

Chaque étape finit par un règlement ou un remboursement. Si la seconde ne trouve pas de contrepartie, l'utilisateur garde ses LTC.

## Pour aller plus loin

Décision du propriétaire, avec un coût : financer une conception ZEC/XMR et son audit. Sans audit, il ne faut pas écrire cette cryptographie.
