# Gaming : images par seconde, délai et reprise, 31 décembre 2026

Branche `claude/gaming-performance-20261231`, partie de main `cec8e271` (PR 465 à 469 et correctifs Mesa inclus).
Matériel : i5-10300H, 11,8 Go, GTX 1650 4 Go. Image très nette (12 000 kbit/s demandés), 1280 × 720.

**Tout ce document vient d'essais sur le premier PC seul. Rien n'est encore mesuré avec le second PC ni par Internet.**

## Muck, même carte (graine 1), scène contrôlée par photo

| Situation | Images/s dans le jeu | Images/s envoyées |
|---|---|---|
| Chrome du propriétaire ouvert, effets de Muck | 34 | 24 |
| Chrome ouvert, sans effets | 29 | 33 |
| Chrome fermé, effets | 51 | 47 à 50 |
| Chrome fermé, sans effets, premier passage | 58 | 41 à 51 |
| Chrome fermé, sans effets, second passage | 59 | 55 à 58 |

- Les autres programmes du propriétaire (un onglet et une extension de Chrome, 2,2 Go, compression de la mémoire par Windows) divisaient presque par deux les images. Leur présence pendant les anciennes locations n'est pas établie.
- Images envoyées : lecteur local qui répond avec 60 ms de retard, plus un retard aléatoire de 30 ms en moyenne.
- 1 à 4 passages de 10 à 12 s par ligne : ordre de grandeur, pas une statistique.

## Où passe le temps (Extreme Tux Racer, banc complet, processeur chargé)

Compression VP8 : 74 à 92 % du temps, environ 21 ms par image. Capture et couleurs : 3 à 8 %. Attente de la page : 0 à 9 %, une fois 44 %.

## Gardé

| Changement | Avant | Après |
|---|---|---|
| Passage d'une image dans le Host (images artificielles, 60/s) | 16,7 ms | 1,3 ms |
| Délai médian, banc complet (un essai chacun) | 31 ms | 18 ms |
| Reprise, coupure chez le locataire (5 et 15 s) | non mesuré | 1,4 à 2,9 s, 8 coupures |
| Reprise, coupure chez le propriétaire (5, 15, 40 s) | 47,6 / 21,0 / 24,7 s (version intermédiaire) | 5,1 / 6,8 / 1,9 s (un essai) |

- Souris : jusqu'à 125 envois par seconde, au lieu du rythme de l'écran du locataire. Testé seul, pas encore ressenti sur le second PC.
- Son : 20 à 80 ms d'avance selon la liaison, au lieu de 80 ms. Testé seul.
- Fin de location annoncée comme telle. Pas encore vue dans une vraie location.

Coupures simulées : les connexions meurent sans prévenir et les nouvelles restent sans réponse. Objectif de 3 s atteint chez le locataire, pas toujours chez le propriétaire : après une coupure de 5 s, le Host met encore 6 à 8 s à être sûr que la liaison est morte.

## Défauts de cette branche trouvés par le banc complet, puis corrigés

1. Le contrôle de la liaison attendait un verrou qu'il tenait déjà : liaison perdue après 50 s.
2. Sous Windows, fermer la connexion ne réveillait pas la lecture en attente (jusqu'à 45 s).
3. Un envoi bloqué empêchait de voir la coupure.

Un test automatique couvre chacun.

## Essayé et écarté

| Idée | Résultat |
|---|---|
| VP8 avec 1, 3 ou 4 fils | pas de gain sûr ; 4 fils bien pires sur un PC chargé (p99 jusqu'à 288 ms) |
| Priorité donnée à la compression | aucun gain |
| File d'attente plus longue (0,3 s) | plus de délai (28 ms), pas plus d'images |
| Préparer l'image suivante pendant la compression | 55,9 contre 56,1 images/s au calme ; 35,8 contre 35,6 en charge : aucun gain |
| VP9 (cpu-used 9, 4 fils) | plus net de 0,8 dB avec environ 35 % de données en moins, mais pas plus rapide |

## Reste à faire

- Essai réel avec le second PC : images reçues, décodage, souris, son, reprise.
- Avertir le propriétaire quand son PC est trop occupé ; diagnostic avant location ; modes de qualité.
- Liaison directe : fragments de 8, 12 et 16 Kio, pertes, RTP natif comparé au canal de données.
- 540p, 900p et 1080p, FPS Chess, un jeu plus lourd, longues sessions, P95, P99 et 1 % low.
