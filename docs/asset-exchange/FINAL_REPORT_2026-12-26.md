# Exchange : rapport final de la mission du 26 décembre 2026

> **Brouillon.** Les cases « en cours » ne comptent pas comme réussies.

**Fonds réels : NO-GO.** Commission GPUbnb 0 %. Aucun fonds réel, aucun Mainnet, aucun déploiement, aucune fusion. Travail et essais faits par l'auteur du code (une IA, Claude) : ce n'est pas un audit indépendant.

## Quatre verdicts

| Question | Verdict | Pourquoi |
|---|---|---|
| 1. Prêt pour des tests privés | en cours | |
| 2. Prêt pour des tests entre deux PC | en cours | l'essai lui-même n'a pas été fait ; il demande vos deux ordinateurs |
| 3. Prêt pour un audit professionnel | **OUI** | dossier `AUDIT_PACKAGE_2026-12-26.md` ; aucun audit n'a eu lieu |
| 4. Prêt pour des fonds réels | **NO-GO** | ni audit, ni portefeuille matériel, ni validation juridique vue, et le programme refuse les vrais réseaux |

Rien ne s'active tout seul, même si tous les essais réussissent.

## 1. Les 36 paires

**28 ouvertes sur les réseaux de test**, dans les deux sens : toutes les paires entre BTC, LTC, DOGE, ZEC, BCH, PRL, ETH et SOL.

**8 suspendues**, toutes avec Monero : BTC/XMR, LTC/XMR, BCH/XMR, PRL/XMR, DOGE/XMR, ZEC/XMR, ETH/XMR, SOL/XMR. Une personne absente trop longtemps peut perdre ses pièces, ou aucun échange direct assez sûr n'existe. Décision du propriétaire : elles restent bloquées. Le moteur, le carnet, l'API et la page les refusent.

Détail paire par paire : `DIRECT_PAIRS_MATRIX.md`.

## 2. Protections en place

- **Arrêt automatique** des nouveaux échanges : gardien absent, sources en désaccord ou en retard, frais trop hauts, réorganisation profonde, fichier abîmé, contrat inconnu. Par monnaie, par paire ou pour tout. Il ne bloque jamais un encaissement ni un remboursement.
- **Gardiens** : deux dans l'essai à deux PC, un par ordinateur. Ils gardent des transactions déjà signées, sans aucune clé, et ne peuvent pas changer le bénéficiaire.
- **Deux ordinateurs** : liaison chiffrée TLS 1.3 ; le certificat est fixé par le code de liaison ; accès révocable.
- **Fichiers abîmés** : mis de côté. L'échange continue en récupération, sans nouveau dépôt.
- **Sauvegarde** : code sur papier, plus un fichier chiffré refait à chaque échange.
- **Coffre** : clés en mémoire seulement, verrouillage après 15 minutes, essais de mot de passe ralentis.
- **Confirmations** propres à chaque monnaie, au lieu de 2 et 3 blocs partout.
- **Double paiement** : un ordre confirmé donne toujours la même transaction.

Panne par panne, avec les limites : `RECOVERY_GUARANTEES_2026-12-26.md`.

## 3. Essais et preuves

Preuves : `asset-exchange/qualification/evidence/2026-12-26-final/`.

| Essai | Version | Résultat |
|---|---|---|
| Moteur : échanges, remboursements, coupures, pannes, arrêts prolongés, congestion, contrats, mise à jour de Zcash, gardiens dans les 56 sens | `7dff8651` | 224 blocs sur 225 ; 1567 scénarios réussis, 1 échec, 11 sans objet |
| Les 7 suites Ethereum, après correction de l'essai en échec | `a88a634f` | 7 sur 7 |
| Défauts mis exprès dans le moteur | `7dff8651` | 16 sur 16 détectés |
| Protections de l'application cassées exprès | `9e15ada0` | 43 sur 43 détectées |
| `npm test` ; coffre, portefeuille, arrêt automatique, réseaux publics | `008ad4cc` | 384 sur 384 ; 26, 26, 20 et 12, sans échec |
| Application : 56 sens, deux personnes, deux gardiens, soldes contrôlés | `6ed196c9` | 56 sens réglés sur 56 ; soldes finaux contrôlés pour 54 (DOGE/BCH : lot coupé avant le contrôle). À refaire sur la version finale |
| Pannes dans l'application | | en cours |
| Endurance de 30 minutes (2 h à l'origine, réduite à la demande du propriétaire) | | en cours |
| Secrets (gitleaks), Zero Royalty et licences | | aucun secret ; 52 sur 52 |
| Vulnérabilités (trivy) | | aucune HIGH ou CRITICAL connue ; 5 Dockerfiles hors exchange sans utilisateur dédié, non modifiés |
| Contrôles GitHub (CI, application, licences) | | en cours |

Entre `7dff8651` et la version finale, le moteur n'a pas changé. Ont changé : la lecture du gardien de l'application (une seule boucle), deux fichiers d'essai et la documentation.

L'essai de la page dans Chrome et la simulation de deux ordinateurs sur un seul PC datent de versions voisines, plus tôt le même jour.

## 4. Échecs et corrections

| Problème | Effet | Correction |
|---|---|---|
| Une partie de la réserve de frais Ethereum restait sur l'adresse de l'échange | jusqu'à 0,0063 ETH non rendu à chaque échange | tout revient ; soldes exacts |
| Le moteur gardait son verrou après un journal abîmé | reprise impossible sans redémarrer | verrou rendu |
| 2 et 3 confirmations sur toutes les monnaies | 75 secondes de marge sur Zcash | valeurs par monnaie |
| Un échange annulé et récupéré n'était couvert par aucun essai | défaut possible sans alerte | essai ajouté |
| LTC/ETH, « frais Ethereum au-dessus du premier prix » : échec | voir ci-dessous | essai corrigé |
| Lot 4 de l'application (DOGE et ZEC avec ETH et SOL) : échec | ETH → DOGE et SOL → DOGE non réglés, remboursés des deux côtés | en cours |

**LTC/ETH.** Sur un ordinateur surchargé, le nœud de test rendait des blocs vides et les frais baissaient au lieu de monter. Observé sur quatre paires. L'état final du premier échec n'avait pas été enregistré : le lien avec cette cause est une déduction.

**Lot 4.** Le processeur est tombé à 800 MHz sur 2500 vers 22 h 54. Le laboratoire accélère les blocs 20 fois et ne suivait plus.

## 5. Risques qui restent

- **Tous les gardiens et B absents** jusqu'à la date de A, après que A a encaissé : B peut perdre son dépôt. Limite du protocole.
- **PC perdu sans le code de sauvegarde** : tout est perdu.
- **Programme malveillant** sur l'ordinateur : il peut guetter le mot de passe ou remplacer les programmes. La page n'est pas un écran indépendant.
- **Frais au-delà du dernier palier** : la transaction attend, alors que les délais continuent.
- **Ordinateur trop lent** : les échanges peuvent se terminer par un remboursement au lieu d'un règlement.
- **Confirmations fixes** : elles ne dépendent pas du montant.
- **Vie privée** : les serveurs publics voient les adresses consultées. Le fichier public du programme Solana contient un chemin de compilation avec le prénom utilisé comme nom de compte Linux ; à recompiler sans ce chemin avant tout usage réel.

## 6. Composants non audités

Aucun composant n'a été audité par une personne indépendante. Les plus sensibles : programme Solana (code maison), signature Schnorr de Pearl en Python, moteur, coffre et sauvegarde, gardiens, liaison entre ordinateurs. Le contrat Ethereum est celui de Boltz, non modifié ; notre façon de l'appeler reste à relire. Liste complète : `AUDIT_PACKAGE_2026-12-26.md`.

## 7. Limites techniques

- Tous les échanges de cette mission ont eu lieu sur des réseaux privés. Les échanges publics (Signet, Sepolia, Devnet) datent d'avant ces changements.
- Les gardiens ont tourné sur un seul ordinateur : leur indépendance physique n'est pas démontrée.
- L'application demande Windows avec Ubuntu, ou Linux. La page est en français seulement.
- L'essai de 72 heures est prévu dans une autre mission.

## 8. Validations matérielles nécessaires

Deux PC réels, et un portefeuille matériel physique (procédure dans `RECOVERY_GUARANTEES_2026-12-26.md`). Rien de cela n'a été fait.

## 9. Validations juridiques nécessaires

À confirmer par un juriste avant toute ouverture au public : statut au regard de MiCA, lutte contre le blanchiment, sanctions, information des utilisateurs, données personnelles, fiscalité. Le propriétaire a déclaré avoir vérifié MiCA et AMLR ; aucun document n'a été vu.

## 10. Ce qui demande une personne

1. Faire vérifier le refroidissement et le chargeur du PC principal.
2. Faire l'essai sur deux PC. Le propriétaire ne veut pas de fichier d'installation : cet essai passera par le site, quand les portefeuilles externes seront intégrés. `tools/package.py` peut refaire le fichier.
3. Trouver un relecteur indépendant, et un spécialiste Solana.
4. Acheter ou prêter un portefeuille matériel, si souhaité.
5. Décider de la fusion et de la mise en ligne.
