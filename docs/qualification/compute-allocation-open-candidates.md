# GPUbnb — attribution gratuite, activation Compute et candidats ouverts

Objectif de livraison confirmé : le parcours utilisable doit apparaître sur
le site GPUbnb public. Aucun parcours n’a été mis en ligne avec ce patch,
et l’ancien parcours public n’est pas modifié. Les tests de développement
ci-dessous ne sont pas un lancement public ni un essai à deux PC.

## Attribution et activation

- `free-compute-staging-allocation.ts` relie, dans une seule transaction,
  l’accord du propriétaire, l’admission de l’image, la réservation 0 SOL et
  l’allocateur exact déjà utilisé. Si la carte, le digest ou l’admission ne
  correspondent pas, tout est annulé. Pas d’enregistrement Payment, d’escrow
  ni de signature financière. L’adaptateur interne reste non enregistré
  sur le site.
- Le serveur réserve jusqu’à deux minutes de marge dans le calendrier pour
  que la durée accordée parte de l’ouverture, sans empiéter sur le créneau
  suivant. Il refuse si les minutes demandées ne tiennent plus dans le créneau.
  Le compteur est stocké à l’activation et ne redémarre pas à la reconnexion.
- `compute-work-activation.ts` ne démarre qu’une session Compute distincte
  déjà rendue prête par le chemin d’agent dédié. Le navigateur n’écrit pas cette
  preuve. Les anciens boutons, nouvelles tentatives et routines Developer
  ne doivent pas transformer la session en GPU_PROOF, ni rendre la carte
  disponible en ignorant le travail à nettoyer.
- Le chemin agent qui enregistre la preuve signée de préparation reste à
  raccorder. L’adaptateur n’a donc pas été activé pour des utilisateurs réels.

## Minage

Le prototype `compute_rental_lifecycle.py` reprend le superviseur existant :
attribution locale de la carte exacte et suspension ciblée, journaux de
revendication persistants, nettoyage par étiquettes de session et quiescence,
puis accord serveur avant de rendre la revendication. Cela ne reprend jamais
le minage de lui-même. Voir [le contrat minage](compute-session-mining-contract.md).
La boucle d’agent et l’accord signé serveur ne sont pas encore reliés à ce
prototype. Il ne faut pas le présenter comme une suspension/reprise physique
fonctionnelle. Une reprise ne sera permise que par consentement persistant
du propriétaire, après nettoyage.

## Pile ouverte et droits

Le nouveau [contrôle Compute ouvert](../../workspaces/compute-open/QUALIFICATION.md)
réutilise GPUbnb OS Debian, Moby et Mesa/Rusticl. Il vérifie une seule carte
AMD/Intel et l’image locale épinglée, refuse le repli logiciel, contrôle
1 048 576 résultats et vérifie que le conteneur disparaît. Il n’écrit rien
dans l’autorité d’admission et ne qualifie ni Vulkan/IREE ni VFIO à lui seul.
KVM/QEMU/VFIO et les autres solutions déjà développées sont conservés.

- Libre : Moby, Mesa et les composants libres du système restent à inventorier
  précisément pour les notices/sources accompagnant les binaires ou l’ISO.
- Gratuit sous conditions : un firmware binaire gratuit n’est pas un firmware
  libre. AMD moderne et Intel avec GuC demandent le contrôle par composant
  et l’exception FW_R1 déjà prévue par notre politique.
- Potentiellement payant : Docker Desktop a son propre accord et des limites
  d’éligibilité. Il n’est pas nécessaire à la pile ouverte retenue.
- Non admis : pilote GeForce propriétaire pour notre cas de location à des tiers,
  ainsi que toute combinaison au firmware ou à la licence non vérifiés. Ne pas
  confondre possibilité technique, absence de facturation et droits d’hébergement.

## Vérifications et bloqueurs réels

30 scénarios API/PostgreSQL réussis pendant cette étape, 36 tests web/locale,
30 tests agent ciblés (simulation, pas de GPU), 7 tests du contrôle ouvert.
Le cloud n’a ni Moby configuré ni nœud AMD/Intel `/dev/dri`. PC 1 :
GTX 1650 sous Windows ; présence d’un descriptif Intel UHD intégré mais
pas de matériel AMD/Intel confirmé et qualifié. Aucun essai nouveau entre
deux ordinateurs ; la licence d’hébergement de la combinaison Windows/GeForce
n’est pas établie. Ne pas activer les annonces ou le parcours financier,
ni publier de version, ni ajouter d’admission sans preuves réunies.
