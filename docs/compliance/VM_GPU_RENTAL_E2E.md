# Location d'une machine virtuelle avec GPU dédié, de bout en bout

Mise à jour : 14 décembre 2026. Workspace `vm-gpu`, mode de virtualisation `kvm-vfio`, profil hôte `vm-gpu-vfio` (`hostGpuFirmware=none`). Suite de `VM_GPU_PASSTHROUGH.md` (PR #445), qui décrit l'hôte, les licences et l'isolation. **Ce n'est pas un avis juridique. La décision commerciale reste NO-GO** (`FINAL_GO_NO_GO.md`, section 17) : le registre d'admission ne contient aucune combinaison, donc aucune location payante ne peut démarrer.

## 1. Le parcours

| Étape | Qui | Ce qui se passe | Code |
|---|---|---|---|
| Catalogue | API | `vm-gpu` est un Workspace BETA, profil `ISOLATED_VM`, surface `DESKTOP`. Il exige la virtualisation matérielle, ni Docker, ni CUDA, ni VRAM mesurée par un pilote (l'hôte n'en charge aucun) | `workspace-manifests.ts`, `workspace-runtime-profiles.ts`, `machine-workspace-catalog.ts` |
| Inventaire | agent | la carte louée est lue dans sysfs (`pci-<adresse>`, pilote `vfio-pci`), puisque l'hôte n'a pas de `nvidia-smi` | `accelerators.py` (`VfioPassthroughProvider`), `vm_gpu_runtime.pci_accelerators` |
| Réservation | locataire | `POST /bookings/:id/workspace/vm-gpu` : même garde d'admission que tous les Workspaces (`admitLaunch`), session `KVM_VFIO`, tâche `WORKSPACE_PREPARE` | `workspace-renter-routes.ts` |
| Admission | API | une combinaison `kvm-vfio` ne lance que `vm-gpu`, une combinaison `container` ne le lance jamais. L'« image » admise est l'outil hôte VM, épinglé par son SHA-256 | `admission-authority.ts` (`launchVirtualisation`), `runtime_images.workspace_image` |
| Préparation | agent | audit firmware (aucun firmware ni pilote GPU sur l'hôte), contrôle IOMMU de la carte, liaison de toutes ses fonctions à `vfio-pci`. Étapes rapportées : `VERIFYING_HOST_FIRMWARE`, `VERIFYING_IOMMU`, `BINDING_VFIO` | `vm_gpu_runtime.prepare`, `cli.py`, `server.ts` |
| Démarrage | agent | une VM par session (disque qcow2 et variables UEFI propres), QEMU/KVM lancé **sans privilèges** (utilisateur `gpubnb-vm`, groupe `kvm`) sous filtre seccomp, carte passée par VFIO. La carte louée doit être celle que l'autorité de ressources a attribuée à la session | `workspace_gateway_v8.py`, `gpubnb_vmgpu.launch_vm` |
| Écran | locataire | la console VNC de la VM (socket Unix privé) est servie par noVNC sur un port `127.0.0.1` que la passerelle GPUbnb relaie, comme tout Workspace : page, fichiers noVNC, WebSocket binaire | `vm_gpu_runtime.ConsoleBridge` |
| Ouverture | locataire | bouton « Ouvrir l'écran de la VM » : jeton d'accès à usage unique, cookie limité au chemin de la session | `workspace-bookings.js`, `workspace-open-guard.js` |
| Redémarrage de l'agent | agent | la VM en cours est reprise (même disque, même processus), jamais recréée ; `recover` ne l'arrête pas (`rental.active`) | `VmGpuRuntimeManager.start` |
| Fin | agent | VM arrêtée, disque et variables UEFI supprimés, carte réinitialisée. `cleaned=true` seulement si les trois sont prouvés ; sinon l'API met la machine en quarantaine | `VmGpuRuntimeManager.stop`, `workspace-gateway.ts` |
| Client suivant | agent | refusé tant que l'hôte n'a pas redémarré (marque sur tmpfs), parce qu'une réinitialisation n'efface pas la VRAM (B-VM-2). Une seule VM par carte | `assert_card_fresh`, `vm_gpu_card_busy` |

## 2. Défaut trouvé et corrigé dans l'outil hôte

**Établi (essai local, QEMU 8.2.2).** La commande `start` de la PR #445 lançait QEMU avec `-sandbox on,…,elevateprivileges=deny,spawn=deny,…` **et** `-run-with user=gpubnb-vm` (ou `-runas`) **et** `-daemonize`. QEMU était tué par son propre filtre seccomp : `SIGSYS` sur `setgid` (appel 106) pour le changement d'utilisateur, et sur `clone` (appel 56) pour `-daemonize` (journal d'audit du noyau). Aucune VM de location ne pouvait donc démarrer ; le banc n'utilisait pas ce chemin.

Correction, sur le modèle de libvirt : l'outil lance QEMU **déjà** sous l'utilisateur `gpubnb-vm` (uid, gid, groupe `kvm` seulement), dans sa propre session, après avoir donné le dossier de la VM à cet utilisateur et relevé la limite de mémoire verrouillée (VFIO épingle toute la RAM de la VM). Le filtre seccomp reste complet. Le fichier pid, écrit par QEMU non privilégié, n'est cru que pour un processus vivant, nommé d'après la VM et appartenant au propriétaire du dossier : il ne peut pas faire signaler un autre processus par root. L'effacement ne refuse plus un lien laissé par QEMU dans le dossier (suppression sans suivre les liens).

**Second défaut, trouvé par la CI de cette PR (établi).** Le service de la clé de test (`gpubnb-vmgpu-boot.service`) avait `StandardInput=tty` sur `tty1`, où le login (`getty@tty1`) démarre aussi. Avec une entrée tty, systemd attend que le terminal soit libéré par son processus de contrôle (systemd.exec(5)) ; le login ne le libère jamais. Selon l'ordre de démarrage, le banc ou l'essai de location ne commençait donc jamais : deux exécutions bloquées 30 et 70 minutes sans une ligne. Le script ne lit pas son entrée : `StandardInput=null`, sortie seule sur `tty1`. La même cause faisait expirer le contrôle informatif `fullGuest` du banc (la VM de test démarre avec la même unité) ; son résultat passe maintenant par un second port série de la VM, sans console ni login, et le contrôle réussit (runs 49426040483 et 49426032402, commit `58f01e48` : VM complète en 25 à 55 s, carte `1234:1111` vue, aucun fichier de firmware GPU dans la VM ; banc 5 contrôles sur 5 et location 16 sur 16). Enfin, chaque ligne est écrite seule sur le port série (le login série raccroche la ligne à son démarrage), et l'essai de location horodate ses étapes, affiche les piles si une étape traîne et s'arrête à 1 500 s.

## 3. Ce qui est testé, et comment

| Niveau | Où | Ce qui est réel | Ce qui est simulé |
|---|---|---|---|
| Unitaires agent | `agent/tests/test_vm_gpu_runtime.py` | réglages, empreinte admise, contrôle de la location, inventaire sysfs, trames WebSocket, refus de chaque étape de préparation | réponses de l'outil |
| Cycle de vie | idem, `PythonVmLifecycle` (CI agent) et `QemuVmLifecycle` (CI VM) | **code de l'outil hôte** (création, démarrage sans privilèges, pid, arrêt, effacement), pont console, WebSocket RFB, reprise après redémarrage de l'agent, une VM par carte, redémarrage exigé | audit firmware, IOMMU, `vfio-pci` et reset de carte (aucune carte sur le runner) ; la VM est une petite VM RFB en Python ou un **vrai QEMU** (TCG) |
| Passerelle | idem, `GatewayVmSession` | superviseur final (v8) : session `vm-gpu` reçue de l'API, autorité de ressources, empreinte admise, enregistrement du port, relais HTTP de la page, arrêt et `cleaned=true` | API |
| Navigateur | idem, `BrowserConsole` (CI VM) | **Chromium** (Playwright) charge la page, **noVNC du paquet Ubuntu** se connecte et dessine l'écran d'un **vrai QEMU** ; capture jointe aux artefacts | — |
| Bout en bout imbriqué | `gpubnb-os/vm-gpu/ci/qemu-vm-rental-e2e.sh` + `ci/rental_e2e.py` | ISO hôte démarrée avec IOMMU émulé ; dedans, **sans simulation** : audit, préflight, liaison `vfio-pci` de la carte émulée (`1234:1111`), VM de location sous KVM avec la carte par VFIO (vue dans l'arbre PCI de la VM), QEMU sous `gpubnb-vm`, page et noVNC de Debian, RFB par WebSocket, reprise, arrêt, effacement, reset, carte toujours sur `vfio-pci`, audit firmware après | la carte est émulée (aucun émulateur n'expose une puce NVIDIA) |
| API | `apps/api/test/*.test.ts` | routes, listes de slugs, compatibilité, étapes de préparation acceptées, règle `kvm-vfio` de l'admission | — |

**Réussi dans la CI** (commit `f4b31fb8`, runs 49424061865 et 49424053748, 15 décembre 2026) : les 16 contrôles de l'essai imbriqué passent dans les deux exécutions. QEMU tourne sous `gpubnb-vm` avec le filtre seccomp, la VM voit la carte émulée `1234:1111` passée par VFIO, la poignée de main RFB passe par le WebSocket du pont (`RFB 003.008`, 640×480, sous-protocole `binary`), la VM est reprise après redémarrage de l'agent, puis arrêtée, effacée et la carte réinitialisée (démarrage 1 s, arrêt 62 s : la VM sans système ignore l’extinction ACPI et QEMU est arrêté par SIGKILL après 60 s). Banc et location prennent 2 minutes chacun. Le job `rental-runtime` (vrai QEMU sous un utilisateur non privilégié, Chromium et noVNC) et les 39 autres contrôles sont verts.

Essai local du 14 décembre 2026 (conteneur sans KVM) : suite complète de l’agent 474 tests réussis, 4 ignorés, dont les 19 tests VM (le vrai QEMU démarré sous `nobody`) ; outil hôte 31 tests réussis ; navigateur : `{"status":"connecté","canvas":{"width":720,"height":400}}`, capture `docs/compliance/evidence/vm-gpu-console-qemu.png` (écran SeaBIOS d’un vrai QEMU vu par noVNC) ; API : 766 tests réussis sur 768 (2 ignorés), 0 échec, avec Postgres 16 et Valkey 8.1.

## 4. Ce qui reste à prouver ou à décider

- **Essai sur la GTX 1650 du propriétaire** (B-VM-1) : `gpubnb.rentale2e=1` sur la clé de test fait le même parcours qu'en CI avec la vraie carte. Rien ne remplace cet essai.
- **Effacement de la VRAM** (B-VM-2) : non prouvé. Règle appliquée par le code : pas de second locataire sans redémarrage de l'hôte ; règle documentée : extinction complète.
- **Installation de l'agent sur un hôte VM** : l'ISO actuelle est une clé de test (banc et essai de location). Un hôte de production a besoin d'un service agent lancé en root avec `KillMode=process` (les VM survivent à un redémarrage de l'agent) et d'un réglage `vmGpu` (adresse PCI de la carte, modèle, VRAM).
- **Accès SSH** à la VM par la passerelle : non relié (la console suffit pour installer et utiliser le système).
- **Autorité de ressources** : n'accepte que des cartes NVIDIA (`rental_gpu_vendor_not_qualified`), comme pour les conteneurs ; à ouvrir à AMD et Intel avec D-2.
- **Licences** : noVNC (MPL-2.0) et ses dépendances Debian sont à lire dans l'inventaire de l'ISO hôte (B-04, B-VM-5) avant toute qualification.
