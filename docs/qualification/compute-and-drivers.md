# GPUbnb Compute et qualification des pilotes

## Exécution vérifiée

La sonde [OpenCL](../../services/compute/opencl-probe.cpp) compile un noyau d’addition vectorielle, alloue les tampons sur le périphérique demandé, déclenche le calcul, relit la sortie et vérifie chaque élément. Le temps vient du compteur d’événements OpenCL et couvre le noyau. La mémoire affichée est la valeur déclarée par le pilote. Les temps d’initialisation, les transferts, la mémoire effectivement louable et la stabilité prolongée demandent des mesures séparées.

| Environnement | Moteur et périphérique | Résultat |
|---|---|---|
| VM GitHub Actions Ubuntu, commit `7f214436d6b1e12c57eff42d0b2053ceaf2db691` | PoCL 6.0+debian, AMD EPYC 7763 exposé au runner | 1 048 576 éléments contrôlés, 741 999 ns en mode CPU et 709 706 ns en mode automatique sur ce runner. La demande GPU et l’index hors limites sont rejetés. [Job](https://github.com/khemisset18/gpubnb/actions/runs/49123435303/job/151109705692) · [Preuves](https://github.com/khemisset18/gpubnb/actions/runs/49123435303/artifacts/16679674037) |
| Conteneur Linux de la session de qualification du 13 décembre 2026 (Ubuntu 24.04, noyau 6.18, sans GPU ni `/dev/kvm`), source SHA-256 `63ff3c94b0dc1c499fedcb3eb80038e8cbf204a170a0238f21f2cdb7e31fd554` | PoCL 5.0+debian (`pocl-opencl-icd 5.0-2.1build3`), CPU virtuel `cpu-skylake-avx512-Intel(R) Xeon(R) Processor @ 2.10GHz`, 14 721 101 824 octets déclarés | 1 048 576 éléments vérifiés, 1 321 985 ns de noyau en mode CPU ; le mode automatique retombe sur le CPU. La demande GPU échoue (`No available OpenCL compiler for requested device index 0`) et l’index hors limites est rejeté. Aucun résultat GPU n’est déduit de cet essai. |
| Hôte Windows, GTX 1650 (`10de:1f99`), pilote NVIDIA `610.91` | OpenCL GPU, 4 294 639 616 octets de mémoire déclarés | 1 048 576 éléments vérifiés, 1 379 264 ns de noyau. Exécutable local SHA-256 `1e4f540879b772d13c93f695d80656c873c2eddc482d01ecfafa6097f16bc093`. [Journal brut](gtx1650-windows-opencl.log) |

L’essai Windows a utilisé la même source C++ que la CI, les en-têtes Khronos `v2025.07.22` ([C](https://github.com/KhronosGroup/OpenCL-Headers/releases/tag/v2025.07.22), [C++](https://github.com/KhronosGroup/OpenCL-CLHPP/releases/tag/v2025.07.22)) et le compilateur MSVC déjà installé. La bibliothèque d’import a été dérivée de la liste d’exports d’`OpenCL.dll` fournie par l’hôte. Le test porte sur le pilote installé et ses droits doivent être évalués séparément avant une location.

L’Ubuntu WSL de l’hôte expose `/dev/dxg` et un dossier `/dev/dri`. Le compte de travail n’a pas accès à `/dev/kvm` et les outils Vulkan et OpenCL ne sont pas installés dans cette distribution. Les preuves GPU Open demandent un hôte Linux et un pilote Nouveau/NVK ou un autre moteur autorisé, avec l’identité du périphérique effectivement exécutant le calcul.

Sur Debian ou Ubuntu, avec `ocl-icd-opencl-dev`, `opencl-clhpp-headers` et un ICD installé, compiler et sélectionner explicitement le périphérique pour les relevés matériels.

```sh
c++ -std=c++17 -O2 -Wall -Wextra -Wpedantic -Werror services/compute/opencl-probe.cpp -lOpenCL -o opencl-probe
./opencl-probe cpu
./opencl-probe gpu 0
```

Le mode `auto` sélectionne un GPU si un ICD le signale disponible avec compilation de noyaux, puis cherche un CPU si aucun GPU de ce type est disponible. L’index est une position d’énumération locale. Pour une allocation de location, il faut une identité matérielle stable, le bail confirmé, un moteur autorisé et une politique de secours explicite.

## Matrice matérielle

| Famille | Pile à évaluer | État de cette campagne |
|---|---|---|
| NVIDIA GTX 16 / RTX 20 (Turing) | Nouveau, Mesa NVK/Zink, Vulkan et firmware exact | GTX 1650 calcul OpenCL sous Windows vérifié. Pile Linux, firmware, rendu et isolation à vérifier |
| NVIDIA RTX 30 (Ampere) | Nouveau/NVK, firmware et capacités par modèle | À vérifier |
| NVIDIA RTX 40 (Ada) | Nouveau/NVK, firmware et capacités par modèle | À vérifier |
| NVIDIA RTX 50 (Blackwell grand public) | NVK et noyau adaptés, firmware et capacités par modèle | À vérifier |
| NVIDIA Tesla ou RTX professionnelle | Génération et identifiant PCI exacts, NVK par carte ou pile sous droits vérifiés | À vérifier |
| AMD GPU | AMDGPU, Mesa RADV/Rusticl et ROCm par modèle | À vérifier |
| Intel GPU | Mesa ANV/Rusticl et composants oneAPI par modèle | À vérifier |
| AMD CPU x86-64 | PoCL | Calcul numérique sur le runner vérifié |
| Intel CPU x86-64 | PoCL | Calcul numérique vérifié sur un CPU virtuel Xeon Skylake AVX-512 (session de qualification). CPU physique identifié à vérifier |
| ARM CPU | PoCL ou moteur CPU du Workspace | À vérifier |

Mesa documente la prise en charge NVK jusqu’à Ada et pour le Blackwell grand public, exigeant au moins un noyau Linux 6.6. Ces données orientent le test du modèle exact. Rusticl cible OpenCL et son activation doit être vérifiée pour le pilote Gallium retenu. [NVK](https://docs.mesa3d.org/drivers/nvk.html) · [Rusticl](https://docs.mesa3d.org/rusticl.html)

La qualification Open doit croiser le PCI ID et le sous-système, la version du noyau, la version du pilote utilisateur, les empreintes des firmwares, la version du moteur, les mesures en charge et le résultat d’isolation. Pour l’IA, qualifier Vulkan et les moteurs d’inférence/entraînement au niveau du format de modèle et des opérations prises en charge. Pour la vidéo et Gaming, mesurer les débits, la latence et le rendu depuis le navigateur sur le périphérique effectivement loué.

## Droits NVIDIA à vérifier par version

- **Pilote**. L’accord NVIDIA consulté limite notamment la location ou la fourniture d’hébergement commercial en 2.7 et réserve l’usage GeForce/Titan au matériel détenu en 2.8, avec restriction de déploiement en datacenter. Identifier le texte applicable au pilote précis, le type d’exploitation et toute autorisation écrite spécifique. [Accord du pilote](https://www.nvidia.com/en-us/drivers/nvidia-license/)
- **Modules noyau**. NVIDIA publie les sources des modules ouverts et documente les cartes Turing et ultérieures prises en charge. Le firmware GSP et les bibliothèques d’espace utilisateur exigent chacun le relevé de leur version et de leurs droits. [Modules NVIDIA](https://github.com/NVIDIA/open-gpu-kernel-modules/) · [Dépôt des firmwares Linux](https://gitlab.com/kernel-firmware/linux-firmware)
- **Toolkit et bibliothèques**. Le Toolkit est couvert par le contrat CUDA et son supplément. La bibliothèque exacte, sa version, sa provenance, son mode de distribution et les avis accompagnant le binaire déterminent les vérifications, y compris pour cuDNN. [Contrat CUDA](https://docs.nvidia.com/cuda/eula/index.html) · [Contrat cuDNN](https://docs.nvidia.com/deeplearning/cudnn/latest/reference/eula.html)
- **Virtualisation**. Les modes vPC et vWS décrits par NVIDIA exigent une licence par VM active et les usages vApps suivent d’autres métriques. Pour VFIO, vérifier le contrat du pilote invité, l’autorisation d’hébergement, la carte exacte et le support du passage de périphérique. [Licences vGPU](https://docs.nvidia.com/vgpu/licensing-faq.html)
