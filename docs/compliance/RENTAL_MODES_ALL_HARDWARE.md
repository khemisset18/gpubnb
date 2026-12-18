# Rendre chaque machine et chaque carte louable : modes de repli

Mise à jour : 18 décembre 2026. Étude technique et de licences, pas un avis juridique. **Décision globale inchangée : NO-GO** (`FINAL_GO_NO_GO.md`) ; le registre d'admission reste vide, donc aucune location payante ne démarre. Ce document dit ce que chaque classe de matériel **peut devenir**, et par quel mode.

## 1. Le problème

La location de la carte entière (`vm-gpu`, PR #445 et #447 ; diagnostic Windows et bascule Windows ↔ GPUbnb OS, PR #450) exige : démarrage sur GPUbnb OS, VT-x/AMD-V, VT-d/AMD-Vi, une carte seule dans son groupe IOMMU et une carte que l'hôte peut céder. Beaucoup de machines échouent à l'une de ces conditions : portables à graphique hybride, cartes mères anciennes sans IOMMU, iGPU qui affiche le seul écran, groupes IOMMU partagés. Avant ce changement, ces machines n'avaient **aucun** mode de location.

## 2. Les cinq modes

| Mode | Ce que loue le client | Exige | Isolation | Modèle économique (matrice) |
|---|---|---|---|---|
| `vm-gpu` (existant) | Une VM KVM avec la carte entière par VFIO ; il installe son système, ses pilotes et firmwares | Linux (GPUbnb OS), VT-x/AMD-V, IOMMU, groupe isolable | VM + IOMMU (la plus forte) | `remote-machine` |
| `vm-cpu` (**nouveau**) | Une VM KVM sans carte (`gpubnb-vmgpu start --gpu none`) | Linux, VT-x/AMD-V seulement | VM | `remote-machine` |
| `container-gpu` (**nouveau**, choix de mode) | Un conteneur durci avec **un seul** nœud `/dev/dri/renderD*` de la carte ; Vulkan/OpenCL libres (Mesa RADV, ANV, NVK, Rusticl ; IREE, CubeCL) | Linux, pilote libre lié (amdgpu, i915/xe, nouveau), moteur de conteneurs | Conteneur ; noyau et pilote GPU de l'hôte partagés | `compute-sale` |
| `container-cpu` (**nouveau**) | Un conteneur durci sans périphérique (PoCL, IREE CPU) | Linux, Docker Engine (moby) ou Podman | Conteneur ; noyau partagé | `compute-sale` |
| `vm-gpu-venus` (recensé) | Vulkan dans une VM par virtio-gpu Venus (QEMU ≥ 9.2, virglrenderer) | Pilote libre sur l'hôte | VM, pilote GPU de l'hôte partagé | `compute-sale` |

`vm-gpu-venus` n'est **jamais proposé** : aucun essai matériel, QEMU de l'ISO trop ancien, licence de virglrenderer à lire (gitlab.freedesktop.org inaccessible, B-13).

Règles communes aux modes GPU sans passthrough, appliquées par le code ou affichées au propriétaire :
- un seul client par carte à la fois, aucun partage simultané entre clients ;
- l'effacement de la VRAM entre clients n'est pas prouvé : redémarrage de l'hôte avant un autre client (même règle que B-VM-2) ;
- jamais `/dev/kfd` (ROCm n'est pas retenu), jamais le nœud d'affichage `card*`, jamais `--privileged`.

## 3. Ce que chaque classe de matériel peut louer

Statuts de licence repris de `compliance/marketplace/admission-matrix.json` : **CANDIDATE** veut dire que les textes le permettent, pas que la combinaison est qualifiée (essai matériel et relecture juridique restent requis).

| Classe de matériel | Avant | Après | Comment |
|---|---|---|---|
| Toute machine Linux x86-64 ou arm64, avec VT-x/AMD-V | Rien sans GPU isolable | **`vm-cpu`** (CANDIDATE) | VM sans carte, isolation VM |
| Toute machine Linux sans virtualisation (vieux CPU, option désactivée) | Rien | **`container-cpu`** (CANDIDATE) | Conteneur durci, OpenCL sur CPU (essai réel ci-dessous) |
| PC Windows (avec ou sans UEFI) | `vm-gpu` si tout est réuni | Mêmes modes, **sous GPUbnb OS** | La location ne tourne pas dans Windows (licence client, PR #450). Bascule automatique : UEFI exigé ; sans UEFI, démarrage manuel de la clé GPUbnb OS (ISO `iso-hybrid`, démarrage BIOS **non essayé**) |
| AMD GCN à RDNA4/CDNA, carte mère sans IOMMU ou groupe partagé | Rien | **`container-gpu`** (CANDIDATE, firmware amdgpu sous FW_R1) | Nœud de rendu, RADV + Rusticl |
| AMD pré-GCN (pilote `radeon`) | Rien | **CPU seulement** | Aucune ligne de matrice ; pas de Vulkan Mesa |
| Intel iGPU (Gen9+) et Arc, y compris iGPU qui affiche l'écran | Rien (carte d'affichage) | **`container-gpu`** (CANDIDATE, FW_R1) | ANV + Rusticl ; génération lue du pilote, à confirmer au banc |
| NVIDIA Kepler, GM107, GM108 (GT 710, GTX 750…) | `vm-gpu` seulement | **`container-gpu`** aussi (CANDIDATE) | nouveau + microcode MIT, aucun fichier NVIDIA ; horloges de démarrage |
| NVIDIA Maxwell 2 à Blackwell (dont GTX 1650) avec IOMMU | `vm-gpu` | `vm-gpu` (inchangé) | Le client installe son firmware |
| NVIDIA Maxwell 2 à Blackwell **sans IOMMU** ou groupe partagé | Rien | **Carte : refusée ; machine : `vm-cpu` / `container-cpu`** | Le calcul exige un firmware signé `LICENCE.nvidia` (« No Rental ») chargé par l'hôte : `compute-sale` est UNCERTAIN. Voie gratuite restante : activer l'IOMMU, ou D-9/D-10 |
| NVIDIA avec pilote propriétaire | Rien | **Carte : refusée** en conteneur ; `vm-gpu` après retrait du pilote | 2.7 du pilote : pas d'hébergement commercial |
| Portable hybride (iGPU + dGPU) | Rien en pratique (dGPU sans sortie vidéo, groupe partagé) | iGPU en **`container-gpu`**, dGPU selon sa classe, machine en **`vm-cpu`** | Location sur secteur seulement |
| Autre fabricant (ASPEED, Matrox, Apple, Qualcomm…) | Rien | **CPU seulement** | Aucune ligne de matrice |
| Mac sous macOS | Rien | **Rien** | Hors périmètre : la licence macOS n'est pas lue ; Linux sur Apple Silicon non étudié |

Conclusion honnête : **toute machine sous Linux ou démarrable sur GPUbnb OS devient louable au moins en CPU**, et la plupart des GPU AMD, Intel et des NVIDIA anciens deviennent louables avec leur GPU même sans IOMMU. **Les NVIDIA Maxwell 2 et suivants ne sont louables avec leur GPU que par `vm-gpu`** : sans IOMMU, aucune voie gratuite et licite n'existe aujourd'hui, et ce code ne la contourne pas.

## 4. Ce qui est construit

- `agent/gpubnb_agent/rental_modes.py` : lit `/proc` et `/sys` en lecture seule (CPU, mémoire, `/dev/kvm`, groupes IOMMU, UEFI, batterie, chaque contrôleur d'affichage avec pilote, `boot_vga`, groupe et nœud de rendu), identifie la puce NVIDIA par son identifiant PCI (`nvidia_chips.py`, généré depuis `gpubnb-os/vm-gpu/data/nvidia-chips.json` et `nvidia-generations.json`), puis décide chaque mode pour la machine et pour chaque carte : `READY`, `NEEDS_ACTION` (avec l'action à faire), `UNAVAILABLE`, `REFUSED` (licence) ou `EXPERIMENTAL`.
- `gpubnb-agent rental-modes [--json]` : le rapport pour le propriétaire.
- `container_gpu_flags(render_node, render_gid)` et `hardened_container_flags()` : options du conteneur. Lecture seule de l'image, aucune capacité, `no-new-privileges`, utilisateur 1000, IPC privé, un seul nœud de rendu.
- `gpubnb-vmgpu argv|start --gpu none` : VM sans carte, même sandbox seccomp, même utilisateur non privilégié, sans port PCIe ni VFIO ; refusée sans `/dev/kvm`.
- Matrice juridique : 4 lignes `cpu-x86-64-arm64/linux-kvm-qemu-pocl` (CANDIDATE), preuves déjà stockées : Linux `fb5a425bd3b3`, QEMU `139c64b7a9ae`, OVMF `4dc477bbbff9`, moby `7c87873291f2`, PoCL `45fb93fabdc1`. Les microcodes CPU (`intel-microcode`, `amd64-microcode`) ne sont pas dans l'ISO : seul celui du BIOS de la carte mère s'applique.

## 5. Preuves

- Tests agent `agent/tests/test_rental_modes.py` (18) : GTX 1650 isolable, même carte sans IOMMU, pilote propriétaire, GT 710 sans IOMMU ni UEFI, NVIDIA inconnue, RX 6600 sans IOMMU, carte liée à vfio-pci, Radeon pré-GCN, portable hybride au groupe partagé, machine sans virtualisation ni moteur, mémoire insuffisante, PC Windows, fabricant inconnu, options de conteneur ; égalité de la table juridique avec la matrice et des tables NVIDIA avec leurs sources.
- Tests `gpubnb-os/vm-gpu/test_vmgpu.py` (+3) : ligne de commande QEMU sans carte, `argv --gpu none` avec et sans `/dev/kvm`.
- **Essai réel** (18 décembre 2026, Docker 29.9.3, Xeon sans GPU) : `agent/tools/rental-modes-probe/run.sh` lance un calcul OpenCL PoCL sur 1 048 576 éléments dans un conteneur démarré avec exactement les options de `container-cpu` ; résultat juste, `CapEff` nul, `NoNewPrivs` à 1, image en lecture seule, aucun `/dev/dri` ni `/dev/kfd`. **Défaut trouvé et corrigé** par cet essai : avec `/tmp` en `noexec`, PoCL échoue au premier noyau (« failed to map segment from shared object ») car il compile chaque noyau en bibliothèque partagée ; `/tmp` est désormais exécutable, l'image reste en lecture seule. Essai local sur une base Ubuntu 24.04 (deb.debian.org est inaccessible depuis l'environnement de travail) ; l'image du dépôt utilise la base Debian trixie épinglée du registre, rejouée en CI par `.github/workflows/rental-modes.yml`.
- Suite agent complète : 495 tests, 1 erreur préexistante (`test_p2p_direct_quic`, IPv6 absent du conteneur, signalée aussi dans la PR #450).

## 6. Ce qui n'est pas prouvé, et la suite

- **Aucun essai sur un GPU réel** en `container-gpu` : ni RADV/ANV/NVK ni Rusticl sur une vraie carte par un seul nœud de rendu (aucun `/dev/dri` dans l'environnement de travail). Essai à faire avec `workspaces/compute-open/smoke.sh --device /dev/dri/renderD128` (chantier H, D-2).
- **VM sans carte non démarrée sous KVM** ici (pas de VT-x dans l'environnement de travail) ; la ligne de commande est celle de `vm-gpu` moins VFIO, dont l'essai imbriqué réussit en CI.
- **Admission côté API** : une annonce sans accélérateur est refusée (`no_accelerator_inventory`) et le registre ne connaît que `container` et `kvm-vfio`. Il faut un type de matériel « CPU » au registre et un Workspace `vm-cpu` au catalogue avant qu'une location CPU puisse être réservée. Laissé pour une PR suivante pour ne pas toucher l'autorité d'admission sans essai ; rien ne devient payant entre-temps.
- **Remplacement du câblage existant** : `runner.gpu_passthrough_flags` donne encore tout `/dev/dri` et `/dev/kfd` aux Workspaces AMD. À remplacer par `container_gpu_flags` quand un Workspace GPU ouvert sera admis.
- **Intel** : la génération n'est pas lue de l'identifiant ; la ligne la plus exigeante (GuC, FW_R1) est appliquée.
- **Portables** : la règle « sur secteur » est affichée, pas encore appliquée par le superviseur.
- **Coordination avec la PR #450** : `rental-modes` renvoie sous Windows vers `vm-gpu-readiness` et la bascule `boot-switch` de cette PR ; aucun fichier de la PR #450 n'est modifié, sauf `cli.py` à un autre endroit (fusion sans conflit attendue).
