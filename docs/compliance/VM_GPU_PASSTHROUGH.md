# Location de machine virtuelle avec GPU dédié (KVM/QEMU + VFIO)

Mise à jour : 14 décembre 2026. Profil expérimental `vm-gpu-vfio`, `hostGpuFirmware=none`. Code : `gpubnb-os/vm-gpu/`. CI : `.github/workflows/vm-gpu-passthrough.yml`. **Ce n'est pas un avis juridique.** Chaque point est marqué **Établi** (texte ou code lu, preuve citée), **Argument** (lecture défendable, non tranchée) ou **Inconnu**. La décision commerciale reste **NO-GO** (`FINAL_GO_NO_GO.md`).

Ce document met en œuvre le modèle 2 de `MARKETPLACE_LEGAL_VIABILITY.md` (« machine complète à distance, le client installe son système et ses firmwares ») et reprend le banc de la PR #443, la matrice de la PR #444, le registre et les preuves des PR #439 et #440.

## 1. Le modèle en une phrase

L'hôte GPUbnb démarre un système Linux libre qui **ne pilote jamais la carte louée et ne contient aucun firmware GPU** ; il lie toutes les fonctions de la carte à `vfio-pci` et la donne entière à **une seule** machine virtuelle, dans laquelle **le client installe son propre système, ses pilotes et ses firmwares**, depuis la source de son choix.

## 2. Ce qui tourne sur l'hôte, et sous quelle licence

| Composant | Rôle | Licence | Statut | Preuve |
|---|---|---|---|---|
| Linux (KVM, VFIO, IOMMU) | Virtualisation et attribution exclusive du GPU | GPL-2.0-only | Établi : aucune clause d'usage, d'hébergement ou de location | `fb5a425bd3b3`, `781942bb6d42` |
| QEMU | Machine virtuelle | GPL-2.0 | CONDITIONAL : notice et source à livrer avec l'ISO (B-04) | `139c64b7a9ae` |
| OVMF (edk2) | UEFI de la VM | BSD-2-Clause-Patent (OpenSSL intégré sous licence OpenSSL) | Établi : aucune restriction d'usage | `4dc477bbbff9` |
| SeaBIOS, iPXE | BIOS et démarrage réseau de la VM | LGPL-3.0 / GPL-2.0 (paquets Debian main) | À lire dans l'inventaire de l'ISO (B-04) | — |
| nftables, Python 3, Debian main | Isolation réseau, outil GPUbnb | GPL-2.0, PSF | Inventaire de l'ISO (B-04) | — |
| `gpubnb_vmgpu.py` | Contrôles, liaison, VM, récupération, banc | Code GPUbnb (licence à déclarer, D-5) | — | — |
| noVNC (paquet Debian `novnc`) | Écran de la VM dans le navigateur du client | MPL-2.0 (bibliothèques JavaScript incluses à lire dans l'inventaire) | À lire dans l'inventaire de l'ISO (B-04) ; aucune clause d'usage connue | — |
| `vm_gpu_runtime.py`, `workspace_gateway_v8.py` (agent) | Location : préparation, VM par session, pont console, arrêt et effacement | Code GPUbnb (D-5) | — | `VM_GPU_RENTAL_E2E.md` |
| **Firmware GPU (NVIDIA, AMD, Intel)** | **Aucun sur l'hôte** | — | Établi par construction et vérifié à chaque essai | section 3 |
| **Pilote GPU (nouveau, nvidia, amdgpu, radeon)** | **Jamais chargé sur l'hôte** | — | idem | section 3 |

Exclus par conception : NVIDIA vGPU, NVIDIA AI Enterprise, VMware, Citrix (licences payantes ou serveur de licences). Le profil n'utilise pas libvirt (LGPL-2.1, déjà CONDITIONAL) : l'outil pilote QEMU directement.

Aucun de ces composants ne demande de redevance, d'abonnement ni d'autorisation individuelle.

## 3. Preuve que l'hôte ne touche à aucun logiciel NVIDIA

1. **Établi (code).** `vfio`, `vfio-pci` et `vfio_iommu_type1` n'appellent jamais le chargeur de firmware du noyau : 74 fichiers de `drivers/vfio` de Linux 6.8 lus, 0 appel à `request_firmware` ni `<linux/firmware.h>` (`781942bb6d42`). Lier une carte à `vfio-pci` ne lit donc aucun fichier de firmware.
2. **Établi (code).** `vfio-pci` retire lui-même le framebuffer de démarrage d'une carte VGA (`aperture_remove_conflicting_pci_devices`, `vfio_pci_core.c` de Linux 6.8) : l'hôte n'a pas besoin d'un pilote GPU pour libérer la carte.
3. **Par construction.** L'ISO est construite avec la seule zone Debian `main` (`--archive-areas main`, `--firmware-chroot false`) ; un hook de construction échoue si un fichier existe sous `/lib/firmware/{nvidia,amdgpu,radeon,i915,xe}`, si un module `nvidia*.ko` existe, ou si un paquet vient de `non-free`, `non-free-firmware` ou `contrib`. La CI le revérifie sur le système de fichiers final.
4. **À chaque démarrage.** `nouveau`, `nvidia*`, `amdgpu` et `radeon` sont mis en liste noire (`modprobe.blacklist=` et `/etc/modprobe.d/gpubnb-vm-host.conf`, avec `install … /bin/false`).
5. **À chaque essai.** `gpubnb-vmgpu firmware-audit` (et le banc, avant et après) refuse l'hôte si un fichier de firmware GPU est présent, si un module GPU est chargé, si un module NVIDIA est installé, ou si le journal noyau montre un chargement de firmware GPU.
6. **VBIOS.** La ROM de la carte reste sur la carte : QEMU l'expose à la VM depuis le matériel. L'outil n'utilise jamais `romfile=` : GPUbnb ne copie, ne stocke ni ne distribue aucun VBIOS (Q-3 reste ouverte pour la licence du VBIOS lui-même, livré avec le matériel).

## 4. Droits commerciaux par constructeur

Lecture des licences déjà épinglées, appliquée au modèle 2. Statuts de `compliance/marketplace/admission-matrix.json` (vérifiée par `scripts/marketplace-matrix.mjs`) ; aucun n'est une qualification.

| Carte | Ce que le client installe dans sa VM | Licence déterminante | Statut | Motif |
|---|---|---|---|---|
| NVIDIA Kepler, GM107, GM108 | nouveau + NVK, sans fichier NVIDIA | aucune licence NVIDIA | CANDIDATE | microcode MIT de nouveau (`82e3f794c8a8`) |
| NVIDIA Maxwell 2 à Blackwell (dont GTX 1060, GTX 1650, GTX 1660, RTX 30xx) | nouveau + NVK, firmware `LICENCE.nvidia` **obtenu par le client** (dépôt de sa distribution) | `LICENCE.nvidia` | CANDIDATE (Argument fort) | le client est le « Customer » (1.1) qui utilise le firmware pour sa propre « Enterprise » (2.1.1) ; ni GPUbnb ni le propriétaire ne fournissent ni ne louent le logiciel (2.1.3) (`bc5225a57f49`) |
| NVIDIA GeForce / Titan | pilote propriétaire NVIDIA | licence du pilote 620.73.04 | **DENIED** | 1.1c « infrastructure you own or lease » est favorable, mais 2.8 (i) limite le logiciel GeForce aux cartes « you own » : le client ne possède pas la carte louée (`d088d505751b`) |
| NVIDIA professionnelle / datacenter | pilote propriétaire | non lue | UNCERTAIN | Q-4 |
| AMD GCN à RDNA 4, CDNA | amdgpu + Mesa, firmware amdgpu | `LICENSE.amdgpu` | CANDIDATE | aucune restriction d'usage, d'hébergement ni de location (`572872598565`) |
| Intel Gen9-Gen12, Arc | i915/xe + Mesa, GuC/HuC si besoin | `LICENSE.i915`, `LICENSE.xe` | CANDIDATE | même structure (`8542aeabf276`, `26b3c946f1f3`) |

Faits de support à connaître (sources secondaires, non épinglées) :

- **Argument.** NVIDIA a officiellement permis le passthrough des GeForce vers une VM à partir du pilote 465.89 (mars 2021), une VM par carte, sans SR-IOV ([KitGuru](https://www.kitguru.net/components/graphic-cards/joao-silva/nvidia-introduces-gpu-passthrough-beta-support-for-windows-virtual-machines), [Unraid](https://unraid.net/blog/big-news-nvidia-adds-official-support-for-virtualizing-geforce-gpus)). C'est une autorisation **technique** ; elle ne change pas les clauses 2.7 et 2.8 du pilote. Elle explique pourquoi l'outil ne masque pas l'hyperviseur (`kvm=off` inutile).
- **Inconnu.** `nvidia.com` n'est pas lisible depuis cet environnement : la page de support d'origine n'est pas épinglée.

### Restrictions qui découlent du texte, à reprendre dans les conditions de location

1. **Le client installe lui-même** son système, ses pilotes et ses firmwares, depuis une source qu'il choisit. GPUbnb ne fournit **aucune image contenant des fichiers NVIDIA**. Une image fournie par GPUbnb ne contient que des logiciels libres sans firmware GPU (Q-2 reste ouverte si un jour une image de distribution avec `firmware-nvidia-graphics` était proposée).
2. **Pilote propriétaire GeForce interdit au client** sur une carte louée (2.8 « you own »), tant que Q-4 n'est pas levée : à écrire dans les conditions. La pile ouverte nouveau + NVK + Mesa (Vulkan, OpenCL Rusticl, IREE, CubeCL) reste disponible. Pas de CUDA.
3. **Une carte, une VM, un client à la fois**, avec la carte entière (toutes ses fonctions) : pas de partage ni de découpage (pas de vGPU, pas de SR-IOV).
4. **Le propriétaire ne doit installer aucun pilote ni firmware GPU** sur l'hôte. L'outil le vérifie ; un hôte qui échoue à l'audit est refusé.
5. Le client déclare détenir les licences des logiciels qu'il installe (comme Vast.ai ou Clore.ai) ; cette clause **ne suffit pas seule** (`NVIDIA_OWNER_RENTAL_STUDY.md` 4.4) : c'est l'architecture (sections 1 à 3) qui porte l'argument.

Questions toujours ouvertes (aucune ne bloque les essais techniques) : Q-2, Q-3, Q-4, Q-5, Q-7 de `MARKETPLACE_LEGAL_VIABILITY.md`. D-8 (avis juridique) a été refusé faute de budget ; D-9 et D-10 (démarches gratuites) attendent l'accord de k.

## 5. Isolation de la VM

| Risque | Mesure | Où |
|---|---|---|
| DMA de la carte vers la mémoire de l'hôte | IOMMU obligatoire ; la carte n'est attribuée que si son groupe IOMMU ne contient que ses propres fonctions (et des ponts PCIe) ; le patch « ACS override » n'est jamais utilisé | `preflight`, `plan` |
| Interruptions injectées vers l'hôte | remapping des interruptions exigé ; `allow_unsafe_interrupts=Y` refusé (vfio le refuse aussi, `781942bb6d42`) | `preflight`, modprobe.d |
| Évasion de QEMU | QEMU lancé directement sous l'utilisateur `gpubnb-vm` (groupe `kvm` seulement) par l'outil, comme le fait libvirt (`-run-with`/`-runas` et `-daemonize` sont tués par le filtre seccomp, voir `VM_GPU_RENTAL_E2E.md` section 2), filtre seccomp (`-sandbox on,…,spawn=deny`), `-nodefaults`, aucun partage de fichiers hôte (ni 9p ni virtiofs), sockets QMP/VNC Unix dans un dossier `0700` de `gpubnb-vm` ; l'écran n'est joignable que par un pont sur `127.0.0.1` relayé par la passerelle GPUbnb (jeton à usage unique) | `build_argv`, `launch_vm`, `vm_gpu_runtime` |
| Disques de l'hôte (dont Windows) | le disque de la VM est un fichier qcow2 sous `/var/lib/gpubnb/vm` ; tout chemin `/dev/…`, tout périphérique bloc, tout lien symbolique et tout chemin hors de ce dossier sont refusés ; les contrôleurs de stockage et réseau ne sont jamais attribués | `safe_file`, `plan` |
| Réseau du propriétaire | réseau utilisateur QEMU ; nftables bloque toute nouvelle connexion de l'utilisateur `gpubnb-vm` vers les réseaux privés, le lien local et le loopback de l'hôte (10.0.2.2), sauf DNS | `host/gpubnb-vm-isolation.nft` |
| Données du client précédent | disque et variables UEFI supprimés (`wipe`) ; carte réinitialisée (FLR ou reset de bus) | `wipe`, `recover` |
| VRAM du client précédent | **ouvert** : une réinitialisation ne garantit pas l'effacement de la VRAM. En attendant un effaceur, règle : **extinction complète de la machine entre deux clients** ; l'agent refuse un second client tant que l'hôte n'a pas redémarré (marque sur tmpfs) | B-VM-2 |

## 6. Récupération après panne

| Panne | Ce qui se passe | Procédure |
|---|---|---|
| QEMU tué ou planté | la carte reste sur `vfio-pci`, jamais reprise par l'hôte | `gpubnb-vmgpu recover --yes` : arrêt des VM orphelines, vérification des liaisons, reset de la carte ; testé à chaque banc (panne simulée par `SIGKILL` puis nouvelle VM) |
| Carte bloquée (reset refusé) | la VM suivante ne démarre pas | extinction complète, puis redémarrage ; le banc signale les cartes sans méthode de reset |
| Hôte planté ou coupure de courant | — | clé USB : redémarrer suffit, rien n'est écrit sur les disques internes ; retirer la clé rend le PC à Windows inchangé. Hôte installé : `recover` au démarrage |
| Écran noir (carte unique liée à `vfio-pci`) | normal : la carte appartient à la VM | attendre la fin du banc (extinction automatique) ; maintenance par le réseau ou en démarrant sans la clé |
| Carte reprise par un pilote de l'hôte | refus : `recover` signale FAIL | redémarrer sur le profil VM |

## 7. Ce qui est prouvé, et ce qui ne l'est pas

- **Prouvé en CI (sans GPU physique)** : construction de l'ISO Debian main sans firmware GPU ; démarrage dans QEMU avec un IOMMU émulé et une carte d'affichage émulée ; contrôles IOMMU et remapping ; liaison à `vfio-pci` ; démarrage de VM recevant la carte par VFIO ; panne simulée et récupération ; disque interne émulé inchangé ; rapport sur la clé USB émulée. **Réussi le 14 décembre 2026** (run 49363398572, commit `2187505`) : hôte en KVM, IOMMU et remapping PASS, audit firmware PASS, carte vue par la VM de test en 16 s à chaque cycle, panne et récupération PASS, VM complète qui voit la carte (`1234:1111`) avec 0 fichier de firmware GPU, disque interne inchangé.
- **Location de bout en bout, en CI** (`VM_GPU_RENTAL_E2E.md`) : dans l'ISO démarrée sous QEMU, préparation par l'agent, VM de location sous KVM avec la carte émulée par VFIO, QEMU sous `gpubnb-vm` et seccomp, écran servi par noVNC et lu par WebSocket, reprise après redémarrage de l'agent, arrêt, effacement et reset ; hors ISO, Chromium ouvre la console noVNC d'un vrai QEMU (capture jointe aux artefacts). **Réussi le 15 décembre 2026** (runs 49424061865 et 49424053748, commit `f4b31fb8`) : 16 contrôles sur 16 dans les deux exécutions.
- **À prouver sur la GTX 1650 du propriétaire** (procédure `gpubnb-os/vm-gpu/windows/PROCEDURE_WINDOWS.md`) : groupe IOMMU réel, reset réel, VM qui lit la puce (registre PMC_BOOT_0) sans pilote ni firmware, cycles et récupération ; puis installation par le « client » d'un système dans la VM.
- **Non prouvé** : effacement de la VRAM (B-VM-2) ; cartes AMD et Intel (matériel D-2) ; tenue juridique du modèle (questions section 4).

## 8. Blocages propres au profil

| # | Blocage | Solution prévue |
|---|---|---|
| B-VM-1 | Aucun essai sur une vraie carte | banc automatique sur la GTX 1650 du propriétaire (prêt) |
| B-VM-2 | Effacement de la VRAM entre clients | extinction complète en attendant un effaceur libre (fenêtre PRAMIN par BAR0 sur NVIDIA, VM d'effacement Mesa sur AMD/Intel) |
| B-VM-3 | Réinitialisation incomplète de certaines AMD (Polaris, Vega, Navi 1x) | cycles du banc obligatoires ; module libre `vendor-reset` (GPL-2.0) à évaluer |
| B-VM-4 | Accès distant du client à la VM (console d'installation, SSH) | **console résolue** : noVNC par la passerelle GPUbnb (`VM_GPU_RENTAL_E2E.md`) ; SSH par la passerelle encore à relier |
| B-VM-5 | Notices et sources GPL de l'ISO | chantier A (B-04) |
| B-VM-6 | Cartes réseau de l'hôte qui exigent un firmware non libre | hors périmètre GPU ; à lister au banc |
