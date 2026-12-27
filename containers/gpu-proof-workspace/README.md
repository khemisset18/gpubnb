# GPU Proof Workspace

Premier workload louable de GPUbnb. Le locataire ne fournit aucune commande, image, variable,
URL ou fichier. Le conteneur exécute uniquement un calcul GPU borné entre 30 et 600 secondes,
publie une preuve toutes les cinq secondes, puis est supprimé et vérifié par l'agent.

Le runtime doit être lancé sans réseau, sans capacité Linux, en lecture seule, sans montage hôte,
avec `no-new-privileges`, une limite de processus, de mémoire et de CPU, et une image GHCR
épinglée par digest.

## Sans logiciel NVIDIA

L'image ne contient aucun fichier NVIDIA : base Debian, un programme C et un noyau PTX écrit à la
main. Le pilote déjà installé sur la machine hôte (`libcuda.so.1`) est ouvert à l'exécution. À la
fin, chaque valeur calculée par la carte est comparée à celle du processeur (`gpu_result_mismatch`).

Essai du 27 décembre 2026, GTX 1650 sous Docker Desktop, options de `gpu_proof_command` : 30 s,
120 243 itérations, résultat vérifié, 77 °C au plus. Sans carte : `gpu_unavailable`, code 2.
Image publiée et signée `sha256:e211526c…`, relancée par le code de l'agent : 121 506 itérations.

Cartes : une version pour toutes les cartes NVIDIA que le pilote de la machine accepte ; seule la
GTX 1650 a été essayée. AMD et Intel ne sont pas pris en charge (l'ancienne image non plus).
