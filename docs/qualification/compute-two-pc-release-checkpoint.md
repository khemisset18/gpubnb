# GPUbnb — préparation, arrêt et restitution signés

Base de revue `ccdde0e`. Objectif : location réellement utilisable depuis le
site GPUbnb public. Aucun déploiement, paiement, changement du registre
Zero Royalty ou de l’exchange dans ce checkpoint.

## Raccordements

- Allocateur exact branché derrière deux opt-in distincts : côté API
  `STAGING_COMPUTE_ENABLE_LIFECYCLE` et garde non-production, Devnet sans escrow ;
  côté agent, `computeLifecycleEnabled === true` et digest du runtime configuré.
  Un dossier d’admission indépendant et actuel reste obligatoire. La valeur par
  défaut ne branche ni passage à READY ni acceptation réelle.
- L’agent lit les affectations signées. Pour préparer, il suspend seulement le
  mineur GPUbnb identifié sur la ressource louée, vérifie la quiescence et exécute
  le traitement de preuve fixé. Les tâches locataires suivantes n’acquièrent pas
  de deuxième revendication. Le travail est refusé avec un bail périmé ou une
  revendication absente.
- PostgreSQL conserve un verrou exact sur la ressource même après la fin du
  créneau, jusqu’à restitution vérifiée. Le serveur bloque les nouveaux batches,
  annule les tâches en attente, attend le drainage et reçoit une preuve de
  nettoyage. Phase 2 : l’agent conserve un journal du retrait local, puis
  signe la confirmation. Le serveur libère en base d’abord et retire l’ancien
  bail Redis par comparaison de son identité après validation. Les relectures
  d’une confirmation validée sont sûres ; une disparition non vérifiée du bail
  n’est pas assimilée à du nettoyage. En cas d’incertitude ou d’expiration sans
  preuve, le GPU demeure bloqué ou l’hôte est mis en quarantaine.
- La reprise automatique du mineur reste **désactivée**. Le canal existant
  interdit la distribution des commandes de minage hors qualification.
  Un futur raccordement doit vérifier l’opt-in persistant de la carte, l’état
  réellement minier avant préemption, l’absence d’un nouveau locataire et une
  nouvelle génération de bail. Le checkout ne lève pas ce verrou.
- Les erreurs Compute et réservation ont des messages distincts : bail perdu,
  préparation non attestée, durée trop longue pour le créneau, admission
  refusée, conflit ou demande expirée. Aucune promesse de réservation publique
  n’est ajoutée aux cartes catalogue.

## CI, preuves et blocage physique

[CI GitHub de ccdde0e](https://github.com/khemisset18/gpubnb/actions/runs/52170981310) :
804 réussites API, 5 échecs et 7 ignorés ; les six autres jobs ont réussi.
Les cinq régressions sont corrigées dans le patch sans retirer de cas.
Un test renforcé a révélé et fait corriger une libération prématurée possible
d’une ancienne session Developer en phase STOPPING/QUARANTINED. Le
[License Guard de cette révision](https://github.com/khemisset18/gpubnb/actions/runs/52170981351)
a terminé ses deux jobs avec succès. Ce n’est pas le verdict de la nouvelle
révision. 60 scénarios API ciblés sur PostgreSQL, 36 tests web/locale et
29 tests Compute agent ciblés ont réussi localement ; ces essais ne prouvent
pas un GPU physique ni une location entre deux ordinateurs.

PC 1 observé : HP UEFI Secure Boot actif, NVIDIA GTX 1650 4 Go PCI 10de:1f99 /
pilote Windows 610.91, Intel UHD intégrée Comet Lake-H GT2 PCI 8086:9bc4.
L’Intel est un candidat à mesurer avec Debian/i915/Mesa/Rusticl, en distinguant
le GPU réel de PoCL/llvmpipe, en observant les firmwares réellement chargés et en
validant l’isolation avec le nœud exact. Ne pas désactiver Secure Boot et ne pas
écrire sur le disque Windows pour un diagnostic. PC 2 n’est pas connecté au Dot ;
il n’a néanmoins besoin que d’un navigateur et d’un compte distinct pour l’essai
quand le site sera prêt. Aucun second GPU AMD/Intel dédié confirmé. L’artefact
GitHub historique de l’ISO est un dossier de preuves, pas une ISO distribuable.
Une acquisition/build, le hash de l’ISO, puis un démarrage ponctuel effectué
avec le propriétaire sont encore nécessaires avant toute preuve sur l’Intel.

Sources : [Intel i5-10300H](https://www.intel.com/content/www/us/en/products/sku/201839/intel-core-i510300h-processor-8m-cache-up-to-4-50-ghz/specifications.html),
[documentation noyau i915](https://www.kernel.org/doc/html/next/gpu/i915.html),
[Mesa/Rusticl](https://docs.mesa3d.org/rusticl.html),
[matrice de qualification ouverte](compute-public-zero-royalty-paths.md).
Les droits de redistribution de l’ISO, des firmwares et de l’image, et les
droits d’hébergement sur la pile exacte restent à vérifier séparément.
