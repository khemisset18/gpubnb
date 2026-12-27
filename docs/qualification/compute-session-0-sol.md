# GPUbnb — preuve GPU et location Compute à 0 SOL

## Verdict

Le diagnostic local de 30 secondes sur GTX 1650 / pilote 610.91 a confirmé
l’image officielle Compute et la suppression de son conteneur. Il ne valide pas
une session locataire. Ne pas activer la bêta publique à partir de cette preuve.

Dans le code actuel, `Compute` est une exécution batch de qualification,
sans surface de travail pour le locataire. Le serveur prépare `GPU_PROOF`,
l’agent et l’image le plafonnent à 600 secondes. Le callback authentifié
confirme l’usage signé et le nettoyage du conteneur avant d’appeler
`completeGpuProofJob`. La fonction tente historiquement de préparer Developer.
Sinon, elle peut clôturer la réservation et libérer le GPU. Elle ne démarre
pas un environnement Compute utilisable.

Le correctif local préserve les sessions locataires existantes lors d’un
callback tardif : il ne modifie ni leurs horaires, ni la réservation, ni
l’allocation GPU quand un vrai environnement est en préparation, en service ou
en cours de nettoyage. Il ne rend pas le diagnostic interactif.

## Contrat du vrai Compute

| Phase | Effet attendu |
|---|---|
| Réservation acceptée | Attribuer une seule carte exacte. Conserver la borne du créneau et la durée autorisée. Une demande non acceptée ne réserve rien. |
| Preuve GPU | Job court distinct du travail du locataire. Vérifier la carte et l’isolation ; supprimer le conteneur temporaire. Ne pas démarrer le compteur locataire ou basculer implicitement sur Developer. |
| Préparation Compute | Créer une session de travail distincte, avec son propre runtime et sa propre image admise. Permettre au minimum de lancer un traitement autorisé et voir sa sortie. Demander l’admission de ce couple matériel/pilote/moteur/image. Ne présenter la session comme prête qu’après contrôle de santé. |
| Utilisation | Démarrer le compteur à l’activation réelle et fournir la durée acceptée. Réserver d’emblée la marge de préparation et de nettoyage dans le planning. Si 30 minutes réelles ne tiennent plus sans chevauchement, informer et proposer un autre créneau plutôt que prolonger d’office ou raccourcir en silence. |
| Arrêt et remise en service | Fin de durée ou arrêt par l’un des deux comptes : couper l’accès, arrêter le travail, enlever uniquement les ressources éphémères de cette session et confirmer leur absence. Ne remettre le GPU en location qu’après la preuve de nettoyage ; sinon, le placer en quarantaine. |

Garder les contrôles d’identité, d’admission et de révocation, l’affectation du GPU
par UUID, le bail agent et ses signatures, le digest d’image, les quotas et
l’absence d’accès au bureau, au socket Docker, aux secrets et aux volumes hôte.
Éviter de transformer le diagnostic épinglé en exécution de code libre.

## Mode gratuit proposé

Dans une étape distincte : le locataire connecté choisit un entier entre
**5 et 1 600 minutes** (26 h 40 maximum) et demande un créneau. Le propriétaire
accepte ou refuse ; l’acceptation vérifie à nouveau disponibilité et admission
dans une transaction. Une demande en attente expire et ne bloque pas la carte.
Un seul créneau incompatible peut être accepté à la fois, même en cas de clics
concurrents. Demander un nouvel accord si la durée ou le créneau change.
Le serveur crée une réservation à 0 SOL, sans dépôt ni transaction Phantom ;
une éventuelle signature d’authentification n’est pas un paiement.
Chaque partie peut arrêter une réservation active ; la procédure de nettoyage
est la même que pour une expiration. Valider séparément les limites 5 et 1 600,
la concurrence, le refus, la perte du Host et le redémarrage pendant le nettoyage
avant d’activer cette plage. Ne pas relever le plafond actuel du diagnostic.

## Critères de validation sur deux ordinateurs

Préproduction isolée, Devnet sans escrow, aucune donnée ou transaction réelle.
PC 1 : Host et agent dédiés au test, GTX 1650, image épinglée, aucun autre job.
PC 2 : navigateur physique avec un compte locataire distinct.

1. Demande à 0 SOL, acceptation propriétaire, puis départ de la preuve. Capturer
   les identifiants de preuve et de session (expurger les secrets et UUID GPU).
2. À la fin de la preuve : conteneur de diagnostic absent, GPU toujours attribué,
   aucune préparation Developer, session Compute prête séparément.
3. Depuis PC 2 : lancer un vrai traitement autorisé, contrôler sa sortie puis
   recharger la page. Contrôler que la session reste exploitable à la minute 29
   et que le compteur part du premier accès effectif, pas de la preuve.
4. À l’échéance : accès invalidé, travail arrêté, ressources temporaires absentes,
   puis seulement allocation libérée. Vérifier qu’une nouvelle réservation peut
   obtenir la même carte. Répéter pour chacun des deux arrêts manuels.
5. Contrôler la perte de heartbeat et l’échec de nettoyage : aucun accès ni
   nouvelle réservation avant la réconciliation. Aucun débit SOL dans tous les cas.

**État** : test PostgreSQL de conservation de l’allocation et du créneau réussi
avec des fixtures ; parcours vrai Compute de 30 minutes et test physique PC 2
non réalisés. Aucun staging distinct accessible n’a été identifié. Devnet sur
le site déjà public n’est pas une préproduction isolée.
