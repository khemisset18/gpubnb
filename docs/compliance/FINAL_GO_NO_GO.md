# Décision finale · offre commerciale Zero Royalty

**Décision : NO-GO.** Plusieurs conditions essentielles sont refusées par les textes, ou restent inconnues faute de lecture, de source ou d'essai.

Les scripts du dépôt établissent les constats ci-dessous et les tests les vérifient. Les textes sont stockés sous `compliance/evidence/` et cités par leur empreinte. Ce document ne donne pas de taux de conformité : il suffit d'un composant refusé dans une combinaison pour refuser la combinaison.

## Décision par périmètre

| Périmètre | Décision | Motif | Référence |
|---|---|---|---|
| GPU NVIDIA (pilote propriétaire, GSP, CUDA) | **Refusé** | La licence interdit la location et l'hébergement commercial ; GeForce est exclu du datacenter | B-01 · `d088d505751b`, `bc5225a57f49`, `ad6f5853fba0` |
| GPU NVIDIA avec nouveau/NVK | **Refusé** | Le firmware GSP est requis depuis Turing et sa licence interdit la location | B-01 · `bc5225a57f49` |
| GPU AMD | **Refusé dans le profil strict** | Firmware binaire sans droit de modification ; il ne serait admissible que si le propriétaire crée un profil d'exception | B-02 · `572872598565` |
| GPU Intel récents (GuC/HuC requis) | **Refusé dans le profil strict** | Même motif | B-02 · `8542aeabf276`, `26b3c946f1f3` |
| iGPU Intel Gen9 à Gen12 sans GuC | **Inconnu** | Seule voie sans firmware sur le papier ; jamais essayée sur du matériel | B-03 |
| GPUbnb OS Open (ISO) | **Inconnu** | 290 paquets, tous dans `main` et tous avec copyright ; aucun n'a d'empreinte, 203 ont des licences non SPDX et 72 sources GPL ne sont pas publiées | B-04, B-05, B-18 |
| Virtualisation KVM/QEMU/VFIO | **Inconnu** | Le noyau est GPL-2.0 ; la licence de QEMU n'est pas encore lue ; libvirt est absent de l'ISO | B-05 |
| Docker Engine (moby) dans l'ISO | **Inconnu** | moby est sous Apache-2.0 (`7c87873291f2`), mais le paquet Debian `docker.io` cite des licences non SPDX | B-18 |
| Docker Desktop (agent Windows) | **Refusé** | La licence est payante au-delà de 250 salariés ou de 10 M$ de chiffre d'affaires | B-11 · `44c39c5e346d` |
| Location Windows | **Exclue** | Hors de l'offre ; seul GPUbnb OS (Linux) est prévu | B-11 |
| Host Desktop : installeurs Windows et macOS signés | **Refusé** | Les certificats de signature et la notarisation sont payants | B-12 |
| Host Desktop : dépendances Rust et npm | **Autorisé (composants)** | 459 crates et 3 paquets npm d'exécution, licences lues dans les archives, notices livrées dans le bundle | LICENSE_AUDIT.md |
| Mineurs | **Refusé** | lolMiner est fermé et prélève des frais ; XMRig officiel impose une donation minimale de 1 % | B-10 · `b505355c4ec2`, `43db798a411d` |
| Workspaces compute et ai | **Refusé** | CUDA | B-06 |
| Workspace mobile (SDK Google) | **Refusé** | La licence du SDK Android interdit la redistribution | B-07 · `3013df6b7133` |
| Workspaces cloud-desktop, gaming, creator, cad | **Refusé** | Un paquet non-free (`i965-va-driver-shaders`) et plus de 1 000 composants sans licence déclarée | WORKSPACE_LICENSE_MATRIX.md |
| Workspaces developer, data, video, audio, api, security-lab | **Inconnu** | Contenu non inventorié (conda-forge, Ubuntu) ; options de compilation de FFmpeg inconnues | B-08 |
| Workspace mobile-open-tools | **Inconnu** | Meilleure candidate (295 paquets Debian main, tous avec copyright), mais ni épinglée ni publiée | B-07, B-09 |
| AgentOS (16 espaces) | **Inconnu** | Images de base `node:22` et Playwright référencées par tag ; aucun modèle qualifié | WORKSPACE_LICENSE_MATRIX.md, AI_MODEL_LICENSE_MATRIX.md |
| Codecs | **Inconnu** | AV1 et VP9 relèvent de licences de brevets gratuites (`20678ab10402`, `cc3273e0694e`) ; Opus n'est pas lu ; H.264, HEVC et AAC sont exclus | CODEC_PATENT_RISK.md |
| API et passerelle de contrôle | **Autorisé (composants)** | 236 paquets npm et 184 crates qualifiés | LICENSE_AUDIT.md |
| Services externes | **Inconnu** | Conditions de Supabase, Netlify, des RPC Solana, de GitHub, de quay.io et de Docker Hub non lues | B-15 |
| Code propre à GPUbnb | **Inconnu** | Aucune licence déclarée ; un second contributeur sans accord archivé | B-14 |

## Ce que l'offre fait aujourd'hui

`apps/api/admission/registry.json` active le mode `zero-royalty` avec une liste vide de combinaisons. Toute réservation payante est donc refusée (`no_zero_royalty_combination`), et tout lancement aussi (`image_not_in_zero_royalty_combination`).

**Si cette branche est fusionnée, aucune réservation payante n'est plus possible** tant qu'aucune combinaison n'est qualifiée. C'est l'effet voulu d'un NO-GO. Rien n'est fusionné ni déployé.

## Conditions d'un GO, toutes à remplir

1. **Une combinaison complète et testée sur du matériel réel** : matériel, firmware, pilote, système, moteur, image, modèles, codecs et virtualisation, pour l'usage `commercial-rental`. Chaque composant doit être ALLOWED à son empreinte exacte, et le registre d'admission doit citer le SHA-256 de `compliance/license-registry.json`. La CI le vérifie.
2. **Le choix du propriétaire sur le firmware (B-02)**. Sans exception, seuls les iGPU Intel sans GuC restent possibles, et ils n'ont pas été essayés (B-03).
3. **Une ISO reproductible et complète (B-04, B-18)** : miroir daté, empreinte de chaque `.deb`, image source publiée, lecture des 203 fichiers copyright non SPDX.
4. **Au moins une image Workspace reconstruite sur Debian main**, épinglée par empreinte, inventoriée sans paquet non libre, avec ses sources et ses notices, puis publiée sur décision du propriétaire (B-08, B-09).
5. **La lecture des sources restées inaccessibles (B-13)** et des conditions des services externes (B-15).
6. **Les décisions du propriétaire** sur la licence du code GPUbnb et l'accord du second contributeur (B-14).
7. **Une CI complète au vert sur un commit stable**, y compris le test E2E « audio » (B-17).
