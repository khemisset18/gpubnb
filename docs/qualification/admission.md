# Admission des profils Open, Licensed et Experimental

## Règle

Une réservation et chaque session de Workspace ne sont créées que si le serveur a admis, pour le profil demandé, le matériel, le pilote, le moteur, l’image et les licences. Tout élément inconnu, absent, ambigu ou révoqué entraîne un refus. Le client choisit le profil, mais il ne peut ni qualifier quoi que ce soit, ni réutiliser une décision.

| Profil | Usage | Licences admises pour l’image |
|---|---|---|
| `OPEN` | Location commerciale | Politique `open` uniquement, sans concession de licence |
| `LICENSED` | Location commerciale | Politique `open` ou `licensed`. Chaque concession doit couvrir `commercial-hosting` et ne pas être expirée. Les licences d’évaluation sont refusées. |
| `EXPERIMENTAL` | Essai non commercial | Toute politique. Le devis doit être nul. Un registre qui rend ce profil commercial est rejeté. |

## Registre

Le registre est versionné dans `apps/api/admission/registry.json`. Il est validé au démarrage par `apps/api/src/admission-registry.ts` :

- Le schéma est strict et refuse les champs inconnus.
- Les identifiants doivent être uniques.
- Un pilote ne peut référencer que du matériel déclaré dans le même profil.
- Un moteur ne peut référencer que du matériel et des pilotes déclarés.
- Une image doit être rattachée au moteur de son Workspace.
- Chaque entrée cite une preuve par SHA-256. Le fichier `apps/api/admission/evidence/<sha256>` doit exister et avoir cette empreinte.

Si le registre est absent, illisible, incohérent ou s’il cite une preuve manquante, il est rejeté en bloc et toutes les admissions sont refusées. Le chemin peut être remplacé par `ADMISSION_REGISTRY_PATH`. Le registre est relu au redémarrage.

**État livré : le registre est vide.** Aucun matériel, pilote, moteur ni image n’a encore de preuve de qualification utilisable (voir [Compute et pilotes](compute-and-drivers.md) et [Workspaces](workspaces.md)). En l’état, l’API refuse donc toute nouvelle réservation, sous les trois profils. C’est le comportement attendu tant que la qualification P4/P5 n’a pas produit de preuves matérielles.

### Qualifier une entrée

1. Produire la preuve :
   - le journal du job de qualification, l’artefact et l’empreinte du commit ;
   - pour une image, le rapport de licences de l’image exacte, par digest ;
   - pour une licence commerciale, le contrat ou la concession signée.
2. Copier chaque document dans `apps/api/admission/evidence/` sous le nom de son SHA-256.
3. Ajouter l’entrée au profil concerné, en citant `sha256` et `uri`.
4. Faire relire, fusionner, puis redémarrer l’API.

Pour retirer une entrée, ajouter une révocation `{id, reason, evidence}`. La révocation s’applique à tous les profils.

## Contrôles

| Couche | Fichier | Contrôle |
|---|---|---|
| Décision | `apps/api/src/admission-authority.ts` | `decideBooking` et `decideLaunch` sont des fonctions pures, voir le détail sous ce tableau. |
| Réservation | `POST /bookings` (`apps/api/src/server.ts`) | `admissionProfile` est obligatoire. `admitBooking` enregistre une décision `BOOKING` dans la transaction de réservation. Un refus renvoie `403 admission_denied`, sans réservation ni décision. |
| Lancement | `workspace-renter-routes.ts`, `rental-workflow-transactions.ts`, `server.ts`, `gpu-proof-completion.ts` | Chaque création de session appelle `admitLaunch`, qui lie la session au Workspace et au digest d’image admis. Le lancement automatique du Workspace Developer est abandonné en cas de refus. |
| Base de données | migration `20261213120000_admission_authority` | Les déclencheurs PostgreSQL appliquent les règles listées sous ce tableau, quel que soit le chemin d’accès (ORM ou SQL brut). |
| Routes | `apps/api/src/admission-guard.ts` | Toute route `POST`, `PUT`, `PATCH` ou `DELETE` sous `/bookings/:id/` ou `/workspace-sessions/:id/` revérifie l’admission avant son traitement, y compris une route ajoutée plus tard. Seules l’annulation et l’arrêt sont exemptés. Le motif du refus n’est donné qu’au locataire ou à l’hôte. Un tiers reçoit `404` et un appel anonyme `401`. |
| Révocation | `revokeStaleAdmissions`, toutes les 60 s sous bail distribué | Les décisions vivantes sont réévaluées. Une décision devenue invalide est révoquée et ses sessions passent en `STOP_REQUESTED` avec le motif `SECURITY_POLICY`. |
| Hôte | `agent/gpubnb_agent/runtime_images.py`, `cli.py`, `workspace_gateway.py` | Le job réclamé et la passerelle reçoivent `admittedImageDigest`, qui vaut `null` si la décision est révoquée ou absente. L’agent refuse de télécharger, démarrer ou adopter une image dont le digest diffère, ou en l’absence de digest. |

`decideBooking` et `decideLaunch` vérifient :

- le statut utilisable et la modération `CLEAR` de chaque accélérateur ;
- le fournisseur, le modèle et la VRAM minimale ;
- la version exacte du pilote, rattachée à ce matériel ;
- un moteur couvrant le Workspace, le matériel et le pilote ;
- une image dont les licences sont valides pour le profil à la date courante ;
- les révocations ;
- le caractère commercial du profil.

Une machine sans inventaire par accélérateur est évaluée sur ses champs GPU de niveau machine, avec les mêmes règles. Une description incomplète n’admet rien.

Les déclencheurs PostgreSQL de la migration appliquent ces règles :

- Une réservation insérée, ou qui passe en `FUNDED`, `STARTING` ou `ACTIVE`, doit porter une décision `BOOKING` du même acheteur, de la même annonce et du même profil, non révoquée et non expirée. À l’insertion, cette décision doit dater de moins de 10 minutes.
- Une session insérée, ou qui passe en `PREPARING`, `READY` ou `RUNNING`, doit porter sa propre décision `LAUNCH` pour la même réservation, le même Workspace, le même locataire et le même profil. La décision de la réservation ne doit pas être révoquée.
- Les décisions sont en ajout seul. Seule une révocation unique est permise, et la suppression est interdite.
- L’admission, l’acheteur et l’annonce d’une réservation sont immuables.

## Tests

### API

Ces tests s’exécutent avec PostgreSQL et Redis, comme dans la CI.

- `apps/api/test/admission-authority.test.ts` (18 tests) :
  - registre livré : valide, il refuse tout ;
  - registre absent, mal formé ou incohérent, et preuve absente ou altérée ;
  - décisions pour chaque profil : matériel, VRAM, pilote, statut, modération, profils séparés, Experimental non commercial, moteur, image, licence expirée, révocations ;
  - couverture des routes par le garde ;
  - déclencheurs : insertion sans décision, décision d’un autre acheteur, d’une autre annonce, d’un autre profil ou d’une autre portée, décision expirée, périmée ou révoquée, SQL brut, réutilisation, immuabilité, activation après révocation, sessions ;
  - balayage de révocation ;
  - garde sur une route ajoutée plus tard et sur une réservation antérieure à l’admission.
- `apps/api/test/admission-api-bypass.test.ts` démarre le vrai serveur (`src/server.ts`) et l’attaque en HTTP avec un cookie de session, sans le client web :
  - profil absent ou inconnu, et appel anonyme ;
  - matériel non qualifié sous les trois profils ;
  - Experimental payant ;
  - accélérateur d’une autre machine ;
  - identifiant de décision rejoué dans le corps de la requête ;
  - après révocation du pilote : refus sur le dépôt, le paiement, le Developer, l’accès AI et les sessions ; `404` pour un tiers et `401` pour un anonyme ; annulation possible ; aucune réactivation par écriture directe en base.
- `apps/api/test/agent-job-claim.test.ts` : un job réclamé porte le digest admis, et `null` après révocation ou en l’absence de décision.

### Agent

- `AdmittedImageTests` (`agent/tests/test_workspace_gateway.py`) : aucune session n’est démarrée ni adoptée sans digest, avec un digest mal formé ou avec un autre digest.
- `AdmittedImageJobTests` (`agent/tests/test_developer_workspace_job_flow.py`) : `WORKSPACE_PREPARE` et `GPU_PROOF` échouent avant tout téléchargement.

Les autres suites créent leurs réservations et sessions avec `apps/api/test/helpers/admission.ts`. Ce module enregistre les décisions comme le ferait l’autorité, et n’est pas utilisé hors des tests.

## Limites connues

- Le registre est vide : aucune location n’est possible tant que la qualification matérielle n’a pas produit de preuves.
- Les réservations créées avant cette migration n’ont pas de décision. Elles ne peuvent plus être financées ni démarrées, seulement annulées ou terminées. Un traitement opérateur (annulation et remboursement) reste à prévoir avant tout déploiement.
- Le registre n’est relu qu’au redémarrage de l’API.
- L’agent vérifie le digest de l’image qu’il lance, mais pas le contenu d’une concession de licence. La validité juridique d’une concession reste une revue humaine, tracée par la preuve citée.
- Les routes `GET` de lecture d’état ne sont pas gardées. Elles ne créent, ne démarrent et n’ouvrent rien.
