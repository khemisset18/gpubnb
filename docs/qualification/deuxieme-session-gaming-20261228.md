# Deuxième session Gaming depuis le PC 2 — 28 décembre 2026

Location gratuite, paiements coupés. PC 1 : GTX 1650, Host `host-v0.2.0-beta.100` (`23b8ac83`), image Gaming
`sha256:cfc75ec0908861bcc2014d7a5e0d95d0d4c03d4c779e18d9b60b124a5f1d18b1`. Heures de Paris.

| Heure | Fait | Source |
|---|---|---|
| 21:34 | Espace ouvert ; OpenGL dans l'espace : `D3D12 (NVIDIA GeForce GTX 1650)` | PC 1 |
| 21:35 | Steam se télécharge (33 % puis 77 %) sans blocage, puis sa fenêtre s'ouvre | PC 1 |
| 21:35 | De 24 à 16 images/s pendant l'installation de Steam ; processeur du PC 1 à 99 % | locataire, PC 1 |
| 21:37:55, 21:38:08, 21:38:16 | Trois essais de liaison directe refusés | journal du serveur |
| 21:41 | Jeu d'essai (Extreme Tux Racer) en marche | PC 1 |
| vers 21:41 | **Par le relais : 13 à 24 images/s, 700 à 1250 ms** | locataire |
| 21:43 | Arrêt par le locataire ; conteneurs et volume de la session effacés, mémoire de la carte à 0 Mio | PC 1 |

Le locataire a ensuite ouvert un autre espace (image Studio), démarré normalement et arrêté.

## Liaison directe : refusée par notre serveur

La page de jeu est servie par l'adresse de l'API. Son `POST …/gpubnb-direct` recevait donc 403 (`untrusted_origin`), en
moins d'une milliseconde, sans atteindre le PC 1. La preuve locale à deux comptes n'envoyait pas l'origine de production :
elle ne pouvait pas voir ce défaut. Corrigé par la PR #462, en ligne à 21:58 : cette seule demande reçoit maintenant 401
sans session, et une autre écriture depuis la même origine reste refusée (403).

## Limites de cette preuve

- **La liaison directe n'a jamais été établie entre les deux PC.** Aucun essai n'a été fait après la correction.
- Le serveur a vu les deux PC avec la même adresse publique : même connexion Internet. Le relais passe bien par Internet,
  mais deux connexions différentes restent à essayer.
- Le jeu mesuré est le jeu d'essai. Aucun jeu Steam lancé n'a été constaté depuis le PC 1.
- Le retard élevé du relais n'est pas expliqué en détail ; la charge du PC 1 (Steam ouvert, 86 °C) a pu y contribuer.
- Non essayés : manette, jeu Windows, session longue.

## Place pour les jeux

La limite de 10 Gio par location est trop petite pour les gros jeux. La PR #463 (brouillon, non installée) laisse le
propriétaire choisir ; calcul fait sur le PC 1 : 82,6 Gio libres et 7,2 réutilisables donnent 74,8 Gio. Aucun gros jeu
n'a encore été installé avec cette limite.
