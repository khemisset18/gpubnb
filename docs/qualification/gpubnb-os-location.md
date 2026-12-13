# GPUbnb OS · système de location

L’ISO diagnostique Debian devient un hôte de location : stockage dédié, partage des ressources, isolation des conteneurs loués, mises à jour signées et récupération. La couche est dans [`gpubnb-os/open-runtime/rental`](../../gpubnb-os/open-runtime/rental). [`prepare-live.sh`](../../gpubnb-os/open-runtime/prepare-live.sh) l’installe dans l’image avec [`install.sh`](../../gpubnb-os/open-runtime/rental/install.sh), le même script que la VM de qualification. Aucune location n’est autorisée par cette couche seule : l’[autorité d’admission](admission.md) reste la condition côté serveur.

## Démarrage

| Ordre | Unité | Rôle |
|---|---|---|
| 1 | `gpubnb-recovery.service` | `gpubnb.recovery` sur la ligne du noyau crée `/run/gpubnb/recovery` : Docker et son socket ne démarrent pas. |
| 2 | `gpubnb-storage.service` | Provisionne si demandé, puis monte le disque de données sur `/var/lib/gpubnb`. |
| 3 | `nftables.service`, `gpubnb-resources.service` | Pare-feu `inet gpubnb`, plafonds des tranches systemd calculés sur le matériel réel. |
| 3 | `systemd-networkd`, `systemd-resolved` | DHCP sur chaque interface filaire, DNS de l’hôte par le résolveur local. Une seule liaison suffit à `network-online.target`, attendue 60 s au plus. |
| 4 | `docker.service` | Démarre seulement si le disque de données est monté, les limites et le pare-feu en place, hors récupération. |
| 5 | `gpubnb-factory-reset.service` | En récupération seulement, avec `gpubnb.factory-reset=IDENTITÉ`. |
| — | `gpubnb-selftest.service` | Seulement avec `gpubnb.selftest` : contrôle sur l’appareil, utilisé par les essais QEMU. |

Sans disque de données, l’ISO reste un support de diagnostic : aucune location ne démarre.

## Stockage dédié

`gpubnb-storage provision DISQUE IDENTITÉ` ou `gpubnb.provision=IDENTITÉ` au démarrage. L’identité est le numéro de série du disque entier (`lsblk SERIAL`). Le formatage est refusé avec un motif `GPUBNB_STORAGE_PROVISION_REFUSED` si :

- l’identité ne correspond pas ou si le disque n’a pas de numéro de série ;
- ce n’est pas un disque entier, s’il a des partitions, est monté, utilisé (holders) ou porte le support live ;
- `wipefs` détecte une signature, le disque fait moins de 256 Mio, ou son premier ou son dernier Mio contient un octet non nul.

Un disque accepté reçoit une table GPT, une partition `GPUBNB-DATA` et un XFS `GPUBNB-DATA` (CRC, reflink). Au démarrage, seule une partition GPT nommée `GPUBNB-DATA` qui porte un XFS du même libellé est retenue ; deux candidates arrêtent le démarrage (`STORAGE_AMBIGUOUS`). Le montage se fait en `noatime,prjquota`, sans `nodev` : Docker lit les quotas par un nœud de périphérique créé dans sa racine (refus constaté en VM sinon). Les conteneurs restent confinés par `no-new-privileges` et le cgroup des périphériques. Si le noyau n’offre pas les quotas de projet XFS, le montage est refusé (`STORAGE_MOUNT_FAILED project_quota_unavailable`) : aucune location ne tourne sans plafond disque. Un disque déjà provisionné n’est jamais reformaté, même si `gpubnb.provision` reste sur la ligne de démarrage.

## Ressources et isolation

- **Tranches systemd.** La réserve de l’hôte vaut `max(2 Gio, 10 % de la RAM)`. `gpubnb-rental.slice` reçoit le reste en `MemoryMax`, sans swap, avec `CPUQuota = (n−1)×100 %` (50 % sur un seul cœur) et `TasksMax=16384`. `gpubnb-host.slice` garantit la réserve (`MemoryMin`). Les valeurs sont appliquées par `systemctl set-property --runtime`. Une machine sans 1 Gio louable est refusée.
- **Docker** ([`daemon.json`](../../gpubnb-os/open-runtime/rental/etc/daemon.json)).
  - Racine `/var/lib/gpubnb/docker`, pilote `overlay2` classique (snapshotter containerd désactivé), plafond par défaut de 20 Go par conteneur via les quotas de projet.
  - Pilote cgroup systemd et `cgroup-parent` `gpubnb-rental.slice`.
  - `icc=false`, `no-new-privileges`, `userland-proxy=false`, `live-restore`, journaux `local` bornés, ulimits, plage d’adresses dédiée.
  - DNS publics explicites (Quad9, Cloudflare), puisque les résolveurs du réseau local sont inaccessibles aux conteneurs.
- **Pare-feu** ([`nftables.conf`](../../gpubnb-os/open-runtime/rental/etc/nftables.conf)). Rien n’est exposé en entrée (DHCP client, ICMP limité, connexions établies). Les conteneurs loués n’atteignent ni l’hôte, ni le réseau local, ni les plages privées, lien-local ou CGNAT, en IPv4 et IPv6. La table est remplacée de façon atomique sans toucher aux règles de Docker.
- **Noyau** ([`99-gpubnb.conf`](../../gpubnb-os/open-runtime/rental/etc/99-gpubnb.conf)). `kptr_restrict`, `dmesg_restrict`, BPF non privilégié désactivé, `ptrace_scope=2`, SysRq désactivé, protections des liens et FIFO, filtrage de chemin inverse, redirections ICMP refusées.
- **Image.** Le hook live-build force la propriété root des scripts et unités copiés par un utilisateur non privilégié, avant l’activation des unités.

## Mises à jour signées

`gpubnb-update verify|stage DOSSIER` vérifie un lot `manifest` + `manifest.sig` avec la clé Ed25519 `/etc/gpubnb/update-signing.pub` (`openssl pkeyutl -rawin`). Le manifeste `gpubnb-os-update/1` porte la version, le noyau, et pour chaque fichier son SHA-256, sa taille et un nom sans chemin. `vmlinuz`, `initrd.img` et `filesystem.squashfs` sont exigés. Les liens symboliques et les doublons sont refusés.

Une version égale ou inférieure à la plus haute version installée ou déjà mise en attente est refusée. Le lot est copié dans l’emplacement inactif (A/B), revérifié après copie, synchronisé, puis renommé. `os/pending` enregistre l’emplacement, la version et trois essais de démarrage.

## Récupération

`gpubnb.recovery` empêche Docker et son socket de démarrer et laisse le disque de données monté pour inspection. `gpubnb.factory-reset=IDENTITÉ` n’est accepté qu’en récupération. Il vérifie que le disque monté porte cette identité, supprime conteneurs, images, volumes et espaces de travail, conserve les emplacements système et l’état, puis horodate la réinitialisation.

## Preuves

### Outils sur périphériques loop (`rental/test/local.sh`)

Exécuté en root dans le conteneur de la session (Ubuntu 24.04, noyau `6.18.44`, xfsprogs 6.6.0, OpenSSL Ed25519, nft) : **32/32 réussis**. Ce noyau n’a pas les quotas XFS ; le test vérifie alors le refus de montage et renvoie les étapes de quota à l’essai en VM.

Le test couvre :

- **Stockage.** Refus pour identité fausse, disque trop petit, système de fichiers présent, données dans le premier ou le dernier Mio ; disque refusé laissé intact ; provisionnement ; pas de second formatage ; libellés GPT et XFS ; argument de démarrage malformé.
- **Récupération.** Réinitialisation hors récupération refusée, disque d’une autre identité refusé, données du locataire effacées et emplacements système conservés.
- **Ressources.** Calcul des tranches ; machine trop petite refusée.
- **Mises à jour** (11 cas). Clé absente ; lot valide installé dans l’emplacement B ; rejeu ; retour arrière ; autre clé ; image ou manifeste modifiés ; lot non signé ; chemin hors du lot signé ; fichiers hors manifeste ignorés.
- **Configuration.** `nft -c` et JSON Docker.

La job CI `rental-host-tools` de [`gpubnb-os-diagnostic.yml`](../../.github/workflows/gpubnb-os-diagnostic.yml) rejoue ce test sur un runner Ubuntu.

### Noyau de distribution réel sous QEMU (`rental/test/vm.sh`)

[`vm.sh`](../../gpubnb-os/open-runtime/rental/test/vm.sh) installe la couche avec `install.sh` dans l’image cloud Ubuntu 24.04 du 17 octobre 2026, vérifiée par `SHA256SUMS` : noyau `6.8.0-147-generic`, Docker `29.1.3`, containerd `2.2.1`, runc `1.3.4`. Elle démarre ensuite six fois sous QEMU avec un disque vierge identifié par son numéro de série.

Quatre passages ont été nécessaires. Chaque défaut trouvé a été corrigé dans la couche, puis le scénario a été rejoué depuis l’image vierge.

| Passage | Défaut constaté | Correction |
|---|---|---|
| 1 | Docker refusait de démarrer : `Storage option overlay2.size not supported. Filesystem does not support Project Quota`. Pour lire les quotas, Docker crée un nœud de périphérique dans sa racine, ce que l’option `nodev` du montage interdisait. | Montage en `noatime,prjquota`. |
| 2 | L’auto-test échouait à l’import de son image (`docker import -q` n’existe pas). Une revue a aussi montré que `MemoryMin` de `gpubnb-host.slice` était borné par sa tranche parente `gpubnb.slice`, sans réserve propre. | Import sans `-q`. `MemoryMin` posé aussi sur `gpubnb.slice`, vérifié par `parent_memory_min`. |
| 3 | `invalid reference format` : les options de `docker run` de l’auto-test étaient placées après l’image. | Séparateur `--` entre options et commande. |
| 4 | Aucun. | — |

Quatrième passage, noyau `Linux version 6.8.0-147-generic … #147-Ubuntu SMP PREEMPT_DYNAMIC Thu Sep 24 11:33:16 UTC 2026` :

| Démarrage | Durée | Résultat |
|---|---|---|
| 1. Installation | 315 s | Docker et la couche installés dans l’image par `install.sh`, unités activées. |
| 2. Provisionnement | 250 s | `STORAGE_PROVISIONED gpubnb-vm-data`, `STORAGE_MOUNTED boots=1`, `RESOURCES_APPLIED memory_total=3914M rental_max=1866M host_reserve=2048M rental_cpu=100%`, `SELFTEST_OK storage_quota memory_limit rental_slice seccomp apparmor network=checked`. Systemd relit `MemoryMax=1956642816`, `MemoryMin=2147483648` sur `gpubnb-host.slice` et sur `gpubnb.slice`, pare-feu chargé. |
| 3. Redémarrage | 226 s | Pas de second formatage, `boots=2`, auto-test réussi, volume du locataire conservé. |
| 4. Récupération | 160 s | `RECOVERY_MODE rentals_disabled`, `FACTORY_RESET_DONE gpubnb-vm-data`, `SELFTEST_RECOVERY_OK docker=inactive`, volume du locataire supprimé. |
| 5. Après réinitialisation | 225 s | `boots=4`, Docker actif, auto-test réussi : l’hôte revient en service. |
| 6. Disque non vierge | 165 s | `STORAGE_PROVISION_REFUSED not_blank`, `SELFTEST_NO_STORAGE_OK docker=inactive`, aucun montage ; empreinte SHA-256 du disque inchangée. |

Résultat : **11/11** sur le code de `5ba4002`. La configuration réseau ajoutée ensuite pour l’ISO (DHCP par `systemd-networkd`) est prouvée par la sonde ISO ci-dessous ; dans la VM Ubuntu, le réseau vient de netplan.

### ISO Debian réelle (`rental-probe.sh`)

[`rental-probe.sh`](../../gpubnb-os/open-runtime/rental-probe.sh) démarre l’ISO construite par la CI en QEMU, avec un disque vierge identifié et la ligne de noyau de l’ISO. Il enchaîne quatre démarrages : provisionnement et auto-test, redémarrage, récupération avec réinitialisation, refus d’un disque non vierge. L’auto-test prouve aussi l’arrêt de Docker en récupération et sans disque de données.

| Commit | Exécution | Résultat |
|---|---|---|
| `3cbceeb` | [run 49151041988](https://github.com/khemisset18/gpubnb/actions/runs/49151041988) | L’ISO Debian trixie provisionne le disque, le monte (`boots=1`), applique les tranches et démarre Docker sous KVM. La sonde cherchait ses marqueurs en début de ligne, alors que la console les préfixe de l’horodatage du noyau et du nom de l’unité. Extraction corrigée. |
| `5ba4002` | [run 49152310623](https://github.com/khemisset18/gpubnb/actions/runs/49152310623) | Quota, plafond mémoire, tranche de location, seccomp et AppArmor validés sur l’ISO. Le contrôle réseau rendait `network=no_uplink`, alors que l’[exécution PR du même commit](https://github.com/khemisset18/gpubnb/actions/runs/49152316217) le validait : rien n’ordonnait l’auto-test après le réseau, et seul `ifupdown` avec `dhcpcd` pouvait obtenir un bail. Ajout de `systemd-networkd` en DHCP, de `systemd-resolved`, et attente de `network-online.target` par l’auto-test. |
| `056b84f` | [run 49153659611](https://github.com/khemisset18/gpubnb/actions/runs/49153659611) | **Réussi.** Provisionnement 27 s, redémarrage 23 s, récupération 11 s, refus 11 s. `SELFTEST_OK storage_quota memory_limit rental_slice seccomp apparmor network=checked` : un conteneur loué n’atteint ni la passerelle ni l’adresse de l’hôte, alors que l’hôte joint la passerelle. Le disque refusé reste identique octet pour octet. |

Dans l’image de `056b84f`, `ifupdown` restait installé à côté de `systemd-networkd` : deux clients DHCP pouvaient prendre chacun un bail sur la même liaison. Le hook de l’image retire `ifupdown` avec `dpkg --purge`, refusé si un autre paquet en dépend. L’auto-test échoue (`second_network_manager`) si `networking.service` ou une unité `ifup@` est active. La sonde recopie aussi ses marqueurs dans le journal de la job, les artefacts n’étant pas lisibles depuis la session.

## Blocages restants

1. **Activation A/B au démarrage.** Les lots sont vérifiés et préparés dans l’emplacement inactif, mais l’ISO démarre toujours son propre système. Démarrer `os/slot-X` demande une chaîne d’amorçage installée : GRUB sur disque ou un `configfile` lu sur `GPUBNB-DATA`, avec décompte des essais et retour automatique. L’ISO se construit désormais en CI, mais la chaîne d’amorçage A/B n’est pas écrite ; `deb.debian.org` reste refusé par le proxy de cette session.
2. **Clé de signature de production.** Aucune clé publique n’est livrée dans l’image : `gpubnb-update` refuse tout lot (`signing_key_not_provisioned`) tant que la clé, sa garde et sa rotation ne sont pas décidées.
3. **Mise en service sur machine réelle.** Les preuves viennent de VM QEMU (Ubuntu en émulation, Debian sous KVM en CI). Aucun hôte physique n’a démarré l’ISO de location avec un disque de données dédié.
4. **Matériel.** GPU, pilotes, firmwares, passage du GPU au conteneur loué, IOMMU, chiffrement du disque de données et effacement sur SSD réel (TRIM, blocs réservés) ne sont pas qualifiés. L’isolation par espace de noms utilisateur (`userns-remap`) n’est pas activée, sa compatibilité avec l’accès GPU devant être testée sur matériel.
5. **Installateur.** Le disque de données est provisionné par paramètre de démarrage ; aucun installateur interactif ni effacement contrôlé de disque usagé n’est fourni.
