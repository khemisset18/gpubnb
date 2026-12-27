# GPUbnb — chemins Zero Royalty avant ouverture Compute

État : sauvegarde de la qualification sur branche dédiée ; aucun changement
de `main`, de l’exchange ou du registre. Le site public reste la seule cible
du parcours utilisateur. Une qualification technique et des preuves de droits
sont des conditions de mise en service, pas des options.

## Choix d’architecture

| Chemin | Usage prévu | Briques à reprendre | Verdict |
|---|---|---|---|
| GPUbnb OS Debian + Moby + AMD RadeonSI/Rusticl, éventuellement Vulkan RADV | Compute natif GPU sans Docker Desktop ni CUDA | `gpubnb-os/open-runtime/`, `workspaces/compute-open/`, GPU exact, quotas XFS et cgroups existants | Premier candidat si modèle, firmware et droits concordent. Firmware binaire conditionnel : contrôler FW_R1 avant diffusion. |
| GPUbnb OS Debian + Moby + Intel Iris/Rusticl, éventuellement ANV | Compute GPU ; génération et besoins firmware à mesurer | Même image et même contrôle de qualification, sans créer un deuxième moteur de location | Deuxième candidat. Gen9–Gen12 sans GuC et Intel moderne avec firmware ne partagent pas le même verdict. Un nom Intel UHD dans Windows ne prouve pas l’accès au GPU réel sous Linux. |
| GPUbnb OS + Mesa NVK/Vulkan sur NVIDIA | Piste Vulkan sans CUDA installé dans l’image | NVK et IREE ouverts, preuve de calcul à ajouter pour le GPU exact | Mesa annonce le support des GTX 16xx dans sa pile NVK ; ne rien admettre sans analyse du firmware signé et preuve d'usage. La compatibilité Vulkan n’est pas une autorisation de location. |
| KVM/QEMU/VFIO + Linux invité | Carte entière isolée par l’IOMMU, adaptée à la VM GPU | Candidat KVM/VFIO GPUbnb et protections de reprise existantes | Ne contourne pas la licence du pilote invité ni du firmware. Prouver groupe IOMMU exclusif, reset, mémoire, arrêt et retour au propriétaire. QEMU est libre sous licences par composant, pas exemption pour le guest. |
| PoCL CPU, llvmpipe/lavapipe | Comparaison de référence, CI, essais d’isolation | Tests déjà présents dans Compute ouvert | Pas une prestation GPU. Ne jamais admettre un GPU d’après ce résultat. |
| GTX 1650 Windows + Docker Desktop + CUDA injecté | Diagnostic existant, non garanti pour un service avec des tiers | Preuve CUDA et récupération Windows, sans réintroduire ce pilote dans la pile ouverte | Ne pas ouvrir les locations externes sur cette configuration sans preuve de droits applicables. Aucune licence commerciale n’est déduite d’un prix de 0 SOL. |

**Recommandation:** qualifier une première carte Linux AMD RadeonSI ou Intel Iris,
sur la pile déjà développée. Commencer par une addition vérifiée élément
par élément et l’isolation du nœud GPU exact. Tester ensuite l’arrêt,
la coupure d’alimentation et la restitution avant d’étendre à Vulkan/IREE,
à la VM GPU et aux 14 Workspaces. Aucun fournisseur, abonnement ou logiciel
payant ajouté au chemin ouvert.

Sources : [Mesa Rusticl](https://docs.mesa3d.org/rusticl.html),
[Mesa NVK](https://docs.mesa3d.org/drivers/nvk.html),
[IREE Vulkan](https://iree.dev/guides/deployment-configurations/gpu-vulkan/),
[VFIO Linux](https://docs.kernel.org/driver-api/vfio.html),
[Licence QEMU](https://www.qemu.org/docs/master/about/license.html),
[licence GeForce](https://www.nvidia.com/fr-fr/drivers/geforce-license/),
[licence Docker Desktop](https://docs.docker.com/subscription-billing/desktop-license/).

## Protocole signé et état

Le rapport de disponibilité doit passer le contrôle de signature de corps v2
et la protection anti-rejeu existants, puis correspondre à la session, à l’image,
à la carte exacte et au bail encore détenu. Le serveur fixe une empreinte de ce
bail, pas le jeton brut, pour revalider au démarrage. Le GPU garde son attribution
si le bail change ou si le navigateur n’a pas accès. La première réception de
nettoyage ne libère ni le GPU ni le bail : si un job est toujours actif ou
si une preuve signée manque, aucune libération ne doit être inférée.

Ce protocole n’autorise pas encore le parcours public : les fonctions agent ne
sont pas câblées à la boucle installée ; il reste la confirmation durable de
libération locale côté serveur, la reprise avec opt-in par carte, l’image
et la configuration admissibles, puis un essai à deux PC sans transaction.
