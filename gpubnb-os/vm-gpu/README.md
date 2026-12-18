# GPUbnb VM GPU host (profil `vm-gpu-vfio`)

Location d'une machine virtuelle avec un GPU entier et exclusif, par KVM/QEMU et VFIO. L'hôte ne pilote jamais la carte et **ne contient aucun firmware GPU** (`hostGpuFirmware=none`) ; le client installe son système, ses pilotes et ses firmwares dans la VM. Analyse des droits : [`docs/compliance/VM_GPU_PASSTHROUGH.md`](../../docs/compliance/VM_GPU_PASSTHROUGH.md). Décision commerciale : **NO-GO** ([`FINAL_GO_NO_GO.md`](../../docs/compliance/FINAL_GO_NO_GO.md)).

| Fichier | Rôle |
|---|---|
| `gpubnb_vmgpu.py` | outil unique, bibliothèque standard Python seulement |
| `data/nvidia-chips.json` | identifiant PCI et registre PMC_BOOT_0 vers puce NVIDIA (pci.ids, nouveau), avec empreintes des sources |
| `host/` | liste noire des pilotes GPU, règles nftables d'isolation, service de démarrage |
| `live/` | ISO live Debian main (`prepare-vm-host-live.sh`, `build-vm-host-iso.sh`) et script de démarrage du banc |
| `ci/qemu-vm-host-probe.sh` | essai imbriqué en CI : IOMMU émulé, carte émulée passée aux VM de test |
| `windows/` | essai physique depuis un PC Windows, sans toucher aux disques |
| `install/grub.cfg`, `host/gpubnb-host*` | GPUbnb OS installé sur le disque à côté de Windows (`scripts/windows/Install-GpubnbOs.ps1`) : démarrage `gpubnb.host=1`, partition de données ext4 formatée au premier démarrage, agent lié automatiquement ; essai `ci/qemu-next-to-windows.sh` |
| `test_vmgpu.py` | tests unitaires sur des arborescences `/sys` et `/proc` factices |

## Commandes

```sh
gpubnb-vmgpu preflight                      # lecture seule ; code 0 si une carte est éligible
gpubnb-vmgpu firmware-audit                 # lecture seule ; FAIL si un firmware ou pilote GPU est sur l'hôte
gpubnb-vmgpu plan --gpu 0000:01:00.0        # lecture seule ; fonctions qui seront attribuées
gpubnb-vmgpu bind --gpu 0000:01:00.0 --yes  # vfio-pci, /dev/vfio/N à l'utilisateur gpubnb-vm
gpubnb-vmgpu create --name r1 --disk-gib 64 --memory-mib 8192 --cpus 4 --iso /var/lib/gpubnb/iso/client.iso --ssh-port 2222 --yes
gpubnb-vmgpu argv --name r1 --gpu 0000:01:00.0    # affiche la ligne QEMU
gpubnb-vmgpu start --name r1 --gpu 0000:01:00.0 --yes
gpubnb-vmgpu stop --name r1 --yes
gpubnb-vmgpu wipe --name r1 --gpu 0000:01:00.0 --yes   # fin de location : disque et UEFI supprimés, carte réinitialisée
gpubnb-vmgpu recover --yes                  # après une panne
gpubnb-vmgpu release --gpu 0000:01:00.0 --yes      # maintenance : rend la carte au noyau
gpubnb-vmgpu bench --yes --full             # banc automatique (clé USB)
```

Toute commande qui modifie la machine exige root et `--yes`. Refus systématiques : chemin `/dev/…` ou périphérique bloc comme disque de VM, fichier hors de `/var/lib/gpubnb/vm`, lien symbolique, groupe IOMMU partagé avec un autre périphérique, contrôleur de stockage ou réseau, `allow_unsafe_interrupts`.

## Compatibilité visée

| Constructeur | Générations | État |
|---|---|---|
| NVIDIA | Kepler à Blackwell ; identification par pci.ids puis, dans la VM, par PMC_BOOT_0 | CI (carte émulée) ; GTX 1650 du propriétaire à essayer |
| AMD | GCN à RDNA 4 | même code ; avertissement sur les générations à reset incomplet (Polaris, Vega, Navi 1x) |
| Intel | Arc (carte dédiée) | même code ; les iGPU (GVT-g, SR-IOV) sont hors du profil |

## Récupération

Voir la section 6 de `docs/compliance/VM_GPU_PASSTHROUGH.md`. En bref : `recover --yes` après tout plantage de QEMU ; extinction complète si la carte refuse le reset ; sur clé USB, retirer la clé rend le PC intact.
