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
- Deux comptes en local, réponses du site ralenties à 600 ms, envoi limité à 8 Mbit/s, un essai chacun :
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

## Reste à faire

- Réduire les pointes de délai (jusqu'à 170 ms) sans baisser la qualité, puis essayer un jeu plus lourd que Muck.
- Prévenir le locataire avant la fin de la location et lui permettre de prolonger.
- Au démarrage, la fenêtre des boutons (Steam) est parfois invisible : visible à cet essai, cause non prouvée.
- Après une vraie coupure de réseau, la page met environ 22 s à revenir : cause non étudiée.
- Essayer la connexion Google avec un nouveau compte.
