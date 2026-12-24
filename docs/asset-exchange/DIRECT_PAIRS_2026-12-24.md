# Échanges directs entre 7 monnaies : état du 24 décembre 2026

**19 paires directes sur 21 fonctionnent en laboratoire.** DOGE/XMR est bloquée. BCH/XMR a fonctionné, mais elle est suspendue parce qu'une perte a été observée. Aucune paire n'est prête pour de l'argent réel : la décision commerciale reste **NO-GO**.

Aucune monnaie intermédiaire, aucun dépositaire, commission GPUbnb de 0 %. Réseaux de test et privés uniquement.

## Les 21 paires

| Paire | Échange direct disponible | Protocole | Implémentation | Tests | Réussi dans les deux sens | Remboursement vérifié | Récupération après panne | Réseau public de test | Licences des nœuds | Preuves | Blocages restants | Statut |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| LTC/BTC | oui | HTLC | oui, `swap_engine.py` | 44/44 le 19/12, 6/6 le 24/12 | oui | oui, 2 sens | oui, 22 coupures | 1 sens (BTC → LTC) | LTC MIT, BTC MIT | [19/12](../../asset-exchange/qualification/evidence/2026-12-19/REPORT.md), [24/12](../../asset-exchange/qualification/evidence/2026-12-24-direct-xmr-engine/REPORT.md), [public](../../asset-exchange/qualification/evidence/2026-12-20-public-ltc-btc/REPORT.md) | audit, frais réels, signataire matériel | TESTÉE EN LABORATOIRE |
| LTC/DOGE | oui | HTLC | oui, `swap_engine.py` | 44/44 le 19/12, 6/6 le 24/12 | oui | oui, 2 sens | oui, 22 coupures | non essayé | LTC MIT, DOGE MIT | [19/12](../../asset-exchange/qualification/evidence/2026-12-19/REPORT.md), [24/12](../../asset-exchange/qualification/evidence/2026-12-24-direct-xmr-engine/REPORT.md) | audit, frais réels, signataire matériel | TESTÉE EN LABORATOIRE |
| LTC/ZEC | oui | HTLC | oui, `swap_engine.py` | 44/44 le 19/12, 6/6 le 24/12 | oui | oui, 2 sens | oui, 22 coupures | non essayé | LTC MIT, ZEC MIT/Apache | [19/12](../../asset-exchange/qualification/evidence/2026-12-19/REPORT.md), [24/12](../../asset-exchange/qualification/evidence/2026-12-24-direct-xmr-engine/REPORT.md) | audit, frais réels, signataire matériel | TESTÉE EN LABORATOIRE |
| LTC/BCH | oui | HTLC | oui, `swap_engine.py` | 44/44 le 19/12, 6/6 le 24/12 | oui | oui, 2 sens | oui, 22 coupures | non essayé | LTC MIT, BCH MIT | [19/12](../../asset-exchange/qualification/evidence/2026-12-19/REPORT.md), [24/12](../../asset-exchange/qualification/evidence/2026-12-24-direct-xmr-engine/REPORT.md) | audit, frais réels, signataire matériel | TESTÉE EN LABORATOIRE |
| LTC/PRL | oui | HTLC | oui, `swap_engine.py` | 44/44 le 19/12, 6/6 le 24/12 | oui | oui, 2 sens | oui, 22 coupures | non essayé | LTC MIT, PRL ISC | [19/12](../../asset-exchange/qualification/evidence/2026-12-19/REPORT.md), [24/12](../../asset-exchange/qualification/evidence/2026-12-24-direct-xmr-engine/REPORT.md) | audit, frais réels, signataire matériel, identité PRL à confirmer | TESTÉE EN LABORATOIRE |
| BTC/DOGE | oui | HTLC | oui, `swap_engine.py` | 44/44 le 19/12, 6/6 le 24/12 | oui | oui, 2 sens | oui, 22 coupures | non essayé | BTC MIT, DOGE MIT | [19/12](../../asset-exchange/qualification/evidence/2026-12-19/REPORT.md), [24/12](../../asset-exchange/qualification/evidence/2026-12-24-direct-xmr-engine/REPORT.md) | audit, frais réels, signataire matériel | TESTÉE EN LABORATOIRE |
| BTC/ZEC | oui | HTLC | oui, `swap_engine.py` | 44/44 le 19/12, 6/6 le 24/12 | oui | oui, 2 sens | oui, 22 coupures | 1 sens (BTC → ZEC) | BTC MIT, ZEC MIT/Apache | [19/12](../../asset-exchange/qualification/evidence/2026-12-19/REPORT.md), [24/12](../../asset-exchange/qualification/evidence/2026-12-24-direct-xmr-engine/REPORT.md), [public](../../asset-exchange/qualification/evidence/2026-12-20-public-zec-btc/REPORT.md) | audit, frais réels, signataire matériel | TESTÉE EN LABORATOIRE |
| BTC/BCH | oui | HTLC | oui, `swap_engine.py` | 44/44 le 19/12, 6/6 le 24/12 | oui | oui, 2 sens | oui, 22 coupures | 1 sens (BTC → BCH) | BTC MIT, BCH MIT | [19/12](../../asset-exchange/qualification/evidence/2026-12-19/REPORT.md), [24/12](../../asset-exchange/qualification/evidence/2026-12-24-direct-xmr-engine/REPORT.md), [public](../../asset-exchange/qualification/evidence/2026-12-19-public-test-networks/REPORT.md) | audit, frais réels, signataire matériel | TESTÉE EN LABORATOIRE |
| BTC/PRL | oui | HTLC | oui, `swap_engine.py` | 44/44 le 19/12, 6/6 le 24/12 | oui | oui, 2 sens | oui, 22 coupures | 2 sens | BTC MIT, PRL ISC | [19/12](../../asset-exchange/qualification/evidence/2026-12-19/REPORT.md), [24/12](../../asset-exchange/qualification/evidence/2026-12-24-direct-xmr-engine/REPORT.md), [public](../../asset-exchange/qualification/evidence/2026-12-22-public-prl-routes/REPORT.md) | audit, frais réels, signataire matériel, identité PRL à confirmer | TESTÉE EN LABORATOIRE |
| DOGE/ZEC | oui | HTLC | oui, `swap_engine.py` | 44/44 le 19/12, 6/6 le 24/12 | oui | oui, 2 sens | oui, 22 coupures | non essayé | DOGE MIT, ZEC MIT/Apache | [19/12](../../asset-exchange/qualification/evidence/2026-12-19/REPORT.md), [24/12](../../asset-exchange/qualification/evidence/2026-12-24-direct-xmr-engine/REPORT.md) | audit, frais réels, signataire matériel | TESTÉE EN LABORATOIRE |
| DOGE/BCH | oui | HTLC | oui, `swap_engine.py` | 44/44 le 19/12, 6/6 le 24/12 | oui | oui, 2 sens | oui, 22 coupures | non essayé | DOGE MIT, BCH MIT | [19/12](../../asset-exchange/qualification/evidence/2026-12-19/REPORT.md), [24/12](../../asset-exchange/qualification/evidence/2026-12-24-direct-xmr-engine/REPORT.md) | audit, frais réels, signataire matériel | TESTÉE EN LABORATOIRE |
| DOGE/PRL | oui | HTLC | oui, `swap_engine.py` | 44/44 le 19/12, 6/6 le 24/12 | oui | oui, 2 sens | oui, 22 coupures | non essayé | DOGE MIT, PRL ISC | [19/12](../../asset-exchange/qualification/evidence/2026-12-19/REPORT.md), [24/12](../../asset-exchange/qualification/evidence/2026-12-24-direct-xmr-engine/REPORT.md) | audit, frais réels, signataire matériel, identité PRL à confirmer | TESTÉE EN LABORATOIRE |
| ZEC/BCH | oui | HTLC | oui, `swap_engine.py` | 44/44 le 19/12, 6/6 le 24/12 | oui | oui, 2 sens | oui, 22 coupures | non essayé | ZEC MIT/Apache, BCH MIT | [19/12](../../asset-exchange/qualification/evidence/2026-12-19/REPORT.md), [24/12](../../asset-exchange/qualification/evidence/2026-12-24-direct-xmr-engine/REPORT.md) | audit, frais réels, signataire matériel | TESTÉE EN LABORATOIRE |
| ZEC/PRL | oui | HTLC | oui, `swap_engine.py` | 44/44 le 19/12, 6/6 le 24/12 | oui | oui, 2 sens | oui, 22 coupures | 2 sens | ZEC MIT/Apache, PRL ISC | [19/12](../../asset-exchange/qualification/evidence/2026-12-19/REPORT.md), [24/12](../../asset-exchange/qualification/evidence/2026-12-24-direct-xmr-engine/REPORT.md), [public](../../asset-exchange/qualification/evidence/2026-12-22-public-prl-routes/REPORT.md) | audit, frais réels, signataire matériel, identité PRL à confirmer | TESTÉE EN LABORATOIRE |
| BCH/PRL | oui | HTLC | oui, `swap_engine.py` | 44/44 le 19/12, 6/6 le 24/12 | oui | oui, 2 sens | oui, 22 coupures | non essayé | BCH MIT, PRL ISC | [19/12](../../asset-exchange/qualification/evidence/2026-12-19/REPORT.md), [24/12](../../asset-exchange/qualification/evidence/2026-12-24-direct-xmr-engine/REPORT.md) | audit, frais réels, signataire matériel, identité PRL à confirmer | TESTÉE EN LABORATOIRE |
| BTC/XMR | oui | signatures adaptatrices | oui, BasicSwap | 19/19 le 19/12 | oui | oui | oui, 4 nœuds tués | 1 règlement, 1 remboursement | BTC MIT, XMR BSD-3 | [19/12](../../asset-exchange/qualification/evidence/2026-12-19/REPORT.md), [public](../../asset-exchange/qualification/evidence/2026-12-21-public-xmr-btc/REPORT.md) | audit, signataire matériel, délais réels | TESTÉE EN LABORATOIRE |
| LTC/XMR | oui | signatures adaptatrices | oui, BasicSwap | 11/11 le 19/12 | oui | oui | oui, 4 nœuds tués | non essayé | LTC MIT, XMR BSD-3 | [19/12](../../asset-exchange/qualification/evidence/2026-12-19/REPORT.md) | audit, réseau public, signataire matériel | TESTÉE EN LABORATOIRE |
| PRL/XMR | oui, laboratoire seulement | signatures adaptatrices Taproot | oui, `xmr_direct_engine.py` | 21/21 le 24/12 | oui (déroulement unique) | oui | oui, coupure à chaque étape | non essayé | PRL ISC, XMR BSD-3 | [24/12](../../asset-exchange/qualification/evidence/2026-12-24-direct-xmr-engine/REPORT.md) | signature écrite par nous, non auditée ; réseau public ; congestion ; frais figés | TESTÉE EN LABORATOIRE |
| ZEC/XMR | oui, laboratoire seulement | signatures adaptatrices ECDSA | oui, `xmr_direct_engine.py` | 22/22 le 24/12 | oui (déroulement unique) | oui | oui, coupure à chaque étape | non essayé | ZEC MIT/Apache, XMR BSD-3 | [24/12](../../asset-exchange/qualification/evidence/2026-12-24-direct-xmr-engine/REPORT.md) | moteur non audité ; réseau public ; congestion ; frais figés ; mise à niveau réseau | TESTÉE EN LABORATOIRE |
| BCH/XMR | **non, suspendue** | signatures adaptatrices | oui, BasicSwap | tous réussis, après 3 échecs le 22/12 | oui | oui, mais une perte observée | oui, redémarrage seulement | non essayé | BCH MIT, XMR BSD-3 | [22/12](../../asset-exchange/qualification/evidence/2026-12-22-direct-bch-xmr/REPORT.md) | **un remboursement tardif a fait perdre les BCH** ; audit | SUSPENDUE |
| DOGE/XMR | **non** | aucun protocole fiable trouvé | non | refus vérifié dans BasicSwap | non | non | non | non essayé | DOGE MIT, XMR BSD-3 | [ci-dessous](#dogexmr--bloquée) | identifiant de transaction modifiable | BLOQUÉE |

- « Déroulement unique » : Monero n'a ni script ni verrou de temps, donc le détenteur de l'autre monnaie dépose toujours en premier. Vendre ou acheter des XMR suit les mêmes étapes ; seul l'auteur de l'offre change, et le moteur ne s'en sert pas.
- BasicSwap est sous licence MIT ; la bibliothèque de signatures `coincurve` (version BasicSwap 0.6) est sous MIT ou Apache-2.0.
- Avis juridique MiCA/AMLR non rendu pour toutes les paires ; l'article 79 de l'AMLR vise ZEC et XMR.

## Le risque commun aux paires avec XMR

Le détenteur de l'autre monnaie (Alice) doit revenir en ligne avant la fin du second délai. S'il reste absent plus longtemps, il perd ses pièces et les XMR restent bloqués. Le protocole est fait ainsi : sans cette règle, Bob pourrait perdre ses XMR. L'interface devra le dire avant tout engagement.

## ZEC/XMR : faisable, réalisé en laboratoire

L'étude du 19 décembre concluait que cette paire demanderait une cryptographie nouvelle. C'était inexact : les signatures nécessaires existent déjà dans la bibliothèque utilisée par BasicSwap. Seuls les contrats et le moteur sont de nous.

| Difficulté | Réponse |
|---|---|
| Zcash n'applique pas les délais relatifs | Délais en hauteur de bloc absolue |
| Une signature ne vaut que pour une version du réseau | Le moteur refuse de commencer si une mise à niveau est prévue avant la fin de l'échange |
| Remboursement signé d'avance | L'identifiant d'une transaction V5 ne dépend pas des signatures (ZIP 244) |

Risque restant : une mise à niveau que le nœud n'annonce pas rendrait le remboursement signé d'avance inutilisable.

## PRL/XMR : réalisée, avec une signature non auditée

Aucune bibliothèque reconnue trouvée n'offre cette signature adaptatrice pour Taproot. `schnorr_adaptor.py` est donc notre propre code. **C'est contraire à la règle « pas de cryptographie expérimentale » pour tout usage hors laboratoire** : la paire y reste limitée jusqu'à un audit.

## DOGE/XMR : bloquée

- Dogecoin n'a pas SegWit : l'identifiant d'une transaction peut changer avant sa confirmation. Le remboursement signé d'avance pointerait alors vers une transaction qui n'existe pas, et l'argent pourrait rester bloqué.
- Cela touche deux transactions, le dépôt puis le remboursement. Chaque partie peut provoquer le changement en signant à nouveau.
- BasicSwap refuse la paire, y compris dans la version 0.19.7. `gateway-fm/lez-atomic-swaps` ne la propose pas.
- L'article « Atomic Swaps with Relaxed Assumptions » (eprint 2026/746) n'a pas pu être lu (accès refusé). D'après son résumé, il s'appuie aussi sur des remboursements signés d'avance.

Ce qui la débloquerait : une évolution de Dogecoin qui stabilise les identifiants, ou un protocole publié et audité qui se passe de remboursement signé d'avance. Ce n'est pas la preuve qu'elle est impossible.

## Politique « direct uniquement »

`core/src/exchange-policy.mjs` impose `DIRECT_ONLY` par défaut dans le moteur, l'API et la page d'aperçu. Une paire indisponible est refusée avec sa raison et n'est jamais remplacée. L'ancien code de routes par une autre monnaie est conservé et ne marche que sur demande explicite (`INDIRECT_HISTORICAL`).

En mode « réseau public de test », seules les 6 paires déjà réglées sur ces réseaux sont proposées.
