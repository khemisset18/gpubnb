# Asset Exchange · audit, consolidation et matrice de qualification

15 décembre 2026 · branche `claude/project-thread-ufditx` · [PR brouillon #448](https://github.com/khemisset18/gpubnb/pull/448)

Échelle de statut utilisée partout, dans l'ordre : **recherche**, **implémenté**, **testé en laboratoire** (vrais nœuds Regtest, Testnet ou Stagenet), **qualifié en interne** (matrice adverse complète et récupération indépendante), **audité indépendamment**, **autorisé commercialement**. Les mocks seuls ne comptent pas. Aucun actif et aucune paire ne dépasse aujourd'hui « testé en laboratoire ». Trois paires l'atteignent : XMR/BTC, XMR/LTC et LTC/BTC. La décision commerciale reste NO-GO (`docs/compliance/EXCHANGE_GO_NO_GO.md`).

## 1. Ce qui a été analysé

- **PR** : 415 PR du dépôt relues (ouvertes, fermées, fusionnées), dont 60 touchent l'échange, les chaînes, les signataires ou les portefeuilles. 52 sont ouvertes, 6 fusionnées (dans `asset-exchange/secure-foundation-v1` ou `main`), 2 fermées sans fusion.
- **Branches** : 53 branches distantes liées à l'échange (`asset-exchange/*`, `qual/*`, `experiment/*`, `integration/*`, `security/*`).
- **Lignée** : tout le chantier part de `asset-exchange/secure-foundation-v1` et avance par PR empilées. Aucun travail d'échange n'est dans `main`.

## 2. Consolidation

Branche dédiée : `claude/project-thread-ufditx`. Aucune branche historique n'est supprimée.

| Reprises | PR | Méthode |
|---|---|---|
| DOGE D0 à D8, Ledger Speculos, banc hors ligne | #286 à #364, #376, #388, #441 | Déjà dans la lignée de #441 |
| BTC Regtest, HTLC, RBF, CPFP | #442 | Fusion |
| ZEC transparent, Zebra 7.1.0, NU7 | #429 | Fusion ; fichiers ZEC identiques à #429 |
| LTC hors ligne et provenance L0 | #390, #359 | Fusion |
| PRL (Pearl) : 6 PR de laboratoire, PostgreSQL et Regtest PoUW | #391 à #397, #399 | Fusion de la tête #399 |
| Diagnostics D2 isolés | #314 | Fusion ; conflit de workflow résolu en gardant les deux contrôles |
| Exécuteur D2 natif sans portefeuille | #343 | Fusion ; scripts de test réunis |
| Sécurité Exchange, npm et S3 | #339, #341 | Fusion ; MinIO résolu par empreinte à l'exécution, puis vérifié et scanné |
| Cohérence de la récupération DOGE | #364 | Fusion |
| Aperçu Trust Wallet DOGE (lecture seule) | #386 | Fusion |
| Diagnostics Rust des avis | #323 | Fusion |
| Régression DOGE complète | #389 | Déjà reprise et corrigée par #441 ; les versions de #441 sont gardées |

Non repris, volontairement :

| PR | Raison |
|---|---|
| #315, #319, #358 | Prototypes de sécurité Rust pour l'escrow Solana du cœur GPUbnb (`programs/gpu_escrow`), hors échange. #375, déjà repris, contient le correctif retenu. Les toucher modifierait le chantier Zero Royalty sans besoin. |
| #353 | Comparateur de rentabilité de minage, hors échange |
| #204, #433 | Hors échange (confidentialité de l'hôte, AgentOS) |

Tests rejoués après consolidation : **332 tests JavaScript** (fondation, API, worker, observateurs, récupération, règlement, web, appariement) et **522 tests Python** (DOGE 346, LTC 175, paires 1). Zéro échec.

## 3. Ajouts techniques de cette consolidation

| Ajout | Statut | Preuve |
|---|---|---|
| HTLC LTC natif (claim, remboursement CLTV, fraudes refusées, réorganisation, MWEB refusé) | Testé en laboratoire | [Run 49440153030](https://github.com/khemisset18/gpubnb/actions/runs/49440153030) |
| Preuves XMR (clé de transaction, OutProof et InProof, réserve, signature de propriété, portefeuille de vue) | Testé en laboratoire | Même run |
| Échanges atomiques par signatures adaptatrices (BasicSwap, MIT) : BTC/XMR 7 sur 7, LTC/XMR 6 sur 6, BTC/DOGE 5 sur 5 | Testé en laboratoire | [Run 49444350719](https://github.com/khemisset18/gpubnb/actions/runs/49444350719), extraits sous `research/2026-12-15/swap-*` |
| Échange LTC/BTC par HTLC sur deux nœuds, avec ordre des délais vérifié en temps réel : 6 sur 6 | Testé en laboratoire | [Run 49444835052](https://github.com/khemisset18/gpubnb/actions/runs/49444835052) |
| Échanges ZEC/LTC et ZEC/BTC par HTLC (jambe ZEC V5 ZIP 244 construite par `zcash/pair_htlc.rs`, vérifiée par le moteur de script de Zebra) : 4 sur 4 chacun | Testé en laboratoire | [Run 49447910374](https://github.com/khemisset18/gpubnb/actions/runs/49447910374), extraits sous `research/2026-12-15/swap-ltc-zec` et `swap-btc-zec` |
| Jambe DOGE P2SH (sighash historique) pour les paires : LTC/DOGE 6 sur 6, ZEC/DOGE 4 sur 4 | Testé en laboratoire | [Run 49448860668](https://github.com/khemisset18/gpubnb/actions/runs/49448860668), extraits sous `research/2026-12-15/swap-ltc-doge` et `swap-doge-zec` |
| Matrice adverse XMR (BasicSwap) sur nœuds BTC et XMR, 7 sur 7 : verrou dépensé puis évincé du mempool, remboursement confirmé avant la dépense, libération « mercy » et mercy invalide, paiement bloqué récupéré, récupération du verrou B en sens inverse, dépense non remplaçable (RBF). Redémarrage brutal d'un participant en plein échange : l'échange se termine. Offres acceptées pendant que le nœud offreur est arrêté : traitées à son retour (run 49452589684). Logique de récupération (remboursement réorganisé ou évincé, signatures rejouées, type de sighash, clé récupérée) : 23 sur 23 sur chaînes simulées | Testé en laboratoire (unités simulées à part) | [Run 49449397820](https://github.com/khemisset18/gpubnb/actions/runs/49449397820), extraits sous `research/2026-12-15/xmr-adversarial` |
| Étude Sapling et Orchard : aucun HTLC possible en pool blindé ; route retenue S0 (échange transparent, puis blindage par l'utilisateur) | Recherche | `ZEC_SHIELDED_STUDY_2026-12-15.md` |
| Appariement automatique non custodial des offres | Implémenté, 6 tests | `asset-exchange/core/src/matching.mjs` |
| Registre des protocoles par paire, avec statut sur l'échelle ci-dessus | Implémenté | `asset-exchange/core/src/pair-protocols.mjs` |
| Correctifs CI hérités (npm, crate cookie, gitleaks) | Fait | Audit de dépendances et analyse de sécurité verts |

## 4. Matrice par actif

| Actif | Implémenté | Testé sur vrais nœuds | Preuves | Limites | Reste à faire |
|---|---|---|---|---|---|
| **DOGE** | HTLC P2SH, claim, remboursement, RBF, épinglage des frais, AuxPoW, récupération sans clés d'origine, signataire externe logiciel, Ledger émulé | Dogecoin Core 1.14.9 Regtest, plusieurs nœuds | #441 et sa lignée (D0 à D7) | D8 Ledger physique bloqué ; D9 audit indépendant non fait ; pas de SegWit, txid malléable | D8 matériel, audit |
| **BTC** | HTLC P2WSH, RBF, CPFP présigné, signataire externe simulé, réorganisations profondes | Bitcoin Core 31.1 Regtest ; Signet en lecture | #442 | Signataire matériel non qualifié | Matériel, audit |
| **ZEC transparent** | Verrou P2SH ZIP 244, claim, remboursement, réorganisation, bascule NU6.3 vers NU7, frontière de frais ZIP 317, éviction, nœud neuf | Zebra 7.1.0 Regtest, deux nœuds | #429 (runs 46210864533, 46267915941) | Congestion prolongée, signataire externe ; Sapling, Orchard et Ironwood exclus | Signataire externe ; paire ZEC/XMR |
| **XMR** | Preuves de paiement et de propriété ; séparation clés de vue et de dépense ; échange par signatures adaptatrices via BasicSwap ; matrice adverse (7 scénarios, redémarrage brutal) | monerod 0.18.5.5 Regtest | Runs 49440153030 et 49449397820 | Aucune paire XMR qualifiée en interne ; récupération testée seulement via BasicSwap | Outil de récupération indépendant de BasicSwap, coupure réseau entre nœuds |
| **LTC** | HTLC P2WSH natif, garde MWEB, provenance signée | Litecoin Core 0.21.5.8 Regtest | Run 49440153030 | MWEB non qualifié (exclu) ; signataire externe ; frais Mainnet | Signataire externe, congestion |
| **PRL (Pearl)** | Brouillons d'offres, contrôle de rejeu, remboursement Taproot à frais plafonnés | Regtest PoUW et Simnet ; PostgreSQL 16.16 | #391 à #399 | Route d'offre absente ; sortie sous plancher bloquée | Route d'offre |
| **BCH** | Identité dans le registre | Non | — | Profil P2WSH de BTC interdit ; sighash propre | Recherche (BasicSwap a une interface BCH) |
| **ETH, ERC-20** | Architecture (escrow minimal non évolutif) | Non | `CHAIN_FAMILY_SETTLEMENT_ROADMAP_V1.md` | Contrat à écrire et auditer | Recherche |
| **SOL, SPL** | Architecture (contrôle des extensions Token-2022) | Non | Même document | — | Recherche |
| **XRP, ADA, BNB, AVAX, KAS, USDT, USDC** | Identité dans le registre seulement | Non | `asset-registry.mjs` | — | Recherche |
| **FIRO** | — | — | — | En quarantaine | — |
| **QUBIC, ALEO, TARI** | — | — | — | Identité non prête | Recherche |

## 5. Matrice des paires prioritaires

| Paire | Protocole | Statut | Preuve | Ce qui manque |
|---|---|---|---|---|
| ZEC / XMR | Signatures adaptatrices | Recherche | Les txid V5 (ZIP 244) ne dépendent pas des signatures : un remboursement présigné reste valable. Le 2-sur-2 P2SH transparent est prouvé par #429 | Aucune implémentation libre n'a d'interface ZEC. BasicSwap utilise une vingtaine de RPC de portefeuille ; Zebra n'en a aucun, et Zallet est en alpha. Il faut un portefeuille interne (clés éphémères comme `pair_htlc.rs`) et un sighash ZIP 244 dans le moteur d'échange |
| ZEC / LTC | HTLC | **Testé en laboratoire** | [Run 49447188367](https://github.com/khemisset18/gpubnb/actions/runs/49447188367) puis 49447910374 : Zebra 7.1.0 et Litecoin Core 0.21.5.8, échange complet avec préimage relu dans le bloc Zebra public, ordre des délais, remboursement ZEC refusé par Zebra avant son verrou puis double remboursement, 4 sur 4 | Réorganisation croisée, congestion, signataire externe, audit ; AMLR art. 79 |
| XMR / LTC | Signatures adaptatrices | **Testé en laboratoire** | Run 49444350719 : échange dans les deux sens, remboursement par le meneur et par le suiveur, récupération quand le verrou XMR n'arrive jamais, entrées invalides, 6 sur 6 | Validation des frais propre à LTC (le test amont suppose le plancher de relais de Bitcoin), matrice adverse complète, récupération indépendante |
| ZEC / DOGE | HTLC | **Testé en laboratoire** | [Run 49448860668](https://github.com/khemisset18/gpubnb/actions/runs/49448860668) : Zebra 7.1.0 et Dogecoin Core 1.14.9, échange complet, ordre des délais, remboursements, 4 sur 4 | Réorganisation croisée, congestion, audit ; AMLR art. 79 |
| XMR / DOGE | Signatures adaptatrices | **Bloqué** | [Run 49454189123](https://github.com/khemisset18/gpubnb/actions/runs/49454189123) : BasicSwap refuse DOGE→XMR et XMR→DOGE (« not currently supported »). DOGE n'a pas de SegWit, et la chaîne de remboursements présignés dépend d'un txid de verrou malléable | Une conception sûre face à la malléabilité, puis un audit. Un test CI surveille ce refus |
| BTC / DOGE | HTLC | Implémenté (jambes testées séparément) | #442 et #441 ; un autre protocole (signatures adaptatrices BasicSwap) passe 5 sur 5 de bout en bout, run 49444350719 | Essai HTLC de bout en bout |
| LTC / DOGE | HTLC | **Testé en laboratoire** | [Run 49448860668](https://github.com/khemisset18/gpubnb/actions/runs/49448860668) : Litecoin Core et Dogecoin Core, mêmes 6 scénarios que LTC / BTC ; le claim DOGE est retrouvé par l'outpoint dépensé, car le txid DOGE est malléable. 6 sur 6 | Réorganisation croisée, congestion, signataire externe |
| ZEC / BTC | HTLC | **Testé en laboratoire** | [Run 49447910374](https://github.com/khemisset18/gpubnb/actions/runs/49447910374) : Zebra 7.1.0 et Bitcoin Core 31.1, mêmes scénarios, 4 sur 4 | Mêmes manques que ZEC / LTC |
| XMR / BTC | Signatures adaptatrices | **Testé en laboratoire** | Run 49444350719 : mêmes scénarios plus validation des frais, 7 sur 7 | Matrice adverse complète, récupération indépendante, signataire externe |
| LTC / BTC | HTLC | **Testé en laboratoire** | Run 49444835052 : échange avec préimage relu sur la chaîne BTC, ordre des délais, remboursement si Bob ne verrouille pas, double remboursement si Alice disparaît, verrou sous-financé refusé, 6 sur 6 | Congestion, signataire externe, reprise après redémarrage |

Règle tenue : aucune paire XMR n'utilise de HTLC transposé. Monero n'a pas de script. Le protocole retenu verrouille l'autre chaîne en 2-sur-2. La signature adaptatrice révèle la part de clé de dépense XMR au moment du claim. Ce protocole a été publié par Gugger en 2020 et BasicSwap l'implémente. Aucune cryptographie n'a été écrite ici.

## 6. Modèle économique dans le code

- Appariement automatique (`matchOffers`) : deux offres signées se correspondent si les actifs et les réseaux sont exactement croisés et si chacun reçoit au moins ce qu'il demande. Les deux offres doivent être du même déploiement, de makers distincts, non expirées et non réutilisées. L'ordre est neutre (empreinte de l'offre) et rejouable.
- Non custodial : la correspondance ne contient que les deux jambes et les frais. GPUbnb ne reçoit ni fonds ni clés. Chaque partie exécute le protocole de la paire depuis son propre portefeuille.
- Frais visibles : la politique de frais est signée dans chaque offre et recopiée dans la correspondance, avec le montant calculé.
- Règlement fermé : `settlementAllowed` vaut vrai seulement pour une paire « autorisée commercialement ». Aucune paire ne l'est.
- Pas de jeton intermédiaire. Le registre des paires s'étend par simple ajout d'une ligne avec protocole, statut et preuve. Une paire absente est bloquée.

## 7. Prochaines actions

1. XMR/LTC et XMR/BTC : ajouter perte de connexion, redémarrage brutal et récupération par un outil indépendant de BasicSwap.
2. ZEC : fait pour ZEC/LTC et ZEC/BTC (4 sur 4 chacun). Reste la réorganisation croisée et la congestion.
3. ZEC/XMR : écrire une interface ZEC transparente pour BasicSwap (licence MIT), essayée sur Zebra et monerod.
4. XMR : outil de récupération indépendant et matrice adverse (perte de connexion, redémarrage brutal, double dépense, rejeu).
5. LTC : signataire externe et profil de frais.

## 8. Durcissement des 7 paires testées (16/12)

Décision du 16/12 : durcir les paires déjà testées en laboratoire avant d'ouvrir de nouvelles paires. Tous les essais tournent en Regtest, sans fonds réels.

| Contrôle | Paires | Résultat | Preuve |
|---|---|---|---|
| Profondeur de confirmation : Bob n'accepte le verrou d'Alice qu'à 2 confirmations. Si une réorganisation retire ce verrou, il est refusé de nouveau jusqu'à ce qu'il soit reminé | LTC/BTC, LTC/DOGE, LTC/ZEC, BTC/ZEC, DOGE/ZEC | Réussi | [Run 49680768598](https://github.com/khemisset18/gpubnb/actions/runs/49680768598), `research/2026-12-16/pairs-hardening` |
| Claim retiré par une réorganisation : il revient dans le mempool, Bob encaisse avec le secret déjà public, puis le claim est reconfirmé sur la nouvelle branche | Les mêmes | Réussi | Même run |
| Échelle de frais : un claim à 1 sat est refusé (plancher de relais). Un claim à frais bas qui signale RBF est ensuite remplacé par des frais normaux. Le secret est retrouvé par l'outpoint dépensé, quel que soit le txid | Les mêmes | Réussi | Même run |
| Litecoin Core 0.21 **refuse tout remplacement** (`txn-mempool-conflict`) | Jambes LTC | Constat. Le repli CPFP (un enfant à frais normaux dépense la sortie du claim) est testé | Même run |
| Dogecoin 1.14.9 **accepte une dépense à 1 sat** comme transaction gratuite prioritaire | Jambes DOGE | Constat. Toutes les versions d'un claim signalent RBF, pour qu'une version bon marché ne bloque pas le claim | Même run |
| Claim ZEC sous les frais conventionnels ZIP 317 : refusé par Zebra (« unpaid actions ») | Paires ZEC | Réussi | Même run |
| Signataire externe : les clés sont dans deux processus séparés. Le signataire recalcule lui-même le condensat (BIP143 ou historique). Il refuse une sortie non autorisée, des frais au-dessus du plafond, un remboursement avant la hauteur CLTV et un script hors gabarit. Un échange complet est signé hors du harnais | LTC/BTC, LTC/DOGE | Réussi, chaque refus pour la raison attendue | `research/2026-12-16/external-signer` |
| Verrou A (BTC ou LTC) retiré par une réorganisation en plein échange adaptatif. S'il revient dans le mempool, l'échange doit se terminer. Si le nœud l'abandonne, le suiveur ne doit jamais envoyer le verrou XMR, et les fonds du meneur doivent rester intacts | XMR/BTC, XMR/LTC | **Sûr mais bloqué.** Sur BTC comme sur LTC, le verrou n'est pas revenu dans le mempool, bien que le nœud l'accepterait, et BasicSwap ne l'a pas rediffusé en 180 s. Le suiveur n'a pas envoyé le verrou XMR et les fonds du meneur sont intacts, mais l'échange reste bloqué jusqu'à expiration. Il faudra rediffuser le verrou A après une réorganisation : à proposer en amont ou à ajouter dans notre surcouche | [Run 49685741897](https://github.com/khemisset18/gpubnb/actions/runs/49685741897), `research/2026-12-16/xmr-reorg` |

| **Veilleur GPUbnb** (`xmr-swaps/gpubnb_lock_watcher.py`) : il garde le verrou A signé et, s'il n'est ni confirmé ni dans le mempool, renvoie exactement les mêmes octets. Il s'arrête si une entrée a été dépensée ailleurs, et ne force jamais un verrou refusé | XMR/BTC, XMR/LTC | **Réussi.** Même réorganisation que la ligne précédente : le premier passage rediffuse le verrou, qui est reminé sur la nouvelle branche, et l'échange se termine des deux côtés. 5 tests hors ligne couvrent les cas confirmé, mempool, rediffusion, conflit et refus | [Run 49688790683](https://github.com/khemisset18/gpubnb/actions/runs/49688790683), `research/2026-12-16/xmr-watcher` |
| Réorganisation côté Monero : le bloc qui contient le verrou XMR est retiré sur les trois `monerod` (`pop_blocks`, 11 blocs pour BTC, 4 pour LTC) | XMR/BTC, XMR/LTC | **Réussi.** Le verrou revient dans le pool, il est reminé et l'échange se termine des deux côtés | Même run |

Contrôle croisé : les 7 paires ont été relancées sur le même commit (bba0e8f1) et sont toutes vertes : [run 49688806489](https://github.com/khemisset18/gpubnb/actions/runs/49688806489) pour les HTLC et [run 49688790683](https://github.com/khemisset18/gpubnb/actions/runs/49688790683) pour XMR (9 cibles sur 9).

| **Sidecar GPUbnb** (`xmr-swaps/gpubnb_lock_sidecar.py`) : branché sur l'API JSON de BasicSwap côté meneur. Il trouve chaque échange actif, capture le verrou A signé dès qu'il apparaît et le surveille jusqu'à la fin de l'échange. Il ne signe rien et n'écrit jamais dans la base de BasicSwap | XMR/BTC, XMR/LTC | **Réussi.** Le nœud n'a pas restauré le verrou, le sidecar l'a rediffusé une fois et l'échange s'est terminé des deux côtés | [Run 49696806692](https://github.com/khemisset18/gpubnb/actions/runs/49696806692), `research/2026-12-16/xmr-sidecar` |
| Réorganisation Monero **après** la libération du verrou A (état 12) : à ce stade le suiveur peut déjà prendre les BTC ou LTC, donc le meneur doit encore pouvoir encaisser ses XMR | XMR/BTC, XMR/LTC | **Réussi.** 10 et 9 blocs retirés sur les trois `monerod`, le verrou XMR est reminé et l'échange se termine des deux côtés | Même run |

Il reste à faire, avant le statut « qualifié en interne » :
- mesurer les frais et la congestion sur un réseau de test public ;
- qualifier un signataire matériel ;
- obtenir un audit indépendant.

## 9. Exchange complet : transport, routes et BTC/DOGE (17/12)

Tout reste en Regtest, sans fonds réels.

| Élément | Ce qui est fait | Preuve |
|---|---|---|
| **Transport du carnet d'ordres** (`asset-exchange/p2p-node/`) | Chaque utilisateur lance un nœud (`bin/gpubnb-book-node.mjs`) et choisit ses pairs. À la connexion, deux nœuds comparent l'empreinte de leur carnet et s'envoient ce qui manque. Une offre nouvelle est relayée une seule fois par nœud. Chaque élément reçu est revérifié (signature du créateur, gratuité). Un pair qui envoie trop d'éléments invalides ou une trame trop grande est déconnecté. GPUbnb ne fait tourner aucun serveur | 5 tests : ligne de 5 nœuds, réseau coupé puis recollé, relais qui forge une offre, pair qui inonde, triangle sans boucle. Essai manuel à deux processus |
| **BTC/DOGE en HTLC** | La paire manquait. Le banc HTLC accepte maintenant BTC comme jambe longue (`PAIR_LONG=bitcoin`, 12 blocs BTC contre 30 blocs DOGE, marge 30 min). 10 scénarios sur 10, dont réorganisations, frais et signataire externe | [Run 50141736275](https://github.com/khemisset18/gpubnb/actions/runs/50141736275), `research/2026-12-17/book-to-settlement` |
| **De l'offre au règlement** | Deux nœuds du carnet reçoivent les offres d'Alice et de Bob par le réseau, calculent chacun le même appariement (frais 0, aucune garde), puis le banc Regtest règle l'échange avec ces montants | Même run, scénario `book_match` |
| **XMR/DOGE et ZEC/XMR** (`core/src/swap-routes.mjs`) | Pas de protocole direct sûr. Le planificateur propose deux échanges testés via LTC (ou BTC). Il signale que la route n'est pas atomique de bout en bout : entre les deux échanges, l'utilisateur détient des LTC dans son propre portefeuille (risque de prix, et il les garde si personne ne prend le second échange). Personne d'autre ne détient les fonds. Aucune route n'est inventée si une jambe manque | 4 tests |

Matrice des 9 paires de la mission plus BTC/DOGE :

| Paire | Statut | Protocole |
|---|---|---|
| LTC/BTC, LTC/DOGE, BTC/DOGE | Testé en laboratoire | HTLC |
| ZEC/LTC, ZEC/BTC, ZEC/DOGE | Testé en laboratoire | HTLC (ZEC transparent) |
| XMR/BTC, XMR/LTC | Testé en laboratoire | Signatures adaptatrices (BasicSwap) + veilleur GPUbnb |
| XMR/DOGE, ZEC/XMR | Route en deux échanges testés via LTC | Adaptateur + HTLC |

Ce qui ne peut pas se faire dans ce dépôt sans argent ni tiers :
- mesurer les frais et la congestion sur un réseau public ;
- qualifier un portefeuille matériel ;
- un audit indépendant ;
- l'avis d'un avocat sur MiCA (dossier prêt, voir `docs/compliance/EXCHANGE_MICA_DECENTRALISATION_DOSSIER.md`).
