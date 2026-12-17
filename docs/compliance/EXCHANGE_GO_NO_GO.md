# Décision · exchange gpu.k.p2p · DOGE, BTC, LTC, ZEC, XMR

Mise à jour : 15 décembre 2026. Ce document complète `docs/compliance/FINAL_GO_NO_GO.md` (section 13, blocage B-12 et périmètre « échange et paiement crypto » de `PR_CONSOLIDATION.md`). Il ne constitue pas un avis juridique.

## 1. Décision

**NO-GO commercial pour l'exchange opéré par GPUbnb avec commission.** Ce n'est pas un problème de licence : les cinq piles de nœuds sont sous licences libres sans redevance (section 3). Le blocage est réglementaire. Depuis le 1er juillet 2026, échanger des crypto-actifs contre d'autres crypto-actifs pour des clients en France exige l'agrément MiCA de prestataire de services sur crypto-actifs (PSCA/CASP) délivré par l'AMF. Cet agrément demande au moins 125 000 € de fonds propres (classe 2) ou 150 000 € pour une plateforme de négociation (classe 3). Le projet n'a pas de budget.

**Ce qui reste possible sans redevance ni budget** (section 6) :

1. **Accepter BTC, LTC et DOGE en paiement des locations GPU que GPUbnb vend lui-même**, vers ses propres adresses. Être payé en crypto pour ses propres services n'est pas, en soi, un service sur crypto-actifs listé par MiCA. C'est la voie commerciale la plus directe. Elle doit être confirmée par un juriste avant le premier euro.
2. **Publier gpu.k.p2p comme logiciel libre d'échange atomique pair à pair**, sans opérateur, sans commission et sans garde. MiCA exclut les services fournis « de manière entièrement décentralisée, sans intermédiaire ». L'ESMA juge cette exclusion au cas par cas et met en garde contre le « decentralisation washing ». Cette voie ne rapporte pas de commission.
3. **XMR et ZEC** : à exclure de toute offre où GPUbnb serait un CASP. Le règlement AMLR interdit aux CASP les comptes permettant l'anonymisation, y compris par des « anonymity-enhancing coins », à partir de juillet 2027. La définition couvre les crypto-actifs dont l'anonymisation est intégrée « de manière systématique ou optionnelle ». ZEC est donc concerné même en usage transparent.

Rien n'est fusionné vers `main`, rien n'est déployé, aucun paiement, dépôt ou échange réel n'est activé. Le registre exécutable garde tous les actifs Mainnet en `MARKETPLACE_ONLY`.

## 2. Travail repris

La branche `claude/project-thread-ufditx` réunit sans conflit les quatre têtes les plus récentes du chantier :

| Branche | PR | Apport |
|---|---|---|
| `qual/doge-consolidated-20261214` | #441 | DOGE D0 à D8 logiciel, Ledger sous Speculos, banc hors ligne |
| `qual/btc-cpfp-20261214` | #442 | BTC Regtest, remboursement HTLC et enfant CPFP après réorganisation |
| `qual/zec-transparent-20261129` | #429 | ZEC transparent sur Zebra 7.1.0, claim, remboursement, réorganisation, passage NU6.3 vers NU7 |
| `experiment/ltc-offline-preflight-20261122` | #390 | LTC hors ligne, 172 tests |

Les 49 PR « échange et paiement crypto » listées dans `PR_CONSOLIDATION.md` sont des étapes intermédiaires de ces quatre branches.

Tests hors ligne rejoués sur la branche réunie, le 15 décembre 2026 : 277 tests de la fondation Exchange (Node), 172 tests LTC, 346 tests DOGE (D0 31, D1 11, D2 95, D6 51, policy 14, D8 44, signataire 60, récupération 40). **795 tests, zéro échec.**

## 3. Licences

Textes officiels lus au tag de la version utilisée et archivés sous `docs/asset-exchange/research/2026-12-15/licenses/` (empreintes dans `SHA256SUMS`).

| Composant | Version | Licence | Redevance | Obligation | Statut |
|---|---|---|---|---|---|
| Bitcoin Core | 31.1 | MIT | Non | Notice | ALLOWED |
| Dogecoin Core | 1.14.9 | MIT | Non | Notice | ALLOWED |
| Litecoin Core | 0.21.5.8 | MIT | Non | Notice | ALLOWED |
| Zebra (ZEC) | 7.1.0 | MIT ou Apache-2.0 | Non | Notice | ALLOWED |
| Monero | 0.18.5.5 | BSD-3-Clause | Non | Notice, pas d'usage du nom pour promouvoir | ALLOWED |
| RandomX (PoW Monero) | intégré | BSD-3-Clause | Non | Notice | ALLOWED |
| BasicSwap (référence) | — | MIT | Non | Notice | ALLOWED, non intégré |
| eigenwallet / xmr-btc-swap (référence) | — | GPL-3.0 | Non | Source correspondante si distribué | CONDITIONAL, non intégré |

Réserve : les binaires officiels de Litecoin et Dogecoin embarquent Berkeley DB 4.8 (licence Sleepycat) pour le portefeuille. Faire tourner ces nœuds sur nos serveurs n'impose rien. Redistribuer ces binaires dans une image GPUbnb obligerait à publier la source correspondante. Les nœuds de l'exchange n'ont pas besoin du portefeuille intégré.

**Aucune licence ne bloque.** Aucune redevance, aucun abonnement, aucune autorisation individuelle.

## 4. Technique

| Actif | Preuve native | Ce qui est prouvé | Ce qui manque |
|---|---|---|---|
| BTC | Bitcoin Core 31.1 Regtest, PR #442 | HTLC P2WSH, claim, remboursement, RBF, CPFP présigné, réorganisations | Signataire matériel, revue externe, Mainnet |
| DOGE | Dogecoin Core 1.14.9 Regtest, PR #441 | D0 à D7 : build reproductible, HTLC P2SH, remboursements, AuxPoW, RBF, récupération sans clés d'origine | D8 sur Ledger physique, D9 audit indépendant |
| LTC | **Nouveau** : Litecoin Core 0.21.5.8 Regtest, [run CI 49440153030](https://github.com/khemisset18/gpubnb/actions/runs/49440153030) | HTLC P2WSH réel : financement exact, claim avec préimage, refus du mauvais préimage, de la mauvaise clé et d'un IF non minimal, refus du remboursement avant la hauteur CLTV, refus d'une signature sur un autre montant, remboursement confirmé, remboursement rejoué après réorganisation. Le nœud produit une adresse MWEB `tmweb1…` et le garde d'adresse la refuse | Signataire externe, politique de frais Mainnet, revue externe |
| ZEC transparent | Zebra 7.1.0 Regtest, PR #429 | Verrou P2SH ZIP 244, claim, remboursement, réorganisation, passage NU7 | Frais ZIP 317, signataire externe. Sapling, Orchard et Ironwood exclus |
| XMR | **Nouveau** : monerod 0.18.5.5 Regtest hors ligne, même run | Modèle « preuve seulement » : preuves de clé de transaction, OutProof et InProof, preuve de réserve, signature de propriété d'adresse, portefeuille de vue sans pouvoir de dépense, fenêtre de verrouillage de 10 blocs | Aucun échange atomique XMR qualifié. Le protocole par signatures adaptatrices existe dans BasicSwap (MIT) ; il faudrait l'intégrer plutôt qu'inventer une cryptographie |

Binaires LTC et XMR vérifiés en CI avant exécution : SHA-256 épinglé pour Litecoin, signature GPG de `hashes.txt` par la clé binaryFate (empreinte `81AC591FE9C4B65C5806AFC3F0AF4D462A0BDF92`, lue au tag v0.18.5.5) pour Monero. Les nœuds tournent sans pair. Les preuves sont téléversées comme artefacts du workflow `asset-exchange-ltc-xmr-regtest.yml` (empreintes `5c694138…` pour LTC, `fa809830…` pour XMR). Chaque scénario est aussi recopié avec ses données dans `docs/asset-exchange/research/2026-12-15/{litecoin,monero}-native/` (extrait du journal, empreinte du journal complet).

### Mise à jour du 16 décembre 2026 : sept paires testées en laboratoire

Statut technique, pas commercial. Toutes les preuves viennent de Regtest, sans fonds réels, et aucune paire n'a d'audit indépendant.

| Paires | Statut | Dernière preuve |
|---|---|---|
| LTC/BTC, LTC/DOGE (HTLC) | Testé en laboratoire, 9 scénarios chacune (réorganisation, frais/RBF/CPFP, signataire externe) | [Run 49688806489](https://github.com/khemisset18/gpubnb/actions/runs/49688806489) |
| LTC/ZEC, BTC/ZEC, DOGE/ZEC (HTLC, ZEC transparent) | Testé en laboratoire, 5 scénarios chacune | Même run |
| XMR/BTC, XMR/LTC (signatures adaptatrices, BasicSwap MIT) | Testé en laboratoire. Réorganisation du verrou A : l'échange se termine avec le veilleur GPUbnb qui rediffuse le verrou, et s'arrête sans perte sans lui. Réorganisation du verrou XMR : l'échange se termine | [Run 49688790683](https://github.com/khemisset18/gpubnb/actions/runs/49688790683) |
| BTC/DOGE (HTLC) | Testé en laboratoire le 17/12, 10 scénarios, montants pris dans un appariement calculé par deux nœuds du carnet P2P | [Run 50141736275](https://github.com/khemisset18/gpubnb/actions/runs/50141736275) |
| XMR/DOGE | Pas de protocole direct (BasicSwap refuse la paire, run 49458476447). Disponible en **deux échanges** via LTC : XMR/LTC puis LTC/DOGE, chacun testé, mais pas atomique de bout en bout | `core/src/swap-routes.mjs` |
| ZEC/XMR | Pas de protocole direct (recherche). Disponible en deux échanges via LTC : ZEC/LTC puis LTC/XMR, même réserve | Même module |

Le détail est dans `docs/asset-exchange/AUDIT_CONSOLIDATION_2026-12-15.md`, sections 8 et 9. Le verdict commercial de la section 1 ne change pas.

## 5. Réglementation France et UE (vérifiée le 15 décembre 2026)

| Texte | Effet pour l'exchange | Source |
|---|---|---|
| MiCA (UE 2023/1114) | Échanger des crypto-actifs contre d'autres crypto-actifs est un service sur crypto-actifs. Agrément obligatoire. Capital minimum 125 000 € (classe 2), 150 000 € si plateforme de négociation (classe 3). | ESMA, règlement interactif, Annexe IV |
| AMF, fin de la transition | Depuis le 1er juillet 2026, les acteurs non agréés MiCA doivent cesser leur activité en France. Sanction : 2 ans d'emprisonnement et 30 000 € d'amende, blocage possible du site. | AMF, communiqués de 2026 |
| MiCA, considérant 22 | Exclusion des services « entièrement décentralisés, sans intermédiaire ». L'ESMA l'apprécie au cas par cas. Une commission, une interface opérée ou un carnet d'ordres géré par GPUbnb font de GPUbnb un intermédiaire. | ESMA, réponse à la consultation sur la revue de MiCA |
| TFR (UE 2023/1113), « travel rule » | Depuis le 30 décembre 2024, un CASP doit transmettre les informations sur l'émetteur et le bénéficiaire. Au-delà de 1 000 € vers ou depuis une adresse auto-hébergée, il doit vérifier que le client la contrôle. La signature de message (BTC, LTC, DOGE) et la preuve de propriété XMR qualifiées ici sont des méthodes reconnues par l'ABE. | Résumé du Parlement européen, lignes directrices de l'ABE |
| AMLR (UE 2024/1624), article 79 | À partir de juillet 2027, les établissements financiers et les CASP ne peuvent plus tenir de comptes permettant l'anonymisation, y compris par des « anonymity-enhancing coins ». Ne vise pas les détenteurs privés ni les portefeuilles auto-hébergés sans contrôle du fournisseur. | Texte de l'AMLR, commentaires publiés |

Limite : EUR-Lex n'est pas accessible depuis l'environnement de travail. Le texte de l'article 79 et la date exacte d'application (10 juillet 2027, date générale de l'AMLR, selon la source académique citée ; d'autres articles évoquent le 1er juillet 2027) doivent être relus sur le Journal officiel avant toute décision.

## 6. Voies de commercialisation

| Voie | Actifs | Revenu | Cadre | Coût | Recommandation |
|---|---|---|---|---|---|
| A. Paiement des locations GPU en crypto, vers GPUbnb | BTC, LTC, DOGE | Oui : le prix de la location | Paiement pour ses propres services, pas un service sur crypto-actifs a priori. À faire confirmer : GPUbnb ne doit ni garder les fonds des hôtes, ni convertir pour le compte de tiers | Aucun | **Oui, en premier.** Réutilise les nœuds, la surveillance de chaîne et les remboursements déjà qualifiés |
| B. Logiciel libre d'échange P2P sans opérateur | BTC, LTC, DOGE, ZEC transparent | Non | Exclusion MiCA possible si aucun intermédiaire, au cas par cas | Aucun | Oui, comme projet libre publié. Commission à zéro et pas de serveur de carnet d'ordres opéré par GPUbnb |
| C. Partenaire CASP agréé | BTC, LTC, DOGE | Partage de commission | Le partenaire porte l'agrément | Contrat à négocier | Plus tard, si le volume le justifie |
| D. Agrément CASP propre | Tous sauf XMR et ZEC | Commission | MiCA, AMF | ≥ 125 000 € de fonds propres et conformité | Exclu sans budget |

XMR et ZEC : exclus des voies C et D (AMLR). En voie A, accepter XMR ne viole pas l'article 79, qui vise les CASP et les établissements. En revanche, la banque de GPUbnb pourrait refuser les fonds issus de ces monnaies. Recommandation : ne pas proposer XMR ni ZEC dans l'offre commerciale initiale, et garder leurs bancs techniques pour la voie B.

## 7. Verdict par actif

| Actif | Licence | Technique (Regtest) | Commercial avec commission | Paiement de locations (voie A) |
|---|---|---|---|---|
| BTC | ALLOWED | Qualifié en Regtest | NO-GO (agrément) | Candidat, à confirmer juridiquement |
| DOGE | ALLOWED | Qualifié en Regtest, D8 matériel bloqué | NO-GO (agrément) | Candidat, à confirmer juridiquement |
| LTC | ALLOWED | Qualifié en Regtest (MWEB exclu) | NO-GO (agrément) | Candidat, à confirmer juridiquement |
| ZEC | ALLOWED | Transparent qualifié en Regtest | NO-GO (agrément, AMLR) | Non recommandé |
| XMR | ALLOWED | Preuves qualifiées ; échanges XMR/BTC et XMR/LTC testés en laboratoire (BasicSwap, Regtest), y compris réorganisations des deux côtés avec le veilleur GPUbnb. Pas d'audit indépendant | NO-GO (agrément, AMLR) | Non recommandé |

« Qualifié en Regtest » ne veut pas dire qualifié commercialement : aucun actif n'a de qualification Mainnet, de revue de sécurité indépendante ni d'avis juridique.

## 8. Décisions du propriétaire

| # | Décision | Recommandation |
|---|---|---|
| X-1 | Retenir la voie A (paiement des locations en BTC, LTC, DOGE) comme première offre crypto | Oui, après avis juridique |
| X-2 | Publier gpu.k.p2p en logiciel libre P2P, commission à zéro, sans serveur opéré (voie B) | Oui ; nécessite aussi la licence du code GPUbnb (B-14) |
| X-3 | Retirer XMR et ZEC de toute offre commerciale | Oui |
| X-4 | Intégrer le protocole BTC↔XMR de BasicSwap (MIT) plutôt qu'écrire une cryptographie maison | Oui, pour la voie B seulement |
| X-5 | Activer un paiement réel, même petit (canari Mainnet) | Non sans X-1 validée et approbation explicite |

## Sources

- AMF, fin de la période transitoire PSAN : https://www.amf-france.org/fr/actualites-publications/actualites/lamf-rappelle-que-la-periode-transitoire-pour-les-psan-pour-continuer-de-fournir-des-services-sur
- AMF, fin de la transition loi PACTE vers MiCA : https://www.amf-france.org/fr/actualites-publications/communiques/communiques-de-lamf/crypto-actifs-la-fin-de-la-periode-de-transition-entre-la-loi-pacte-et-le-reglement-europeen-mica
- ESMA, exigences de capital (Annexe IV MiCA) : https://www.esma.europa.eu/publications-and-data/interactive-single-rulebook/mica/minimum-capital-requirements-crypto-asset
- ESMA, Q&A 2343 : https://www.esma.europa.eu/publications-data/questions-answers/2343
- DeFi et MiCA, considérant 22 : https://legal.pwc.de/en/news/articles/demystifying-defi-in-micar
- TFR, résumé du Parlement européen : https://oeil.europarl.europa.eu/oeil/en/procedure-document-summary/pdf?id=1747057
- AMLR, texte : https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX%3A32024R1624 (non accessible depuis l'environnement ; copie : https://anti-money-laundering.eu/wp-content/uploads/2026/01/OJ_L_202401624_EN_TXT.pdf)
- AMLR, date d'application de l'article 79 : https://arxiv.org/pdf/2504.20296
- BasicSwap : https://github.com/basicswap

## Exchange gratuit et sans serveur (16 décembre 2026)

Décision du propriétaire : l'Exchange est gratuit (aucune commission, aucun abonnement, aucun revenu indirect obligatoire), indépendant de la marketplace GPU et doit continuer à fonctionner sans GPUbnb. Ce qui est désormais appliqué par le code (`asset-exchange/`, PR #449) :

| Règle | Où | Preuve |
|---|---|---|
| Seule la politique de frais nulle `gpubnb-free-v1` est acceptée pour l'appariement ; une offre qui paie un frais, même minimum, n'est jamais appariée | `core/src/fee-policy.mjs`, `core/src/matching.mjs` | `core/test/matching.test.mjs` |
| Aucun administrateur ne peut activer un frais non nul : plafond fixé à 0 dans le code, toute configuration supérieure refuse de démarrer | `api/src/admin-fee-service.mjs` | `api/test/admin-fee-service.test.mjs` |
| Carnet d'ordres pair à pair : offres et annulations signées Ed25519 par la clé du créateur, fusion par union d'ensembles (convergence quel que soit l'ordre des messages), appariement déterministe calculé par chaque client | `core/src/p2p-offer-book.mjs` (vérification) et `wallet-agent/p2p-book-signer.mjs` (signature, sur l'appareil de l'utilisateur) | `core/test/p2p-offer-book.test.mjs` (convergence de 3 pairs, offre forgée, offre altérée, annulation par une autre clé, offre payante, résurrection impossible) |
| Aperçu DOGE déplacé hors du site de la marketplace | `asset-exchange/web/preview/` | `web/test/trust-wallet-doge.test.mjs` |

Ce qui reste central et doit devenir optionnel (liste complète C-1 à C-14 dans `EXCHANGE_MICA_DECENTRALISATION_DOSSIER.md`) : le serveur API et ses sessions liées au SSO de la marketplace, PostgreSQL et Redis comme carnet, l'interrupteur `operator_state`, le liage des offres à un `deploymentId` d'opérateur, le worker qui diffuse les transactions et le veilleur de verrou XMR prévu sur une machine d'opérateur. Le transport du carnet existe depuis le 17/12 : `asset-exchange/p2p-node/` relie directement les nœuds des utilisateurs en TCP, chacun choisissant ses pairs, sans serveur ni liste d'amorçage GPUbnb (5 tests à plusieurs nœuds, [run 50141736275](https://github.com/khemisset18/gpubnb/actions/runs/50141736275)). Un pont vers le réseau SMSG de BasicSwap ou vers Nostr reste possible plus tard.

Ce qui ne change pas : la gratuité, le code ouvert ou l'absence de garde ne suffisent pas à sortir de MiCA (considérant 22, appréciation au cas par cas). **NO-GO maintenu** jusqu'à l'avis d'un professionnel sur le dossier.
