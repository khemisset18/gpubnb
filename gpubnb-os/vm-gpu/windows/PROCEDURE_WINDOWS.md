# Essai physique du profil VM GPU sur votre PC Windows (GTX 1650 ou autre carte)

Durée : environ 30 minutes, dont 15 à 20 minutes sans intervention. **Windows et vos disques ne sont ni modifiés ni effacés** : l'ordinateur démarre une fois sur la clé USB, le système GPUbnb tourne en mémoire vive, les machines virtuelles de test n'ont aucun disque, puis l'ordinateur s'éteint seul. Au prochain démarrage normal, Windows se lance comme avant.

Le banc détecte lui-même la carte (modèle, puce, génération) : GTX 1650 (Turing, TU117) d'après vos essais précédents, mais une GTX 1060 (Pascal), une GTX 1660 (Turing) ou une RTX 30xx (Ampere) sont gérées de la même façon.

## Ce qu'il faut

- Une clé USB de 4 Go ou plus, **dont le contenu sera effacé** (seule la clé est effacée).
- L'ISO de test `gpubnb-vm-host.iso` et son fichier `SHA256SUMS`, dans l'artefact `gpubnb-vm-host-iso` du workflow « VM GPU passthrough host » de la PR (onglet *Checks*, puis *Artifacts*, compte GitHub requis).
- [Rufus](https://rufus.ie) (logiciel libre GPL-3.0, version portable, aucune installation).

## Étapes

1. **Vérifier l'ISO (lecture seule).** Dans le dossier téléchargé :
   `powershell -ExecutionPolicy Bypass -File .\Verifier-GPUbnb.ps1 -Iso .\gpubnb-vm-host.iso -Sums .\SHA256SUMS`
   Le script doit afficher `OK`. Si BitLocker est actif, notez votre clé de récupération par précaution.
2. **Écrire la clé avec Rufus.** Choisir la clé USB dans *Périphérique* (vérifiez le nom et la taille : c'est elle qui sera effacée), puis l'ISO, schéma **GPT**, système de fichiers **FAT32**, *Démarrer*, puis **« Écrire en mode Image ISO (recommandé) »** : la clé reste inscriptible et recevra le rapport.
3. **Démarrer une fois sur la clé.** Clé branchée, redémarrer et appuyer sur la touche du **menu de démarrage ponctuel** : F12 (Dell, Lenovo, Gigabyte), F8 (ASUS), F11 (MSI, ASRock), Échap ou F9 (HP). Choisir *UEFI: nom de la clé*. Secure Boot peut rester actif.
4. **Laisser tourner.** Un message s'affiche pendant 20 secondes, puis le banc démarre. **Si la GTX est votre seule carte graphique, l'écran s'éteint pendant le test : c'est normal**, la carte est alors donnée à la machine virtuelle de test. L'ordinateur s'éteint seul à la fin (15 à 20 minutes).
5. **Récupérer le rapport.** Retirer la clé, redémarrer : Windows se lance normalement. Sur la clé, dossier `GPUbnb-rapports\vm-report-…` : envoyez tout le dossier (au moins `RAPPORT.md`, `report.json` et `SHA256SUMS`).

## Si le rapport indique « IOMMU inactif » ou « ni VT-x ni AMD-V »

La virtualisation est désactivée dans le BIOS/UEFI. C'est un réglage du BIOS, pas de Windows ni des disques, et il se remet comme avant de la même façon :

- Intel : activer **Intel Virtualization Technology (VT-x)** et **VT-d** ;
- AMD : activer **SVM Mode** et **IOMMU** (parfois « AMD-Vi »).

Puis refaire l'étape 3. Ne le faites que si vous êtes à l'aise avec le BIOS ; sinon, envoyez le rapport tel quel, il est déjà utile.

## Ce que le banc fait

1. Contrôle de la machine : virtualisation, IOMMU, remapping des interruptions, groupe IOMMU de la carte, méthode de réinitialisation, mémoire.
2. Audit : aucun firmware ni pilote de carte graphique sur le système GPUbnb (ni NVIDIA, ni AMD, ni Intel).
3. Liaison de la carte et de sa fonction audio à `vfio-pci`.
4. Trois démarrages d'une machine virtuelle qui reçoit la carte entière, avec réinitialisation de la carte entre chaque.
5. Panne simulée (QEMU tué pendant que la VM tient la carte), récupération, puis nouvelle VM.
6. Démarrage complet d'une VM de test qui lit l'identité de la puce directement sur la carte (registre PMC_BOOT_0), **sans pilote ni firmware NVIDIA**.
7. Rapport signé par empreintes SHA-256 sur la clé.

## Ce que le banc ne fait jamais

- Il ne monte, ne formate et ne modifie aucun disque interne ; il n'écrit que dans le dossier `GPUbnb-rapports` d'une partition FAT32 ou exFAT d'un disque USB. Les VM de test n'ont aucun disque : seule la clé leur est prêtée, en lecture seule.
- Il ne change ni l'ordre de démarrage, ni le BIOS, ni Windows.
- Il ne charge aucun logiciel NVIDIA et ne déclare jamais une configuration « qualifiée » : la décision reste dans `docs/compliance/FINAL_GO_NO_GO.md`.

## Options (touche `e` au menu de la clé, à ajouter à la ligne `linux`)

- `gpubnb.gpu=0000:01:00.0` : choisir la carte si l'ordinateur en a plusieurs (l'adresse est dans `preflight.json` d'un premier rapport) ;
- retirer `gpubnb.vmbench=1` : démarrer le système sans lancer le banc.
