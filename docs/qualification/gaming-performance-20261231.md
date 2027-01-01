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

Coupures simulées : les connexions meurent sans prévenir et les nouvelles restent sans réponse. Objectif de 3 s atteint en général, pas toujours : voir la dernière série plus bas.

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
| Limite de 60 images dans Muck | processeur 287 → 135 %, mais refusée par le propriétaire : aucune limite d'images |
| VP8 sur 3 ou 4 fils, en vraie partie | égal au calme, 20 à 25 contre 34 images/s en charge |

## Après-midi : VP9, envoi au-delà de 60, ouvriers Unity

Muck, sans effets, Chrome fermé. Netteté mesurée sur 60 images de jeu enregistrées, pas en direct.

| | VP8 avant | VP9 maintenant (12 000 demandés) |
|---|---|---|
| Débit réel | 17,7 à 18,2 Mbit/s | 11,9 à 12,1 Mbit/s |
| Images/s envoyées, en mouvement (2 passages) | 57,8 et 55,2 | 54,3 et 62,6 |
| Netteté au débit réel | 40,1 dB (17,4 Mbit/s) | 40,6 dB (12,7 Mbit/s) |
| PC chargé (3 passages) | 34,7 à 39,5 images/s | 30,3 à 32,4 images/s |

- Sur un PC chargé, l'envoi revient seul à VP8 pendant deux minutes. Ce retour est testé seul, pas encore vu dans une vraie partie.
- « Très nette » passe de 12 000 à 15 000 : 41,2 dB sur les images enregistrées, pas encore mesuré dans Muck.
- L'écran est regardé 90 fois par seconde. En VP8, à compression comparable (19 contre 22), 66 images/s au lieu de 53, pour 21,8 Mbit/s au lieu de 19,4 (un passage).
- Muck lance 7 ouvriers Unity qui se réveillent 2 900 fois par seconde chacun. Avec un seul : processeur 287 → 220 % sans effets, 280 → 206 % avec. En charge, 1 à 3 images/s de plus seulement.
- Banc complet, vrai navigateur, Extreme Tux Racer, VP9 : 40 à 53 images/s, délai médian 9 ms, p90 20 à 23 ms.

## Essais de 12 h 40 à 14 h, version finale de la branche

Muck en vraie partie (photo au début et à la fin de chaque série), un ouvrier, sans effets, 15 000 demandés, en mouvement, une série chacune :

| | Images/s envoyées | 1 % low | Pauses de plus de 100 ms |
|---|---|---|---|
| 720p, ligne régulière | 55 à 61 | 15 à 34 | 1 en 30 s |
| 720p, ligne irrégulière (simulée) | 54 à 58 | 9 à 13 | 8 en 40 s |
| 720p, PC chargé, 12 000 demandés | 42 à 44, après retour automatique à VP8 | 10 à 14 | 3 en 30 s |
| 1080p | 33, après retour automatique à VP8 | 23 à 24 | 0 en 20 s |

Banc complet, Extreme Tux Racer, ligne du propriétaire limitée (médiane des relevés, un essai par case) :

| Ligne | Ancienne image (VP8) | Nouvelle (VP9) |
|---|---|---|
| 3 Mbit/s | 30 images/s, délai p90 93 ms | 42 images/s, p90 67 ms |
| 8 Mbit/s | 50 images/s, p90 64 à 83 ms | 47 images/s, p90 75 à 95 ms |

Coupures, avant puis après la surveillance plus rapide (un essai chacun), en secondes après le retour du réseau :

| | Locataire 5 s | Locataire 15 s | Propriétaire 5 s | Propriétaire 15 s | Propriétaire 40 s |
|---|---|---|---|---|---|
| Avant | 3,2 | 3,0 | 9,4 | 2,6 | 1,5 |
| Après | 2,6 | 2,6 | 2,0 | 4,3 | 2,0 |

- Chaleur : même essai commencé juste après une carte à 94 °C, 12 à 29 images/s et 1 Mbit/s ; commencé à 71 °C, 48 à 58 images/s et 11 Mbit/s.
- Mesures annulées : une série de 24 minutes et ses suites avaient été faites sur le menu de Muck, plus léger que la partie.
- Lors d'un premier essai de 8 minutes le personnage est mort vers la troisième. Deux minutes valables, 58 et 62 images/s.

## Longue partie et réglage de l'envoi (15 h à 15 h 35)

Muck dans le monde (contrôle automatique chaque minute), sans limite d'images, regard qui tourne sans marcher, ligne régulière, 15 000 demandés.

- **20 minutes : 63 à 69 images/s chaque minute, 1 % low 19 à 36, aucune pause de plus de 100 ms**, carte à 92 °C à la fin.
- Limiter Muck à 90 images : 69 à 72 images/s et 87 à 88 °C, contre 67 à 71 et 88 à 89 °C sans limite. Écarté.
- Au-dessus de 90 °C, la carte est bridée jusqu'à 300 MHz et le processeur passe de 117 à 82 % de sa vitesse de base.
- L'envoi VP9 occupe plus le processeur (2,4 cœurs) que Muck (2,0).

| Envoi à 15 000 | Images/s dans Muck | Processeur de l'envoi | Netteté (images enregistrées) |
|---|---|---|---|
| VP9, 4 fils, `row-mt` (avant) | 62,6 à 67,1 | 223 à 234 % | 41,2 dB |
| **VP9, 4 fils, sans `row-mt` (gardé)** | 65,4 à 71,0 | 212 à 228 % | 41,3 dB |
| VP9, 3 fils | 48,7 et 59,1 | 207 à 214 % | non mesurée |
| VP9, 2 fils | 51,7 et 48,5 | 172 % | non mesurée |
| VP8 | 75,2 et 70,1 | 130 à 135 % | 39,2 dB |

## Publication

Image publiée : `sha256:eab4c3ba…`. Location locale complète avec elle, ligne de 8 Mbit/s : 42 à 56 images/s en VP9, 9 réponses sur 10 sous 80 et 93 ms, carte rendue. Pas encore essayée par Internet.

Avec elle, `ws` passe de 7.5.14 à 7.5.16 côté site : quatre failles publiées le 29 décembre (saturation de la mémoire ou arrêt du serveur).

## Reste à faire

- Longue session avec déplacements et sur une ligne irrégulière.
- Essai réel avec le second PC : images reçues, décodage, souris, son, reprise.
- Avertir le propriétaire quand son PC est trop occupé ; diagnostic avant location ; modes de qualité.
- Liaison directe : fragments de 8, 12 et 16 Kio, pertes, RTP natif comparé au canal de données.
- 540p, 900p et 1080p, FPS Chess, un jeu plus lourd, longues sessions, P95, P99 et 1 % low.

## 31 décembre, soir : jouer sans dépendre du site

Render a suspendu le site : les 5 Go gratuits du mois étaient utilisés. Deux causes, mesurées sur PC 1 en comptant tout ce
qui sort du site (essai local, sans les octets du chiffrement) :

| | Avant | Après |
|---|---|---|
| Une heure de jeu | environ 5 Go à 12 Mbit/s (calcul) | 1,6 Mo |
| Un Host allumé sans location, tout le mois | 7,31 Go (demandes toutes les 5 s et chaque seconde) | 0,31 Go |

- La liaison directe s'ouvre d'elle-même après l'accord du locataire, et se rouvre seule. Le site présente les deux PC, puis
  une seule petite question par le site démarre la location.
- Site arrêté pendant 21 s en pleine partie : 56 à 60 images/s, aucune interruption (cinq essais ; une mesure à 42, une à 51, une à 52). Liaison coupée exprès :
  revenue en 8 à 9 s, son compris.
- Si le site ne répond plus, le Host termine lui-même la location à son heure.
- Si la liaison directe manque, le site prend le relais seul (au plus tard après 8 s), puis rend la main quand elle revient.
- Secours par le site : 2,5 Mbit/s au plus, et 2,5 Go par mois au plus pour toutes les images.
- Le Host ne demande plus sans arrêt : le site l'appelle, sur la connexion permanente, dès qu'une location change ou qu'une
  page l'attend. Sans cette connexion, ou avec un ancien site, il redemande toutes les 10 s. Il se signale toutes les 30 s,
  et tout de suite à la fin d'une location. À 60 s, une carte n'était plus publiée à temps au démarrage.

Essais simulés : navigateur, jeu libre et site sur le même PC. Pas vérifié : deux PC sur deux connexions Internet
différentes, ni Muck avec cette version. Certaines connexions (mobile, entreprise) refusent la liaison directe.

Image publiée avec ce fonctionnement : `sha256:304071feea529ab6a133c760115979dd47812e7e523dce7409d310cb16baf2ee` (fabrication 53000895254). Location locale complète avec elle : 59 à 60
images/s en direct, 59 à 60 avec le site arrêté, secours en 2 s, liaison revenue en 7 s.

## 1er janvier 2027 : locataire sur un téléphone

Location réelle de Muck, PC 1 sur la box, PC 2 en partage de téléphone : liaison directe tenue 15 min 18 s sans coupure. Mesures prises sur PC 2 :

| Qualité | Images/s | Débit | Retard moyen / maximum |
|---|---|---|---|
| Automatique | 28 à 29 | 1,1 à 1,3 Mbit/s | 53 à 59 / 135 ms |
| Très nette (15000) | 23 | 6,9 Mbit/s | 136 / 282 ms |

Corrigé : une qualité choisie devient une limite et suit la ligne ; un retard par paquets n'est plus pris pour une ligne pleine ; 60 images/s dès 2 Mbit/s au lieu de 2,5 ; la fin d'un geste de souris ne reste plus bloquée (`Illegal invocation`).

Vrai programme d'image sur PC 1 (qui minait), ligne **imitée** de 6 Mbit/s rendant ses images toutes les 140 ms, 24 s par essai (30 s pour « très nette ») :

| | Avant | Après |
|---|---|---|
| Automatique | 30 images/s (6 essais sur 6), retard médian 113 à 119 ms | 56 à 61 (8 sur 8), 117 à 123 ms |
| Très nette, un essai | 17 images/s, 702 ms | 59 images/s, 117 ms (avant le dernier réglage des seuils) |
| Ligne régulière de 3 Mbit/s, un essai | 30 images/s, 91 ms | 58, 85 ms |
| Ligne régulière de 20 Mbit/s, un essai | 65 images/s, 67 ms | 68, 68 ms |
| 1,5 Mbit/s par paquets, un essai | 30 images/s, 117 ms | 29, 129 ms |

Que les paquets viennent du téléphone est une hypothèse : l'imitation redonne les chiffres de PC 2, la cause n'a pas été observée directement. Pas encore essayé : ces corrections dans une vraie location.

Image publiée avec ces corrections : `sha256:32e2dd6f8d995f9d893a1fedaa79ddd3de62211353e2c07948e71dbe1d45f982` (fabrication 53144071050). Location locale complète réussie, PC encore chaud du minage : ancienne image
51 images/s en moyenne, nouvelle 54 (un essai chacune).

### Vraie location avec cette image

Muck, 15 h 12 à 15 h 33, PC 1 sur la box, PC 2 en 4G par le téléphone, 1280 × 720, mesures prises dans Chrome sur PC 2 :

| | Avant, 13 h 33 | Après, 15 h 29 |
|---|---|---|
| Automatique | 28 à 29 images/s, retard 53 à 59 ms | 47 images/s (67 s), 61 ms, maximum 121 |
| Très nette | 23 images/s (27 s), 136 ms, maximum 282 | 48 images/s (177 s), 71 ms, maximum 328 |
| Débit en très nette | 6,9 Mbit/s | 2,8 Mbit/s |

Aucune image perdue détectée sur environ 34 300. `Illegal invocation` n'est plus apparue. L'écran de PC 2 n'en montre qu'environ 39 par seconde. Scène et réseau diffèrent entre les deux essais : la part exacte due aux corrections n'est pas isolée.

Reste : 13 secondes sur 177 sous 20 images/s en très nette, dont une partie sur un écran sans doute fixe ; `ID3D12DeviceFactory::CreateDevice failed` vu au démarrage dans le terminal du workspace, jeu pourtant affiché en 3D, usage de la carte non mesuré pendant la partie ; environ 1,2 Go par heure.

PC 2 a changé de réseau à 15 h 21 : 12 s sans image, puis reprise seule. PC 1 en perdait 5 à interroger Internet depuis un réseau interne (WSL ou Docker) sans issue : réponse en 5,02 s avant, 0,02 s après correction (trois mesures chacune). Cette correction demande une nouvelle version du Host, pas encore installée.
