# Location gratuite Compute : essai physique du 27/12/2026

Reprise de la branche `qualification/compute-zero-royalty-2026-12-27` (`be781bc`).
Rien n'est fusionné dans `main` ni déployé ; l'exchange n'est pas modifié.

## Ce qui a réellement tourné

Machine : GTX 1650 4 Go, pilote Windows 610.91, Docker 29.7.2. Vrai serveur
(`src/server.ts`), vrai agent (`python -m gpubnb_agent _run`) en HTTPS, PostgreSQL et
Redis locaux jetables, **deux comptes** passant uniquement par les routes du site.

Script : `apps/api/test/physical/free-compute-two-accounts.ts`.

| Scénario | Résultat |
|---|---|
| Demande de 5 min, acceptation, préparation, ouverture, 4 096 additions vérifiées, arrêt par le locataire | réussi, carte libérée |
| Agent tué 45 s en pleine session, redémarré, nouveau calcul, arrêt par le propriétaire, même carte relouée ensuite | réussi, carte libérée |
| Expiration normale après 5 min pleines, un calcul au début et un vers la fin, nouveau calcul refusé dans les 40 dernières secondes | réussi, carte libérée |
| Refus : annonce fermée, propriétaire louant sa carte, 4 min, 1 601 min, autre compte | refusés |

Aucun paiement, dépôt ni signature en base.

Un premier passage de l'expiration s'est arrêté avant la fin : le script demandait un
calcul à 17 s du terme, que le serveur refuse volontairement (40 s minimum). Le script a
été corrigé, pas la protection, et le scénario refait en entier sur une base neuve.

**Limites de cet essai.** Les deux comptes étaient sur le même PC : ce n'est pas
encore l'essai depuis le PC 2 par Internet. L'image était construite localement. Les
30 et 1 600 min n'ont pas été tenues en vrai (seules leurs règles sont testées).
L'indicateur « CUDA vérifié » de la machine a été posé en base par le script. Aucun
mineur ne tournait : la suspension du minage n'est testée qu'avec des processus simulés.

## Défauts trouvés et corrigés

1. Le parcours était interdit en production, donc jamais utilisable sur le site. Il
   s'ouvre maintenant avec `FREE_COMPUTE_PUBLIC_ENABLED=true` (fermé par défaut), en
   gardant toutes les autres conditions : une machine, une image, Devnet, 0 SOL.
2. Le locataire n'avait que 2 min après l'heure prévue pour ouvrir sa session : 15 min.
   Si personne n'ouvre, la carte est rendue au bout de ce délai.
3. Une demande sans date commence à l'acceptation (10 s après).
4. Aucun lien ne menait à la session, et la page n'était reliée à rien. Nouvelle page
   `free-rental.html`, liée depuis l'annonce et le menu.
5. L'agent coupé plus de 30 s perdait son bail et la carte restait bloquée. Le verrou
   local suit désormais le nouveau bail, pour la même session et la même carte, après une
   nouvelle preuve que rien ne tourne.
6. Une session arrêtée avant d'être prête ne pouvait jamais être nettoyée.
7. Un PC en veille à la fin d'une session bloquait la carte pour toujours. La machine
   passe toujours en quarantaine, mais le nettoyage peut être prouvé au retour.
8. L'arrêt à l'échéance ne dépendait que des appels de l'agent ; le serveur le fait aussi.

## Ce qui reste

- Fait le 27/12 à 22:13 UTC : image publiée (`sha256:475ae30d8db023f60b976e021451faaaaecfe20bc715d5e2191539b4ba8e0625`) et rejouée 6 fois sur la GTX 1650,
  résultats exacts. Le registre n'ouvre que le profil **EXPERIMENTAL**, pour cette carte, le
  pilote 610.91 et cette image. Une mise à jour du pilote refermera la location jusqu'à un
  nouvel essai. OPEN reste vide : la location payante demeure NO-GO.
- Installer le nouveau Host, le relier au serveur public et faire l'essai depuis le PC 2.
- Compute ne fait que l'addition de vecteurs. Ce n'est pas un espace de travail complet.
- Droits d'usage du pilote GeForce et de Docker Desktop pour des tiers : non établis ici.
- La reprise automatique du minage reste désactivée.
