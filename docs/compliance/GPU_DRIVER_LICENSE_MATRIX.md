# Matrice des pilotes GPU · profil OPEN_ZERO_ROYALTY

Date de consultation des textes : 13 décembre 2026. Chaque ligne cite une preuve de `compliance/evidence/sources.json`, désignée par l'empreinte SHA-256 du fichier stocké, ou indique que la source était inaccessible. Aucun GPU physique n'était disponible pendant cette campagne : les colonnes « fonctionne » reposent sur la documentation des projets et sur les textes, jamais sur un essai matériel.

## Textes déterminants

| Composant | Clause | Preuve |
|---|---|---|
| Pilote NVIDIA 620.73.04 (licence livrée dans le paquet) | 1.1 c « Deploy, for your own use, the SOFTWARE on infrastructure you own or lease »<br>2.7 « you may not sell, rent, sublicense, distribute or transfer the SOFTWARE or provide commercial hosting services with the SOFTWARE »<br>2.8 GeForce/Titan « not licensed for datacenter deployment » | `d088d505751b` (verbatim, extrait du paquet Ubuntu restricted `nvidia-kernel-common-620`, .deb sha256 `9c2845b6…e560`). La page nvidia.com est inaccessible depuis le réseau de qualification. |
| Firmware NVIDIA de linux-firmware (GSP, firmware signé utilisé par nouveau) | 2.1.1 usage « solely for Customer's use within Customer's Enterprise »<br>2.1.3 « No Rental. Customer may not rent or lease the SOFTWARE to someone else. » | `bc5225a57f49` (LICENCE.nvidia au commit `bccca66f` de linux-firmware) |
| CUDA 12.9.79 (EULA livrée dans la wheel NVIDIA) | « you may not copy, sell, rent, sublicense, transfer, distribute, modify, or create derivative works of any portion of the SDK » ; distribution limitée aux portions désignées, intégrées dans une application ; « You may not use the SDK in any manner that would cause it to become subject to an open source software license » | `ad6f5853fba0` (wheel sha256 `25bba2df…96c3`) |
| Modules noyau ouverts NVIDIA | MIT / GPL-2.0 | `d8e96d29bc32` |
| NVIDIA Container Toolkit | Apache-2.0 | `cfc7749b96f6` |
| cuDNN, TensorRT, NCCL, Video Codec SDK, vGPU | non lus | sources inaccessibles (nvidia.com, docs.nvidia.com) |
| Noyau Linux (nouveau, amdgpu, radeon, i915, xe, KVM, VFIO) | GPL-2.0 avec Linux-syscall-note | `fb5a425bd3b3`, `635a61aa4734`, `8e378ab93586` |
| ROCm | dépôt méta MIT ; « Proprietary components are organized in a proprietary subdirectory » ; ROCprof Trace Decoder et AOCC sous accord séparé | `a1f3488f19e2`, `0cfb96900df0` |
| Intel Compute Runtime, Level Zero | MIT | `987a002c6c9e`, `f2e82047a47c` |
| Mesa (NVK, RADV, RadeonSI, ANV, Iris, Rusticl) | 26.2.8 amont : « The core Mesa library is licensed according to the terms of the MIT license » ; 4 261 fichiers MIT, 60 Apache-2.0, 16 SGI-B-2.0, 3 BSL-1.0, GPL seulement dans les en-têtes noyau ; aucune clause non commerciale ni de redevance | `0d1a0472ecc8`, `951449c2b1db` (archive `mesa_26.2.8.orig.tar.xz`, sha256 `58878dba…cbcf`). Mesa 25.0.7 de l'ISO reste à lire dans son fichier copyright Debian |
| IREE, CubeCL, PoCL, chargeurs Vulkan et OpenCL Khronos | Apache-2.0 WITH LLVM-exception ; MIT OR Apache-2.0 ; MIT ; Apache-2.0 ; Apache-2.0 | `579fa63489ca`, `b3b77503e549`, `45fb93fabdc1`, `43c0a37e6a0f`, `c71d239df917` |

## Matrice par fabricant et génération

| Fabricant · génération | Pile propriétaire | Pile ouverte | Firmware requis | Décision Zero Royalty |
|---|---|---|---|---|
| NVIDIA Turing, Ampere, Ada, Hopper, Blackwell (GSP) | Pilote propriétaire : location et hébergement commercial interdits (2.7), datacenter exclu pour GeForce (2.8) | nouveau + NVK + Rusticl ; modules ouverts | Firmware GSP sous LICENCE.nvidia : « No Rental », usage limité à l'entreprise du client | **Incompatible.** Aucune pile n'évite le firmware GSP, dont la licence interdit la location. |
| NVIDIA Maxwell 2, Pascal, Volta | Même pilote, mêmes interdictions | nouveau sans reclocking, accélération seulement avec le firmware signé | Firmware signé gr/sec2/acr sous LICENCE.nvidia | **Incompatible** (même licence de firmware) et non viable en performance. |
| NVIDIA Kepler et antérieurs | Branches legacy hors support | nouveau avec firmware généré par le projet | aucun firmware NVIDIA pour l'accélération de base | Juridiquement possible ; techniquement obsolète (pas de calcul moderne). Non qualifié. |
| AMD GCN, RDNA, CDNA (amdgpu) | ROCm : en partie propriétaire, composants non inventoriés | amdgpu + RADV/RadeonSI + Rusticl/Vulkan compute | Obligatoire, sous LICENSE.amdgpu : gratuit, redistribuable par toute personne, sans restriction d'usage, d'hébergement ni de location ; modification et ingénierie inverse interdites | **Refusé par le profil strict** : la modification du firmware est interdite. **Voie la plus simple juridiquement** si le propriétaire accepte une exception firmware documentée (voir LEGAL_BLOCKERS.md, B-02). |
| Intel Gen9 à Gen12 intégrés avant Alder Lake-P (i915, exécution par execlists) | aucune | i915 + Iris/ANV + Rusticl ou Compute Runtime (MIT) | GuC/HuC/DMC facultatifs sur ces générations (DMC : économie d'énergie de l'affichage) | **Seule voie sans firmware** identifiée. Puissance de calcul faible. Non testée sur matériel : statut UNKNOWN tant qu'aucun essai n'a été fait. |
| Intel Arc, Alder Lake-P et ultérieurs (GuC obligatoire), xe | aucune | i915/xe + ANV + Compute Runtime | GuC/HuC/GSC sous LICENSE.i915 / LICENSE.xe : usage et redistribution binaires sans modification | Refusé par le profil strict (modification interdite). Même exception firmware que pour AMD. |

## Virtualisation

| Mode | Composants | Décision |
|---|---|---|
| Conteneurs (mode actuel de GPUbnb OS) | Docker Engine (moby, Apache-2.0, `7c87873291f2`), runc, cgroups | Licences établies ; versions et empreintes à prendre dans l'inventaire ISO. |
| VM avec passthrough GPU | KVM et VFIO (noyau, GPL-2.0), QEMU, libvirt | KVM/VFIO établis par la licence du noyau. QEMU et libvirt ne sont pas utilisés et leurs fichiers copyright n'ont pas été lus : UNKNOWN. |
| NVIDIA vGPU, VMware, Citrix, RDS | — | Exclus par conception : licence payante ou serveur de licences. |

## Conséquence

Aucune combinaison GPU n'est admissible aujourd'hui dans l'offre Zero Royalty. Le registre d'admission livré (`apps/api/admission/registry.json`) active l'offre sans aucune combinaison, donc toute réservation payante est refusée. Une combinaison ne peut être ajoutée que si chacun de ses composants est ALLOWED dans `compliance/license-registry.json` avec la même empreinte, ce que vérifie `node scripts/zero-royalty.mjs check`.
