# GPUbnb OS Moby + Compute ouvert : matrice et contrôle local

Le présent document qualifie les **preuves à produire**, pas les configurations.
L'offre commerciale reste **NO-GO**. Aucune entrée d'admission n'est ajoutée.

| Pile / rôle | Droits à documenter | Preuve actuelle | Décision |
|---|---|---|---|
| GPUbnb OS Debian main + Moby/Engine + runc/containerd | Licences libres (Moby Apache-2.0) ; conserver licences, notices et sources correspondantes selon le paquet exact, l'ISO et les binaires redistribués. Ne pas confondre avec Docker Desktop. | Installation/stockage/XFS, limites et récupération testés en QEMU selon `docs/qualification/gpubnb-os-location.md`. | Hôte candidat ; pas de preuve GPU, de production ou de droits par famille. |
| Compute Open sur PoCL, llvmpipe ou lavapipe | Debian main et dépendances par archive ; image, inventaire et notices à vérifier. | Garde-fou CI pour comparer les résultats, compilation et isolation de laboratoire uniquement. | Candidat CPU ; jamais preuve GPU. |
| AMD GCN/RDNA/CDNA : amdgpu + RadeonSI/Rusticl (ou RADV/Vulkan) | Mesa en majorité MIT, notices par fichier ; firmware AMD binaire gratuit, non modifiable, redistribution conditionnée. Profil strict non satisfait par ce firmware ; seule exception ciblée FW_R1, notices encore nécessaires. Ne pas ajouter ROCm sans vérifier toutes ses dépendances. | Chemin README et mode `container-gpu` existants ; aucun GPU réel validé ici. | CANDIDATE sous FW_R1 ; viser d'abord une carte et un firmware exacts. |
| Intel Gen9–Gen12 sans GuC : i915 + Iris/Rusticl, éventuellement ANV | Mesa/Intel Compute Runtime libres selon composants ; vérifier par machine l'absence de firmware obligatoire pour le calcul. | Pile candidate historique ; pas d'essai matériel dans cette intervention. | CANDIDATE dans la matrice, pas admis. |
| Intel Arc / plateformes GuC : i915 ou xe + Iris/Rusticl/ANV | Firmware Intel binaire non modifiable, redistribution/notice sous conditions ; FW_R1 seulement. | Chemin candidat ; pas de preuve GPU/firmware exacte ici. | CANDIDATE sous FW_R1, pas admis. |
| GTX 1650 / Turing + nouveau/NVK/Rusticl | Mesa libre, mais le firmware NVIDIA signé du chemin de calcul reste soumis à sa propre licence. La matrice considère la vente de calcul UNCERTAIN ; la politique refuse les incertitudes. | Calcul CUDA de diagnostic historique sous Windows, non transposable au noyau Linux libre. | Non admis ; non testé par ce contrôle AMD/Intel. |
| GTX 1650 Windows + Docker Desktop + logiciel GeForce injecté | Conditions Docker Desktop et pilote hôte séparées ; absence de redistribution du pilote ne règle pas l'hébergement. | Diagnostic local historique uniquement. | Commercial DENIED dans la matrice ; aucun test externe/public autorisé par le prix nul. |

Sources : [politique GPUbnb](../../compliance/open-policy.json),
[matrice de marché](../../compliance/marketplace/admission-matrix.json),
[état Zero Royalty](../../docs/compliance/FINAL_GO_NO_GO.md),
[licences Debian](https://www.debian.org/legal/licenses/),
[Moby](https://github.com/moby/moby/blob/master/LICENSE),
[Mesa](https://docs.mesa3d.org/license.html),
[AMD firmware](https://kernel.googlesource.com/pub/scm/linux/kernel/git/firmware/linux-firmware.git/%2B/5e8604bf711921f55a8cfe25c2b9c44ede2c0d83/LICENSE.amdgpu),
[Intel firmware](https://github.com/intel/intel-linux-firmware/blob/main/LICENSE.i915),
[NVIDIA GeForce](https://www.nvidia.com/fr-fr/drivers/geforce-license/).

## Exécuter un calcul GPU, sans publication

Sur un hôte **de laboratoire** GPUbnb OS avec Moby local déjà en service,
choisir le nœud de rendu exact d'une carte AMD ou Intel et un digest d'image
Compute Open déjà revu et installé. Vérifier en amont qu'aucune session ni
aucun minage ne tourne sur cette carte. Ne pas exécuter ce contrôle sur une
machine de production ou utiliser un GPU réservé à quelqu'un d'autre.

```sh
# Depuis la racine du dépôt. Construire seulement dans le laboratoire.
docker --host unix:///var/run/docker.sock build -t gpubnb-compute-open:lab -f workspaces/compute-open/Dockerfile .
image_id=$(docker --host unix:///var/run/docker.sock image inspect --format '{{.Id}}' gpubnb-compute-open:lab)
python3 workspaces/compute-open/qualify-gpu.py --image "$image_id" --render-node /dev/dri/renderD128
```

Utiliser le vrai nœud, pas forcément renderD128. Un manifeste
`nom@sha256:…` préinstallé convient aussi. Un identifiant local de
configuration d'image n'est pas le digest d'un manifeste distribué ; conserver
les deux dans le dossier avant tout déploiement. Aucun téléchargement
d'image n'est effectué par le contrôle.

Le script vérifie le profil local Moby, l'identité PCI/sysfs et le module
amdgpu/i915/xe, passe **un seul** nœud de rendu (pas l'ensemble de /dev/dri),
écarte le chemin CPU, limite et isole un seul conteneur éphémère puis vérifie
sa disparition. Il force le mode GPU du probe Rusticl, vérifie le résultat
de **1 048 576** éléments et refuse les noms de moteurs logiciels. Il refuse
aussi un chemin non PCI, un serveur Desktop, un tag mutable et un nettoyage
non confirmé. Le JSON de succès indique toujours `admission: NOT_GRANTED`.

Ce contrôle n'est pas un attestateur distant : l'opérateur doit vérifier
l'intégrité de l'image utilisée et conserver la provenance de l'hôte. Il ne
valide pas Vulkan/IREE sur ces GPU, la coupure du minage, le nettoyage VRAM,
la résistance multi-locataire, le modèle juridique commercial, ni la persistance
après panne. Ne pas lever une quarantaine en se fondant sur ce résultat.

### Dossier attendu, avant toute nouvelle qualification

- modèle et adresse PCI de la carte, noyau, pilote, version Mesa et firmware exact ;
- version Moby et réception des protections GPUbnb OS : cgroups, XFS quotas,
  pare-feu, preuve GPU, absence de périphérique étranger, STOP et isolation ;
- digest image, SBOM, notices, fichiers de licence, sources correspondantes
  URL/SHA et licence des artefacts IREE/firmware ; verrouiller les paquets du
  build et attester les couches exactes réellement distribuées ;
- résultat témoin CPU séparé du résultat matériel, tests de deux locations
  successives et de nettoyage en panne puis revue indépendante des droits.
