# GPUbnb — intégration privée Compute et bilan Zero Royalty

Base `45bb2fc`, reprise de GPUbnb-Compute-Reel-Point-Etape. Patch non poussé,
public désactivé. L’exchange et le registre d’admission n’ont pas changé.
Ce document est un point d’étape et non une qualification.

## Niveau réellement atteint

| Volet | Preuve | Reste à faire |
|---|---|---|
| Demandes gratuites | Migration PostgreSQL, opt-in, demande sans hold, décision propriétaire transactionnelle, contrôles d’acceptation, test concurrence et rollback. Page privée de demande et de refus. | L’adaptateur d’acceptation qui alloue réellement le GPU reste désactivé. Les tests qui acceptent utilisent un allocateur fictif en base isolée. |
| Compute | Job COMPUTE_BATCH distinct de GPU_PROOF, API de préproduction, relation à une session active, exact GPU/digest/bail, UI addition de vecteurs, retour résultats et journaux, annulation et vérification de nettoyage. | Préparer et activer une vraie session de travail après preuve ; cela n’est pas déclenché par la réservation actuelle. L’API refuse les sessions héritées et ne fabrique pas un état READY. |
| Minage | Le job refuse un GPU non quiescent. Le nettoyage incertain déclenche le chemin de quarantaine ; un batch en attente expiré ne libère plus la session. | Raccorder le propriétaire de la session au superviseur existant `gpu_rental_preemption.py` / `workspace_gateway_v5.py`. Ne pas appeler `preempt_for_rental` à chaque batch : une interruption entre deux jobs laisserait un claim sans propriétaire de cycle de vie. La pause et la reprise automatiques ne sont pas livrées ici. |
| Vrai test 0 SOL à deux PC | Ancien essai CUDA 30 s sur GTX, autre image ; nouveau flux HTTP/DB avec fixtures et agent simulé. | Aucun essai physique nouveau. Il faut une pile isolée API, Redis, Postgres et des identités séparées, une image qualifiée et un PC hôte non concurrent de la production. Le PC 2 peut utiliser uniquement son navigateur ; aucun Host ou contrôle du bureau n’est requis. |

Routes uniquement hors `NODE_ENV=production`, en Devnet sans escrow ni mainnet,
sur une machine et une image épinglées. La création de jobs exige une session
de travail distincte, une admission valide et une carte exacte déjà allouée.
Le résultat est accepté uniquement s’il correspond au calcul demandé et si
l’agent confirme nettoyage et quiescence. La fin d’un job ne met pas fin à la
session locataire. Le mécanisme de job périmé met une machine en quarantaine
si un job avait été pris en charge sans preuve, et ne libère pas la location
lorsqu’un simple batch jamais pris en charge expire.

## Tests exécutés

- 28 tests API, PostgreSQL 16 local neuf avec migrations, dont tests HTTP
  privés, refus d’acceptation sans adaptateur, confidentialité des demandes,
  limitation à un batch en cours, attribution signée via bail de job et
  résultat, et préservation de la réservation quand un sous-job jamais
  démarré expire.
- 35 tests web et traductions ; vérification TypeScript et syntaxe JavaScript.
- 9 tests Compute agent, 5 tests GPU_PROOF, 8 contrôles natifs de validation
  d’entrée du binaire. Les tests Compute agent utilisent notamment des mocks et
  des processus de test, pas de GPU physique.
- Suite agent complète dans le banc de revue : 561 réussites, 6 ignorés,
  5 erreurs des fixtures QEMU privées de sockets Unix. Aucun de ces
  résultats ne qualifie la GTX Windows ou les 14 runtimes.

## Inventaire de licences (pas de réutilisation silencieuse)

| Étape | Dépendances / droits | Décision |
|---|---|---|
| Demandes, tâches et navigateur | Réutilise TypeScript/Prisma/Fastify/Zod et l’API native du navigateur déjà présents. Pas de nouveau paquet applicatif ou de service de paiement. Vérifier leurs notices dans l’inventaire existant lors d’une distribution. | Pas de nouvelle redevance identifiée pour cette étape. |
| Conteneur CUDA | C et PTX GPUbnb ; provenance/licence de distribution à formaliser. Image Debian épinglée, mais frontend Dockerfile et paquets GCC/libc6-dev du build pas encore qualifiés/épinglés jusqu’au paquet. ELF local : seul `libc.so.6` en dépendance déclarée ; libcuda.so.1 est chargée à l’exécution depuis le pilote. Limiteur GNU `timeout` de la base Debian. Obtenir SBOM de l’image construite et fournir notices/sources correspondantes et remplacement LGPL selon les obligations applicables. | Candidat de test privé, pas d’autorisation de distribution ou d’hébergement commercial déduite. Pas de CUDA Toolkit, bibliothèques NVIDIA ou pilote dans le conteneur. |
| Machine Windows | NVIDIA impose des restrictions sur l’hébergement commercial avec le pilote GeForce ; une location à 0 SOL ne suffit pas à qualifier automatiquement le modèle. Docker Desktop a ses propres conditions, distinctes de Docker Engine/Moby. Examiner les termes réellement applicables à la configuration et au mode de test. | Pas de lancement public/à des tiers avec ce couple en l’absence de preuves ou accord applicable. |
| Chemin ouvert repris | GPUbnb OS (Debian, Docker Engine/Moby), `workspaces/compute-open/` (Mesa/Rusticl/Vulkan/IREE), inventaire de licences et matrice interne déjà dans le dépôt. Privilégier AMD Radeon/Mesa ou Intel/Mesa pour la prochaine qualification sur matériel réellement accessible ; d’abord firmware exact, permission commerciale/hébergement et redistribution, puis GPU effectif et isolement. Les options firmware AMD/Intel modernes restent conditionnelles au profil FW_R1 ; ancien Intel sans GuC reste un candidat non éprouvé. | Pas de substitution automatique du GPU au CPU. Aucune entrée d’admission ajoutée. Pas de GPU conseillé comme déjà qualifié. |
| Minage | Garder les exécutants, licences, consentements et politiques existants. Cette étape ne lance ni ne télécharge un mineur, ne touche pas les frais et n’introduit aucun service de minage. | Pause seulement via un futur propriétaire de session, sur le seul UUID réservé ; reprise après preuve et accord persistant. |

Sources primaires : [NVIDIA §§1.1, 2.7–2.8](https://www.nvidia.com/fr-fr/drivers/geforce-license/),
[Docker Desktop](https://docs.docker.com/subscription-billing/desktop-license/),
[Moby](https://github.com/moby/moby/blob/master/LICENSE),
[Debian et redistribution](https://www.debian.org/CD/vendors/legal),
[glibc Debian](https://sources.debian.org/src/glibc/2.41-12%2Bdeb13u3/debian/copyright),
[Rusticl](https://docs.mesa3d.org/rusticl.html),
[Compute ouvert GPUbnb](../../workspaces/compute-open/README.md).
L’inventaire des 14 workspaces est dans le [point d’étape précédent](compute-development-checkpoint.md).
