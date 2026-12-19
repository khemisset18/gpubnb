# Décision finale · offre commerciale Zero Royalty

Mise à jour : 18 décembre 2026 (modes de location de repli, section 20 ; qualification consolidée : sections 18 et 19 réunies ; section 19 : Host Windows et GPUbnb OS à côté de Windows). Historique : 16 décembre 2026 (finalisation globale, section 18 ; profil VM GPU ajouté, PR #445 ; consolidation des 412 PR et correction du test E2E « audio », section 16 ; location de VM GPU reliée de bout en bout et testée sans matériel, section 17). Rapport en 15 points. Chaque constat cite une preuve stockée sous `compliance/evidence/` par son empreinte SHA-256, un run de CI ou un fichier du dépôt. Ce document ne donne pas de taux de conformité : un seul composant refusé dans une combinaison suffit à refuser la combinaison.

## 1. Décision

**NO-GO.** Aucune combinaison matériel, firmware, pilote, système, moteur, image, modèles, codecs et virtualisation n'est qualifiée sur preuve pour l'usage `commercial-rental`. L'offre `zero-royalty` du registre d'admission est active et vide : toute réservation payante est refusée. Rien n'est fusionné vers `main`, rien n'est déployé et aucun paiement réel n'est activé.

Le NO-GO n'est pas un point d'arrêt. La section 15 donne le plan de travail parallèle qui mène à une première combinaison commercialisable sans redevance.

## 2. Périmètre et méthode

- **Profil** : `OPEN_ZERO_ROYALTY` (`compliance/open-policy.json`), 12 droits par composant ; un droit inconnu refuse le composant ; pas de repli vers les profils Licensed ou Experimental.
- **Registre** : `compliance/license-registry.json`, généré par `node scripts/zero-royalty.mjs write`, vérifié par `check` en CI. Aucune décision n'est saisie à la main.
- **Preuves** : textes officiels lus à un commit ou une archive épinglés, nommés par leur SHA-256 ; les sources inaccessibles sont listées dans `sources.json` (`inaccessible`).
- **Limite** : aucun GPU physique n'était disponible. Aucune colonne « fonctionne » ne repose sur un essai matériel.

## 3. État de la CI (PR #439, commit `a83f3ae9`)

Au 14 décembre 2026, 00 h 04 UTC : **49 contrôles réussis, aucun échec, 4 encore en cours** (installeurs Windows x64 et macOS arm64, `windows-installer`, inventaire de l'image `mobile` côté PR ; ce dernier a déjà réussi côté push).

- Garde `zero-royalty` : réussie (runs 49181784187 et 49181725831).
- `diagnostic-iso` : réussi (runs 49181784171 et 49181725929). La liste de référence de l'ISO n'a donc pas changé avec la nouvelle traduction des licences Debian.
- Inventaire des 7 images Workspace : réussi (run 49181725845).
- Le test E2E Workspace « audio » (B-17) : cause trouvée et corrigée le 14 décembre 2026 sur #438 (réponse `kernel_info` jamais reçue sur la première connexion ; chaque tentative utilise maintenant un noyau neuf, 4 tentatives tracées). Le blocage reste ouvert tant que le run CI de ce commit n'est pas vert (section 16).

## 4. Registre des droits

**1 306 composants : 936 ALLOWED, 90 CONDITIONAL, 16 DENIED, 264 UNKNOWN** (registre régénéré le 14 décembre 2026 après la mise à jour de la pile #439 à #445 ; les 290 paquets de l'ISO ont maintenant leur empreinte `.deb`).

- Les 918 ALLOWED sont les dépendances npm, Cargo et PyPI de l'API, du Host Desktop, de l'agent et du programme d'escrow.
- Les 8 composants ajoutés le 14 décembre (sections 7 à 9) sont des candidats de remplacement : 7 en CONDITIONAL, en attente de leurs notices et de leur source, et Mesa en UNKNOWN (section 7).
- Les 290 paquets de l'ISO restent UNKNOWN (section 10).

## 5. GPU NVIDIA : refusé

- Pilote propriétaire 620.73.04 : « you may not sell, rent, sublicense […] or provide commercial hosting services » (2.7) ; GeForce exclu du datacenter (2.8). `d088d505751b`.
- Firmware NVIDIA de linux-firmware (`LICENCE.nvidia`) : « No Rental » (2.1.3) et usage limité à l'entreprise du client (2.1.1). `bc5225a57f49`. Pas de redevance, de contrat ni d'autorisation.
- CUDA 12.9 : location, modification et dérivés interdits. `ad6f5853fba0`.
- **Turing (GTX 1660, TU116), vérifié dans le code le 14 décembre 2026** (`NVIDIA_TURING_QUALIFICATION.md`) : sans aucun fichier NVIDIA, nouveau n'active pas le moteur de calcul (`gm200_gr_nofw`, `45e36f384792`) et NVK refuse la carte. Avec le firmware signé sans GSP, le calcul fonctionne aux horloges de démarrage (pas de reclocking, `0843a6bbb781`) ; avec le GSP, aux horloges complètes. Les deux jeux de fichiers sont sous `LICENCE.nvidia` (WHENCE, `caca232b7d04`) : **le blocage ne vient pas du GSP seul mais de tout firmware NVIDIA signé, et c'est le seul composant bloquant** ; nouveau, NVK, Rusticl, IREE et CubeCL sont libres.
- **Kepler et Maxwell 1 (GM107, GM108)** calculent avec un microcode MIT écrit par nouveau (`82e3f794c8a8`, `dbf3d62b04a0`), NVK conforme : candidats au profil strict, jamais essayés.
- Banc de qualification et ISO de test USB non destructive : `gpubnb-os/gpu-bench/` (PR #443) ; l'essai physique est à faire. **Correction du 14 décembre 2026** : la carte du propriétaire est une **GeForce GTX 1650** (TU117, Turing, 4 Go), d'après les essais précédents sur main (`RC1_REPORT.md`, `docs/FIRST_REAL_GPU_RENTAL_RESULT.md`), et non une GTX 1660 ; même génération, mêmes conclusions de licence. Les bancs détectent désormais le modèle exact.
- **Profil VM GPU, hôte sans firmware GPU** (`VM_GPU_PASSTHROUGH.md`, `gpubnb-os/vm-gpu/`, PR #445, 14 décembre 2026) : mise en œuvre du modèle 2. L'hôte (ISO Debian `main` seule) ne charge ni nouveau, ni nvidia, ni amdgpu, ni radeon, et ne contient aucun fichier sous `/lib/firmware/{nvidia,amdgpu,radeon,i915,xe}` ; la carte entière passe à une VM par `vfio-pci`, qui ne lit aucun firmware (74 fichiers de `drivers/vfio` de Linux 6.8 lus, 0 appel au chargeur de firmware, `781942bb6d42`). Le client installe son système, ses pilotes et ses firmwares. Contrôles avant activation (IOMMU, groupe, remapping des interruptions, reset, audit firmware), isolation (seccomp, utilisateur dédié, disques `/dev` refusés, nftables), récupération après panne et banc physique automatique : construits et testés en CI sur carte émulée (run 49363398572 réussi : liaison `vfio-pci`, VM de test, panne et récupération, disque interne inchangé) ; **essai sur la GTX 1650 à faire**. Restriction tirée du texte : pilote propriétaire GeForce interdit au client sur une carte louée (2.8 « you own », `d088d505751b`).
- **Propriétaire loueur, GPUbnb simple intermédiaire** (`NVIDIA_OWNER_RENTAL_STUDY.md`, 14 décembre 2026, étude non juridique) : l'accord du propriétaire ne lève rien, car il possède la carte, pas le logiciel (`bc5225a57f49`, préambule et 7). Pilote propriétaire : **toujours refusé**, 2.7 interdit au propriétaire lui-même de « provide commercial hosting services » (`d088d505751b`). Firmware `LICENCE.nvidia` sous nouveau : le blocage devient une question d'interprétation (2.1.1 « Enterprise », 2.1.3 « rent the SOFTWARE ») sans être levé : **non qualifié**. Vast.ai, Salad et RunPod louent des GeForce sans autorisation publique connue de NVIDIA : tolérance de fait, pas droit ; NVIDIA a fait suspendre une offre GeForce chez Sakura Internet en 2017.

**Modèle économique** (`MARKETPLACE_LEGAL_VIABILITY.md`, 14 décembre 2026, étude non juridique ; matrice `compliance/marketplace/admission-matrix.json`, vérifiée par `scripts/marketplace-matrix.mjs`) : les licences NVIDIA interdisent de louer le *logiciel* ou d'héberger avec le pilote, pas de louer le *matériel*, dont la vente est exclue de `LICENCE.nvidia` (préambule). En **location de matériel physique** ou de **machine complète à distance où le client installe lui-même son système et ses firmwares** (hôte sans aucun firmware GPU, carte entière en VFIO), toutes les générations NVIDIA deviennent **CANDIDATE** avec la pile libre ; le pilote propriétaire GeForce reste refusé (2.8 « you own »). En vente de calcul ou exécution de tâches, NVIDIA Maxwell 2+ reste **UNCERTAIN**. AMD et Intel sont CANDIDATE dans les cinq modèles. CANDIDATE n'est pas une qualification : essai matériel et relecture juridique restent requis.

**Conséquence** : NVIDIA Maxwell 2 et suivants (dont Turing) restent exclus de l'offre Zero Royalty tant que `LICENCE.nvidia` interdit la location, D-8 (avis juridique) ayant été refusé faute de budget. La voie NVIDIA gratuite est Kepler et GM107/GM108, sans aucun firmware NVIDIA. Les hôtes NVIDIA restent possibles dans les profils Licensed ou Experimental, hors de cette offre.

## 6. GPU AMD et Intel : refusés par le profil strict

- Firmware amdgpu : gratuit, redistribuable par tous, **sans restriction d'usage, d'hébergement ni de location**, mais sans droit de modification. `572872598565`.
- Firmware Intel GuC/HuC/GSC : même structure. `8542aeabf276`, `26b3c946f1f3`.
- iGPU Intel Gen9 à Gen12 sans GuC : seule voie sans firmware, jamais essayée (B-03).

**Décision du propriétaire (D-1), 14 décembre 2026 : profil firmware versionné accepté.** Il est mis en œuvre sous le nom `OPEN_ZERO_ROYALTY_FW_R1` :

- **Définition** : `firmwareProfiles` de `compliance/open-policy.json`.
- **Calcul** : `decideFirmwareProfiles` de `scripts/zero-royalty.mjs`.
- **Admission** : champ `profile` d'une combinaison dans `apps/api/admission/registry.json`.

Le profil ne lève que deux droits, `modification` et `modifiedRedistribution`, et seulement pour la catégorie `gpu-firmware`. Les dix autres droits restent exigés, dont location, hébergement, absence de redevance et absence d'autorisation. Tout autre composant d'une combinaison reste jugé par le profil strict.

Résultat au registre, avec les firmwares AMD et Intel épinglés au commit linux-firmware `bccca66f` :

- **AMD et Intel** : CONDITIONAL sous FW_R1. Seule manque la notice dans l'ISO.
- **NVIDIA GSP** : DENIED sous FW_R1 (« No Rental »).

Les tests couvrent ces cas.

**Admission dans l'ISO (14 décembre 2026).** `GPUBNB_FIRMWARE_PROFILE=OPEN_ZERO_ROYALTY_FW_R1` construit l'ISO avec la zone `non-free-firmware`, limitée aux paquets `firmware-amd-graphics` et `firmware-intel-graphics` (`firmware-fw-r1.list.chroot`).

Le comparateur (`--firmware-profile`) n'admet que ces deux paquets, nommés dans `compliance/os/firmware-profiles.json`. Chaque fichier qu'ils installent sous `/usr/lib/firmware` doit se trouver dans `amdgpu/`, `radeon/`, `i915/` ou `xe/` : tout autre blob est refusé, y compris un blob NVIDIA.

Le job CI `firmware-fw-r1-iso` construit cette ISO, la démarre et applique ces règles. Le microcode `radeon` (LICENSE.radeon, `fc6223d4bfe9`) entre au registre avec le même résultat que amdgpu. Sa licence porte en plus une mention de contrôle des exportations américain, à examiner par un avocat.

**Résultat CI (run 49191508822, commit `4d179c2`).** L'ISO FW_R1 est construite et démarre. Elle contient 292 paquets :

- 290 dans `main` ;
- `firmware-amd-graphics` et `firmware-intel-graphics` 20250410-2, admis par le profil.

Après filtrage, AMD garde 887 fichiers et Intel 66, tous dans `amdgpu/`, `radeon/`, `i915/` et `xe/`. Les blobs NPU et IPU (caméra), sous d'autres licences, ont été retirés avant la régénération de l'initramfs. Aucun paquet n'est sans copyright, et l'empreinte de chaque `.deb` est relevée.

Restent :
- épingler les deux firmwares à l'empreinte de leur `.deb` plutôt qu'au seul commit de la licence ;
- livrer une notice firmware explicite dans l'ISO ;
- un essai sur un GPU AMD ou Intel réel.

## 7. Pile graphique et de calcul ouverte : Mesa, NVK, Vulkan, OpenCL

- **Mesa 26.2.8** (RADV, ANV, NVK, Rusticl, Gallium) lu fichier par fichier dans l'archive amont (`sha256:58878dba…cbcf`) :
  - 4 261 fichiers MIT, 60 Apache-2.0, 16 SGI-B-2.0 (GLX), 3 BSL-1.0 ;
  - du GPL seulement dans les en-têtes noyau, ou en double licence GPL/MIT ;
  - aucune clause non commerciale, de redevance ou de restriction d'usage.

  Preuves : `0d1a0472ecc8` (`docs/license.rst`) et `951449c2b1db` (recensement SPDX). L'entrée reste UNKNOWN pour une seule raison de licence : SGI-B-2.0 et GPL-1.0-or-later ne sont pas encore classés par la politique (décision D-3, section 14). Mesa 25.0.7 de l'ISO reste régi par l'inventaire Debian.
- **Chargeur Vulkan Khronos** : Apache-2.0. `43c0a37e6a0f`. CONDITIONAL (notice).
- **Chargeur OpenCL ICD Khronos** : Apache-2.0. `c71d239df917`. CONDITIONAL.
- **PoCL** : MIT. `45fb93fabdc1`. CONDITIONAL. Il complète Rusticl (OpenCL sur CPU, Vulkan et Level Zero).
- **Intel Compute Runtime et Level Zero** : MIT (`987a002c6c9e`, `f2e82047a47c`), non épinglés.
- **ROCm** : dépôt méta MIT, avec des composants propriétaires annoncés (`0cfb96900df0`). Il n'est pas retenu, au profit de Mesa RADV et Rusticl.

## 8. Moteurs de calcul : remplacement de CUDA

- **IREE** (compilateur et runtime MLIR, back end Vulkan) : Apache-2.0 WITH LLVM-exception. `579fa63489ca`. CONDITIONAL. Il remplace l'inférence CUDA des Workspaces compute et ai sur tout GPU Vulkan de Mesa. Ses back ends CUDA et ROCm restent exclus.
- **CubeCL** (noyaux GPU en Rust, back end wgpu/Vulkan) : MIT OR Apache-2.0. `b3b77503e549`, `bdd26d197850`. CONDITIONAL. Il est candidat pour la preuve de calcul GPUbnb et pour un Workspace ai fondé sur Burn.
- **OpenCL** par Rusticl et PoCL : voir la section 7.

Aucune de ces briques ne demande de redevance, de contrat ni d'autorisation. Il reste à les construire dans une image, avec notices et source, puis à les essayer sur du matériel.

## 9. Virtualisation : KVM, VFIO, QEMU, libvirt

- **KVM et VFIO** : noyau Linux GPL-2.0. `fb5a425bd3b3`.
- **QEMU** : « as a whole is released under the GNU General Public License, version 2 ». `139c64b7a9ae`. CONDITIONAL : notice et source correspondante à publier avec l'ISO (B-04). Les firmwares embarqués par QEMU (SeaBIOS, iPXE, OVMF) relèvent de leurs propres licences, à lire dans l'inventaire de l'ISO.
- **libvirt** : LGPL-2.1-or-later. `8177f9751321`. CONDITIONAL. Il est absent de l'ISO ; l'agent peut piloter QEMU directement.
- **Exclus par conception** : NVIDIA vGPU, VMware, Citrix et RDS (licence payante ou serveur de licences).
- **VFIO sans firmware (Établi, code)** : `vfio`, `vfio-pci` et `vfio_iommu_type1` n'appellent jamais le chargeur de firmware ; vfio refuse une VM sans remapping des interruptions (`781942bb6d42`). Lier une carte NVIDIA, AMD ou Intel à `vfio-pci` ne fait lire aucun fichier à l'hôte.
- **OVMF** (UEFI de la VM, edk2) : BSD-2-Clause-Patent, OpenSSL intégré sous licence OpenSSL, aucune restriction d'usage (`4dc477bbbff9`, paquet `ovmf_2024.02-2`).
- **Profil `vm-gpu-vfio`** : `gpubnb-os/vm-gpu/`, analyse dans `VM_GPU_PASSTHROUGH.md` ; parcours de location (Workspace `vm-gpu`, écran noVNC par la passerelle) dans `VM_GPU_RENTAL_E2E.md`.
- L'entrée historique `virtualisation:qemu-libvirt` reste UNKNOWN (non épinglée) ; elle est remplacée par les deux entrées épinglées.

## 10. GPUbnb OS Open (ISO)

- 290 paquets, tous dans `main`, tous avec un fichier copyright (run 49164082938, confirmé par le run 49181784171).
- Ils restent tous UNKNOWN :
  - aucune empreinte `.deb` n'est relevée ;
  - le miroir n'est pas daté ;
  - 203 paquets ont une licence non SPDX ou un copyright en texte libre ;
  - 72 paquets GPL/LGPL n'ont pas de source publiée.
- Il faut un miroir `snapshot.debian.org` daté, les index apt conservés, l'image source (`lb config --source true`) et la lecture des 203 copyrights (B-04, B-18).

## 11. Workspaces (30 : 14 de location, dont `vm-gpu` ajouté en section 17, et 16 espaces AgentOS)

| Workspace | Décision | Voie ouverte |
|---|---|---|
| compute, ai | DENIED (CUDA) | `workspaces/compute-open/` construite et testée en CI (chantier B) ; ai à dériver avec IREE ou CubeCL |
| mobile (SDK Google) | DENIED (redistribution interdite) | `Dockerfile.open-tools`, 295 paquets Debian main, à épingler et publier |
| cloud-desktop, gaming, creator, cad | DENIED (`i965-va-driver-shaders` non-free, plus de 1 000 composants sans licence) | base Debian : Xfce, TigerVNC, noVNC, websockify ; Blender et FreeCAD de Debian main |
| data, video, audio, api | UNKNOWN (conda-forge, FFmpeg) | Debian main + FFmpeg de Debian (LGPL/GPL, sans `--enable-nonfree`) |
| developer, security-lab | UNKNOWN | reconstruction Debian ; code-server est MIT |
| vm-gpu (machine virtuelle, GPU entier) | Non admis : aucune combinaison `kvm-vfio` au registre d'admission | hôte Debian main sans firmware ni pilote GPU, QEMU/KVM/VFIO, noVNC ; le système installé dans la VM est celui du client, sous sa propre licence (section 17) |
| 16 espaces AgentOS | UNKNOWN (`node:22` et Playwright non épinglés) | images épinglées par empreinte ; Chromium de Debian à la place des navigateurs embarqués par Playwright |

### Décision par périmètre

| Périmètre | Décision | Motif | Référence |
|---|---|---|---|
| GPU NVIDIA (pilote propriétaire, GSP, CUDA) | **Refusé** | La licence interdit la location et l'hébergement commercial ; GeForce est exclu du datacenter | B-01 · `d088d505751b`, `bc5225a57f49`, `ad6f5853fba0` |
| GPU NVIDIA Maxwell 2 à Blackwell avec nouveau/NVK (dont GTX 1660) | **Refusé** | Le calcul exige un firmware signé NVIDIA (avec ou sans GSP), sous `LICENCE.nvidia` qui interdit la location ; sans firmware, pas de calcul | B-01 · `bc5225a57f49`, `caca232b7d04`, `45e36f384792` |
| GPU NVIDIA Kepler, GM107, GM108 avec nouveau/NVK | **Inconnu** | Microcode libre de nouveau, aucun fichier NVIDIA ; jamais essayé sur matériel | `82e3f794c8a8` · NVIDIA_TURING_QUALIFICATION.md |
| GPU NVIDIA Maxwell 2 à Blackwell, nouveau/NVK, location du matériel ou de la machine entière, firmware installé par le client | **Inconnu** (CANDIDATE sur le texte) | Le propriétaire ne fournit ni n'exécute aucun firmware NVIDIA ; le client est le licencié ; profil d'hôte VFIO **construit et testé en CI sur carte émulée** (PR #445), essai sur la GTX 1650 à faire ; questions Q-2 et Q-3 | `bc5225a57f49`, `781942bb6d42` · VM_GPU_PASSTHROUGH.md |
| Modes de repli `vm-cpu`, `container-cpu` (toute machine Linux ou GPUbnb OS, sans GPU) | **Inconnu** (CANDIDATE sur le texte) | Linux, KVM/QEMU, OVMF, moby, PoCL : aucune restriction de location ; essai conteneur réel réussi ; admission API d'une location CPU à construire | RENTAL_MODES_ALL_HARDWARE.md |
| Mode `container-gpu` (AMD, Intel, NVIDIA Kepler/GM107/GM108, sans IOMMU) | **Inconnu** (CANDIDATE sur le texte) | Pilote libre et firmware FW_R1 sur l'hôte, un nœud de rendu par client ; jamais essayé sur carte réelle ; VRAM : redémarrage entre clients | RENTAL_MODES_ALL_HARDWARE.md |
| Mode `container-gpu`, NVIDIA Maxwell 2 et suivants | **Refusé** | L'hôte chargerait un firmware `LICENCE.nvidia` (« No Rental ») : `compute-sale` UNCERTAIN ; seule voie : `vm-gpu` | `bc5225a57f49` · RENTAL_MODES_ALL_HARDWARE.md |
| Profil d'hôte VM GPU `vm-gpu-vfio` (KVM, QEMU, VFIO, OVMF, aucun firmware GPU) | **Inconnu** | Composants libres sans restriction de location (`fb5a425bd3b3`, `139c64b7a9ae`, `4dc477bbbff9`) ; notices et sources GPL de l'ISO à livrer (B-04) ; aucun essai sur carte réelle ; effacement de la VRAM entre clients non résolu (B-VM-2) | VM_GPU_PASSTHROUGH.md |
| Pilote propriétaire GeForce installé par le client dans une VM louée | **Refusé** | 1.1c (« infrastructure you own or lease ») est favorable, mais 2.8 limite le logiciel GeForce aux cartes « you own » | `d088d505751b` |
| GPU AMD | **Refusé (strict) ; droits établis sous FW_R1** | Firmware binaire sans droit de modification. Le profil `OPEN_ZERO_ROYALTY_FW_R1`, approuvé le 14 décembre 2026, lève ce seul motif : il ne reste que la notice à livrer dans l'ISO | B-02 · `572872598565` |
| GPU Intel récents (GuC/HuC requis) | **Refusé (strict) ; droits établis sous FW_R1** | Même motif, même effet du profil firmware | B-02 · `8542aeabf276`, `26b3c946f1f3` |
| iGPU Intel Gen9 à Gen12 sans GuC | **Inconnu** | Seule voie sans firmware sur le papier ; jamais essayée sur du matériel | B-03 |
| GPUbnb OS Open (ISO) | **Inconnu** | 290 paquets, tous dans `main`, avec copyright et empreinte : 15 autorisés, 83 sans source GPL/LGPL publiée, 192 avec une licence non SPDX ou en texte libre | B-04, B-05, B-18 |
| Virtualisation KVM/QEMU/VFIO | **Inconnu** | Noyau GPL-2.0 ; licences QEMU (GPL-2.0) et libvirt (LGPL-2.1+) lues le 14 décembre 2026 et entrées au registre en CONDITIONAL (notice et source à livrer) ; le paquet QEMU de l'ISO reste UNKNOWN | B-05 · `139c64b7a9ae`, `8177f9751321` |
| Docker Engine (moby) dans l'ISO | **Inconnu** | moby est sous Apache-2.0 (`7c87873291f2`), mais le paquet Debian `docker.io` cite des licences non SPDX | B-18 |
| Docker Desktop (agent Windows) | **Refusé** | La licence est payante au-delà de 250 salariés ou de 10 M$ de chiffre d'affaires | B-11 · `44c39c5e346d` |
| Location dans Windows (Hyper-V, WSL2, Docker Desktop) | **Refusée** | Licence Windows client : pas d'hébergement commercial ; Windows Server : SPLA mensuelle ; WSL2 sans accès PCI | B-11 · HOST_WINDOWS.md §3 |
| Location depuis un PC Windows démarré sur GPUbnb OS | **Inconnu** (statut du profil `vm-gpu-vfio`) | Même PC, Windows intact ; GPUbnb OS sur sa propre partition (`Install-GpubnbOs.ps1`) ; bascule automatique ; diagnostic `gpubnb-agent vm-gpu-readiness` sous Windows | section 19 |
| Host Desktop : installeurs Windows et macOS signés | **Refusé** | Les certificats de signature et la notarisation sont payants ; voie gratuite candidate sous Windows : MSIX du Microsoft Store (D-11) | B-12 |
| Host Desktop Windows non signé : installation sur PC neuf | **Autorisé (technique)** | Tunnel lié statiquement au runtime Visual C++, table d'import vérifiée en CI ; WebView2 embarqué | section 19 |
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

## 12. Codecs et modèles d'IA

- **Codecs** : AV1 (`20678ab10402`) et VP8/VP9 (`cc3273e0694e`) sont couverts par des licences de brevets gratuites. Opus n'est pas lu (opus-codec.org inaccessible). H.264, HEVC et AAC sont exclus de l'offre (pools de brevets, `98e5606cf275`).
- **Modèles d'IA** : aucun modèle n'est qualifié. Le registre des modèles est fourni par l'opérateur et il est vide (AI_MODEL_LICENSE_MATRIX.md). Un modèle ne sera admis qu'avec une licence sans clause d'usage restreint ni plafond d'utilisateurs : Apache-2.0, MIT ou équivalent. Les licences Llama, Gemma et les licences OpenRAIL à usages restreints sont exclues tant qu'elles ne sont pas lues et classées.

## 13. Host Desktop, mineurs et services externes

- **Host Desktop** : 459 crates et 3 paquets npm ALLOWED, notices livrées. Les installeurs Windows et macOS signés sont refusés, car la signature est payante (B-12). La voie retenue est la distribution Linux.
- **Docker Desktop** : refusé (abonnement au-delà de 250 salariés ou 10 M$, `44c39c5e346d`). Docker Engine (moby, Apache-2.0) est utilisé sur GPUbnb OS.
- **Mineurs** : lolMiner est refusé (fermé, avec frais). XMRig officiel est refusé (donation minimale de 1 %, `43db798a411d`). Une compilation GPL depuis la source avec un niveau de donation choisi est possible : c'est la décision D-4.
- **Échange crypto** : analyse dans `EXCHANGE_GO_NO_GO.md` (PR #448). NO-GO pour un service d'échange à commission : agrément de prestataire de services sur crypto-actifs (MiCA) exigé depuis le 1er juillet 2026, avec au moins 125 k€ de fonds propres. Les licences des nœuds des cinq monnaies (BTC, LTC, DOGE, ZEC, XMR) sont ALLOWED (MIT, MIT/Apache-2.0, BSD-3-Clause). XMR et ZEC sont en outre visés par l'article 79 du règlement AMLR à partir de juillet 2027. Voie proposée, sous réserve d'un avis juridique : accepter BTC, LTC et DOGE comme moyen de paiement des locations GPU.
- **Services externes** : conditions de Supabase, Netlify, des RPC Solana, de GitHub, de quay.io et de Docker Hub non lues (B-15). Redis 8 est sous RSALv2/SSPL/AGPL ; le remplaçant retenu est Valkey (BSD-3-Clause, `9a67d40ae907`).

## 14. Décisions du propriétaire

| # | Décision | Effet | Recommandation |
|---|---|---|---|
| D-1 | Profil « Zero Royalty + firmware redistribuable » (B-02) | Ouvre AMD (toutes générations) et Intel récents | **Accepté le 14 décembre 2026** ; mis en œuvre sous `OPEN_ZERO_ROYALTY_FW_R1`. Une relecture juridique reste conseillée avant le premier GO |
| D-2 | Matériel d'essai : un iGPU Intel Gen9 à Gen12 et un GPU AMD RDNA (B-03) | Premier essai matériel, sans lequel aucun GO n'est possible | Oui (dépense à approuver) |
| D-3 | Classement de SGI-B-2.0 et GPL-1.0-or-later | Mesa peut devenir ALLOWED | SGI-B-2.0 est reconnue libre par la FSF depuis 2008 ; à confirmer juridiquement |
| D-4 | Mineurs : retirer lolMiner ; XMRig compilé depuis la source | Supprime la redevance en nature | Oui |
| D-5 | Licence du code GPUbnb et accord du second contributeur (B-14) | Propriété du code | — |
| D-6 | Publication des images reconstruites (GHCR ou registre OCI auto-hébergé) | Mise en production, soumise à approbation | Après l'inventaire vert |
| D-7 | Autoriser l'accès à debian.org, nvidia.com, ffmpeg.org, opus-codec.org et gitlab.freedesktop.org (B-13) | Lecture des sources manquantes | Oui, ou lecture depuis les runners CI |
| D-8 | Avis juridique sur `LICENCE.nvidia` (2.1.1, 2.1.3) pour la location de temps de calcul | Aurait pu ouvrir NVIDIA Maxwell 2 et suivants | **Refusé le 14 décembre 2026 (aucun budget)**. Seules les voies gratuites sont retenues : NVIDIA Kepler et GM107/GM108 sans firmware, AMD/Intel sous FW_R1 |
| D-9 | Demander publiquement à NVIDIA si « No Rental » (`LICENCE.nvidia` 2.1.3) couvre la location de temps de calcul par le propriétaire sous nouveau | Une réponse ou une nouvelle licence publique pourrait ouvrir Maxwell 2 et suivants pour tous, sans autorisation individuelle | Gratuit ; message sortant à approuver par k (`NVIDIA_OWNER_RENTAL_STUDY.md`, section 7) |
| D-10 | Saisir gratuitement l'Autorité de la concurrence de la clause « No Rental » appliquée au matériel acheté | Pourrait ouvrir les modèles 3 et 4 en NVIDIA pour tous | Action externe à approuver par k ; à préparer avec Q-10 (`MARKETPLACE_LEGAL_VIABILITY.md`) |
| D-11 | Signature de l'installeur Windows (B-12) : Microsoft Store en MSIX (gratuit, vérification d'identité de k), abonnement Azure Artifact Signing, ou rester non signé | Supprime l'avertissement « Windows a protégé votre PC » | Store MSIX : gratuit, sans redevance ; à confirmer que le Store accepte le service Windows (`HOST_WINDOWS.md` §5) |

## 15. Conditions d'un GO et plan de travail parallèle

Un GO exige, ensemble : une combinaison complète testée sur du matériel réel, dont chaque composant est ALLOWED à son empreinte exacte, et que le registre d'admission cite avec le SHA-256 du registre des droits ; une ISO reproductible avec sa source ; au moins une image Workspace épinglée et publiée ; les décisions D-1 à D-7 ; une CI complète au vert sur un commit stable.

Chantiers indépendants, menés en parallèle :

| Chantier | Blocages levés | Livrable vérifiable | Dépend de |
|---|---|---|---|
| A. ISO reproductible | B-04, B-05, B-18 | Miroir snapshot daté, empreinte de chaque `.deb`, image source, copyrights extraits en artefact CI et lus | — |
| B. Image compute ouverte | B-06 | **Construite et testée en CI** (commit `067c599`) : `workspaces/compute-open/` (Debian main, Mesa Rusticl 25.0.7, PoCL, IREE 3.14.0 et ml-dtypes épinglés). Test de fumée réussi sans GPU (run 49183915854) : OpenCL vérifié sur 1 048 576 éléments avec PoCL et avec Rusticl, IREE vérifié sur CPU et sur Vulkan (lavapipe). Inventaire (run 49183915851) : 180 paquets dpkg, tous dans `main`, tous avec copyright, 58 copyrights en texte libre à lire, aucun paquet signalé, 9 distributions PyPI. Notices livrées dans l'image (`/usr/share/doc/gpubnb/compute-open/THIRD-PARTY-NOTICES.txt`, prises en compte par la garde seulement si le Dockerfile les copie). Au registre, `ml-dtypes@0.7.0` est ALLOWED ; le `third_party` d'IREE v3.14.0 a été lu sous-module par sous-module, avec nanobind et les bibliothèques ROCm `ockl.bc`/`ocml.bc` (licence NCSA, ajoutée à la classe permissive). Ses textes sont reproduits dans les notices de l'image. `iree-base-compiler@3.14.0` est désormais ALLOWED. La wheel publiée `iree-base-runtime@3.14.0` reste UNKNOWN : son pilote CUDA est compilé avec `cuda.h` de NVIDIA. Elle est donc remplacée dans l'image par un runtime reconstruit depuis la source v3.14.0 (étape `iree-runtime` du Dockerfile), sans CUDA, HIP ni Tracy. Ce runtime est entré au registre comme `source-build:iree-runtime@v3.14.0`, ALLOWED. Essai local : pilotes `local-sync`, `local-task` et `vulkan` seulement, test IREE réussi sur CPU et sur Vulkan. Restent la lecture des 58 copyrights, la source des paquets GPL et un essai sur GPU | — |
| C. Images bureau Debian | cloud-desktop, gaming, creator, cad | Xfce + TigerVNC + noVNC sur Debian main ; inventaire sans paquet non-free | — |
| D. Images Jupyter Debian | B-08 | data, video, audio, api sans conda-forge ; FFmpeg de Debian | — |
| E. Mobile open-tools | B-07, B-09 | Image épinglée, SBOM, notices et source | D-6 pour la publication |
| F. AgentOS | 16 espaces | `node:22` et Playwright épinglés par empreinte ; Chromium de Debian | — |
| G. Hygiène du dépôt | B-16, Redis | Actions GitHub épinglées par commit ; supabase-js depuis npm ; Valkey à la place de Redis | — |
| H2. Banc NVIDIA | B-01 | **Construit** (PR #443) : banc 3 modes nouveau, ISO de test USB, procédure Windows ; essai physique sur la GTX 1650 du propriétaire | — |
| K. Location de VM, GPU dédié | B-01 (modèle 2), B-VM-1 à B-VM-6 | **Construit** (PR #445) : outil `gpubnb-vmgpu` (contrôles, VFIO, VM, récupération), ISO hôte Debian `main` sans firmware GPU, banc automatique, essai CI imbriqué. **Location reliée de bout en bout** (section 17) : réservation, préparation par l'agent, VM par session sous KVM, écran noVNC par la passerelle, arrêt, effacement et reset, testés en CI sans GPU. Restent l'essai sur la GTX 1650, une carte AMD (D-2), l'effaceur de VRAM, le service agent d'un hôte installé et SSH par la passerelle | essai physique par k |
| H. Banc matériel | B-03 | `workspaces/compute-open/smoke.sh` lancé avec `--device /dev/dri`, puis en `kvm-vfio` ; résultats signés et joints au registre d'admission | D-2 |
| I. Sources et services | B-13, B-15 | Textes lus depuis les runners CI et stockés comme preuves ; conditions des services lues ou remplacement auto-hébergé | D-7 |
| J. Mineurs | B-10 | Build XMRig GPL reproductible ; lolMiner retiré de l'offre | D-4 |

La première combinaison visée est la plus courte vers un GO :

- **Matériel** : AMD RDNA (si D-1) ou iGPU Intel Gen9 à Gen12.
- **Logiciel** : GPUbnb OS Open, Mesa (RADV et Rusticl), image compute ouverte, mode `container` puis `kvm-vfio`, sans modèle ni codec breveté.

## 16. Consolidation des PR et essais sans matériel (14 décembre 2026)

- **Inventaire** : les 412 PR du dépôt sont classées dans `PR_CONSOLIDATION.md` (données brutes : `compliance/evidence/pr-inventory-2026-12-14.tsv`). Sont gardées `main`, #437, #418 à #436 et la pile #438 à #445, réunies sur la branche `claude/project-thread-8pi08d`. Les branches Windows natives (91 PR), le minage (47) et l'échange crypto (49) ne sont pas fusionnées, pour les motifs de la section 13 et de B-12.
- **Pile remise à jour** : #439 à #445 contiennent désormais la correction E2E de #438 ; conflits de #440 et #443 résolus, registre régénéré, `check` réussi ; tests locaux : scripts 54/54, banc 11/11, VM GPU 28/28.
- **Ce que la CI prouve sans GPU** : ISO sans firmware GPU, démarrage QEMU avec IOMMU émulé, liaison `vfio-pci`, VM recevant un périphérique par VFIO, panne et récupération, calcul OpenCL sur CPU, Workspaces lancés de bout en bout dans Docker.
- **Ce que rien ne remplace** : un essai sur la GTX 1650 du propriétaire (groupe IOMMU réel, réinitialisation, calcul nouveau/NVK, effacement de la VRAM). Aucun émulateur n'expose une puce NVIDIA. **La décision reste NO-GO** : aucune configuration n'est déclarée commercialement qualifiée sans cet essai et sans les décisions juridiques ouvertes (sections 14 et 15).

## 17. Location de VM avec GPU dédié, reliée de bout en bout (14 décembre 2026)

Détail : `VM_GPU_RENTAL_E2E.md`. Branche `claude/vm-gpu-rental-e2e`, PR brouillon sur `claude/project-thread-8pi08d`.

- **Ce qui est relié** : un Workspace de location `vm-gpu` (BETA). L'API le réserve avec la même garde d'admission que les autres ; une combinaison `kvm-vfio` est la seule qui puisse le lancer. L'agent prépare l'hôte (audit firmware, IOMMU, `vfio-pci`), démarre une VM par session et sert son écran par noVNC (paquet Debian `novnc`, MPL-2.0) à travers la passerelle GPUbnb. À la fin, la VM est arrêtée, son disque et ses variables UEFI sont supprimés et la carte est réinitialisée ; `cleaned=true` n'est envoyé que si les trois sont prouvés.
- **Défaut corrigé** (établi, essai local QEMU 8.2.2) : la commande `start` de la PR #445 faisait tuer QEMU par son propre filtre seccomp (`-run-with`/`-runas` et `-daemonize`). L'outil lance désormais QEMU directement sous `gpubnb-vm`, filtre seccomp complet.
- **Règle VRAM appliquée par le code** (B-VM-2) : une seule VM par carte, et aucun second client sans redémarrage de l'hôte.
- **Preuves sans matériel** : tests agent (cycle de vie avec un vrai QEMU sous un utilisateur non privilégié, passerelle, refus d'une carte non attribuée ou d'un profil non admis) ; Chromium affiche par noVNC l'écran d'un vrai QEMU (`docs/compliance/evidence/vm-gpu-console-qemu.png`) ; essai imbriqué dans l'ISO hôte, sous KVM avec IOMMU émulé et carte émulée passée par VFIO (`gpubnb-os/vm-gpu/ci/qemu-vm-rental-e2e.sh`) ; tests API. **L'essai imbriqué réussit** : 16 contrôles sur 16 dans les runs 49424061865 et 49424053748 (commit `f4b31fb8`), avec QEMU sous `gpubnb-vm`, la carte émulée vue dans la VM et l'écran lu par WebSocket.
- **Défaut de la clé de test corrigé** (établi) : le service de démarrage attendait `tty1`, tenu par le login, et le banc ou l'essai ne démarrait parfois jamais ; même cause pour le contrôle `fullGuest`, qui expirait déjà sur la branche de base. Après correction, banc 5 contrôles sur 5 (dont la VM complète qui voit la carte sans firmware GPU) et location 16 sur 16 (runs 49426040483 et 49426032402, commit `58f01e48`) ; les 41 contrôles CI de la PR sont verts.
- **Ce que ces preuves ne couvrent pas** : une carte NVIDIA réelle (aucun émulateur n'en expose), l'effacement de la VRAM, la lecture des copyrights de l'ISO (B-04, dont noVNC), les questions juridiques de la section 4 de `VM_GPU_PASSTHROUGH.md` et les décisions de la section 14.
- **Décision : NO-GO inchangé.** Le registre d'admission reste vide ; aucune location payante ne peut démarrer. Le parcours `gpubnb.rentale2e=1` de la clé de test est prêt pour l'essai sur la GTX 1650 du propriétaire.

## 18. Finalisation globale (16 décembre 2026, PR #449)

Matrice globale, une ligne par fonctionnalité, avec les sept statuts demandés : `GLOBAL_QUALIFICATION_MATRIX.md` (source `compliance/global-matrix.json`, vérifiée en CI par `scripts/global-matrix.mjs`). La CI refuse tout statut « VALIDÉ EN CONDITIONS RÉELLES », « AUDITÉ » ou « PRÊT POUR LA PRODUCTION » sans preuve physique, d'audit ou juridique, et toute décision autre que NO-GO tant qu'une ligne n'est pas prête. Au 16 décembre : 77 lignes, aucune au-delà de « TESTÉ EN LABORATOIRE ».

- **CI de `main`** : les deux échecs du 15 décembre sont corrigés (`diff-integrity` : textes de licence verbatim exemptés de `git diff --check` ; Data Plane : API rustls 0.23.49 dépréciée remplacée par `builder_with_provider(ring)`).
- **Minage** : gratuit, commission GPUbnb 0 % dans tous les modes, pool géré refusé (il détiendrait les récompenses des propriétaires). Les frais des éditeurs de mineurs sont affichés (lolMiner 0,7 à 2 %, XMRig officiel 1 %) ; FLUX (plus minable depuis PoUW v2) et CTXC (algorithme erroné) ne peuvent plus être activés ; les adresses sont vérifiées selon le réseau. Registre sourcé de 21 cryptomonnaies : `compliance/mining/coin-registry.json`. BTC, BCH, LTC, DOGE, ZEC, KAS, ALEO, ALPH et ETC sont dominés par des ASIC et ne sont pas présentés comme rentables sur CPU ou GPU. D-4 (XMRig à 0 % depuis la source GPL) reste à exécuter ; lolMiner reste DENIED.
- **Exchange** : arbre `asset-exchange/` de la PR #448 consolidé sans modifier la marketplace ; gratuit par construction (seule la politique de frais nulle est appariée, plafond administrateur à 0) ; carnet d'ordres pair à pair signé Ed25519, sans serveur. Dossier préparatoire MiCA/AMLR : `EXCHANGE_MICA_DECENTRALISATION_DOSSIER.md` (pas un avis juridique ; textes officiels inaccessibles depuis l'environnement de travail, sources secondaires signalées). XMR/DOGE reste bloqué (BasicSwap v0.19.6 refuse la paire, txid DOGE malléable) ; ZEC/XMR en développement (aucune interface ZEC libre).
- **Registre des droits** : régénéré après l'import des workflows de l'Exchange : 17 composants CI ajoutés en UNKNOWN (actions GitHub épinglées par commit et téléchargements de ces workflows), à qualifier.
- **Tests locaux du 16 décembre** : API 776/776 (PostgreSQL 16, Valkey), Host Rust 516/516, Exchange 338/338, edge et control-gateway clippy `-D warnings` propres.

**Décision : NO-GO inchangé.** Restent indispensables : l'essai sur la GTX 1650 et sur un GPU AMD ou Intel, l'audit de sécurité indépendant, l'avis juridique (marketplace et Exchange) et les décisions D-2 à D-7.

## 19. Host Windows (17 décembre 2026)

Détail : `docs/HOST_WINDOWS.md`. Section 18 : voir la PR #449.

- **Défaut établi et corrigé** : le tunnel `gpubnb-host-tunnel.exe` de `host-test-latest` (build du 15 décembre 2026) importe `VCRUNTIME140.dll`, lu dans sa table d'import PE. Un PC Windows sans le Redistributable Visual C++ ne pouvait pas le lancer. Il est maintenant lié statiquement (`+crt-static`) et `scripts/windows/Assert-NoMsvcRuntimeImport.ps1` refuse en CI tout exécutable installé qui importe ce runtime. L'application et l'agent n'étaient pas concernés.
- **Installeur** : amorçage WebView2 embarqué ; installeur en français ou en anglais selon Windows.
- **Location depuis un PC Windows** : refusée dans Windows (licence client, SPLA de Windows Server, WSL2 sans PCI, Docker Desktop et pilote GeForce déjà refusés). Retenue : le même PC démarré sur GPUbnb OS. `gpubnb-agent vm-gpu-readiness` vérifie sous Windows, en lecture seule, UEFI, virtualisation, carte dédiée, mémoire, Secure Boot et BitLocker ; GPUbnb OS vérifie l'IOMMU au démarrage. Exécuté en CI sur Windows (installé et figé).
- **Bascule automatique** (demande du propriétaire) : le PC reste sous Windows ; une location de carte entière le fait démarrer une fois sur GPUbnb OS, sans intervention si personne n'est là (personne connecté, 10 min d'inactivité ou pas de réponse en 2 min), puis il revient sous Windows après effacement confirmé. `boot_switch.py`, `gpubnb-agent boot-switch`, 25 tests. Reliée de bout en bout le 18 décembre 2026 : API « une machine, deux systèmes » (`boot-companion.ts`, 8 tests sur PostgreSQL réel), fenêtre et réglages du Host Desktop, GPUbnb OS installé sur une partition à côté de Windows (`Install-GpubnbOs.ps1`, entrée « GPUbnb OS » ajoutée en dernier, Windows reste par défaut) avec liaison automatique par un code de 30 jours (`HOST_WINDOWS.md` §4 bis et §4 ter). Preuves CI : run 50200581504 (job `gpubnb-os-next-to-windows`) : installation réelle sur un Windows UEFI, ordre de démarrage `{bootmgr}` → `{bootmgr} {entrée GPUbnb OS}`, entrée trouvée par l'agent, démarrage unique posé puis annulé, désinstallation et C: rendu ; un essai précédent (run 50197326187) a montré le retour en arrière automatique après une erreur. Run 50199124730 (job `iso`) : démarrage UEFI depuis le disque par shim et GRUB signés Debian, partition de données formatée ext4, carte émulée trouvée, agent configuré (liaison refusée faute de réseau, comme prévu), partition « Windows » inchangée. Non essayé sur un PC physique ; Secure Boot dépend de l'autorité « Microsoft UEFI CA » qui signe shim.
- **Preuve manquante** : la clause « commercial hosting » est lue dans les conditions de Windows 10 ; le texte de Windows 11 doit être stocké sous `compliance/evidence/` (microsoft.com et learn.microsoft.com inaccessibles depuis cette session, B-13). Aucun essai sur un Windows 10/11 grand public fraîchement installé.
- **D-11 (propriétaire)** : signature de l'installeur Windows. Gratuit : Microsoft Store en MSIX (compte individuel gratuit, Microsoft signe ; vérification d'identité du propriétaire ; service Windows soumis à l'accord du Store). Payant : Azure Artifact Signing ou certificat Authenticode. Sinon : avertissement SmartScreen.
- **Décision : NO-GO inchangé.** Ces changements rendent l'installation Windows plus sûre ; ils ne qualifient aucune combinaison de location.
## 20. Modes de location de repli : rendre chaque machine louable (18 décembre 2026)

Détail : `RENTAL_MODES_ALL_HARDWARE.md`. Branche `claude/project-thread-5wi95m`, PR brouillon.

- **Problème** : `vm-gpu` exige IOMMU, groupe isolable et carte cessible ; portables hybrides, cartes mères anciennes et iGPU d'affichage n'avaient aucun mode.
- **Construit** : `gpubnb-agent rental-modes` décide pour la machine et chaque carte entre `vm-gpu`, `vm-cpu` (VM KVM sans carte, `gpubnb-vmgpu start --gpu none`), `container-gpu` (un seul nœud de rendu, Mesa libre), `container-cpu` et `vm-gpu-venus` (recensé, jamais proposé), avec le statut de la matrice juridique par modèle économique. 4 lignes CPU ajoutées à la matrice (CANDIDATE).
- **Résultat** : toute machine sous Linux ou démarrable sur GPUbnb OS devient louable au moins en CPU ; AMD, Intel et NVIDIA Kepler/GM107/GM108 deviennent louables avec leur GPU sans IOMMU. NVIDIA Maxwell 2 et suivants restent louables avec leur GPU **seulement** en `vm-gpu`.
- **Preuves** : 18 tests agent, 3 tests de l'outil VM, essai réel OpenCL dans un conteneur aux options de `container-cpu` (un défaut `noexec` trouvé et corrigé), CI `rental-modes`.
- **Non prouvé** : aucun essai `container-gpu` sur carte réelle, VM sans carte non démarrée sous KVM réel, admission API d'une location CPU absente.
- **Décision : NO-GO inchangé.**

