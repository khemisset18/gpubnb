# Inventaire et consolidation des PR de GPUbnb

Mise à jour : 14 décembre 2026. Instantané de l'API GitHub du dépôt `khemisset18/gpubnb` : **412 PR** (222 ouvertes, 165 fusionnées, 25 fermées sans fusion). Les données brutes sont dans `compliance/evidence/pr-inventory-2026-12-14.tsv` (numéro, état, fusion, incluse dans la branche consolidée, incluse dans `main`, branches, titre) ; l'inclusion est calculée avec `git merge-base --is-ancestor`.

Objectif retenu : une location de GPU commercialisable sans redevance, sans abonnement et sans autorisation à négocier (instructions du projet). Critère : une PR est gardée si elle sert cet objectif **et** si sa CI et ses tests passent.

## 1. Résultat

| Décision | PR | Pourquoi |
|---|---:|---|
| Gardé (dans la branche consolidée) | 25 | Pile Zero Royalty : 29 Workspaces (#437), AgentOS (#418 à #436), qualification npm et admission côté serveur (#438), registre des droits (#439), calcul ouvert Mesa/PoCL/IREE (#440), banc Turing et ISO de test (#443), étude juridique (#444), location de VM avec GPU dédié par VFIO (#445). CI verte, tests rejoués ici. |
| Déjà dans `main`, donc dans la branche consolidée | 155 | Historique déjà fusionné (fusions par squash) : la branche consolidée part de `main` et le contient entièrement. |
| Référencé, non fusionné : hôte Windows natif | 91 | L'hôte Windows natif (Stage 3/4, Gaming, installeur Host, signature) exige un certificat Authenticode payant (B-12) et le pilote GeForce sur l'hôte, refusé pour la location (licence 2.8, `d088d505751b`). Le profil VM VFIO (#445) le remplace : l'hôte Linux ne charge ni pilote ni firmware GPU. Le code reste disponible pour une réutilisation ciblée (#437 le référence) ; les correctifs testés de ces PR visent des fichiers `windows-native-*` absents de la pile, donc rien ne s'applique tel quel. |
| Écarté de l'offre de location : minage | 47 | Le minage n'est pas l'offre de location. lolMiner est refusé (fermé, frais), XMRig officiel est refusé (don minimal de 1 %, `43db798a411d`) ; décision D-4 en attente. |
| Hors périmètre : échange et paiement crypto | 49 | DOGE, LTC, ZEC, PRL, BTC, Solana et le comparateur concernent l'échange et le paiement, pas les redevances logicielles du GPU. Activer un paiement exige votre accord : non touché. |
| Remplacé : correctifs CI d'une branche non retenue | 4 | Correctifs MinIO, Trivy et Borsh posés sur des branches de sécurité non retenues ; la pile consolidée a ses propres audits `dependency-audit` et `security-static-analysis` au vert. |
| Obsolète : base de juillet à septembre 2026 | 4 | Ouvertes sur `main` entre juillet et septembre 2026, 270 commits de retard ou plus ; leur contenu utile est déjà dans `main` par d'autres PR. |
| Abandonné auparavant (fermé sans fusion) | 25 | Déjà fermées sans fusion par le propriétaire ou remplacées. |
| Fusionné dans une branche non retenue | 10 | Fusionnées dans des branches Windows Stage 3/4, minage ou crypto, elles-mêmes non retenues. |
| Écarté après examen (voir section 3) | 2 | Voir section 3. |

La branche consolidée est `claude/project-thread-8pi08d` : elle contient `main`, #437, #418 à #436 et la pile #438 à #445, à jour entre elles (conflits de #440 et #443 résolus le 14 décembre 2026).

## 2. Corrections apportées pendant la consolidation

- **#438, test E2E « audio » (B-17).** Échec sur deux runs : le serveur Jupyter recevait le `kernel_info_request` de la passerelle mais jamais la réponse sur le canal shell, alors que `data` et `api` passaient avec la même image. Chaque tentative utilise désormais son propre noyau et sa propre connexion (avec `session_id`, comme JupyterLab), 4 tentatives de 25 s dans le budget de 240 s, chaque tentative conservée dans la preuve (`kernelAttempts`). Vérifié contre Jupyter Server 2.21.0 et ipykernel 7.4.0 : 5 exécutions sur 5, et reprise correcte quand les deux premières requêtes sont volontairement perdues.
- **#440 contre #439.** Conflits dans la politique, le registre, les SBOM et la décision. Politique : union des deux côtés (curl, LGPL-2.0, GPL-1.0-or-later, NCSA). Registre et SBOM régénérés par `node scripts/zero-royalty.mjs write`, `check` réussi.
- **#443 contre #440, #445 contre #444.** Les deux côtés ajoutaient des preuves dans `compliance/evidence/sources.json` : toutes conservées (72, identifiants uniques), registre régénéré.
- Tests rejoués : `node --test scripts/*.test.mjs` 54/54, banc GPU (pytest) 11/11, profil VM GPU (pytest) 28/28.

## 3. PR examinées une à une et écartées

- **#317, six studios en incubation.** Écartée : quatre images partent de `pytorch-notebook` avec CUDA (redistribution refusée, `ad6f5853fba0`), le studio de serveur de jeu télécharge le `server.jar` de Mojang (licence propriétaire) ; CI `api` et `contract` en échec.
- **#374, bureaux Linux en streaming (lab).** Écartée : exige le pilote NVIDIA et EGL sur l'hôte, ce que la location interdit pour les GeForce (2.8). Le modèle VFIO (#445) donne la carte entière à la VM du client, qui y installe son bureau.
- **#377, garde de sécurité des bureaux.** Écartée avec #374 dont elle dépend (6 conflits de verrous npm).

## 4. Ce qui remplace les essais physiques, et ce qui ne peut pas l'être

Automatisé en CI, sans GPU : construction de l'ISO Debian `main` sans firmware GPU ; démarrage dans QEMU avec IOMMU émulé ; liaison `vfio-pci` et VM recevant un périphérique par VFIO ; panne simulée et récupération ; disque interne émulé inchangé (#445) ; banc et ISO de test démarrés dans QEMU (#443) ; calcul OpenCL sur CPU par PoCL et sonde CubeCL (#440, #443) ; Workspaces lancés de bout en bout dans Docker (#438).

Impossible à émuler : le groupe IOMMU et la réinitialisation de **votre** GTX 1650, le calcul réel par nouveau et NVK sur cette puce, l'effacement de la VRAM entre deux clients. Aucun émulateur n'expose une puce NVIDIA. Sans ces mesures, **aucune configuration ne peut être déclarée commercialement qualifiée** : la décision reste NO-GO (`FINAL_GO_NO_GO.md`). L'essai restant est préparé pour être court : démarrer le PC sur la clé USB (`gpubnb-os/vm-gpu/windows/PROCEDURE_WINDOWS.md`), sans rien installer sur Windows.

## 5. Liste complète

| PR | État | Décision | Titre |
|---:|---|---|---|
| #445 | ouverte | Gardé (dans la branche consolidée) | Location de VM avec GPU dédié : profil KVM/QEMU + VFIO sans firmware GPU sur l'hôte (NO-GO) |
| #444 | ouverte | Gardé (dans la branche consolidée) | Marketplace GPUbnb : viabilité juridique en 5 modèles et matrice d'admission (NO-GO inchangé) |
| #443 | ouverte | Gardé (dans la branche consolidée) | NVIDIA Turing (GTX 1660) : banc de qualification, ISO de test USB et analyse des firmwares (NO-GO) |
| #442 | ouverte | Hors périmètre : échange et paiement crypto | BTC Regtest · récupérer le remboursement HTLC et son enfant CPFP après une réorganisation |
| #441 | ouverte | Hors périmètre : échange et paiement crypto | DOGE · réunir les contrôles D8 et la régression isolée, corriger l’export LibreSSL |
| #440 | ouverte | Gardé (dans la branche consolidée) | Zero Royalty: open compute and VM evidence, 15-point GO/NO-GO report (NO-GO) |
| #439 | ouverte | Gardé (dans la branche consolidée) | Zero Royalty: rights registry, CI guard, exact-combination admission (NO-GO) |
| #438 | ouverte | Gardé (dans la branche consolidée) | GPUbnb Open: npm qualification, server-side admission, rental OS, runtime E2E (NO-GO) |
| #437 | ouverte | Gardé (dans la branche consolidée) | GPUbnb — convergence des 29 Workspaces et architecture Linux sans redevance (NO-GO) |
| #436 | ouverte | Gardé (dans la branche consolidée) | feat(agentos): ajouter les connecteurs HTTPS authentifiés et la délégation |
| #435 | ouverte | Gardé (dans la branche consolidée) | AgentOS · consolidation et qualification de la pile #418–#434 |
| #434 | ouverte | Gardé (dans la branche consolidée) | feat(agentos): ajouter les webhooks authentifiés et leurs rejeux idempotents |
| #433 | ouverte | Gardé (dans la branche consolidée) | fix(agentos): isoler les tables privées, purger les transferts expirés et consigner la qualification |
| #432 | ouverte | Gardé (dans la branche consolidée) | feat(agentos): inférence locale et recherche sémantique privée |
| #431 | ouverte | Gardé (dans la branche consolidée) | feat(agentos): workflows multi-agents à dépendances et tentatives bornées |
| #430 | ouverte | Gardé (dans la branche consolidée) | fix(agentos): restreindre la visibilité des missions et corriger les dépendances HTTP |
| #429 | ouverte | Hors périmètre : échange et paiement crypto | Zcash transparent — qualification Zebra et remboursement Regtest |
| #428 | ouverte | Gardé (dans la branche consolidée) | feat(agentos): private versioned local services and rollback |
| #427 | ouverte | Gardé (dans la branche consolidée) | feat(agentos): resumable private chunked file transfers and storage quotas |
| #426 | ouverte | Gardé (dans la branche consolidée) | feat(agentos): approved HTTPS reader and enforced network quotas |
| #425 | ouverte | Gardé (dans la branche consolidée) | feat(agentos): consented multi-agent team orchestration and private results |
| #424 | ouverte | Gardé (dans la branche consolidée) | feat(agentos): bounded local skills, memory ranking, evaluations and durable automation |
| #423 | ouverte | Gardé (dans la branche consolidée) | feat(agentos): connect existing GPUbnb runtimes with secure delegated telemetry |
| #422 | ouverte | Gardé (dans la branche consolidée) | feat(security/agentos): enforce workspace grants and private mission collaboration |
| #421 | ouverte | Gardé (dans la branche consolidée) | feat(agentos): persistent tools across all sixteen workspace pilots |
| #420 | ouverte | Gardé (dans la branche consolidée) | fix(security): prepare verified dependency upgrade candidate for AgentOS |
| #419 | ouverte | Gardé (dans la branche consolidée) | feat(agentos): external autonomous agents and human collaboration pilot |
| #418 | ouverte | Gardé (dans la branche consolidée) | fix(catalogue): show unqualified desktop workspaces as not ready |
| #417 | ouverte | Référencé, non fusionné : hôte Windows natif | feat(host): bind complete unsigned native build chain to exact installer evidence |
| #416 | ouverte | Référencé, non fusionné : hôte Windows natif | feat(native): prepare retained-file SHA-256 evidence for private Host trust review |
| #415 | ouverte | Référencé, non fusionné : hôte Windows natif | fix(gaming): atomically reserve exact private GPU with booking |
| #414 | ouverte | Référencé, non fusionné : hôte Windows natif | fix(gaming): safely terminate failed browser viewer initialization |
| #413 | ouverte | Référencé, non fusionné : hôte Windows natif | feat(host): report private Gaming installation prerequisites automatically |
| #412 | ouverte | Référencé, non fusionné : hôte Windows natif | test(host): complete unified installer and running service identity evidence |
| #411 | ouverte | Référencé, non fusionné : hôte Windows natif | fix(gaming): consistent browser controller pacing across refresh rates |
| #410 | ouverte | Référencé, non fusionné : hôte Windows natif | feat(signing): prepare free first-time private Gaming certificate |
| #409 | ouverte | Référencé, non fusionné : hôte Windows natif | fix(gaming): align private Host preflight GPU binding with booking admission |
| #408 | ouverte | Référencé, non fusionné : hôte Windows natif | fix(stage4): separate source review evidence from installation authority |
| #407 | ouverte | Référencé, non fusionné : hôte Windows natif | fix(gaming): bound live A/V playout and arbitrate overlapping input sources |
| #406 | ouverte | Référencé, non fusionné : hôte Windows natif | build(host): prepare verified unsigned signing handoff with explicit publisher pin |
| #405 | ouverte | Référencé, non fusionné : hôte Windows natif | fix(gaming): require explicit owner consent in Host activation |
| #404 | ouverte | Référencé, non fusionné : hôte Windows natif | fix(host): strengthen unified installer provenance and signing prerequisites |
| #403 | ouverte | Référencé, non fusionné : hôte Windows natif | ci(stage4): verify exact inherited Gaming web snapshots without branch-name bypass |
| #402 | ouverte | Référencé, non fusionné : hôte Windows natif | build(gaming): consolidate unified Host CI preflight with consent and API fixes |
| #401 | ouverte | Référencé, non fusionné : hôte Windows natif | test(gaming): repair scoped console-proof preflight regressions |
| #400 | ouverte | Référencé, non fusionné : hôte Windows natif | fix(gaming): stop session immediately on consent revocation |
| #399 | ouverte | Hors périmètre : échange et paiement crypto | Pearl PRL — PostgreSQL 16.16, Regtest PoUW et remboursement à frais plafonnés |
| #398 | ouverte | Référencé, non fusionné : hôte Windows natif | fix(gaming): enable private dedicated-console workspace |
| #397 | ouverte | Hors périmètre : échange et paiement crypto | fix(exchange/prl): finalize qualification report; PostgreSQL remains blocked |
| #396 | ouverte | Hors périmètre : échange et paiement crypto | fix(exchange/prl): 160/160 WSL2 offline PASS; SQL replay quarantine remains unexecuted |
| #395 | ouverte | Hors périmètre : échange et paiement crypto | fix(exchange/prl): 143/143 WSL2 offline PASS; historical offer acceptance guarded, SQL not deployed |
| #394 | ouverte | Référencé, non fusionné : hôte Windows natif | build(windows): bundle native gaming payload in one Host installer |
| #393 | ouverte | Hors périmètre : échange et paiement crypto | fix(exchange/prl): WSL2 109/109 offline tests PASS; PRL offers remain blocked |
| #392 | ouverte | Hors périmètre : échange et paiement crypto | test(pearl): 94/94 WSL2 offline PRL draft security checks confirmed — no production activation |
| #391 | ouverte | Hors périmètre : échange et paiement crypto | test(pearl): PRL offline 47/47 WSL2 PASS; marketplace offer route still absent |
| #390 | ouverte | Hors périmètre : échange et paiement crypto | test(ltc): 172/172 offline tests confirmed — native qualification blocked |
| #389 | ouverte | Hors périmètre : échange et paiement crypto | test(DOGE): campagne de régression logicielle complète en réseau isolé, sans fonds |
| #388 | ouverte | Hors périmètre : échange et paiement crypto | test(DOGE D8): diagnostic gratuit de l'application Ledger dans Speculos (sans fonds) |
| #387 | ouverte | Référencé, non fusionné : hôte Windows natif | fix(gaming): wire private end-to-end Gaming qualification |
| #386 | ouverte | Hors périmètre : échange et paiement crypto | feat(DOGE): aperçu Trust Wallet en lecture seule, sans signature ni fonds réels |
| #385 | ouverte | Référencé, non fusionné : hôte Windows natif | feat(gaming): add browser player workspace shell |
| #384 | ouverte | Référencé, non fusionné : hôte Windows natif | feat(cloud-gaming): add renter-scoped WASAPI capture |
| #383 | ouverte | Référencé, non fusionné : hôte Windows natif | feat(cloud-gaming): reliable game controls and direct session stop |
| #382 | ouverte | Référencé, non fusionné : hôte Windows natif | fix(ci): show Stage 4 source drift before failing parity gate |
| #381 | ouverte | Référencé, non fusionné : hôte Windows natif | feat(cloud-gaming): manette navigateur vers clavier/souris sécurisé (prototype, NO-GO) |
| #380 | ouverte | Référencé, non fusionné : hôte Windows natif | feat(windows): intégrer quatre Workspaces natifs louables sans Linux sur l’hôte |
| #379 | ouverte | Référencé, non fusionné : hôte Windows natif | docs(Windows): comparer les méthodes gratuites de streaming et leurs risques de sécurité |
| #378 | ouverte | Référencé, non fusionné : hôte Windows natif | feat(workspaces): relier Cloud Desktop, Creator, CAD et Gaming aux locations réelles |
| #377 | ouverte | Écarté après examen (voir section 3) | test(security): qualification gates for 4 desktop workspaces (NO-GO, draft) |
| #376 | ouverte | Hors périmètre : échange et paiement crypto | fix(doge): consolidate security corrections and external signer qualification |
| #375 | ouverte | Hors périmètre : échange et paiement crypto | fix(security): preserve verified GLib source fix with Rand migration |
| #374 | ouverte | Référencé, non fusionné : hôte Windows natif | feat(desktop): lab-only streaming rental integration for Creator, Cloud Desktop, CAD and Gaming |
| #373 | ouverte | Référencé, non fusionné : hôte Windows natif | feat(web): sélectionner les 13 Workspaces et diagnostiquer les bureaux virtuels sans ouvrir PC1 |
| #370 | fermée | Abandonné auparavant (fermé sans fusion) | feat(stage4): private Gaming visual pilot through qualified Cloud Desktop (NO-GO public) |
| #368 | fermée | Abandonné auparavant (fermé sans fusion) | feat(stage4/web): guarded Windows Cloud Desktop access from Workspaces (private only) |
| #367 | ouverte | Référencé, non fusionné : hôte Windows natif | fix(stage4): include missing PowerShell path-policy dependency in Windows signing bundle |
| #366 | ouverte | Référencé, non fusionné : hôte Windows natif | fix(stage4): compare private Render's observed live commit and guard browser source parity |
| #365 | ouverte | Référencé, non fusionné : hôte Windows natif | Stage 4: design fail-closed recovery from expired Authenticode backups (NO-GO) |
| #364 | ouverte | Hors périmètre : échange et paiement crypto | fix(doge): stop recovery on inconsistent RPC or funding reorganisation |
| #363 | ouverte | Hors périmètre : échange et paiement crypto | fix(security): remove Rand 0.7 through compatible Solana host recovery migration |
| #362 | ouverte | Hors périmètre : échange et paiement crypto | test(doge): verify native RBF replacement count and new-input boundaries |
| #361 | ouverte | Hors périmètre : échange et paiement crypto | audit(doge): freeze qualification evidence and bind review bundles to exact Git sources |
| #360 | ouverte | Hors périmètre : échange et paiement crypto | test(doge): validate new AuxPoW encoding and merkle boundaries |
| #359 | ouverte | Hors périmètre : échange et paiement crypto | test(ltc-l0): prepare pinned Litecoin Core release provenance in isolated branch |
| #358 | ouverte | Hors périmètre : échange et paiement crypto | fix(security): integrate verified compatible GLib and Rand source backports |
| #357 | ouverte | Hors périmètre : échange et paiement crypto | test(doge): recover through independent VM handoffs without original keys |
| #356 | ouverte | Hors périmètre : échange et paiement crypto | test(doge): add native RBF, pinning and keyless recovery matrix |
| #355 | ouverte | Référencé, non fusionné : hôte Windows natif | consolidate(stage4): Redis/STOP hardening and verified Windows package |
| #354 | ouverte | Hors périmètre : échange et paiement crypto | feat(doge): validate keyless refunds, native AuxPoW controls and D3 diagnostics |
| #353 | ouverte | Hors périmètre : échange et paiement crypto | feat: comparateur 14 cryptos, collecte horaire gratuite isolée et sécurité renforcée |
| #352 | ouverte | Référencé, non fusionné : hôte Windows natif | fix(stage4): fence delayed authority and restore legacy readiness |
| #351 | ouverte | Hors périmètre : échange et paiement crypto | DOGE: validate bounded refund recovery when fees become insufficient |
| #350 | ouverte | Hors périmètre : échange et paiement crypto | DOGE: validate refund retries and funded script rejection boundaries |
| #349 | ouverte | Hors périmètre : échange et paiement crypto | DOGE: require durable refund before funding and test hostile transactions |
| #348 | ouverte | Remplacé : correctifs CI d'une branche non retenue | fix(ci): pin Trivy 0.76.2 security release and preserve all gates |
| #347 | ouverte | Remplacé : correctifs CI d'une branche non retenue | test(security): verify Borsh ZST fix without suppressing the scanner |
| #346 | ouverte | Hors périmètre : échange et paiement crypto | test(doge-d2): measure native dust surcharge and rolling fee rejection |
| #345 | ouverte | Remplacé : correctifs CI d'une branche non retenue | fix(ci): refresh MinIO fixture without relaxing signature or vulnerability gates |
| #344 | ouverte | Hors périmètre : échange et paiement crypto | feat(doge-d2): execute source-pinned private signed HTLC experiment |
| #343 | ouverte | Hors périmètre : échange et paiement crypto | feat(doge-d2): add walletless native Regtest claim/refund executor |
| #341 | ouverte | Hors périmètre : échange et paiement crypto | chore(integration): verify Exchange, npm and S3 security fixes together |
| #340 | ouverte | Remplacé : correctifs CI d'une branche non retenue | fix(ci-s3): verify a current digest-pinned MinIO fixture before tests |
| #339 | ouverte | Hors périmètre : échange et paiement crypto | fix(exchange): bound rate/session memory and harden JSON input |
| #338 | ouverte | Hors périmètre : échange et paiement crypto | fix(deps): update static serving graph to patched glob and minimatch |
| #337 | ouverte | Hors périmètre : échange et paiement crypto | fix(exchange): preserve watcher conflicts, bound JSON parsing and pin Pearl identities |
| #336 | ouverte | Référencé, non fusionné : hôte Windows natif | perf(stage4): replace exclusive per-frame lock with shared STOP fence after activation |
| #335 | ouverte | Référencé, non fusionné : hôte Windows natif | test(api): fix Redis client missing from native STOP revocation integration test |
| #334 | ouverte | Hors périmètre : échange et paiement crypto | fix(asset-exchange): bound atomic amount parsing and offline swap replay state |
| #333 | ouverte | Référencé, non fusionné : hôte Windows natif | audit(stage4): consolidate private qualification/rollback and native revocation guard (NO-GO) |
| #332 | ouverte | Référencé, non fusionné : hôte Windows natif | security(stage4): remove native channel positive-grant cache and test revocation |
| #331 | ouverte | Référencé, non fusionné : hôte Windows natif | prep(stage4): pinned reversible PC1 four-file maintenance with same-NTFS ACL and rollback |
| #330 | ouverte | Référencé, non fusionné : hôte Windows natif | audit(stage4): prove pinned Render/API source delta while keeping PC1 install NO-GO |
| #329 | ouverte | Référencé, non fusionné : hôte Windows natif | feat(stage4): isolated four-file rollback reconstruction and Windows negative tests |
| #328 | ouverte | Référencé, non fusionné : hôte Windows natif | feat(stage4): independently pinned read-only cutover evidence gate |
| #327 | ouverte | Référencé, non fusionné : hôte Windows natif | feat(stage4): separate scoped private qualification package path (prepare only) |
| #326 | fusionnée | Fusionné dans une branche non retenue | test(stage4): integrated browser safety + signed terminal cleanup recovery (NO GO) |
| #325 | ouverte | Référencé, non fusionné : hôte Windows natif | fix(stage4): recover terminal stale RENTAL_ACTIVE claims only with signed STOP proof |
| #324 | fusionnée | Fusionné dans une branche non retenue | fix(stage4): CSP-compliant native viewer and fail-closed WebSocket diagnostics |
| #323 | ouverte | Hors périmètre : échange et paiement crypto | test(security): verify Rust advisory dependency paths without waivers |
| #322 | ouverte | Référencé, non fusionné : hôte Windows natif | draft(stage4): signed console GPU proof, owner-only private test and Windows WTS safety fence |
| #320 | ouverte | Hors périmètre : échange et paiement crypto | feat(exchange): add DOGE HTLC checks, durable offline recovery and chain boundaries |
| #319 | ouverte | Hors périmètre : échange et paiement crypto | test(security): verify Rust account guards and reconcile published advisory evidence |
| #318 | ouverte | Hors périmètre : échange et paiement crypto | test(doge-d2): prepare distinct-key HTLC and six-chain qualification gaps offline |
| #317 | ouverte | Écarté après examen (voir section 3) | feat(workspaces): six studios logiciels Docker en incubation (non réservables) |
| #316 | ouverte | Référencé, non fusionné : hôte Windows natif | draft(stage4): fail-closed live renter console guards for Windows Home dedicated-host route |
| #315 | ouverte | Hors périmètre : échange et paiement crypto | prototype(security): verify isolated Anchor migration and GLib backport |
| #314 | ouverte | Hors périmètre : échange et paiement crypto | feat(doge-d2): isolated script diagnostics with explicit qualification blockers |
| #313 | ouverte | Hors périmètre : échange et paiement crypto | fix(security): validate Core and desktop updates with isolated DOGE qualification |
| #312 | ouverte | Hors périmètre : échange et paiement crypto | fix(asset-exchange): reproduce official DOGE D0 archive with release metadata |
| #311 | ouverte | Hors périmètre : échange et paiement crypto | test(asset-exchange/doge): refuse wrong attested Focal kernel before build |
| #309 | ouverte | Référencé, non fusionné : hôte Windows natif | fix(stage4): preserve IddCx lifecycle causes and retain promotion blockers |
| #308 | ouverte | Référencé, non fusionné : hôte Windows natif | fix(stage4): preserve native lifecycle failure classes and pin evidence review |
| #307 | fusionnée | Fusionné dans une branche non retenue | fix(stage4): secure Windows GPU fencing, native cleanup recovery and Zod migration |
| #306 | ouverte | Référencé, non fusionné : hôte Windows natif | fix(agent): prevent Windows virtual-display heartbeat probes from racing rentals |
| #305 | ouverte | Référencé, non fusionné : hôte Windows natif | fix(native Windows): diagnose IddCx virtual-display activation failures precisely |
| #304 | ouverte | Référencé, non fusionné : hôte Windows natif | fix(agent): do not quarantine native GPU rental on transient cleanup quiescence |
| #303 | ouverte | Référencé, non fusionné : hôte Windows natif | prep(stage4): consolidate private PC1-PC2 qualification stack |
| #302 | ouverte | Référencé, non fusionné : hôte Windows natif | prep(stage4): vérifier les 4 binaires CI et signer des copies avec le certificat de test PC1 |
| #301 | ouverte | Référencé, non fusionné : hôte Windows natif | feat(stage4): témoin PC2 de 300 s de vidéo continue, sans confondre avec preuve des entrées |
| #300 | ouverte | Référencé, non fusionné : hôte Windows natif | fix(stage4): refuser toute réservation PC2 avant préflight privé sans paiement et PC1 prête |
| #299 | ouverte | Référencé, non fusionné : hôte Windows natif | fix(stage4): publication cohérente des 4 binaires Windows avec Agent vérifié |
| #298 | ouverte | Référencé, non fusionné : hôte Windows natif | test(stage4): signature Authenticode isolée, contrôle strict des identités |
| #297 | ouverte | Référencé, non fusionné : hôte Windows natif | fix(ci): tests S3 réels sur SeaweedFS à empreinte Docker figée |
| #296 | ouverte | Référencé, non fusionné : hôte Windows natif | fix(security): aligner le verrou npm racine sur les correctifs Fastify et brace-expansion |
| #295 | ouverte | Référencé, non fusionné : hôte Windows natif | fix(stage4-private): HTTPS same-origin sans dépendance Render codée en dur |
| #294 | fusionnée | Fusionné dans une branche non retenue | fix(stage4-private): gateway ws7 et corrections des contrôles pré-déploiement |
| #293 | ouverte | Référencé, non fusionné : hôte Windows natif | test(stage4): reconstruction AMD64 avec nouvelle empreinte publique sans signer |
| #292 | ouverte | Référencé, non fusionné : hôte Windows natif | chore(stage4): inventaire PC1 strictement en lecture seule |
| #291 | ouverte | Référencé, non fusionné : hôte Windows natif | fix(security): restore Stage 4 Authenticode verifier with isolated provenance |
| #290 | ouverte | Référencé, non fusionné : hôte Windows natif | fix(stage4): integrate browser-only renter flow directly on #285 |
| #289 | ouverte | Référencé, non fusionné : hôte Windows natif | fix(web): connexion navigateur et reprise du choix GPU/workspace locataire |
| #287 | ouverte | Hors périmètre : échange et paiement crypto | security(dogecoin-d0): fail-closed attestation input verification |
| #286 | ouverte | Hors périmètre : échange et paiement crypto | Qualify Dogecoin D0 with independent reproducible builds |
| #285 | ouverte | Référencé, non fusionné : hôte Windows natif | fix(stage4): preserve ws7 native input and prevent partial TCP video stalls |
| #284 | fusionnée | Fusionné dans une branche non retenue | Document Dogecoin D0 release-integrity blocker |
| #283 | fusionnée | Fusionné dans une branche non retenue | Harden recovery bundle validation and reproducibility |
| #282 | ouverte | Référencé, non fusionné : hôte Windows natif | hardening(stage4): Windows native production readiness |
| #281 | fusionnée | Fusionné dans une branche non retenue | fix(stage3): finalize Windows native helper qualification |
| #280 | fermée | Abandonné auparavant (fermé sans fusion) | fix(stage3): expose bounded IddCx failure classes |
| #279 | fermée | Abandonné auparavant (fermé sans fusion) | build(stage3): enable physical qualification helper |
| #278 | fermée | Abandonné auparavant (fermé sans fusion) | fix(stage3): expose bounded renter session subcauses |
| #277 | fermée | Abandonné auparavant (fermé sans fusion) | build(stage3): bind helper to qualified local worker signer |
| #276 | fermée | Abandonné auparavant (fermé sans fusion) | build(stage3): validate native capability telemetry recovery fix |
| #275 | fermée | Abandonné auparavant (fermé sans fusion) | build(stage3): validate deferred native cleanup Agent fix |
| #274 | fermée | Abandonné auparavant (fermé sans fusion) | build(stage3): validate reconnect-safe Windows media helper |
| #273 | fermée | Abandonné auparavant (fermé sans fusion) | build(stage3): validate direct-loopback Agent fix |
| #272 | ouverte | Écarté de l'offre de location : minage | fix(mining): keep owner mining intent across rentals |
| #270 | ouverte | Écarté de l'offre de location : minage | fix(host): hide stale thermal warning after miner exit |
| #269 | fusionnée | Fusionné dans une branche non retenue | feat(host): save and safely reevaluate thermal protection |
| #268 | fusionnée | Fusionné dans une branche non retenue | fix(mining): keep personal mining available with Docker Desktop stopped |
| #267 | fusionnée | Fusionné dans une branche non retenue | security(mining): inject local pool secrets without miner argv leakage |
| #266 | ouverte | Écarté de l'offre de location : minage | feat(mining): add cross-platform local pool secret broker |
| #265 | ouverte | Écarté de l'offre de location : minage | fix(mining): reject invalid START before lease acquisition |
| #264 | ouverte | Écarté de l'offre de location : minage | security(mining): bound Agent safety-event payloads |
| #263 | ouverte | Écarté de l'offre de location : minage | security(mining): separate heartbeat and Agent safety lifecycle authority |
| #262 | ouverte | Écarté de l'offre de location : minage | security(mining): verify Host Stratum TLS with native roots |
| #261 | ouverte | Écarté de l'offre de location : minage | feat(mining): carry Windows DPAPI secret broker into current stack |
| #260 | ouverte | Écarté de l'offre de location : minage | feat(mining): carry signed resource telemetry into current stack |
| #259 | ouverte | Écarté de l'offre de location : minage | security(mining): carry verified Stratum TLS into current stack |
| #258 | ouverte | Écarté de l'offre de location : minage | fix(mining): remove fake GPU intensity from API contract |
| #257 | ouverte | Écarté de l'offre de location : minage | fix(mining): align current UI with qualified operational scope |
| #256 | ouverte | Écarté de l'offre de location : minage | fix(mining): restrict pool secrets to qualified local references |
| #255 | ouverte | Écarté de l'offre de location : minage | security(mining): tighten owner-pool endpoint contract |
| #254 | ouverte | Écarté de l'offre de location : minage | fix(mining): expire durable commands independent of rollout |
| #253 | ouverte | Écarté de l'offre de location : minage | security(mining): keep command rollout explicitly dark |
| #252 | ouverte | Écarté de l'offre de location : minage | fix(mining): align API contract with operational owner-pool scope |
| #251 | ouverte | Écarté de l'offre de location : minage | fix(mining): quarantine unverified terminal command failures |
| #250 | ouverte | Écarté de l'offre de location : minage | fix(mining): preserve durable Gateway command ordering |
| #249 | ouverte | Écarté de l'offre de location : minage | fix(mining): reconcile dead and expired durable commands |
| #248 | ouverte | Écarté de l'offre de location : minage | fix(mining): serialize durable fast-path commands per machine |
| #247 | ouverte | Écarté de l'offre de location : minage | fix(mining): serialize durable fast-path commands per machine |
| #246 | ouverte | Écarté de l'offre de location : minage | feat(mining): production integration v2 on fenced runtime |
| #245 | ouverte | Écarté de l'offre de location : minage | feat(mining): show fresh exact-GPU telemetry in owner portal |
| #244 | ouverte | Écarté de l'offre de location : minage | feat(mining): add safe owner start-stop runtime controls |
| #243 | ouverte | Écarté de l'offre de location : minage | feat(mining): integrate production security, telemetry and owner runtime |
| #242 | ouverte | Écarté de l'offre de location : minage | feat(mining): synchronize rental resource state and safe auto-resume |
| #241 | ouverte | Écarté de l'offre de location : minage | feat(mining): add explicit owner runtime controls to mining UI |
| #240 | ouverte | Écarté de l'offre de location : minage | feat(mining): add owner-controlled durable mining start and stop |
| #239 | ouverte | Écarté de l'offre de location : minage | feat(mining): create durable fenced start and stop commands |
| #238 | ouverte | Écarté de l'offre de location : minage | feat(mining): enable fenced durable START/STOP owner commands |
| #237 | ouverte | Écarté de l'offre de location : minage | fix(mining): align owner UI with qualified operational runtime |
| #236 | ouverte | Écarté de l'offre de location : minage | feat(mining): publish exact-resource telemetry through signed heartbeats |
| #235 | ouverte | Écarté de l'offre de location : minage | security(mining): verify Stratum TLS in Agent before miner spawn |
| #234 | ouverte | Écarté de l'offre de location : minage | feat(mining): add Windows DPAPI-backed local pool secret broker |
| #233 | ouverte | Écarté de l'offre de location : minage | fix(mining): make web UI consume authoritative runtime contract |
| #232 | ouverte | Écarté de l'offre de location : minage | feat(mining): publish sanitized resource telemetry through signed heartbeat |
| #231 | ouverte | Écarté de l'offre de location : minage | fix(mining): normalize lolMiner pool and TLS CLI arguments |
| #228 | ouverte | Écarté de l'offre de location : minage | feat(mining): show measured electricity cost without guessing revenue |
| #227 | ouverte | Écarté de l'offre de location : minage | feat(mining): enforce per-GPU owner watt and thermal limits |
| #226 | ouverte | Écarté de l'offre de location : minage | security(mining): harden custom pool network validation |
| #225 | ouverte | Écarté de l'offre de location : minage | feat(mining): add resource-scoped miner telemetry |
| #224 | ouverte | Écarté de l'offre de location : minage | feat(mining): enforce owner thermal cutoff in exact-GPU Agent watchdog |
| #223 | ouverte | Écarté de l'offre de location : minage | feat(mining): add fenced exact-GPU structured telemetry pipeline |
| #222 | ouverte | Écarté de l'offre de location : minage | feat(agent): enforce per-GPU mining thermal watchdog |
| #221 | ouverte | Écarté de l'offre de location : minage | feat(mining): let hosts configure thermal cutoff from 85 to 98 C |
| #220 | ouverte | Référencé, non fusionné : hôte Windows natif | feat(workspace): add Windows-native desktop runtime backend |
| #219 | ouverte | Référencé, non fusionné : hôte Windows natif | feat(workspace): wire Cloud Desktop, Creator, CAD and Gaming runtimes |
| #218 | ouverte | Référencé, non fusionné : hôte Windows natif | fix(workspace): pause billing and runtime during 10-minute reconnect grace |
| #217 | ouverte | Référencé, non fusionné : hôte Windows natif | fix(agent): connect Windows service to SCM before heavy runtime startup |
| #216 | ouverte | Référencé, non fusionné : hôte Windows natif | hardening(agent): wire recovery policy into real Host supervisors |
| #215 | ouverte | Référencé, non fusionné : hôte Windows natif | hardening(prephysical): add staged logic and safety qualification gates |
| #213 | ouverte | Référencé, non fusionné : hôte Windows natif | hardening(compat): negotiate signed release protocols and gate unsafe new work |
| #212 | ouverte | Référencé, non fusionné : hôte Windows natif | feat(web): enterprise-grade public site and trust center |
| #209 | ouverte | Référencé, non fusionné : hôte Windows natif | hardening(final): wire verified updates, rollback and Windows release trust gates |
| #208 | ouverte | Référencé, non fusionné : hôte Windows natif | hardening(release): add support provenance and rollback manifest contract |
| #207 | ouverte | Référencé, non fusionné : hôte Windows natif | feat(web): make renter trust signals evidence-based and explicit |
| #206 | ouverte | Référencé, non fusionné : hôte Windows natif | feat(host): add owner status and one-click privacy-safe diagnostics |
| #205 | fermée | Abandonné auparavant (fermé sans fusion) | hardening(privacy): define Host/renter isolation and data-minimization contract |
| #204 | ouverte | Référencé, non fusionné : hôte Windows natif | docs(privacy): make Host isolation and support-data boundary explicit |
| #203 | ouverte | Référencé, non fusionné : hôte Windows natif | feat(recovery): define bounded fail-closed Host self-healing policy |
| #202 | ouverte | Référencé, non fusionné : hôte Windows natif | feat(readiness): add stable hardware compatibility reason codes |
| #201 | ouverte | Référencé, non fusionné : hôte Windows natif | hardening(installer): preserve Host identity across repair and uninstall |
| #200 | ouverte | Référencé, non fusionné : hôte Windows natif | feat(release): define fail-closed cross-component compatibility contract |
| #199 | ouverte | Référencé, non fusionné : hôte Windows natif | feat(host): define privacy-safe support report |
| #198 | ouverte | Référencé, non fusionné : hôte Windows natif | fix(state): stop generic degradation masquerading as diagnostic failure |
| #197 | ouverte | Référencé, non fusionné : hôte Windows natif | hardening(update): pin release identity and rollback acceptance contracts |
| #196 | ouverte | Référencé, non fusionné : hôte Windows natif | hardening(release): add Windows Authenticode trust gate |
| #194 | ouverte | Référencé, non fusionné : hôte Windows natif | feat(host): add GPUbnb standby and automatic Windows startup recovery |
| #192 | ouverte | Obsolète : base de juillet à septembre 2026 | docs: freeze beta.85 physical pass baseline and define post-pass hardening gate |
| #189 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix(workspace): tolerate legacy missing binary metadata on code-server channels |
| #188 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix(workspace): remove WebSocket open head-of-line blocking and restore code-server service worker |
| #187 | fermée | Abandonné auparavant (fermé sans fusion) | fix(workspace): make browser handshake wait for real upstream readiness |
| #186 | fermée | Abandonné auparavant (fermé sans fusion) | docs: record beta.81 physical qualification and remaining workspace blockers |
| #184 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix(agent): recover stale quarantined rental claims with newer fence |
| #183 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix(host): harden Windows heartbeat and background probes |
| #182 | fermée | Abandonné auparavant (fermé sans fusion) | draft: harden Windows Host stability and heartbeat behavior |
| #181 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix(auth): clear stale Supabase sessions after rejection |
| #179 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix(render): make blueprint sync entry valid |
| #178 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix: publish and verify Host alias deterministically |
| #176 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix: refresh verified Host metadata on Netlify |
| #175 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix: recover automatic Developer workspace end to end |
| #174 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix: automatically prepare Developer after verified GPU proof |
| #173 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix: harden PC B workspace opening and public release preflight |
| #172 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | test(qualification): harden two-PC release preflight and evidence collection |
| #171 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | docs: make current physical qualification status explicit |
| #170 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | test(e2e): prove Developer workspace sees exact leased GPU UUID |
| #169 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | test(e2e): require a fresh heartbeat after Agent recovery |
| #168 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix(e2e): make post-run cleanup proof compatible with terminal metadata |
| #167 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | test(e2e): prove exact Docker cleanup after main real-GPU run |
| #166 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | test(e2e): make harness cleanup non-destructive |
| #165 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | test(e2e): harden real Agent restart recovery path |
| #164 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | test(e2e): require real code-server traffic and clean completion |
| #163 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | test(e2e): require real GPU_PROOF before Developer workspace |
| #162 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | docs(beta): make current physical qualification fail-closed |
| #161 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix(deploy): make verification provider-neutral |
| #160 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix(redis): require capability proof in API readiness |
| #159 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix(diagnostics): verify Host Docker runtime cleanliness before unquarantine |
| #158 | fermée | Abandonné auparavant (fermé sans fusion) | fix(deploy): require provider-neutral runtime process topology |
| #157 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | feat(observability): correlate renter workspace opens end to end |
| #156 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | chore(repo): remove stale root API and web copies |
| #155 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | docs(redis): codify control-plane state semantics |
| #154 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | chore(deploy): define provider-neutral runtime process topology |
| #153 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix(deploy): make web public origins provider-neutral |
| #152 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix(runtime): coordinate background schedulers across replicas |
| #151 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | feat(storage): add verified resumable artifact migration |
| #150 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | feat(storage): add durable S3-compatible artifact backend |
| #149 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix(storage): confine artifacts behind backend-aware storage |
| #148 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix(agent): harden control-channel resume-state boundary |
| #147 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | test(reliability): enforce quarantine write authority |
| #146 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix(reliability): fence destructive sweeps across replicas |
| #145 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | security(db): lock Prisma application data behind the server API |
| #144 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | docs(architecture): establish provider-neutral deployment source of truth |
| #143 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix(reliability): expire stale workspace gateway registrations |
| #142 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | test(reliability): fault-inject a 30s claimed-job network outage |
| #141 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix(reliability): preserve production heartbeat offline margin |
| #140 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix(reliability): preserve 90s job lease outage margin |
| #139 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix(reliability): retry idempotent mining runtime events |
| #138 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix(reliability): retry exact GPU listing transactions |
| #137 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix(reliability): retry heartbeat and gateway cleanup transactions |
| #135 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix(reliability): retry critical Serializable lifecycle transactions |
| #134 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | Fix Windows agent bugs blocking unattended e2e; prove agent-crash recovery |
| #133 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | Fix GPU quarantine + premature workspace READY (real E2E validated) |
| #132 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | Don't complete a booking until its Developer workspace is done |
| #131 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | Developer workspace after GPU_PROOF, bound to the rented GPU UUID |
| #130 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | Add safe archive path for legacy FULL_MACHINE listings |
| #129 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | feat(p2p): add qualification ticket issuer |
| #128 | fermée | Abandonné auparavant (fermé sans fusion) | temp: refresh deepmerge lockfiles |
| #126 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | feat(rental): production hardening for exact GPU listings |
| #125 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix(api): route beta bypass to compute GPU proof flow |
| #124 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix(agent): qualify GPU proof runtime image and pull timeout |
| #123 | fermée | Abandonné auparavant (fermé sans fusion) | feat(p2p): add qualification ticket issuer |
| #122 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | feat(p2p): direct QUIC session v1 |
| #121 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix(ci): replace verified release alias safely |
| #120 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix(ci): match published checksum entries |
| #119 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | feat(agent): add P2P candidate discovery v1 |
| #118 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | feat(p2p): serverless direct-first control plane v1 |
| #117 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | feat(qualification): production-scale distributed load lab v1 |
| #116 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | feat(qualification): distributed load lab and multi-region chaos v1 |
| #115 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | feat(qualification): hyperscale load and chaos platform v1 |
| #114 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | feat(rental): resource-scoped GPU preemption and quiescence v1 |
| #113 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | feat(gpu-runtime): resource-scoped GPU supervisor v1 |
| #112 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | feat(runtime): durable rental stop and hot presence v1 |
| #111 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | feat(agent-control): persistent QUIC host control channel v1 |
| #110 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | feat(control-gateway): regional persistent QUIC control plane v1 |
| #109 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | feat(control-plane): global architecture foundation for million-host scale |
| #108 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | test(data-plane): close final QUIC abuse qualification gaps |
| #107 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | hardening(data-plane): production qualification and release gate |
| #106 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | feat(agent): bootstrap and package outbound Host workspace tunnel |
| #105 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | feat(data-plane): route workspace streams over outbound Host QUIC |
| #104 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | hardening(edge): bound QUIC transport memory and connection admission |
| #103 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | test(data-plane): add real QUIC replay/reconnect E2E gate |
| #102 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | security(edge): persist replay state across restart |
| #101 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | security(data-plane): bind authorities to selected Edge |
| #100 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | security(edge): atomic bounded authority replay protection |
| #99 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | hardening(edge): make QUIC early-data policy explicit |
| #96 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | feat(edge): authenticated QUIC/TLS data-plane MVP |
| #94 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | architecture: introduce GPUbnb data plane v1 contracts |
| #93 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | reliability: verified release promotion and workspace fault hardening |
| #92 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | reliability: add production qualification gates for Developer Workspace |
| #91 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | ci: verify published Windows Host release on a fresh runner |
| #90 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | ci: retry transient host installer bundle failures |
| #89 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix: make Developer WebSocket browser relay lossless and bounded |
| #88 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix: harden live Developer workspace WebSocket handshakes |
| #87 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix: rebuild Developer workspace tunnel for VS Code burst traffic |
| #86 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix: stop legacy replay auth from dropping concurrent workspace relay traffic |
| #85 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix: remove database activation from repeated workspace frames |
| #84 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix: keep Developer workspace responsive during VS Code startup |
| #82 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix: allow VS Code runtime CSP only inside workspace gateway |
| #80 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix: harden signed artifact upload transport |
| #79 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix: harden GPU rental lifecycle and resource safety |
| #78 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix: acknowledge Developer workspace WebSocket upstream open |
| #77 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | feat: harden job execution leases, fencing and machine release safety |
| #76 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | Harden Developer workspace WebSocket upgrades |
| #75 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | Start billing only after interactive workspace connection |
| #74 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | Fix blank Developer workspace caused by large asset rejection |
| #73 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | Fix Developer workspace opening through the public gateway |
| #72 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | Fix Developer preflight home mount |
| #71 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | Pin the fixed Developer image in agent 0.5.3 |
| #70 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | Fix Developer startup with an isolated loopback proxy |
| #69 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | Fix Developer booking diagnostic race |
| #68 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | Fix Gateway polling rate-limit failures |
| #67 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | Recover orphaned Developer workspace jobs |
| #65 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | Recover workspace preparation lifecycle |
| #64 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | Prewarm workspaces and bill from ready |
| #63 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | Automate renter workspace provisioning |
| #62 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | Stabilize Windows tests and dependency security |
| #61 | fermée | Abandonné auparavant (fermé sans fusion) | Stabilize cross-platform tests and dependency security |
| #60 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix(host-desktop): keep readiness and installer messages truthful |
| #59 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix(host-desktop): detect the installed agent with its real version command |
| #58 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix(api): watchdog for FUNDED/STARTING bookings that never activate |
| #57 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix(api,web): let a renter cancel a never-funded booking blocking new ones |
| #56 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix(web): use the dev-fund bypass instead of real escrow for Developer bookings |
| #55 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | feat(web): add a real Developer Workspace booking button |
| #54 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix(installer): force-kill a hung previous agent before replacing it |
| #53 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix(ci): rebuild host-test-latest release when the agent changes |
| #52 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix(agent): stop print_json crashing the CLI on a real Windows console |
| #51 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | feat(rental): close the gaps in the real Developer Workspace runtime |
| #50 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix(host-desktop): ship the real Windows installer, detect the real service state |
| #49 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix(host-desktop): reconcile real mining/rental state at startup instead of trusting Idle |
| #48 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix(agent): make the Developer workspace's /workspace actually writable |
| #47 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix(agent): recover from a desynced heartbeat counter instead of looping forever |
| #46 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | Secure renter workspace: unified runtime, access policy and renter UI |
| #45 | ouverte | Obsolète : base de juillet à septembre 2026 | [DRAFT] Beta readiness hardening — PHYSICAL TWO-MACHINE VALIDATION PENDING, do not merge |
| #44 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | Validate and fix the first real end-to-end GPU rental |
| #43 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | Add secure GPU Proof rental workspace |
| #42 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | Étape 2.5 — durcir GPUbnb Host avant installation |
| #40 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | Operational owner-pool mining runtime |
| #39 | ouverte | Écarté de l'offre de location : minage | Mining runtime orchestrator v2: emergency-stop and recovery foundation |
| #38 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | Optional idle-mining foundation with rental-first safety |
| #37 | ouverte | Obsolète : base de juillet à septembre 2026 | Introduce centralized machine rental state, gate publishing, and update UI/docs |
| #36 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | Complete Netlify and GPUbnb Host onboarding flow |
| #35 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | Harden final validation workflows |
| #34 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix(host): embarquer un agent Windows autonome dans l’installateur |
| #33 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | docs(audit): documenter les bloqueurs pré-lancement Windows |
| #31 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix(host): fiabiliser le parcours Windows et bloquer les faux succès |
| #30 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | Fix desktop runtime build scripts |
| #29 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | Feature-gate Tauri runtime, improve local agent handling, and tighten web pairing flows |
| #28 | fermée | Abandonné auparavant (fermé sans fusion) | fix(host): fiabiliser l’ouverture du navigateur depuis l’application |
| #27 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | v1: parcours complet de location GPU production-ready |
| #25 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix: activer la connexion du compte dans GPUbnb Host |
| #24 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix: publier une version Windows portable vérifiée |
| #23 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix: télécharger l’installateur Windows en ZIP |
| #22 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix: supprimer la page 404 au téléchargement Host |
| #21 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | fix: rendre GPUbnb Host téléchargeable automatiquement |
| #20 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | feat: professional GPUbnb test-ready experience |
| #19 | fermée | Abandonné auparavant (fermé sans fusion) | feat(downloads): serve GPUbnb Host directly from the site |
| #18 | fermée | Abandonné auparavant (fermé sans fusion) | feat(web): complete UI navigation, host onboarding and Netlify visibility |
| #17 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | Étape 8 — Fondation marketplace professionnelle multi-GPU |
| #16 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | Étape 7 — Onboarding Host professionnel et installateurs multiplateformes |
| #15 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | Étape 6 — Premier test de location GPU de bout en bout |
| #14 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | Étape 5 — Image GPU diagnostic officielle, attestée et vérifiée |
| #13 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | Étape 4 — Host Desktop et fondations sécurisées de location GPU |
| #12 | fermée | Abandonné auparavant (fermé sans fusion) | Abandonnée — orchestration du minage reportée |
| #11 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | Étape 3 — GPUbnb Host Desktop multiplateforme |
| #9 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | Étape 2 — Inventaire matériel et télémétrie GPU sécurisée |
| #8 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | Étape 1 — Signature agent v2 liée au contenu |
| #6 | ouverte | Obsolète : base de juillet à septembre 2026 | Audit Phase 1/2: fix CI-blocking vuln + add GPU agent simulator |
| #5 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | Fix Render runtime configuration and private Redis validation |
| #4 | fusionnée | Déjà dans `main`, donc dans la branche consolidée | Repair CI builds and enforce escrow expiry invariant |
| #3 | fermée | Abandonné auparavant (fermé sans fusion) | Harden security, introduce multi‑identity auth and DB migrations, tighten CI and contract escrow logic |
| #2 | fermée | Abandonné auparavant (fermé sans fusion) | Fix blocking Prisma, Anchor, Docker and CI failures |
| #1 | fermée | Abandonné auparavant (fermé sans fusion) | API: add booking escrow expiry, Supabase public-config, Docker & CI improvements |
