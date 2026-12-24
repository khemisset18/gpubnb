# Échange direct PRL ↔ XMR en laboratoire — 24 décembre 2026

pearld 1.6.3 (Simnet, deux nœuds) et Monero 0.18.5.5 (Regtest), réseau privé isolé, pièces sans valeur. Aucune monnaie intermédiaire. BasicSwap ne connaît pas Pearl : le côté PRL est du code nouveau (`pairs/schnorr_adaptor.py`, `pairs/prl_xmr_lab.py`). La preuve qui relie les deux courbes (DLEAG) vient de la bibliothèque de BasicSwap.

| Scénario | Résultat (2 passages, réseau neuf à chaque fois) |
|---|---|
| Échange complet : Bob reçoit les PRL, Alice reçoit les XMR | réussi 2/2 |
| Alice s'arrête après le dépôt de Bob : chacun récupère ses pièces | réussi 2/2 |
| Bob ne dépose jamais : Alice récupère ses PRL sans lui | réussi 2/2 |
| Alice disparaît : Bob prend les PRL, seulement après le second délai | réussi 2/2 |
| Délais relatifs, au bloc près | réussi 2/2 |
| Tentatives de triche (8 cas) | toutes refusées 2/2 |

Un seul protocole sert aux deux sens : le détenteur de PRL dépose toujours en premier, car Monero n'a ni script ni verrou de temps. Qui a publié l'offre ne change rien au déroulement ; seul ce déroulement a été exécuté.

## Pourquoi PRL convient, et pas Zcash tel quel

- L'identifiant du dépôt ne dépend pas des signatures (Taproot) : le remboursement signé d'avance reste valable.
- Le verrou de temps relatif est appliqué **par le consensus**, pas seulement par le relais. Un bloc proposé au nœud avec un remboursement trop tôt est refusé (`bad-txns-unfinalizedtx`), et avec un délai raccourci aussi (`bad-script-validate`). Le même bloc, au bon moment, est accepté : c'est le contrôle.

## Risques et limites

- **Alice doit être en ligne avant le second délai.** Sinon elle perd ses PRL, et les XMR de Bob restent bloqués.
- **Cryptographie nouvelle, non auditée, pas à temps constant.** Clés de laboratoire seulement.
- Un seul programme joue les deux parties. Il n'y a ni journal, ni reprise après coupure, ni messages réseau : ce n'est pas encore un moteur d'échange.
- Les frais du remboursement sont figés à la signature ; un réseau encombré n'a pas été essayé.
- Délais de 20 blocs, choisis pour le laboratoire. Ceux du réseau principal restent à définir.
- Réorganisations, nœuds tués, réseaux publics de test et signataire matériel non essayés.

## Refaire l'essai

Dans un espace réseau privé, avec `PYTHONPATH` vers BasicSwap `ba9db2e5…` : `prl_xmr_lab.py <pearld> <dossier monero> <preuves.jsonl>`. Tests de la signature : `python3 -m unittest test_schnorr_adaptor` (6 tests). Les empreintes des programmes sont dans `run1.jsonl` et `run2.jsonl`.
