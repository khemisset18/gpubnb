# Ce qui bloque encore

État au 25 décembre 2026.

| Blocage | Pourquoi | Qui peut le lever |
|---|---|---|
| Audit indépendant | l'auteur du code ne peut pas se relire lui-même | la connaissance choisie par le propriétaire |
| Programme Solana | code maison jamais audité | un spécialiste Solana |
| Portefeuille réel | le mot de passe existe ; l'envoi vers une adresse aussi ; restent les adresses normales de LTC, DOGE, ZEC, BCH et PRL, et l'écran de confirmation indépendant | développement, puis audit |
| Accès aux vraies blockchains | l'application connaît les réseaux privés et trois réseaux publics de test ; les vraies blockchains sont volontairement impossibles à choisir | développement, puis essais |
| Page sur le site public | la page a besoin d'un programme sur l'ordinateur de l'utilisateur, car les clés n'en sortent pas | version installable prête pour les réseaux publics de test, à publier après accord du propriétaire |
| Portefeuille matériel | essais faits sur émulateur seulement | le propriétaire, s'il possède un appareil |
| Cadre légal (MiCA, AMLR) | vérifié par le propriétaire selon sa déclaration du 25 décembre 2026 ; aucun document vu par l'auteur du code. Voir `docs/compliance/EXCHANGE_GO_NO_GO.md` | le propriétaire |
| Traductions de la page | la page est en français ; les 11 autres langues du site n'ont pas encore ses textes | développement |
| Monero (8 paires) | aucune protection qualifiée contre l'absence, ou aucun protocole prouvé | recherche ; peut rester impossible |
| Fusion, mise en ligne, activation | jamais automatiques | accord explicite du propriétaire |

L'essai sur deux ordinateurs a été abandonné à la demande du propriétaire le 25 décembre. Il est remplacé par deux utilisateurs simulés, avec des programmes, des clés et des dossiers séparés, **sur une seule machine**. Les pannes d'un vrai réseau domestique ne sont donc pas testées.
