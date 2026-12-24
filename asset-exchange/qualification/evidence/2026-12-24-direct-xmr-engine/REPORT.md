# Moteur d'échange direct ZEC ↔ XMR et PRL ↔ XMR — 24 décembre 2026

**ZEC/XMR : 22 cas réussis sur 22. PRL/XMR : 21 sur 21.** Réseaux privés isolés, pièces sans valeur, aucune monnaie intermédiaire, commission 0. Moteur du commit `5e5e36cb`, identique pour les deux paires.

Zebra 8.0.1 (Regtest) ou pearld 1.6.3 (Simnet), deux nœuds à chaque fois, et un nœud Monero 0.18.5.5 (Regtest). Chaque partie a son propre programme, ses secrets, son journal et son portefeuille Monero. Le résultat est lu sur les chaînes : qui détient quoi, et Bob n'a payé qu'une fois.

| Cas | Fin attendue et obtenue | ZEC/XMR | PRL/XMR |
|---|---|---|---|
| Échange complet | échange terminé | réussi | réussi |
| Programme d'Alice tué à chaque étape | échange terminé | réussi, 33 coupures | réussi, 33 coupures |
| Programme de Bob tué à chaque étape | échange terminé | réussi, 27 coupures | réussi, 27 coupures |
| Remboursement, les deux tués à chaque étape | les deux remboursés | réussi, 9 coupures | réussi, 9 coupures |
| Bob disparaît avant de payer | Alice remboursée, Bob n'a rien payé | réussi, 2 coupures | réussi, 2 coupures |
| Alice disparaît pour toujours | Bob prend les pièces d'Alice | réussi, 2 coupures | réussi, 2 coupures |
| Bob s'absente après avoir payé | les deux remboursés | réussi | réussi |
| Alice revient trop tard pour conclure | les deux remboursés | réussi | réussi |
| Bob revient trop tard pour encaisser | les deux remboursés | réussi | réussi |
| Dépôt d'Alice effacé par une réorganisation | échange terminé | réussi | réussi |
| Encaissement effacé par une réorganisation | échange terminé | réussi | réussi |
| Réorganisation de Monero | échange terminé | réussi | réussi |
| Monero en panne jusqu'au remboursement | les deux remboursés | réussi | réussi |
| Monero oublie le paiement de Bob | les deux remboursés | réussi | réussi |
| Un des deux nœuds en panne | échange terminé | réussi | réussi |
| Messages perdus | échange terminé | réussi | réussi |
| Messages modifiés | échange terminé | réussi | réussi |
| Adresse de Bob remplacée en route | aucune pièce ne bouge | réussi | réussi |
| Adresse d'Alice remplacée en route | aucune pièce ne bouge | réussi | réussi |
| Journal perdu | échange terminé | réussi | réussi |
| Délais imposés par les nœuds | les deux remboursés | réussi | réussi |
| Mise à niveau du réseau prévue | aucune pièce ne bouge | réussi | sans objet |

Zcash a été testé en deux passages (8 cas, puis 14) avec le même code : le PC manquait de mémoire et le premier s'est arrêté.

## Défauts trouvés puis corrigés

| Passage | Cas en échec | Cause | Correction |
|---|---|---|---|
| 1, ZEC 18/20 | Adresse de paiement remplacée | **Moteur.** L'encaissement est signé en dernier : le changement n'était vu qu'après les deux paiements | Les deux parties signent toutes les transactions, adresses comprises, avant tout dépôt |
| 1, ZEC 18/20 | Bob revient trop tard | Test : Bob avait déjà encaissé avant d'être mis hors ligne | Bob est arrêté dès son paiement |
| 2, ZEC 20/21 | Monero en panne jusqu'au remboursement | **Moteur.** Monero tué avant d'avoir miné le paiement : Bob attendait sans fin, ses XMR restés dans son portefeuille | Le même paiement est renvoyé, puis récupéré |

Les passages 1 et 2 sont conservés (`first-run-*`, `second-run-*`), échecs compris. Au passage 2, PRL avait réussi 20 cas sur 20. Le cas « Monero oublie le paiement » a été ajouté ensuite pour reproduire ce défaut à coup sûr. Plus tôt dans la journée, l'écran bleu du PC et des arrêts à la main ont interrompu d'autres essais ; ils ne comptent pas comme résultats et ne sont pas dans ce dossier.

## Les 15 paires sans XMR

Règlement et remboursements rejoués le même jour dans les deux sens, sur le même commit : **90 essais réussis sur 90** (`regression/`). Les coupures et pannes de ces paires datent du 19 décembre et n'ont pas été rejouées ; leur moteur n'a pas changé depuis le 20 décembre.

## Limites

- **Alice perd ses pièces si elle reste absente au-delà des deux délais.** C'est une règle du protocole.
- PRL : signature adaptatrice écrite par nous, non auditée, pas à temps constant. ZEC : signatures de la bibliothèque de BasicSwap, mais contrats et moteur non audités.
- Frais du remboursement figés à la signature. Congestion et variation des frais non essayées.
- Perte du carnet d'ordres non essayée à part : une fois les conditions fixées, le moteur ne le lit plus.
- Réseaux publics de test, signataire matériel et vrais échanges entre deux ordinateurs non essayés.
- Une mise à niveau de Zcash que le nœud n'annonce pas annulerait le remboursement signé d'avance.

## Refaire l'essai

`qualify_xmr_direct.py <PRL/XMR ou ZEC/XMR> <pearld ou zebrad> <dossier monero> <preuves.jsonl> [cas…]`, dans un espace réseau privé, avec `PYTHONPATH` vers BasicSwap `ba9db2e5…`.
