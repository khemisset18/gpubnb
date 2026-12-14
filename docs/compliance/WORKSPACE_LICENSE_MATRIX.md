# Workspaces · matrice des licences

## 13 Workspaces de location

Les images d'exécution sont épinglées dans `agent/gpubnb_agent/runtime_images.py`. Les six images sans empreinte publiée ont été reconstruites depuis leur Dockerfile, sans publication, par le workflow « Workspace licence inventory » : run 49164164236, commit `1510844e`, 13 décembre 2026. Pour chacune, le workflow a exporté le système de fichiers et produit un SBOM syft et l'inventaire dpkg (`scripts/os-sbom-compare.mjs`). Les artefacts du run contiennent les listes complètes.

| Workspace | Image | Contenu mesuré | Problème | Décision |
|---|---|---|---|---|
| developer | ghcr.io/khemisset18/gpubnb-developer@sha256:bd99f5f1… (code-server 4.130.0, Ubuntu) | non mesuré dans ce run | Couches non inventoriées | UNKNOWN |
| compute | ghcr.io/khemisset18/gpu-proof-workspace@sha256:8ac92e95… (FROM nvidia/cuda 13.0.1) | — | EULA CUDA : location et modification interdites | **DENIED** |
| data, video, audio, api | quay.io/jupyter/datascience-notebook@sha256:20cbe280… | non mesuré (quay.io inaccessible d'ici) | conda-forge non inventorié ; FFmpeg aux options inconnues | UNKNOWN |
| ai | quay.io/jupyter/pytorch-notebook@sha256:de7e7da7… (CUDA 12) | — | Bibliothèques CUDA | **DENIED** |
| mobile | gpubnb-mobile-workspace@sha256:93c5903b… (local) | 256 paquets dpkg (tous `main`, 2 sans copyright), **1 566 composants Maven** (SDK Android, Gradle), 1 349 composants sans licence déclarée | Licence du SDK Android : redistribution interdite (3.4), usage limité (3.1) | **DENIED** |
| mobile (open tools) | `workspaces/mobile/Dockerfile.open-tools` (debian:trixie-slim) | **295 paquets dpkg, tous dans `main`, aucun sans copyright**, 66 copyrights en texte libre, 4 composants Maven | Image non publiée ; base `debian:trixie-slim` par tag ; textes libres à lire | UNKNOWN : meilleure candidate, à épingler, publier et lire |
| security-lab | gpubnb-security-lab-workspace@sha256:c7e64763… (FROM developer) | 297 paquets dpkg (`main`, 2 sans copyright, 92 en texte libre), 71 modules Go, 8 npm, 4 NuGet, 3 PyPI ; 90 composants sans licence déclarée | Hérite de l'image developer ; outils hors paquets | UNKNOWN |
| cloud-desktop | gpubnb-cloud-desktop-workspace@sha256:c3d3cba6… (linuxserver/webtop, base Ubuntu) | 741 paquets dpkg, **dont 1 non-free (`i965-va-driver-shaders`)**, 4 sans copyright, 187 en texte libre ; 973 modules Go, 102 PyPI ; 1 068 composants sans licence déclarée | Paquet non libre ; contenu non inventorié | **DENIED** (paquet hors `main`) |
| gaming | gpubnb-gaming-workspace@sha256:4b2dda2b… (webtop) | identique à cloud-desktop | idem | **DENIED** |
| creator | gpubnb-creator-workspace@sha256:b17566e9… (webtop + Blender) | 879 paquets dpkg, dont 1 non-free ; 1 071 composants sans licence déclarée | idem | **DENIED** |
| cad | gpubnb-cad-workspace@sha256:f6f4d0c7… (webtop + FreeCAD) | 935 paquets dpkg, dont 1 non-free ; 1 077 composants sans licence déclarée | idem | **DENIED** |

### Reconstruction proposée (non publiée)

- **Bureaux** (cloud-desktop, creator, cad, gaming) : une base `debian:trixie-slim` épinglée, avec Xfce, TigerVNC (GPL-2.0), noVNC (MPL-2.0) et websockify (LGPL-3.0) de Debian main. Ajouter Blender (GPL-2.0+) pour creator et FreeCAD (LGPL-2.1+) pour cad. Une telle image peut passer l'inventaire dpkg sans paquet hors `main`, et sa source correspondante reste à publier.
- **Compute** : Debian main avec Mesa Rusticl, PoCL, clinfo et python3-pyopencl. Cela suppose d'avoir levé B-05 (licence Mesa).
- **Mobile** : `Dockerfile.open-tools`, déjà validé en CI par la signature d'un APK lors de la campagne précédente.
- La publication d'une image (GHCR ou registre OCI auto-hébergé, par exemple distribution/distribution sous Apache-2.0) est une décision de mise en production : elle n'est pas prise ici.

## 16 espaces AgentOS

Espaces : missions, code, browser, memory, skills, evolution, training, multiagent, files, automation, models, tools, compute, observability, deploy, budgets (`apps/api/src/agentos-access.ts`). Ils s'exécutent dans `sandbox/agentos` :

| Élément | État | Décision |
|---|---|---|
| Image de base `node:22-bookworm-slim` | tag mobile, non épinglé | UNKNOWN |
| Image `mcr.microsoft.com/playwright:v1.64.1-noble` (espace browser) | tag mobile ; navigateurs embarqués non inventoriés ; la licence Apache-2.0 de Playwright (`45873d00a0dd`) ne couvre pas les navigateurs | UNKNOWN |
| Modèles (espace models) | registre fourni par l'opérateur, vide | aucun modèle qualifié (AI_MODEL_LICENSE_MATRIX.md) |
| Connecteurs | profils fournis par l'opérateur (`agentos-connectors.ts`), aucun intégré | sans objet tant qu'aucun n'est configuré ; chaque service relève d'EXTERNAL_SERVICE_DEPENDENCIES.md |
| Paquets npm de l'API qui sert AgentOS | qualifiés (236 ALLOWED) | ALLOWED |

Aucun espace AgentOS n'est donc admissible dans l'offre Zero Royalty tant que les deux images de base ne sont pas épinglées et inventoriées.
