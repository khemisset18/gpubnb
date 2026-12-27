# Prototype : réserver le GPU pour toute la session Compute

Cette unité Windows/NVIDIA n'est **pas enregistrée** dans la boucle de
l’agent, ni disponible côté API. Elle réutilise le superviseur de préemption
et le magasin de revendications existants, sans lancer un mineur à la fin.
Les tests utilisent une vraie persistance locale dans un répertoire temporaire,
des processus miniers simulés et des réponses Docker/NVIDIA simulées.
L’autre GPU de l’hôte ne doit pas être arrêté. Il reste à qualifier ceci sur
un GPU physique avant activation. Cette unité ne change pas le registre Zero Royalty.

## Contrat à câbler aux commandes et attestations de l’agent

1. **PREPARING — exact GPU.** Une autorité fraîche provenant du point d’accès
   d’autorisation de location (requête signée, preuve d’admission, bonne version
   de l’agent et session Compute distincte) contient exactement une carte et
   renseigne session, ressource, UUID, propriétaire du bail, identifiant du bail
   et jeton. L’hôte ferme la concurrence avec toute ancienne session et appelle
   `hold_for_session`. Le GPU local est bloqué pour le minage par le magasin
   persistant. Le superviseur existant ne peut arrêter qu’un mineur GPUbnb
   dont l’identité du processus et la génération correspondent, puis prouve
   sa quiescence. Ce retour **ne valide pas READY** : contrôler séparément
   image/digest isolés, capacité à exécuter le traitement et preuves physiques
   avant une attestation de disponibilité liée à la session, à l’allocation,
   au digest et au même jeton.
2. **RUNNING — ne pas confondre session et job.** Les traitements Compute
   portent un label de session SHA-256, en lecture seule et sans volume
   ni réseau. Aucun batch ne réacquiert, ne relâche, ne redémarre le minage.
   Pendant la location, conserver le bail serveur en vigueur ; en cas de perte
   d’autorité, arrêter les traitements sans remettre la carte en location.
3. **STOPPING — d’abord clôturer la distribution.** Bloquer transactionnellement
   les nouvelles demandes et attributions, canceller les jobs actifs, fermer la
   porte de démarrage locale et attendre que tout lancement en cours soit passé
   par son nettoyage. Un inventaire Docker vide seul ne prouve pas qu’un
   lancement en vol ne peut plus apparaître. Après redémarrage, repartir d’une
   autorité fraîche et du magasin persistant. Avant la première mise en service,
   ne garder aucun ancien Compute tournant sans le nouveau label.
4. **Attester sans dégager la carte.** `prove_stopped` prouve l’absence de
   conteneurs, volumes et réseaux portant le label exact (inventaires sans
   suppression) puis la quiescence du GPU exact. Envoyer la réception au serveur
   avec la signature et lier son identité, la session, le GPU et le jeton à ce
   compte rendu. Absence de preuve, erreur d’inventaire, processus restant,
   revendication manquante ou jeu de jetons différent : pas de libération ;
   mettre en quarantaine côté serveur.
5. **Décision de libération à deux étapes.** Le serveur accuse réception de
   cette preuve exacte, garde la distribution fermée, le bail et la réservation
   intacts en attendant la preuve de dégagement local. Après réception
   authentifiée, `release_after_server_ack` recontrôle inventaire/quiescence
   et l’empreinte du bail, puis retire la revendication locale via
   `release_after_cleanup`. Le serveur peut alors solder le bail et relouer
   après confirmation. Prévoir une réception durable côté serveur/host et une
   réconciliation explicite si une réponse se perd après le retrait local :
   **ne jamais inférer un nettoyage vérifié de l’absence de revendication**.
6. **Ne pas reprendre implicitement.** Aucune commande START_MINING n’est
   émise par ce prototype. Une reprise en production doit être une décision
   explicite serveur après la complétion intégrale et seulement si l’opt-in du
   propriétaire pour cette carte est toujours persisté, avec génération neuve
   et commandes habituelles signées. Une perte de preuve laisse le minage
   suspendu. Aucune variante AMD/Intel n’est activée par ce prototype.

Aucune modification de la configuration ou du PC hôte n'est nécessaire pour
exécuter les tests. La suspension de minage réel et le cycle multi-PC
restent non validés.

## Client d'attestation candidat

Le helper dormant `agent/gpubnb_agent/compute_readiness.py` accepte
uniquement une image officielle locale `computeBatchImage`, avec le même
digest admis par le serveur. Il demande l’autorité, détient la revendication
persistée exacte, exécute seulement `vector-add-i32` avec `[1]` et `[2]` sous
l’échéance reçue, puis exige `[3]`, trois buffers de 4 octets et le retrait
du conteneur. Il vérifie de nouveau le bail exact et la quiescence physique,
puis signe `POST /agent/compute/:machineId/sessions/:sessionId/ready`. Cet
envoi n’est pas une mise à disposition côté agent : seul le serveur peut
l’autoriser. Un échec conserve la revendication ; aucun démarrage de mineur
ni effacement de bail. Le test transporte la vraie requête signée vers un
transport simulé ; aucun GPU ni serveur public n’a été utilisé.

## Boucle agent derrière double opt-in

La boucle de l'agent ne pollue pas la flotte existante : elle ne fait les
requêtes Compute que si `computeLifecycleEnabled` vaut le booléen `true`
en configuration locale **et** sous réserve des affectations renvoyées par
le serveur pour cette machine. Elle tourne à part des heartbeats. Le poll
`GET /agent/compute/:machineId/assignments` signe chaque demande et n'accepte
que PREPARING, READY, RUNNING ou STOPPING, avec digest et échéance explicites.
PREPARING lance l’attestation candidate ; READY/RUNNING rafraîchit l’autorité
exacte sans sonder le GPU en service ni répéter la preuve. Le job Compute
exige maintenant lui aussi cet opt-in et une revendication locale active
correspondant à la ressource et au jeton serveur.

STOPPING attend que le verrou d’exécution local soit libre : aucun batch du
même processus ne peut démarrer entre la preuve et l’accusé. La fermeture
du dispatcher et l’annulation des baux en cours demeurent obligatoires
côté serveur. `POST …/cleanup` transporte la preuve. Seul l’accusé HTTPS
exact `{accepted:true,sessionId,resourceReleased:false}` peut déclencher
un nouvel examen avant le retrait local. Le journal JSON est remplacé
atomiquement et synchronisé : le signal `POST …/release-confirmed` n’est
émis qu’après retrait local réussi et écriture durable. Un signal sans
réponse peut être réessayé même si l’assignation a disparu ; le serveur
vérifie toujours le jeton et doit refuser tout bail différent. Seul
`{accepted:true,sessionId,resourceReleased:true}` retire le reçu du journal.
Si une panne sépare le retrait du claim de l’écriture de sa confirmation
durable, l’agent ne déduit pas le succès de l’absence de claim et la
réservation reste en attente de réconciliation. Aucun mineur n’est repris
automatiquement par ces traitements.

Le prototype ne prouve toujours aucun résultat physique. Ne pas activer
sur un Host réel ou exposer au public sans les qualifications matérielles,
licences, contrôles et preuves de bout en bout.
