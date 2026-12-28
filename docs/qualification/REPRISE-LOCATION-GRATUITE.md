# Reprise : location gratuite GTX 1650 (état au 27/12/2026, 22:45 UTC)

## Fait
- PR #453 fusionnée (`f48d60fb`). Site, serveur et base en ligne ; location gratuite activée par `render.yaml`.
- Image `compute-batch` publiée et rejouée sur la GTX 1650 ; registre EXPERIMENTAL rempli, payant fermé.
- Host `host-v0.2.0-beta.95` publié et vérifié par la CI (sha256 `dd783d93…5545`).
- Trois scénarios réussis sur la vraie carte, deux comptes sur le même PC
  (`free-compute-physical-run-20261227.md`).

## Pas fait
- **Le Host du PC 1 n'est pas mis à jour.** Il parle encore à l'ancien serveur privé Stage 3.
- L'annonce n'est pas ouverte aux demandes gratuites : personne ne peut encore demander la carte.
- Aucune location depuis le PC 2.

## Reprendre, dans cet ordre
1. Propriétaire devant le PC 1, aucun jeu ni minage. Depuis PowerShell 7, sans administrateur :
   `scripts/qualification/update-pc1-host-compute.ps1 -Tag host-v0.2.0-beta.95 -Commit f48d60fb4ac33b4038a33ae474605e03182bea25`
   Accepter la fenêtre Windows. Le script sauvegarde d'abord et annule si elle est refusée.
2. Vérifier dans `C:\ProgramData\GPUbnb\agent.log` les battements de cœur vers le serveur public.
3. Suspendre le service Render `gpubnb-stage3-private` : il partage la base du site avec un
   ancien code, et pourrait lancer ses diagnostics sur une location s'il est réveillé.
4. PC 1, compte propriétaire : `free-rental.html`, ouvrir l'annonce aux demandes.
5. PC 2, compte locataire : demander 5 min puis 30 min, calculer, recharger la page, arrêter.
6. Contrôler que la carte est libérée et que le minage peut reprendre (reprise manuelle).

## Ensuite
- Ménage des anciens essais Stage 3/4 demandé par le propriétaire : lui montrer la liste
  exacte avant toute suppression (sauvegardes, certificats et travaux en cours s'y mêlent).

## Suite du 28/12/2026 (heure de Paris)
- Étapes 1 à 4 faites : Host beta.95 installé, `gpubnb-stage3-private` suspendu, annonce ouverte.
- Première demande depuis un second compte : bloquée par `rental_resource_fence_stale`. Le PC 1 gardait
  la génération 92 donnée par l'ancien serveur ; le compteur du serveur public repartait de 1.
  Corrigé à la main, après sauvegarde : enregistrement `STOPPED` retiré de `gpu-resource-runtime-v1.json`,
  sans location ni minage actifs. L'agent a ensuite préparé la carte tout seul (session `READY`).
- Tout Host qui change de serveur peut rencontrer ce blocage : il faudra un traitement prévu dans l'agent.
- Écran du locataire refait : l'espace s'ouvre seul quand il est prêt, avec un seul bouton pour démarrer.
- Le parcours simple d'avant est rétabli, à 0 SOL : choisir la carte, se connecter avec Solana (signature d'un
  texte, aucune transaction), louer, l'espace s'ouvre seul. L'ouverture de l'annonce vaut accord du propriétaire
  jusqu'à 60 min ; au-delà ou pour plus tard, il décide. Admission, bail et carte exacte restent contrôlés.
- Le bouton « Choisir cet espace » menait au parcours payant, fermé (registre OPEN vide) : une annonce
  gratuite n'y passe plus.
- L'ancien espace Developer (VS Code) n'est pas rouvert : son image n'est pas au registre d'admission.

## VS Code dans la location gratuite (28 décembre 2026)

- Le locataire choisit « VS Code » ou « Calcul simple ». Première fois : le propriétaire accepte la personne. Ensuite, automatique jusqu'à 60 minutes.
- Image : `ghcr.io/khemisset18/gpubnb-developer@sha256:d0030e51ed51cf763f821f5d0c8ca6a3a73ff4c9010d2f5a350318a07f3a4181`, sans GitHub Copilot. Le Host doit la déclarer dans `workspaceImages.developer` de `config.json`, puis redémarrer : sinon il refuse de lancer l'espace.
- Fin de location : la carte n'est rendue qu'après le nettoyage prouvé (`free-developer-release.ts`).
- Essai réel sur la GTX 1650, en local : deux locations VS Code puis un calcul. Pas encore essayé depuis le PC 2, par Internet.
- Pilote NVIDIA 610 : la ligne « CUDA Version » s'appelle « CUDA UMD Version ». Les Hosts installés ne la lisent pas ; le serveur se fie alors au test CUDA réussi.
- Offre payante : inchangée, toujours NON.

## Étape franchie le 28 décembre 2026 : première location VS Code par Internet
- PR #455 fusionnée (`7f60087e`), site et serveur à jour, Host beta.96 installé sur le PC 1.
- Depuis le PC 2, par Internet et à 0 SOL : demande, accord du propriétaire, VS Code ouvert dans le navigateur.
  `nvidia-smi` dans l'espace montre la GTX 1650 du PC 1 ; le numéro de l'espace est celui du conteneur du PC 1.
- Arrêt par le locataire : conteneurs et volume effacés, carte rendue, annonce de nouveau disponible (vérifié).
- Isolement contrôlé depuis l'intérieur : aucun droit administrateur, système en lecture seule, ni Internet, ni
  réseau local, ni fichiers Windows. Un gardien coupe l'espace après 10 Gio écrits, ou s'il reste moins de 5 Gio.
- Libre de droits : GitHub Copilot retiré, licences contrôlées à la fabrication de l'image. Offre gratuite
  seulement (profil EXPERIMENTAL) ; l'offre payante reste fermée.
- Blocage rencontré : Telegram Desktop gardait la carte sur le PC 1 (`rental_gpu_compute_processes_present`).
  Le quitter a suffi. À faire : l'écrire clairement sur la page au lieu de laisser attendre.

## Cinq espaces de plus, sans redevence (28 décembre 2026)

- IA, Données, Vidéo, Audio et Laboratoire de sécurité s'ouvrent dans l'éditeur du navigateur, depuis une seule image
  libre : `ghcr.io/khemisset18/gpubnb-studio@sha256:1dd16037ab350299e05713e2056f381871ca8816d24f64f5fe9e0f8ab23462f1`.
- L'espace s'ouvre sur son mode d'emploi en français et son essai démarre seul. Seul l'espace IA reçoit la carte.
- Essais réels sur la GTX 1650, en local, avec deux comptes : les cinq espaces, VS Code et des calculs, tous réussis,
  sans paiement. **Pas encore essayés depuis le PC 2, par Internet.**
- Défauts trouvés et corrigés pendant ces essais : l'ouverture de l'éditeur épuisait la limite générale de 120 requêtes
  par minute (aperçus vides, « Arrêter » refusé) ; les pages internes de l'éditeur étaient bloquées ; un espace accepté
  à la main devenait un calcul simple.
- Le Host doit être mis à jour, puis déclarer cette image dans `workspaceImages` pour `ai`, `data`, `video`, `audio` et
  `security-lab`.
- Non ouverts : API (rien à voir dans un navigateur), Mobile (SDK Android de Google non libre), Bureau, Creator et CAD
  (affichage 3D Linux absent sous Windows), Jeux (Steam propriétaire), carte entière en machine virtuelle (Linux requis).
- Le registre d'admission reste EXPERIMENTAL : 0 SOL seulement. La location payante reste fermée.

## Premier essai Internet de l'espace IA et liaison coupée (28 décembre 2026)

- L'espace IA s'est ouvert sur le PC 2 par Internet, mais la liaison de l'éditeur a été coupée deux fois.
- Cause : 37 Mo envoyés à l'ouverture, plus vite que la connexion du PC 1 ; le Host fermait la liaison au lieu d'attendre.
- Corrigé : le Host ralentit l'éditeur, laisse plus de temps aux gros fichiers, et l'image n'envoie plus que 4,7 Mo.
- Les cinq espaces ont été réessayés avec un envoi limité à 4 Mbit/s : aucune coupure. À refaire par Internet.
- Preuve de la première connexion (VS Code) : `premiere-connexion-internet-20261228.md`.
