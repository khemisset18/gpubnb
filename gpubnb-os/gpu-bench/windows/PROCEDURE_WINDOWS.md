# Essai physique de la GTX 1660 depuis un PC Windows

Durée : environ 45 minutes, dont 30 minutes sans intervention. Windows n'est ni modifié ni effacé : l'ordinateur démarre une seule fois sur la clé USB, le banc tourne en mémoire vive, puis l'ordinateur s'éteint. Au prochain démarrage normal, Windows se lance comme avant.

## Ce qu'il faut

- Une clé USB de 4 Go ou plus, **dont le contenu sera effacé** (seule la clé est effacée).
- L'ISO de test `gpubnb-gpu-bench.iso` et son fichier `SHA256SUMS`, dans l'artefact `gpubnb-gpu-bench-iso` du workflow « GPU bench ISO » de la PR (onglet *Checks* puis *Artifacts*, compte GitHub requis).
- [Rufus](https://rufus.ie) (logiciel libre GPL-3.0, version portable, aucune installation).

## Étapes

1. **Vérifier l'ISO (lecture seule).** Dans le dossier téléchargé, clic droit sur `Verifier-GPUbnb.ps1`, *Exécuter avec PowerShell*, ou :
   `powershell -ExecutionPolicy Bypass -File .\Verifier-GPUbnb.ps1 -Iso .\gpubnb-gpu-bench.iso -Sums .\SHA256SUMS`
   Le script doit afficher `OK`. Si BitLocker est actif, notez votre clé de récupération par précaution.
2. **Écrire la clé avec Rufus.** Choisir la clé USB dans *Périphérique* (vérifiez le nom et la taille : c'est elle qui sera effacée), puis l'ISO, schéma **GPT**, système de fichiers **FAT32**, *Démarrer*. À la question, choisir **« Écrire en mode Image ISO (recommandé) »** : la clé reste inscriptible et recevra le rapport.
3. **Démarrer une fois sur la clé.** Clé branchée, redémarrer et appuyer sur la touche du **menu de démarrage ponctuel** (pas le BIOS) : F12 (Dell, Lenovo, Gigabyte), F8 (ASUS), F11 (MSI, ASRock), Échap ou F9 (HP). Choisir l'entrée *UEFI: nom de la clé*. Aucun réglage du BIOS n'est à changer ; Secure Boot peut rester actif.
4. **Laisser tourner.** Le banc démarre seul. L'écran peut s'éteindre quelques secondes à chaque changement de mode du pilote : c'est normal. Comptez 35 minutes (3 modes, dont 10 minutes de stabilité chacun).
5. **Éteindre.** À l'affichage de « Terminé », appuyer sur Entrée : l'ordinateur s'éteint. Retirer la clé, redémarrer : Windows se lance normalement.
6. **Envoyer le rapport.** Sur la clé, dossier `GPUbnb-rapports\gpubnb-bench-…` : envoyez tout le dossier (ou au moins `RAPPORT.md`, `report.json` et `SHA256SUMS`).

## Options (facultatives)

Au menu de démarrage de la clé, la touche `e` permet d'ajouter à la ligne `linux` :

- `gpubnb.duration=120` : stabilité de 2 minutes par mode au lieu de 10 ;
- `gpubnb.modes=nofw,signed` : limiter les modes ;
- `gpubnb.vfio=try` : essai d'attribution de la carte à une machine virtuelle (non persistant ; nécessite VT-d ou AMD-Vi déjà actif dans le BIOS) ;
- `gpubnb.bench=off` : démarrer la clé sans lancer le banc.

## Ce que le banc ne fait jamais

- Il ne monte, ne formate et ne modifie aucun disque interne ; il n'écrit que dans le dossier `GPUbnb-rapports` d'une partition FAT32 ou exFAT d'un disque USB.
- Il ne change ni l'ordre de démarrage, ni le BIOS, ni Windows. Tout ce qu'il règle (pilote, firmware masqué, VFIO) est en mémoire vive et disparaît à l'extinction.
- Il ne déclare jamais une configuration « qualifiée » : il produit les preuves techniques ; la décision juridique est dans `docs/compliance/FINAL_GO_NO_GO.md`.

## Si la clé a été écrite en mode DD

La clé est alors en lecture seule : le banc demande de brancher une seconde clé FAT32 ou exFAT (de préférence nommée `GPUBNB`) et y écrit le rapport. Il attend 10 minutes.
