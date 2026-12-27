# Open compute Workspace (Zero Royalty candidate)

Remplace l'image `compute` fondée sur CUDA (refusée : EULA CUDA, `ad6f5853fba0`) par une pile entièrement ouverte :

| Couche | Composant | Licence | Origine |
|---|---|---|---|
| Base | `debian:trixie-slim`, épinglée par empreinte | paquets Debian `main` | Docker Hub |
| OpenCL | Mesa Rusticl (radeonsi, iris, llvmpipe) et PoCL (CPU) | MIT | Debian `main` |
| Vulkan | Mesa RADV, ANV, NVK, lavapipe ; chargeur Khronos | MIT ; Apache-2.0 | Debian `main` |
| Compilateur ML | IREE 3.14.0 (back ends `llvm-cpu` et `vulkan-spirv`) | Apache-2.0 WITH LLVM-exception (composants embarqués : voir les notices) | PyPI, épinglé par SHA-256 |
| Runtime ML | IREE v3.14.0 reconstruit depuis la source : pilotes `local-sync`, `local-task` et `vulkan` seulement, sans CUDA, HIP ni Tracy | Apache-2.0 WITH LLVM-exception, BSD-3-Clause, MIT | GitHub, épinglé par commit |
| Calcul Python | NumPy, SymPy | BSD-3-Clause | Debian `main` |
| Types ML | ml-dtypes 0.7.0 (dépendance de `iree.runtime`, inclut Eigen) | Apache-2.0 ; MPL-2.0 | PyPI, épinglé par SHA-256 |

Aucun paquet CUDA, NVIDIA ou ROCm : la CI le vérifie. La wheel PyPI du runtime IREE contient un pilote CUDA compilé avec `cuda.h` de NVIDIA ; elle n'est donc pas utilisée. Le build échoue si un fichier CUDA, HIP ou Tracy entre dans la wheel reconstruite, et `iree_smoke.py` refuse ces pilotes.

## Test de fumée

`smoke.sh` est le point d'entrée de l'image. Il exécute :

1. `clinfo -l` ;
2. une addition de vecteurs de 1 048 576 éléments vérifiée élément par élément, sur PoCL puis sur Rusticl (`services/compute/opencl-probe.cpp`) ;
3. `vulkaninfo --summary` ;
4. un calcul IREE de 4 096 éléments sur CPU et sur Vulkan, comparé à NumPy.

Sans GPU, le test passe par llvmpipe et lavapipe : c'est ce que fait la CI (`.github/workflows/compute-open-image.yml`). Avec un GPU AMD ou Intel transmis au conteneur (`--device /dev/dri`), les mêmes étapes exercent RADV, ANV ou radeonsi et iris.

## Ce qui manque avant une qualification commerciale

- l'inventaire des paquets de l'image, lu paquet par paquet (workflow « Workspace licence inventory », entrée `compute-open`) ;
- les notices et la source correspondante livrées avec l'image ;
- la publication par empreinte, qui relève d'une décision du propriétaire ;
- un essai sur du matériel réel, avec le firmware admis par le profil firmware.

Pour ne pas confondre le smoke CI (CPU ou rendu logiciel) avec un essai matériel,
utiliser le [contrôle GPUbnb OS Moby dédié](QUALIFICATION.md).
