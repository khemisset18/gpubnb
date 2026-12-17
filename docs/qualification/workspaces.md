# Qualification des 29 Workspaces

Base catalogue et moteur de référence `e4738ca17b3210f6df22df7428fe6ec97a844d49`. Les preuves historiques ci-dessous portent sur les versions et environnements de leurs rapports. Le catalogue commercial Open de cette campagne compte zéro espace autorisé. Les colonnes OS, matériel et licences indiquent les résultats sur le profil Open candidat.

## Location

Les identifiants viennent des [manifestes de location](../../apps/api/src/workspace-manifests.ts). Le [catalogue](../../apps/api/src/machine-workspace-catalog.ts) applique les règles historiques de compatibilité et de publication. Les preuves historiques de tests sont détaillées dans [Workspaces Overview](../WORKSPACES_OVERVIEW.md).

| Catalogue | Interface / API historiques | Moteur branché ou candidat | Preuve logicielle | OS | Matériel | Licences | Réservation Open |
|---|---|---|---|---|---|---|---|
| `compute` | Catalogue, réservation, sessions et jobs | Agent batch GPU Proof | Parcours historique de location. Sonde OpenCL CPU autonome dans cette campagne | À faire | À faire | À faire | Refusée |
| `developer` | Interface et API d’ouverture après réservation | code-server via Gateway | Parcours historique via Gateway | À faire | À faire | À faire | Refusée |
| `data` | Interface et API de session | Jupyter Data Science | Pile historique exercée via Gateway | À faire | À faire | À faire | Refusée |
| `ai` | Interface et API de session | Jupyter PyTorch, CUDA historique | GPU réel observé dans le conteneur historique | À faire | À faire | À faire | Refusée |
| `video` | Interface et API de session | FFmpeg NVENC historique | Encodage matériel effectué dans le runtime historique | À faire | À faire | À faire | Refusée |
| `audio` | Interface et API de session | FFmpeg DSP | Filtre loudnorm effectué dans le runtime historique | À faire | À faire | À faire | Refusée |
| `api` | API de session et accès REST/WebSocket | Jupyter Server sans interface | Exécution via noyau Jupyter historique | À faire | À faire | À faire | Refusée |
| `mobile` | Interface et API de session | SDK Android/Gradle historique, outils Debian candidats | Build Gradle historique. APK de ressources Debian vérifié dans cette campagne | À faire | À faire | À faire | Refusée |
| `security-lab` | Interface et API de session | tshark, YARA, radare2 | Analyse défensive de fichiers exercée dans le runtime historique | À faire | À faire | À faire | Refusée |
| `cloud-desktop` | Carte et compatibilité via API | Webtop/Selkies candidat | Préparation et essai historique, qualification de location en attente | À faire | À faire | À faire | Refusée |
| `creator` | Carte et compatibilité via API | Webtop/Selkies et Blender candidat | Préparation et essai historique, qualification de location en attente | À faire | À faire | À faire | Refusée |
| `cad` | Carte et compatibilité via API | Webtop/Selkies et FreeCAD candidat | Préparation et essai historique, qualification de location en attente | À faire | À faire | À faire | Refusée |
| `gaming` | Carte expérimentale et compatibilité via API | Webtop/Selkies, bureau sans Steam | Test de démarrage du candidat, parcours de jeu à qualifier | À faire | À faire | À faire | Refusée |

## Exécution de bout en bout (campagne du 13 décembre 2026)

[`workspace_runtime_e2e.py`](../../agent/qualification/workspace_runtime_e2e.py) lance un Workspace par le code de l’agent (`GatewaySupervisor._start_runtime` puis `_stop_runtime`), sur un vrai Docker :

- vérifie la porte d’image admise de l’agent (le digest admis passe, tout autre digest est refusé) ;
- télécharge l’image et le proxy par digest, puis contrôle les `RepoDigests` ;
- démarre le conteneur durci et attend la santé à travers le proxy loopback ;
- relève le durcissement effectif (`docker inspect` : racine en lecture seule, `CapDrop ALL`, `no-new-privileges`, 512 processus, réseau `--internal` seul, aucun port publié ni périphérique) et vérifie l’absence de sortie directe vers Internet ;
- exécute une charge réelle dans un noyau Jupyter via le proxy, puis arrête et vérifie qu’il ne reste ni conteneur, ni volume, ni réseau de session.

Le seul élément remplacé est la garde anti-minage Windows, par un contrôle des processus Linux.

Le protocole Jupyter du harnais a été exécuté dans cette session contre JupyterLab 4.4.10 / jupyter_server 2.21.2 réels :

- `data`, avec la protection XSRF de Lab : sortie `332833500` ;
- `api`, en serveur sans interface : sortie `332833500` ;
- un POST sans jeton XSRF est refusé en 403 et une cellule en erreur est détectée.

Le parcours complet avec les images épinglées ne peut pas tourner dans la session : `quay.io` et le stockage des couches GHCR (`pkg-containers.githubusercontent.com`) y sont refusés par le proxy. Le workflow [`workspace-runtime-e2e.yml`](../../.github/workflows/workspace-runtime-e2e.yml) l’a exécuté sur des runners GitHub Ubuntu 24.04 (CPU, sans GPU) au commit `5b944af775b3e259d14812002688ffa720ad1265`. Les trois Workspaces réussissent ([exécution](https://github.com/khemisset18/gpubnb/actions/runs/49150916020)) :

| Workspace | Démarrage et santé | Charge exécutée via le proxy | Résultat |
|---|---|---|---|
| `api` ([job](https://github.com/khemisset18/gpubnb/actions/runs/49150916020/job/151197347715)) | 2,6 s, serveur Jupyter sans interface | `sum(i*i)` → `332833500` | Réussi |
| `data` ([job](https://github.com/khemisset18/gpubnb/actions/runs/49150916020/job/151197347608)) | 6,8 s, JupyterLab avec XSRF | pandas → `332833500` | Réussi |
| `audio` ([job](https://github.com/khemisset18/gpubnb/actions/runs/49150916020/job/151197347297)) | 2,1 s | FFmpeg `loudnorm` sur une sinusoïde → `loudnorm_ok` | Réussi |

Les trois jobs relèvent les mêmes contrôles :

- **Porte d’image admise.** Le digest `sha256:20cbe280…3dc4` est accepté et tout autre digest est refusé.
- **Images.** L’image Jupyter et le proxy `gpubnb-developer@sha256:bd99f5f1…8bc4` sont téléchargés par digest, et leurs `RepoDigests` sont vérifiés.
- **Durcissement effectif.** Racine en lecture seule, `CapDrop ALL`, `no-new-privileges`, 512 processus, 4 Gio, 2 CPU. Le seul réseau est `--internal`, sans port publié ni périphérique.
- **Réseau.** Aucune sortie directe vers Internet.
- **Arrêt.** Il ne reste ni conteneur, ni volume, ni réseau de session.

Ces essais qualifient le parcours logiciel sur CPU. L’OS GPUbnb, le matériel loué et les licences de l’image Jupyter restent à qualifier.

Le parcours est vert sur chaque commit poussé depuis, sauf sur `6d11c48` : la job `audio` y est restée bloquée 28 minutes, jusqu’au délai de la job ([job](https://github.com/khemisset18/gpubnb/actions/runs/49154814001/job/151209759043)). Image téléchargée, conteneur durci et sans sortie directe, mais aucune réponse du noyau à l’exécution. L’échéance de 240 s du harnais n’était jamais vérifiée, car `ws.recv()` répond lui-même aux pings du serveur Jupyter et reste bloqué tant que le noyau se tait. Ce comportement est reproduit dans la session contre jupyter_server 2.21.2 avec des pings toutes les 3 s.

Le harnais lit désormais trame par trame avec l’échéance comme délai du socket. Il échoue avec `kernel_execute_timeout` ou `kernel_dead` / `kernel_restarting`, joint les journaux du conteneur et arrête la session. Les quatre cas ont été rejoués contre le serveur réel : calcul, cellule en erreur, noyau muet et noyau qui meurt.

Sur `084fb3e`, `api` et `data` réussissent ; `audio` échoue en 240 s au lieu de bloquer ([job](https://github.com/khemisset18/gpubnb/actions/runs/49158373519/job/151221170917)). Le noyau démarre et répond aux `kernel_info_request` du serveur, mais aucun message n’arrive pour la requête d’exécution. Trois hypothèses ont été écartées :

- **Requête précoce.** jupyter_server 2.21.0 attend son propre échange `kernel_info` avant de traiter les messages du client, selon le code de cette version téléchargé depuis PyPI.
- **Relais.** Le relais de l’agent est un `pipe` TCP Node.
- **FFmpeg.** Il hérite d’une entrée standard fermée, et son exécution est bornée à 120 s dans la sonde.

Le harnais attend maintenant, comme JupyterLab, la réponse à sa propre `kernel_info_request` avant d’exécuter. En cas d’échéance, il relève l’état du noyau par l’API REST, la trace des messages reçus et la liste des processus du conteneur. La cause reste à établir : `audio` est réussi sur cinq commits, et a échoué sur les deux derniers avant ce changement.

| Workspaces | Blocage de l’exécution de bout en bout | Preuve |
|---|---|---|
| `api`, `data`, `audio` | Parcours logiciel réussi sur CPU (ci-dessus). Restent l’OS GPUbnb, le matériel loué et le rapport de licences de l’image `quay.io/jupyter/datascience-notebook` par digest | [Exécution CI](https://github.com/khemisset18/gpubnb/actions/runs/49150916020) |
| `developer` | Le lancement historique ajoute toujours `--gpus=device=0` (ou `/dev/dri`) : aucun démarrage sur hôte sans GPU | `gpu_passthrough_flags` dans [`runner.py`](../../agent/gpubnb_agent/runner.py) |
| `compute`, `ai`, `video` | GPU NVIDIA requis (`official_gpu_diagnostic_supports_nvidia_only`, `--gpus`, NVENC) ; aucun GPU dans les environnements disponibles | [`runtime_images.py`](../../agent/gpubnb_agent/runtime_images.py), [`workspace_gateway.py`](../../agent/gpubnb_agent/workspace_gateway.py) |
| `mobile`, `security-lab`, `cloud-desktop`, `creator`, `cad`, `gaming` | Le digest épinglé désigne une image construite localement et jamais publiée : aucun hôte ne peut l’obtenir. Il faut une image construite en CI avec provenance et SBOM, publiée par digest, avant toute admission ou exécution | `PINNED_*_IMAGE` sans registre dans [`workspace_gateway.py`](../../agent/gpubnb_agent/workspace_gateway.py) |

La réservation Open reste refusée pour les 29 identifiants : le [registre d’admission](admission.md) est vide tant qu’aucune combinaison matériel, pilote, moteur, image et licences n’est qualifiée sur preuve.

## AgentOS

Les identifiants viennent du [catalogue AgentOS](../../apps/api/src/agentos-catalogue.ts). L’[interface pilote](../../apps/web/agentos.js) et l’[API des espaces](../../apps/api/src/agentos-workspace-routes.ts) sont complétées par les moteurs de la [qualification AgentOS de novembre](../AGENTOS_QUALIFICATION_2026-11-29.md). Les lignes de cette section décrivent des pilotes AgentOS dont le déploiement Open reste bloqué.

| Catalogue | Interface / API pilotes | Moteur branché ou candidat | Preuve logicielle | OS | Matériel | Licences | Réservation Open |
|---|---|---|---|---|---|---|---|
| `missions` | Fiches, offres et conversations | Workflow de collaboration et PostgreSQL | Offres, attribution, livraison et acceptation | À faire | À faire | À faire | Refusée |
| `code` | Fiches, liens vers sessions et ordres locaux | Gateway Developer, exécution locale bornée | Accès délégué à une session existante | À faire | À faire | À faire | Refusée |
| `browser` | Fiches et lecture HTTPS | Lecteur limité et sandbox Chromium de test | Lecture autorisée avec transport de test ; sandbox exercée en CI historique | À faire | À faire | À faire | Refusée |
| `memory` | Notes, recherche | PostgreSQL, recherche vectorielle et modèles locaux | Embeddings CPU et recherche depuis Chromium | À faire | À faire | À faire | Refusée |
| `skills` | Gestion de fiches et exécution locale | Opérations déterministes et quotas | Opérations, limites et permissions éprouvées | À faire | À faire | À faire | Refusée |
| `evolution` | Fiches et évaluations | Moteur d’évaluation locale | Cas déterministes et score vérifié | À faire | À faire | À faire | Refusée |
| `training` | Suivi de fiches et lien vers sessions AI | Accès aux sessions et métriques existantes | Pipeline d’entraînement à réaliser | À faire | À faire | À faire | Refusée |
| `multiagent` | Rôles, consentements et dépendances | Orchestrateur DAG et baux | Lancements, dépendances, tentatives et reprise exercés | À faire | À faire | À faire | Refusée |
| `files` | Fichiers et transferts | Blocs PostgreSQL avec SHA-256 | Reprise, quotas et purge vérifiés | À faire | À faire | À faire | Refusée |
| `automation` | Calendriers et déclencheurs | Planificateur et webhooks authentifiés | Exécution persistée et rejeux idempotents | À faire | À faire | À faire | Refusée |
| `models` | Profils et essais | Connecteur local llama.cpp | Inférence CPU réelle via l’API et Chromium | À faire | À faire | À faire | Refusée |
| `tools` | Connecteurs, secrets et délégations | Lecteur HTTPS, stockage chiffré et quotas | Parcours Chromium avec fournisseur de test | À faire | À faire | À faire | Refusée |
| `compute` | Sessions et métriques | Gateway et moteur de location existants | Lecture déléguée, allocation physique Open à vérifier | À faire | À faire | À faire | Refusée |
| `observability` | Mesures et événements | Mesures de session et journaux persistés | Données persistées, corrélation de traces en attente | À faire | À faire | À faire | Refusée |
| `deploy` | Versions et actions locales | Moteur de publications locales privées | Activation, invocation et retour de version testés | À faire | À faire | À faire | Refusée |
| `budgets` | Quotas et permissions des agents | Contrôles serveur, scopes et révocation | Limites d’usage et révocation testées, budget monétaire à réaliser | À faire | À faire | À faire | Refusée |
