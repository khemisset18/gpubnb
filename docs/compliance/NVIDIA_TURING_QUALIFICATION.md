# Qualification NVIDIA Turing (GTX 1660) pour GPUbnb Zero Royalty

Mise à jour : 14 décembre 2026. Chantier NVIDIA, PR #443 (basée sur #440). Chaque constat cite une preuve de `compliance/evidence/` par le début de son SHA-256.

## 1. Réponse courte

**La GTX 1660 ne peut pas être louée dans l'offre Zero Royalty avec la pile ouverte, en l'état du texte de licence lu.** Ce n'est pas le GSP seul qui bloque : sur Turing, **tout** calcul GPU exige un firmware signé par NVIDIA, avec ou sans GSP, et tous ces fichiers sont sous la même licence, `LICENCE.nvidia`, qui contient « No Rental ».

| Mode nouveau | Calcul GPU | Firmware NVIDIA chargé | Licence | Location Zero Royalty |
|---|---|---|---|---|
| Sans aucun firmware NVIDIA | **Non** : `gr: firmware unavailable`, aucun canal 3D/calcul, NVK refuse la carte. Affichage seul | aucun | noyau GPL-2.0, Mesa MIT | licence propre, mais rien à louer |
| Firmware signé, sans GSP (`NvGspRm=0`) | Oui, **aux horloges de démarrage** (pas de reclocking sur TU116 sans GSP) | 22 fichiers `nvidia/tu116/{acr,gr,sec2,nvdec}` | `LICENCE.nvidia` | **Refusée** (« No Rental ») |
| GSP (`NvGspRm=1`, défaut du noyau actuel) | Oui, horloges complètes | images GSP-RM 570.144 ou 535.113.01 et leurs chargeurs | `LICENCE.nvidia` | **Refusée** (« No Rental ») |

Le blocage tient à **un seul composant juridique** : `LICENCE.nvidia`. Le pilote noyau (nouveau, GPL-2.0), Vulkan (NVK, MIT), OpenCL (Rusticl, MIT), IREE (Apache-2.0) et CubeCL (MIT/Apache-2.0) sont tous utilisables commercialement ; CUDA, le pilote propriétaire et vGPU ne sont pas nécessaires.

Toute la gamme NVIDIA n'est pas exclue (section 5) : les Kepler et Maxwell 1 (GM107/GM108) font du calcul avec un microcode écrit par nouveau, sans aucun fichier NVIDIA.

## 2. Ce que le code exige (sources épinglées)

Noyau Linux v7.4-rc7, commit `0c2bc7e77f8a`, `drivers/gpu/drm/nouveau/nvkm` :

- **Moteur graphique et de calcul de Turing** (`engine/gr/tu102.c`, `fbc51944c095`) :
  `{ 0, gm200_gr_load, &tu102_gr, &gp108_gr_fecs_acr, &gp108_gr_gpccs_acr }, { -1, gm200_gr_nofw }`.
  Sans fichier, `gm200_gr_nofw` (`engine/gr/gm200.c`, `45e36f384792`) écrit « firmware unavailable » et renvoie `-ENODEV` : pas de PGRAPH, donc ni Vulkan ni OpenCL. Les microcontrôleurs FECS/GPCCS de Turing n'acceptent que du code signé par NVIDIA (démarrage sécurisé ACR) : un microcode libre ne peut pas y être chargé, et contourner la signature serait illégal.
- **GSP de TU116** (`subdev/gsp/tu116.c`, `3e280f44490c`) : versions 570.144 et 535.113.01, sinon `gv100_gsp_nofw` (mode sans GSP). `NvGspRm` vaut `true` par défaut (`subdev/gsp/tu102.c:461`, `015da835fd19`).
- **Pas de reclocking sans GSP** : la liste des sous-systèmes de TU116 n'a pas d'entrée `clk` (`engine/device/base.c`, `0843a6bbb781`). Sans GSP, la carte reste aux horloges du VBIOS au démarrage.
- **Contre-exemple Maxwell 1** (`engine/gr/gm107.c`, `82e3f794c8a8`) : `{ -1, gf100_gr_load, &gm107_gr }, { -1, gf100_gr_nofw, &gm107_gr }` ; `gf100_gr_nofw` (`engine/gr/gf100.c`, `dbf3d62b04a0`) bascule sur le microcode compilé dans le module (`fuc/hubgm107.fuc5.h`, MIT). Kepler (gk104, gk110, gk208) suit le même schéma.

Mesa 26.2.8 (`docs/drivers/nvk.rst`, `e4ba633260a3`) : NVK prend en charge Kepler à Ada et Blackwell grand public, conforme Vulkan 1.4 sur Turing, noyau 6.6 ou plus. NVK refuse un périphérique sans moteur 3D (`nvk_physical_device.c`, `9b08c775bcf3`). Rusticl accepte `nouveau` et `zink` (sur NVK).

## 3. Firmwares de la GTX 1660 et licence

linux-firmware, commit `bccca66f`, WHENCE (`caca232b7d04`) : la section nouveau se termine par une seule ligne `Licence: Redistributable. See LICENCE.nvidia for details`, qui couvre tous les fichiers `nvidia/*`, dont :

- sans GSP : `nvidia/tu116/acr/{bl,ucode_ahesasc,ucode_asb,ucode_unload,unload_bl}.bin`, `gr/{fecs,gpccs}_{bl,data,inst,sig}.bin`, `gr/sw_{bundle_init,ctx,method_init,nonctx,veid_bundle_init}.bin`, `nvdec/scrubber.bin`, `sec2/{desc,image,sig}.bin` ;
- GSP : `nvidia/tu116/gsp/booter_{load,unload}-{570.144,535.113.01}.bin`, et les liens vers `tu102/gsp/{bootloader,gen_bootloader,gsp}-*.bin`.

`LICENCE.nvidia` (`bc5225a57f49`), lue en entier :

| Clause | Texte | Effet pour GPUbnb |
|---|---|---|
| 2.1.1 Rights | « solely for Customer's use within Customer's Enterprise » | usage limité à l'hôte lui-même |
| 2.1.2 Open Source Exception | redistribution « solely for use on operating systems distributed under the terms of an OSI-approved open source license », binaires non modifiés, licence jointe | GPUbnb OS peut **distribuer** les fichiers |
| 2.1.3 No Rental | « Customer may not rent or lease the SOFTWARE to someone else. » | **location refusée** |
| 2.1.3 Usage | seulement sur des processeurs conçus et vendus ou licenciés par NVIDIA | sans effet (carte NVIDIA) |
| Redevance, contrat, autorisation | aucune | — |

Lecture : la licence n'impose ni redevance ni contrat, et elle ne cite ni l'hébergement ni le datacenter (au contraire du pilote propriétaire, section 2.8 de sa licence). Elle interdit en revanche de louer le logiciel à autrui et limite son usage à l'entreprise du client. Louer du temps de calcul sur une carte dont ce firmware s'exécute est, au minimum, un risque que le profil Zero Royalty refuse : un droit non accordé explicitement est un refus. Seul un avis juridique écrit pourrait conclure que la location d'un service de calcul n'est pas une location du logiciel ; ce document ne le présume pas (décision D-8 ci-dessous).

## 4. Pile ouverte qui remplace CUDA sur Turing

Si le firmware était admissible, rien d'autre ne bloquerait :

| Couche | Composant | Licence | État |
|---|---|---|---|
| Noyau | nouveau, KVM, VFIO | GPL-2.0 | ALLOWED (registre) |
| Vulkan | Mesa NVK | MIT | conforme Vulkan 1.4 sur Turing |
| OpenCL | Rusticl (nouveau, ou Zink sur NVK), PoCL en référence | MIT | à mesurer sur la carte |
| Calcul | IREE (Vulkan HAL), CubeCL (wgpu/Vulkan) | Apache-2.0 WITH LLVM-exception ; MIT OR Apache-2.0 | vérifiés en CI sur lavapipe |
| Virtualisation | QEMU + VFIO, carte entière | GPL-2.0 | sans vGPU ni licence |

Limites techniques connues pour TU116 : pas de matrices coopératives efficaces (`is_tu11x` dans NVK), file de transfert dépendante du GSP, et horloges de démarrage sans GSP. Le banc mesure l'écart.

## 5. Voies légales qui restent ouvertes

1. **GPU NVIDIA Kepler et Maxwell 1 (GM107, GM108)** : calcul sans aucun fichier NVIDIA (microcode MIT de nouveau), NVK conforme. Candidats même au profil strict, à qualifier sur matériel ; intérêt commercial faible (cartes anciennes, Vulkan 1.3, reclocking expérimental).
2. **Avis juridique sur « No Rental »** (D-8, **refusé le 14 décembre 2026 : aucun budget**) : si un juriste conclut par écrit que la location de temps de calcul n'est pas une location du firmware et que l'hôte reste « Customer » dans son entreprise, un profil `OPEN_ZERO_ROYALTY_FW_R2` pourrait admettre `LICENCE.nvidia` pour le seul usage `commercial-rental` de l'hôte. C'est une dépense à approuver.
3. **Changement de licence public par NVIDIA** : une nouvelle version de `LICENCE.nvidia` dans linux-firmware s'appliquerait à tous, sans autorisation individuelle. Le registre la relirait automatiquement (empreinte épinglée).
4. **AMD et Intel** : la voie FW_R1 (D-1) reste la plus courte vers un GO, sans changement.

Il n'existe aucun firmware libre pour les GPU NVIDIA Maxwell 2 et suivants, et aucun projet expérimental ne peut en produire : la signature est vérifiée par le matériel.

## 6. Banc de qualification et essais physiques

- Banc : `gpubnb-os/gpu-bench/bench/gpubnb_gpu_bench.py`. Il teste les trois modes du tableau 1 sur la même carte, relève les fichiers de firmware réellement lus par le noyau (journal du chargeur de firmware) avec leur SHA-256, et calcule pour chaque mode un verdict technique et un verdict de licence. Il ne déclare jamais une configuration qualifiée.
- ISO de test : `gpubnb-os/gpu-bench/live/`, Debian trixie. Elle contient `firmware-nvidia-graphics` (non-free-firmware) **pour l'essai seulement** : c'est un usage interne permis par 2.1.1, et la redistribution est permise par 2.1.2. Elle n'est ni GPUbnb OS Open ni une offre.
- CI : `.github/workflows/gpu-bench-iso.yml` construit l'ISO, la démarre en QEMU sans GPU et vérifie que le rapport arrive sur la clé USB émulée et que le disque interne émulé n'a pas changé.
- Procédure : `gpubnb-os/gpu-bench/windows/PROCEDURE_WINDOWS.md`.

Ce que l'essai physique doit établir : (a) le mode sans firmware ne fournit aucun calcul (confirmation du blocage) ; (b) les performances réelles sans GSP et avec GSP, pour chiffrer ce que coûterait chaque voie ; (c) l'isolation, dont les résidus de VRAM entre processus ; (d) l'éligibilité VFIO de la carte sur la carte mère de l'essai.

## 7. Décision

| Combinaison | Décision |
|---|---|
| GTX 1660, nouveau sans firmware | **Refusé (technique)** : aucun calcul |
| GTX 1660, nouveau + firmware signé ou GSP + NVK/Rusticl/IREE/CubeCL | **Refusé (licence)** : `LICENCE.nvidia` « No Rental », seul composant bloquant |
| GTX 1660, pilote propriétaire ou CUDA | **Refusé (licence)**, inchangé |
| NVIDIA Kepler, GM107, GM108 avec nouveau + NVK | **Inconnu** : candidat strict, jamais essayé sur matériel |

Décision du propriétaire, 14 décembre 2026 : **D-8 refusé** (pas de budget pour un juriste). Seules les voies légales et gratuites sont poursuivies :

- la GTX 1660 sert de banc d'essai (mesures, isolation, VFIO, preuve du blocage), pas de carte louable ;
- NVIDIA : Kepler (GTX 600/700, sauf Tegra) et Maxwell 1 (GM107/GM108 : GTX 750, 750 Ti, 745, MX/9xxM sur GM108) avec nouveau + NVK, mode `nofw` du banc, qui ne charge aucun fichier NVIDIA ;
- AMD et Intel sous FW_R1 (D-1), sans changement.
