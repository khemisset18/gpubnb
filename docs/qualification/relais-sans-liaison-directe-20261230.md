# Relais sans liaison directe : journée du 30 décembre 2026

Location gratuite Gaming, locataire sur un second PC, carte GTX 1650 du premier PC, image relayée par le
site public (sans liaison directe). Ce compte rendu dit aussi ce qui n'est pas encore prouvé.

## Ce qui a changé

| Étape | Contenu | État |
| --- | --- | --- |
| PR #465 | Une connexion permanente Host → site remplace une requête signée par lot d'images | fusionnée, en ligne |
| PR #466 | Messages `alive` à la place des pings WebSocket, reprise en 1 s au lieu de 30 s | fusionnée, en ligne |
| PR #467 | Lecture et envoi TLS ne se croisent plus dans le Host | fusionnée, Host beta.104 installé |

## Mesures

- Ancien relais, essai réel : 13 à 18 images/s, image jugée faible (« 480p ou moins »).
- Deux comptes en local, réponses du site ralenties à 600 ms, envoi limité (réglé sur 8 Mbit/s, en réalité
  0,8 à 5,7 selon la taille des paquets, défaut du banc d'essai corrigé le soir), un essai chacun :
  ancien relais 9 à 18 images/s et 790 à 1350 ms ; connexion permanente 40 à 50 images/s et 42 à 187 ms.
- Nouveau relais, essai réel : « beaucoup plus fluide », mais coupures répétées.

## Cause des coupures

- Au moment des coupures, le site ne ferme rien : son journal indique `replaced`, c'est-à-dire que le Host
  revient alors que le site croit l'ancienne connexion encore ouverte.
- Réseau du premier PC : 0 réponse perdue sur 611 mesures, vers la box et vers Internet.
- Le Host livré utilise Python 3.12. Un fil y lit la connexion TLS pendant que d'autres envoient l'image, sans
  protection entre les deux. Une lecture sans donnée peut alors recevoir `SSLEOFError`, que la bibliothèque
  présente comme « Connection to remote host was lost », sur une connexion saine.

Reproduction sous Windows, avec le Python 3.12.10 et les bibliothèques extraits du Host installé, 2 connexions,
40 s, 3 fils d'envoi et des ordres entrants toutes les 8 ms :

| Code | Coupures | Messages reçus | Messages envoyés (9 Ko) |
| --- | --- | --- | --- |
| Avant | 214 | 9 557 | 63 048 |
| Après | 0 | 9 876 | 65 040 |

## Essai réel après réparation

Host beta.104 (`5d3e8cf0`), site public, second PC, sans liaison directe, session ouverte à 13 h 51.

- Connexion Host → site : ouverte à 13 h 49 min 37 s, toujours la même à 14 h 19 min 29 s, soit près de 30 minutes sans coupure.
  Une seule coupure depuis l'installation, à 13 h 49 min 36 s, avant la session, pendant le redémarrage du site.
- Images par seconde lues par le locataire : 33 à 61 dans Steam en mouvement, 16 sans bouger,
  26 à 47 dans le jeu Muck (13 à 18 le matin avec l'ancien relais).
- Avis du locataire : bonne qualité d'image, pas d'image figée.
- Au dernier relevé, session ouverte depuis 27 minutes, dont 17 dans Muck. En fin d'essai : 26 à 40 images/s et
  un délai affiché de 46 à 170 ms, qui varie encore trop pour un jeu rapide.
- Processeur de l'espace de jeu à 367 % au même moment, carte graphique à 30 % ; lien avec le délai non prouvé.

### Session complète

- Location gratuite de 30 minutes demandée depuis le second PC. Le locataire a téléchargé Steam puis Muck, et a joué.
- Session de 13 h 51 min 59 s à 14 h 21 min 59 s, terminée à la durée demandée. Aucune coupure de la connexion
  Host → site ; le canal de l'image est resté le même du début à la fin (51 023 envois).
- Après la fin : espace de jeu supprimé, aucune location sur la carte, 0 Mio de mémoire graphique utilisée.
- Conclusion du locataire : tout a bien fonctionné, 30 à 50 images/s.
- Limite : un seul essai, un seul jeu, un seul couple de PC.

## Erreurs d'analyse corrigées

- Cette cause avait été écartée le matin après un essai sous Linux, où elle n'apparaît pas. L'essai n'était pas
  représentatif du Host Windows.
- La PR #466 supposait que les pings étaient bloqués par le site public. Les coupures par silence ont cessé
  après elle, mais elle n'a pas supprimé les autres.

## Soir : délai et boutons invisibles

### Délai

Banc local à deux comptes, jeu libre, ligne d'envoi simulée, versions échangées pendant la même partie.

- Cause : le réglage automatique remplit la ligne, l'encodeur vidéo met environ une seconde à obéir à une baisse, et
  jusqu'à 24 images attendent entre-temps. Les gestes passent par la même ligne et attendent derrière.
- Dans l'espace de jeu, la réponse prend environ 0,5 ms et le processeur n'est jamais freiné : il n'est pas en cause ici.
- Réparation : une image est sautée quand la plus ancienne attend depuis plus d'un dixième de seconde de trop, et le
  débit remonte lentement près de la dernière limite.

| Ligne | Version | 9 réponses sur 10 sous | Données envoyées |
| --- | --- | --- | --- |
| 8 Mbit/s | avant (2 passages) | 237 et 205 ms | 6,8 et 5,9 Mbit/s |
| 8 Mbit/s | après (2 passages) | 83 et 88 ms | 7,0 et 7,0 Mbit/s |
| 3 Mbit/s | avant (2 passages) | 272 et 204 ms | 2,1 et 2,2 Mbit/s |
| 3 Mbit/s | après (2 passages) | 82 et 83 ms | 2,4 et 2,4 Mbit/s |
| sans limite | avant (4 passages) | 38 à 40 ms | 10,1 à 11,1 Mbit/s |
| sans limite | après (4 passages) | 37 à 45 ms | 10,0 à 11,9 Mbit/s |

Images par seconde : 41 à 43 avant et 41 à 44 après sur 8 Mbit/s. Sans limite, un premier passage donnait 42 avant et 36
après ; trois autres de chaque donnent 40 en moyenne pour les deux.

Une première version, qui ne faisait que freiner plus tôt, a été écartée : résultats irréguliers, et une fois moins
de données d'image.

### Boutons invisibles (écran noir à l'ouverture)

- Cause : le menu et le gestionnaire de fenêtres démarrent ensemble ; une demande d'affichage arrivée trop tôt est
  oubliée. Vu 1 fois sur 18 ouvertures normales.
- Réparation : le menu attend le gestionnaire, et redémarre s'il n'est pas affiché après 3 secondes.
- Moment défavorable provoqué (retard de 0,38 à 0,50 s) : ancien menu invisible 4 fois sur 4, menu réparé visible
  12 fois sur 12.

Image publiée avec ces deux réparations : `sha256:34fba72f…`. Location locale complète sur 8 Mbit/s : 9 réponses sur 10
sous 72 et 104 ms, 32 à 54 images par seconde, menu visible, carte rendue.

### Essai par Internet, second PC, sans liaison directe

Location de 30 minutes, de 21 h 11 à 21 h 41, Muck par Steam. Chiffres lus à l'écran par le joueur.

| | Après-midi | Soir, image réparée |
| --- | --- | --- |
| Délai affiché | 46 à 170 ms | 65 à 114 ms |
| Images par seconde dans Muck | 26 à 47 | 31 à 47 |
| Coupures de la connexion permanente | 0 | 0 |

- Avis du joueur : image plus nette, jeu plus fluide, moins de bugs. Menu affiché dès l'ouverture.
- Envoi moyen pendant le jeu : environ 5 Mbit/s. Espace effacé et carte libérée à la fin.
- Un seul essai par version, à des heures différentes : l'état de la ligne a pu jouer aussi.

## Reste à faire

- Essayer un jeu plus lourd que Muck.
- Prévenir le locataire avant la fin de la location et lui permettre de prolonger.
- Après une vraie coupure de réseau, la page met environ 22 s à revenir : cause non étudiée.
- Essayer la connexion Google avec un nouveau compte.

## Location Gaming de 60 minutes, 30 décembre au soir

Second PC, Muck, sans liaison directe, environ 22h26 à 23h26. Mesures du second PC : une par seconde, de 22h58 à la fin.

| Mesure | Résultat |
|---|---|
| Coupures pendant la partie | 0 |
| Images par seconde | moyenne 32,9, médiane 32, de 3 à 59 |
| Temps sous 30 / sous 20 images par seconde | 31 % / 9 % |
| Délai | moyenne 76 ms, médiane 65 ms, maximum 402 ms |
| Temps au-dessus de 100 / 150 ms | 12 % / 5 % |
| Nettoyage | espace, volume et réseau supprimés, carte libre |

Constats :

- Vers 23h05, fenêtre réduite puis onglet caché 25 s sur le second PC : la baisse de débit vue du premier PC à ce moment-là ne prouve pas un défaut.
- À 23h09 et 23h11, 3 à 7 images par seconde pendant quelques secondes avec un délai normal (54 à 71 ms) : la liaison n'était pas en cause. Écran immobile, chargement du jeu ou premier PC ralenti : non tranché.
- À 23h23, environ 23 images par seconde en moyenne sur la minute, au moment où le premier PC manquait de mémoire (1,2 Go libre sur 11,8). Coïncidence dans le temps, cause non prouvée ; un contrôle lancé sur le premier PC à 23h23 a pu y contribuer.
- Le navigateur du second PC n'affichait qu'environ 40 images par seconde : au-delà, les images reçues ne se voient pas.
- Vers 22h50 et 22h54, une mesure lancée dans l'espace de jeu a probablement ralenti la partie : ses chiffres ne sont pas retenus.
- Défaut : à la fin normale de la location, la page affiche « Image perdue, nouvel essai… » puis « Connexion perdue, nouvel essai… » au lieu d'annoncer la fin.

## Location Gaming de 30 minutes, 31 décembre, mesurée des deux côtés

Environ 00h14 à 00h44, Muck, 0 perte de la liaison entre le Host et le site, nettoyage complet. Second PC mesuré dans la page de 00h16 à 00h44.

| Période (image très nette, 1280 × 720) | Délai médian | Images/s | Pauses > 100 ms | Pauses > 250 ms |
|---|---|---|---|---|
| Par le site, 00h29 à 00h36 | 92 ms | 31,7 | 48/min | 5,2/min |
| Liaison directe, en jeu, 00h36 à 00h40 | 57 ms | 30,6 | 59/min | 4,8/min |

- Sur l'ensemble : 34 images par seconde en moyenne, 31 % du temps sous 30, plus longue pause 983 ms.
- Qualité automatique : 37,1 images/s et 3,4 Mbit/s ; image très nette : 31,9 images/s et 12,7 Mbit/s. La période automatique comprend l'installation de Steam : comparaison imparfaite.
- Les canaux du site fermés à 00h35 correspondent au passage en liaison directe, pas à une panne.
- La liaison directe réduit le délai mais ne change ni les images par seconde ni les pauses : le chemin réseau n'est probablement pas leur cause principale (un seul essai).
- Premier PC : vitesse du processeur d'environ 3,5 GHz au début à environ 2,4 GHz une fois chaud, charge de 76 à 90 %, carte à 90-92 °C et utilisée à 30 % environ, ralentissement thermique signalé par le pilote NVIDIA. Mémoire libre descendue à 50 Mo à 00h21, pendant le chargement.
- L'arrêt de l'image à 00h44 est la fin normale de la location ; la page l'annonce à tort comme une perte de connexion.
