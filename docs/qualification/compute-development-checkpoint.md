# GPUbnb — point d’étape : vrai Compute et location gratuite

Base GitHub : `45bb2fc873cec37d05701694b3668d1335c583aa`. Patch local, non publié.
Ce document est un point d’étape, pas un certificat d’ouverture.

## Développement vérifié

- `containers/compute-batch/{compute_batch.c,Dockerfile}` : première vraie
  opération GPU proposée, addition exacte de deux vecteurs entiers. Jusqu’à
  4 096 valeurs de chaque côté, bornées, sans code fourni par le locataire.
  Le calcul appelle le pilote CUDA et n’a pas de fallback CPU. Le CPU vérifie
  le résultat lu. Conteneur distinct de GPU_PROOF, base Debian épinglée, user
  non-root, pas de logiciel NVIDIA redistribué par cette image. Les droits
  d’utilisation du pilote/runtime hôte restent à qualifier.
- `agent/gpubnb_agent/compute_batch.py` : opération autorisée, digest conforme
  à l’admission, UUID exact, pas de shell, pas de réseau, pas de montage hôte,
  limites et nettoyage vérifié. Renvoie valeurs, nombre d’éléments et mémoire
  de trois buffers, pas une mesure de la VRAM totale. Le code appelant devra
  persister états, erreurs et journaux bornés. Ce module n’est **pas** branché
  à la boucle de l’agent ni aux routes locataire.
- `apps/api/src/free-rental-request.ts` : règles pures de demande à 0 SOL,
  consentement, opt-in, durée entière 5–1 600 min. Aucune opération financière.
  Les demandes ne sont pas encore persistées. Valider consentement et
  réserver dans **la même transaction** avec l’allocation GPU existante ;
  ne pas traiter le résultat de cette fonction comme une réservation ferme.
- `apps/api/src/compute-work-lease.ts` : transitions pures, preuve distincte,
  activation réelle, durée disponible, reconnexion sans prolongation, arrêt
  propriétaire/locataire, expiration, rapport de nettoyage lié au bail,
  quarantaine si résultat incomplet. Les transitions ne sont pas encore
  connectées à la base, aux messages signés de l’agent ou au navigateur.
- Le patch reprend le correctif réservé à `gpu-proof-completion.ts`, les
  règles de la bêta de diagnostic à 0 SOL et la séparation des cartes
  consultables/réservables. Aucun changement de l’exchange ; aucune entrée
  de qualification ajoutée au registre Zero Royalty.
- Tests ajoutés : `agent/tests/test_compute_batch.py`,
  `containers/compute-batch/tests/validate-input.sh`,
  `apps/api/test/{free-rental-request,compute-work-lease}.test.ts`. CI locale
  additionnée de la compilation C et du test d’entrée sans GPU.

## Historique à réutiliser, pas à dupliquer

| PR et état | À réutiliser |
|---|---|
| [#114](https://github.com/khemisset18/gpubnb/pull/114) | Attribution exacte, bail signé, préemption ciblée par GPU et confirmation de quiescence. Voir `gpu_rental_preemption.py`. |
| [#124](https://github.com/khemisset18/gpubnb/pull/124), [#125](https://github.com/khemisset18/gpubnb/pull/125), [#163](https://github.com/khemisset18/gpubnb/pull/163) | Preuve CUDA et parcours historique : conserver la preuve séparée, ne pas reprendre le diagnostic comme travail. |
| [#133](https://github.com/khemisset18/gpubnb/pull/133), [#134](https://github.com/khemisset18/gpubnb/pull/134), [#165](https://github.com/khemisset18/gpubnb/pull/165), [#172](https://github.com/khemisset18/gpubnb/pull/172) | Vrai timer Developer au premier accès, redémarrage Windows, banc et préflight sur deux PC. Adapter au nouveau batch ; ne pas déclarer Developer comme Compute. |
| [#378](https://github.com/khemisset18/gpubnb/pull/378), brouillon | Choix de workspace explicite et conservé au-delà de GPU_PROOF ; modèle d’intégration, pas candidat qualifié. |
| [#218](https://github.com/khemisset18/gpubnb/pull/218), [#242](https://github.com/khemisset18/gpubnb/pull/242), brouillons | Reconnexion, preuve de nettoyage et reprise minage selon accord ; vérifier l’état dans main avant reprise. |
| [#317](https://github.com/khemisset18/gpubnb/pull/317), [#418](https://github.com/khemisset18/gpubnb/pull/418), [#437](https://github.com/khemisset18/gpubnb/pull/437), [#445](https://github.com/khemisset18/gpubnb/pull/445) | Plans desktop, convergence runtime ouvert, candidats batch/VM et non-qualification. Aucun de ces éléments ne livre un Compute locataire indépendant prêt pour Windows. |

L’ancien essai GTX 1650 [#44](https://github.com/khemisset18/gpubnb/pull/44)
était un diagnostic sur un seul hôte Windows avec deux comptes. Il ne valide
pas un poste locataire distinct. Ne pas remplacer ces preuves par une autre
interprétation.

## Catalogue (14 profils)

Minimums déclarés dans `workspace-manifests.ts`. « Oui » signifie consultable
selon la VRAM (≤4 Gio ou aucun minimum déclaré), pas qualifié ni réservable.
La GTX présente 4 096 MiB VRAM et la machine avait 12 064 MiB RAM dans l’inventaire.
La licence « libre » est un libellé de manifeste, pas la validation des
dépendances, images et droits d’utilisation.

| Workspace | RAM / disque / VRAM (Gio) | Exigences supplémentaires | Déclaré | Détails 4 Gio |
|---|---|---|---|---|
| AI | 16 / 30 / 8 | Docker, CUDA, runtime NVIDIA | Mixte | Non |
| Developer | 8 / 20 / — | Docker, CUDA, runtime NVIDIA | Libre | Oui |
| Cloud Desktop | 8 / 40 / 2 | Docker, runtime NVIDIA, rendu desktop | Libre | Oui |
| Compute | 4 / 10 / — | Docker ; le nouveau batch exige en plus un CUDA qualifié | Libre | Oui |
| API | 4 / 10 / — | Docker | Libre | Oui |
| Creator | 16 / 40 / 6 | Docker, runtime NVIDIA, rendu desktop | Libre | Non |
| Video | 16 / 100 / 6 | Docker, runtime NVIDIA | Libre | Non |
| Data | 16 / 50 / — | Docker | Libre | Oui |
| Mobile | 16 / 60 / — | Docker | Libre | Oui |
| Security Lab | 8 / 20 / — | Docker | Libre | Oui |
| CAD | 16 / 60 / 6 | Docker, runtime NVIDIA, rendu desktop | Libre | Non |
| Gaming | 16 / 100 / 8 | Docker, runtime NVIDIA, rendu desktop | Mixte | Non |
| Machine virtuelle GPU | 16 / 100 / — | Virtualisation et runtime VFIO à qualifier | Licence apportée | Oui |
| Audio | 8 / 40 / — | Docker | Libre | Oui |

On ne qualifie ni ne rend réservable aucun nouvel espace ici. Au moins Redémarrage,
VRAM exacte, dépendances et droits à la distribution/production restent à vérifier
par combinaison. Boutons catalogue précédemment vérifiés, pas les 14 runtimes.

## Tests et preuves

- 15 tests API ciblés : demande gratuite, limites 5 et 1 600, activation,
  reconnexion, séparation preuve/travail, arrêt des deux comptes, expiration,
  nettoyage et décision d’admission synthétique.
- 4 tests spécifiques agent en Docker **simulé**, 5 tests de régression de la
  commande GPU_PROOF, 8 refus d’entrées du binaire C **natif sans GPU**.
- 32 tests web/traductions et contrôle TypeScript. Le patch de garde précédent
  a aussi été testé sur PostgreSQL (19 réussites) ; ce sont des fixtures, pas
  le test deux PC.
- **Réel, précédent uniquement** : le 27 décembre, l’image diagnostic CUDA
  officielle a travaillé 30 s sur PC 1 et le conteneur a été supprimé.
  Le nouveau binaire C compile mais son PTX n’a pas été exécuté sur la GTX ;
  sans pilote dans l’environnement de build, l’exécution valide répond
  `gpu_unavailable`, comme prévu. Aucun test physique du nouveau batch ou
  location complète sur PC 2.

## Suite nécessaire avant essai réel

1. Persister les demandes et protéger acceptation/opt-in/allocation par CAS et
   transaction sérialisable. Utiliser l’allocation existante avec son verrou
   machine et ses contraintes de chevauchement. Refuser toute activation sans
   autorité fraîche. Ne pas relier la demande à l’ancien flux proof-only.
2. Ajouter un job de travail Compute distinct et sa route locataire authentifiée ;
   persister résultats/journaux, émettre commande signée, faire appliquer
   la date limite et le fence côté hôte, puis connecter l’état au navigateur.
   N’exposer aucun job sans qualification de l’image de preuve et de celle de travail.
3. Raccorder le moteur de préemption existant avant lancement. Ne reprendre que
   le GPU loué, après nettoyage et si le propriétaire l’a autorisé. Quand le
   Host disparaît, faire expirer le bail localement et attendre une nouvelle
   attestation de nettoyage ; en son absence, garder la carte en quarantaine.
4. Durant le test physique : PC 1 signe les preuves ; PC 2 ouvre le navigateur
   privé avec un autre compte, sans installation d’agent. Il n’a pas besoin de
   connexion au Dot si le propriétaire réalise les clics. Besoin d’un environnement
   isolé ou d’une fenêtre autorisée où l’agent public ne peut pas attribuer
   simultanément la même GTX. Le site public en Devnet n’est pas ce staging.
   Exécuter 5 puis 30 min, et les arrêts/reconnexion/redémarrage/expiry, puis relouer
   le même GPU. Aucun paiement, aucun dépôt et aucune transaction réelle.
