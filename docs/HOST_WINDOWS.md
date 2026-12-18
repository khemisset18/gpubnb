# GPUbnb Host sous Windows

Mise à jour : 17 décembre 2026.

## 1. En bref

| Ce que fait le Host | Windows 10/11 | Linux (Debian/Ubuntu) | GPUbnb OS |
|---|---|---|---|
| Installer l'application, le service et le tunnel | Oui (`gpubnb-host-windows-x64.exe`, une seule fenêtre d'autorisation) | Oui (`.deb`) | Intégré |
| Lier la machine au compte, prix, disponibilités | Oui | Oui | Oui |
| Diagnostic du PC pour la location de VM avec GPU dédié | Oui : `gpubnb-agent vm-gpu-readiness` | `gpubnb-vmgpu preflight` | `gpubnb-vmgpu preflight` |
| **Louer la carte entière en VM** | **Depuis le même PC** : il reste sous Windows et bascule tout seul sur GPUbnb OS le temps d'une location, puis revient (§4 bis) | Sur GPUbnb OS | Oui (KVM/QEMU + VFIO) |
| Location de conteneurs GPU (Workspaces) dans Windows | Non (voir §3) | Non hors GPUbnb OS | Selon la qualification de chaque Workspace |

La location tourne toujours sous GPUbnb OS. Sous Windows, l'application installe, relie, configure et vérifie le PC ; pour louer, le PC démarre sur GPUbnb OS, puis revient à Windows au redémarrage suivant.

## 2. Installation sans problème sur un PC neuf

Ce qui a été corrigé le 17 décembre 2026 :

1. **Runtime Visual C++.** Le tunnel `gpubnb-host-tunnel.exe` publié dans `host-test-latest` importait `VCRUNTIME140.dll` (lu dans sa table d'import). Les machines de CI l'ont, un PC Windows neuf pas toujours : le tunnel ne démarrait pas. Il est maintenant lié statiquement (`scripts/windows/Build-HostTunnel.ps1`). L'application Tauri l'était déjà (`STATIC_VCRUNTIME`), l'agent PyInstaller embarque ses propres DLL.
2. **Preuve en CI.** `scripts/windows/Assert-NoMsvcRuntimeImport.ps1` lit la table d'import PE (imports directs et différés) de chaque exécutable installé et refuse `vcruntime140*.dll`, `msvcp140*.dll`, `concrt140.dll`. Il tourne dans `host-windows-preflight`, `publish-host-test-release` et `scripts/verify-windows-release.ps1`.
3. **WebView2.** L'installeur embarque le programme d'amorçage WebView2 (`embedBootstrapper`, environ 1,8 Mo) au lieu de le télécharger. WebView2 est déjà présent sur Windows 11 et sur Windows 10 à jour ; c'est un filet de sécurité. Le runtime WebView2 est redistribuable gratuitement par Microsoft.
4. **Langue.** L'installeur s'affiche en français sur un Windows français, en anglais sinon.

Déjà vérifié à chaque publication (inchangé) : installation silencieuse, service `GPUbnbAgent` automatique et redémarré, répertoire `%ProgramData%\GPUbnb` limité à SYSTEM, Administrateurs et l'utilisateur qui installe (par SID, donc sur un Windows en français aussi), désinstallation propre.

Limite : les runners GitHub sont des Windows Server. Aucun essai n'a été fait sur un Windows 10/11 grand public fraîchement installé ; c'est ce que les contrôles 1 et 2 compensent sans le remplacer.

## 3. Pourquoi la location ne tourne pas dans Windows

| Voie | Verdict | Motif |
|---|---|---|
| Hyper-V sur Windows 10/11 (DDA ou GPU-P) | Refusée | Les conditions de licence de Windows client interdisent d'utiliser le logiciel « for commercial hosting » (clause lue dans les conditions de Windows 10 ; texte de Windows 11 à stocker comme preuve, microsoft.com inaccessible depuis la CI, voir B-13). DDA n'est documentée que pour Windows Server. |
| Hyper-V DDA sur Windows Server | Refusée | Louer des VM à des tiers depuis Windows Server exige une licence SPLA, payée chaque mois à Microsoft : c'est une redevance. |
| WSL2 | Impossible | WSL2 ne donne pas de périphérique PCI à Linux ; le GPU n'y est accessible qu'à travers le pilote Windows du constructeur. |
| Conteneurs GPU dans Windows (Docker Desktop, WSL2) | Refusée | Docker Desktop est payant au-delà de 250 salariés ou 10 M$ (`44c39c5e346d`, B-11) ; l'accès au GPU passe par le pilote GeForce de l'hôte, dont la clause 2.8 est refusée pour la location (`d088d505751b`, B-01). |
| **Démarrer le PC sur GPUbnb OS** | **Retenue** | KVM, QEMU, VFIO et OVMF sont libres et sans restriction de location ; l'hôte ne charge aucun pilote ni firmware GPU ; le client installe les siens dans sa VM. Statut commercial : celui du profil `vm-gpu-vfio` (FINAL_GO_NO_GO.md). |

## 4. Parcours d'un fournisseur sous Windows

1. Installer `gpubnb-host-windows-x64.exe`, lier la machine.
2. Lancer le diagnostic, en lecture seule :

   ```powershell
   & "$env:ProgramFiles\GPUbnb Host\gpubnb-agent.exe" vm-gpu-readiness
   ```

   Il vérifie le démarrage UEFI, la virtualisation (VT-x/AMD-V, en tenant compte d'un Hyper-V actif qui masque ces drapeaux), la présence d'une carte dédiée NVIDIA, AMD ou Intel Arc, la mémoire (mêmes seuils que `gpubnb-vmgpu preflight`), Secure Boot et BitLocker (rappel de noter la clé de récupération). L'IOMMU et le groupe de la carte ne sont lisibles que depuis Linux : GPUbnb OS les vérifie à son premier démarrage. Code de sortie : 0 prêt, 1 pas prêt, 2 vérification impossible. `--json` donne le rapport machine. Aucun identifiant de la machine n'est collecté.
3. Préparer la clé GPUbnb OS et démarrer dessus : `gpubnb-os/vm-gpu/windows/PROCEDURE_WINDOWS.md`.

## 4 bis. Bascule automatique : le PC reste sous Windows tant que personne ne loue

Demande du propriétaire (17 décembre 2026) : l'utilisateur se sert de son PC normalement ; s'il n'est pas là, la bascule se fait toute seule.

Prérequis : GPUbnb OS installé à côté de Windows (§4 ter), sur une partition du même disque, avec sa propre entrée de démarrage UEFI nommée `GPUbnb OS`. L'entrée par défaut reste Windows et n'est jamais modifiée : une coupure de courant ou un plantage ramène toujours sous Windows.

Règles (`agent/gpubnb_agent/boot_switch.py`, fonctions pures testées) :

| Situation au moment d'une location de carte entière | Action |
|---|---|
| Bascule automatique non activée par le fournisseur, ou hors de ses disponibilités | Refus, la location n'est pas acceptée par ce PC |
| Personne n'est connecté à Windows | Bascule automatique après 60 s d'avertissement |
| L'utilisateur n'a touché ni clavier ni souris depuis 10 min | Bascule automatique après 3 min de compte à rebours annulable |
| L'utilisateur est actif | Il est prévenu ; s'il ne répond pas en 2 min, il est considéré absent et la bascule suit (compte à rebours de 3 min) |
| L'utilisateur refuse ou repousse | Refus définitif pour cette location |

Retour à Windows, sous GPUbnb OS : seulement quand aucune location n'est active, que l'effacement (disque, variables UEFI, réinitialisation de la carte) est confirmé, qu'aucune réservation ne commence dans les 5 min, et 5 min après la fin de la location ; après un démarrage sans location, GPUbnb OS attend 15 min la réservation qui l'a déclenché. Un PC dédié peut rester sous GPUbnb OS.

Mécanismes, tous intégrés aux systèmes et gratuits : `bcdedit /set {fwbootmgr} bootsequence {GUID}` puis `shutdown /r` sous Windows, `efibootmgr --bootnext` puis `systemctl reboot` sous GPUbnb OS. Ce sont des démarrages « une seule fois » (UEFI BootNext).

Commandes (administrateur) :

```text
gpubnb-agent boot-switch status                    # entrées de démarrage ; code 0 si la cible est trouvée
gpubnb-agent boot-switch to-gpubnb-os --yes [--countdown 60]
gpubnb-agent boot-switch cancel --yes              # annule le redémarrage et le démarrage unique
gpubnb-agent boot-switch to-windows --yes          # depuis GPUbnb OS
```

Preuves : 25 tests unitaires (bcdedit en français et dans une langue inconnue, efibootmgr, entrée absente ou en double refusée, identifiant injecté refusé, règles ci-dessus) ; en CI Windows, `boot-switch status` lit la vraie sortie de `bcdedit`.

Les trois pièces sont reliées (branche `claude/project-thread-2349mm`) :

1. **API** (`apps/api/src/boot-companion.ts`) : la machine GPUbnb OS désigne sa machine Windows (`bootCompanionId`, même propriétaire). Tant que Windows est en ligne et prêt, l'annonce GPUbnb OS reste réservable (« démarrage de la machine en 2 min environ ») ; le heartbeat Windows reçoit l'ordre de bascule 10 min avant la location, celui de GPUbnb OS l'indication de retour.
2. **Host Desktop** : carte « Bascule automatique vers GPUbnb OS » (activer, jours et horaires), fenêtre « Quelqu'un veut louer votre carte graphique » (Redémarrer maintenant, Pas maintenant, Refuser) puis compte à rebours avec « Annuler le redémarrage ». L'inactivité clavier/souris est lue dans la session de l'utilisateur par un fil natif toutes les 15 s ; l'application démarre réduite à chaque ouverture de session (clé `Run` posée par l'installeur, retirée à la désinstallation, vérifiée en CI) et revient au premier plan une seule fois par demande.
3. **GPUbnb OS sur le disque** (§4 ter).

## 4 ter. Installer GPUbnb OS à côté de Windows

`scripts/windows/Install-GpubnbOs.ps1` (administrateur ; `-DryRun` affiche le plan sans rien changer) :

| Étape | Ce qui est fait | Ce qui n'est jamais fait |
|---|---|---|
| Vérifications | UEFI, disque GPT, place réellement libérable sur C: (30 Go laissés libres par défaut), BitLocker signalé | Aucune modification sans `-Yes` |
| Partitions | C: réduit de `SystemSizeGB + DataSizeGB` (4 + 100 Go par défaut) ; `GPUBNBOS` (FAT32, sans lettre de lecteur) ; partition de données de type Linux, formatée ext4 par GPUbnb OS au premier démarrage | Aucun fichier de Windows touché ; aucune partition existante formatée |
| Fichiers | Contenu de l'ISO vérifié par SHA-256, copie contrôlée par empreinte ; `gpubnb\host.json` (machine Windows, API, code de liaison 30 jours) | |
| Démarrage | shim et GRUB signés par Debian dans `\EFI\gpubnb` ; entrée « GPUbnb OS » (`bcdedit /copy {bootmgr}`) **ajoutée en dernier** | L'entrée par défaut et l'ordre existant ne changent pas |
| Échec | Retour en arrière automatique (`Uninstall-GpubnbOs.ps1`) | |

Premier démarrage (`gpubnb.host=1`, service `gpubnb-host`) : formate la partition de données seulement si elle ne porte aucune signature, détecte la carte éligible, lie sa propre clé avec le code (effacé ensuite), se rattache à la machine Windows, puis lance l'agent. La location et l'effacement sont ceux de l'ISO de test (KVM/VFIO, aucun firmware GPU sur l'hôte).

`Uninstall-GpubnbOs.ps1 -Yes` retire l'entrée, `\EFI\gpubnb`, les deux partitions (vérifiées par leur GUID) et rend l'espace à C:.

Preuves en CI :

* `host-windows-preflight.yml`, job `gpubnb-os-next-to-windows` (vert : run 50200581504) : installation réelle sur un Windows (machine virtuelle UEFI jetable de GitHub), contrôle des partitions, de `host.json`, de l'ordre de démarrage (inchangé, « GPUbnb OS » en dernier), de l'entrée trouvée par l'agent ; démarrage unique posé puis annulé ; désinstallation et C: rendu à l'octet près.
* `vm-gpu-passthrough.yml`, `qemu-next-to-windows.sh` (vert : run 50199124730) : disque GPT construit comme l'installeur, démarrage UEFI (OVMF) par `\EFI\gpubnb\shimx64.efi`, service hôte lancé, partition de données formatée ext4, carte émulée trouvée, configuration de l'agent écrite, partition « Windows » inchangée.

Limites connues : Secure Boot doit accepter l'autorité « Microsoft UEFI CA » qui signe shim (désactivée par défaut sur certains PC « Secured-core ») ; non essayé sur un PC physique ; la liaison réelle avec l'API n'est pas jouée en CI (pas de réseau dans la VM de test) ; l'interface Host Desktop n'a pas encore de bouton « Installer GPUbnb OS » (script en administrateur).

## 5. Signature de l'installeur (B-12)

Sans signature, Windows affiche « Windows a protégé votre PC » (bouton *Informations complémentaires*, puis *Exécuter quand même*). Options étudiées le 17 décembre 2026 :

| Option | Coût | Obstacle |
|---|---|---|
| Microsoft Store, paquet MSIX | Compte développeur individuel gratuit depuis septembre 2025 ; Microsoft signe lui-même le MSIX | Vérification d'identité du propriétaire ; le service Windows d'un MSIX exige les capacités restreintes `packagedServices` et `localSystemServices`, soumises à l'accord du Store (non confirmé) |
| Azure Artifact Signing (ex-Trusted Signing) | Abonnement mensuel, facturé dès la création du compte | Dépense récurrente : décision du propriétaire |
| Certificat Authenticode classique | Payant chaque année | Idem |
| SignPath Foundation | Gratuit | Réservé aux projets open source publics ; le dépôt est privé et sans licence déclarée (B-14) |
| Rester non signé | Gratuit | Avertissement SmartScreen à chaque installation |

Aucune de ces options n'est activée ici : la vérification d'identité et toute dépense appartiennent au propriétaire.
