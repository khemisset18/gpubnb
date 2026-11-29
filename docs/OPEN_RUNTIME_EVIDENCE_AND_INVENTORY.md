# Qualification et inventaire — étape 2
Périmètre : candidat #437, pas un contrôle de production. Aucun achat ni service payant ajouté.

## Exécution locale sans téléchargement
Depuis la racine, avec Node déjà installé :
`node scripts/open-runtime-inventory.mjs > npm-license-inventory.json`.
Lit les trois lockfiles existants sans réseau, sans installation, sans exécuter les dépendances. Les licences déclarées, empreintes et entrées manquantes sont des indices, pas des approbations. L'inventaire ne couvre pas les paquets OS, Python/Rust/Go, firmwares, images OCI, poids IA, codecs, SDK, services ni les logiciels du client.

État constaté sur b6522840 : racine et API, chacune 233 entrées, 31 sans licence déclarée, 0 sans intégrité. Ces deux lockfiles se recouvrent, ne pas additionner comme composants uniques. Host Desktop : 78 entrées, aucune licence déclarée manquante ni intégrité manquante. `rpc-websockets@9.3.9` déclare LGPL-3.0-only, à examiner avec les conditions de distribution ; ce n'est pas une redevance automatique.

## Module de preuve signé
`apps/api/src/open-runtime-evidence.ts` vérifie hors ligne une signature Ed25519 sur les octets du dossier, son périmètre (famille, Workspace, machine, GPU, configuration, artefact et politique), les preuves requises, leur empreinte, expiration (maximum 30 jours) et révocation. Même un dossier valide retourne commercialAuthorized=false. Les clés, identités, liste des preuves et révocations doivent provenir d'une autorité serveur indépendante. Ce module n'est pas branché à la réservation ; aucune preuve fournisseur auto-déclarée ne vaut qualification. Les empreintes ne vérifient pas le contenu juridique ou matériel des rapports. Aucun jeu de clés de production n'est créé.

Les tests API existants découvriront les deux fichiers de tests sans nouveau workflow ni dépendance.

## Sources et décisions
- Moby Apache-2.0 : https://github.com/moby/moby/blob/master/LICENSE ; noyau Linux GPL-2.0-only : https://docs.kernel.org/process/license-rules.html . Notices, sources et obligations de distribution à satisfaire pour chaque build.
- NVK/Zink Turing : https://docs.mesa3d.org/drivers/nvk.html ; chaque firmware et sa licence WHENCE : https://gitlab.com/kernel-firmware/linux-firmware . Aucune approbation par marque.
- llama.cpp MIT : https://github.com/ggml-org/llama.cpp/blob/master/LICENSE ; poids et datasets restent distincts.
- Mobile : le Dockerfile historique accepte automatiquement les conditions du SDK Google ; ne pas assimiler ces binaires à AOSP. Ne pas redistribuer dans le candidat avant examen des droits. Conserver les tests historiques, construire un nouveau profil AOSP séparé.
- AgentOS : les images node et Playwright actuelles sont des tags, pas des digests ; épinglage et SBOM à produire avant qualification commerciale. Les résultats CI ne sont pas une preuve de droit.
- Gaming : client libre de choisir un lanceur autorisé dans son espace ; aucune redistribution Steam ni de jeux par GPUbnb. Les conditions des utilisateurs et éditeurs restent applicables.
- Aucun modèle de langage payant, API externe payante ou achat de licence n'est nécessaire pour ces contrôles. Les coûts d'exploitation et de paiement et les obligations légales ne disparaissent pas.
