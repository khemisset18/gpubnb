# Banc de qualification GPU GPUbnb (premier cas : NVIDIA GTX 1660)

- `bench/` : banc (`gpubnb_gpu_bench.py`), mesures OpenCL (`opencl_bench.py`) et IREE (`iree_bench.py`), connaissance des générations NVIDIA et de leurs firmwares (`nvidia-generations.json`), tests unitaires (`python3 -m unittest test_bench`).
- `cubecl-probe/` : sonde CubeCL (runtime wgpu/Vulkan seul, verrouillé) : axpy et chaîne de FMA vérifiés contre le CPU.
- `live/` : recette de l'ISO live de test (Debian trixie) et service qui lance le banc au démarrage.
- `ci/qemu-bench-probe.sh` : démarrage de l'ISO en QEMU avec clé USB et disque interne émulés (`.github/workflows/gpu-bench-iso.yml`).
- `windows/` : procédure d'essai sur un PC Windows et script de vérification en lecture seule.

Analyse technique et juridique : `docs/compliance/NVIDIA_TURING_QUALIFICATION.md`.

Lancement manuel sur un système live : `sudo /opt/gpubnb/bench/gpubnb-gpu-bench --modes nofw,signed,gsp --duration 600`. Ajouter `--vfio-try` pour l'essai d'attribution VFIO (non persistant).
