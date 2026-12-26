# Récupération : ce qui est garanti, et jusqu'où

Vaut pour l'application `asset-exchange/app`, réseaux de test seulement. A crée l'offre et dépose la première ; B dépose ensuite. « Date de A » : moment où A peut reprendre son dépôt.

## La règle

Rien de nouveau ne part au moindre doute. Ce qui est engagé peut toujours être encaissé ou remboursé : l'arrêt automatique (`app/agent/safety.py`) n'est jamais consulté pour cela.

## Panne par panne

| Situation | Ce qui se passe | Limite |
|---|---|---|
| A ou B absent longtemps | Les gardiens encaissent ou remboursent à sa place, vers son adresse | un gardien au moins doit marcher avant la date de A |
| A et B absents ensemble | Chacun est remboursé, ou l'échange se termine, par les gardiens | idem |
| Un gardien en panne | Les nouveaux échanges s'arrêtent. L'autre gardien suffit pour ceux en cours | |
| **Tous les gardiens et B absents** jusqu'à la date de A, après que A a encaissé | **B peut perdre son dépôt** | aucune protection : limite du protocole |
| Site GPUbnb ou carnet d'offres arrêté | Sans effet : le portefeuille lit les blockchains lui-même sur les réseaux publics de test | au laboratoire, les réseaux privés sont sur le PC 1 |
| Coupure de courant | Reprise au même point, mêmes octets renvoyés, jamais deux dépôts | il faut retaper le mot de passe |
| Internet coupé | Attente, puis reprise | la date de A continue d'approcher |
| Une source blockchain arrêtée ou différente | Aucun nouveau dépôt ; encaissement et remboursement par l'autre source | |
| Transaction bloquée, frais en hausse | Trois paliers de frais (BTC, LTC, DOGE, PRL, ETH, SOL) ; frais élevés d'emblée pour ZEC et BCH. Nouveaux échanges arrêtés quand le réseau demande plus de la moitié du dernier palier | au-delà du dernier palier, la transaction attend |
| Réorganisation courte | La transaction disparue est renvoyée | |
| Réorganisation plus profonde que les confirmations demandées | Monnaie arrêtée jusqu'à décision de l'utilisateur | un dépôt annulé à cette profondeur peut faire perdre l'autre partie |
| Journal abîmé ou perdu | Mis de côté ; l'échange continue en mode récupération, sans aucun nouveau dépôt. Il n'est déclaré « rien déposé » qu'après les deux dates | |
| Fichier de l'échange abîmé | Refait à partir du coffre | |
| Fichier du coffre abîmé | Mis de côté, nouveaux échanges arrêtés | l'échange de ce fichier revient par la sauvegarde ou les gardiens |
| Retour après plusieurs jours | Le portefeuille regarde la blockchain et finit ce qui peut l'être | après la date de A, B dépend de ce que les gardiens ont fait |
| PC perdu, code **et** fichier de sauvegarde | Portefeuille et échanges en cours retrouvés | fichier plus ancien que l'échange : seuls les gardiens peuvent le finir |
| PC perdu, code seul | Pièces du portefeuille retrouvées | échange en cours : gardiens seulement |
| PC perdu, sans le code | **Tout est perdu** | personne ne peut aider |

Un gardien n'a aucune clé d'utilisateur. Il garde des transactions déjà signées, dont le bénéficiaire ne peut pas être changé. Le pire qu'il puisse faire est de ne rien faire.

## Confirmations par blockchain

| Monnaie | Avant d'agir | Échange terminé | Marge pour révéler le secret |
|---|---|---|---|
| BTC | 2 | 3 | 3 blocs, 30 min |
| LTC | 4 | 6 | 4 blocs, 10 min |
| DOGE | 6 | 10 | 10 blocs, 10 min |
| ZEC | 12 | 24 | 24 blocs, 10 min |
| BCH | 3 | 6 | 3 blocs, 30 min |
| PRL | 4 | 8 | 4 blocs, 13 min |
| ETH | bloc finalisé | bloc finalisé | 50 blocs, 10 min |
| SOL | finalisé | finalisé | 10 min |

Avant cette mission : 2 et 3 blocs partout, donc 75 secondes de marge sur Zcash. Ces valeurs conviennent à des essais. Pour de vraies sommes, elles doivent dépendre du montant et être fixées par un spécialiste.

## Mise à jour majeure d'une blockchain

1. Suspendre toutes les paires de cette monnaie sur la page (« Arrêter ») au moins une durée d'échange complète avant la date.
2. Attendre la fin des échanges en cours. Pour Zcash c'est obligatoire : une mise à jour rend invalides les transactions signées d'avance des gardiens. Le gardien refuse déjà un dossier si une mise à jour est annoncée.
3. Mettre à jour les deux logiciels de nœud, puis rejouer sur le laboratoire : `pairs`, `faults`, `guardian`, `congestion`, et `upgrade` pour Zcash.
4. Ethereum et Solana : revérifier le code du contrat (`runtime_matches`) et le coût en gaz.
5. Rouvrir seulement si tout passe. En cas de séparation en deux chaînes, garder la suspension.

## Valider un portefeuille matériel, le jour où il existe

Le moteur sait parler à un signataire externe (`external_signer.py`, `ledger_signer.py`). Essayé avec un émulateur seulement, ce qui ne compte pas.

1. Appareil acheté neuf chez le fabricant, réservé aux tests, initialisé par vous.
2. Ne jamais taper sa phrase secrète sur un ordinateur.
3. Vérifier que l'écran montre la monnaie, le montant et l'adresse, et qu'ils sont ceux de la page.
4. Refuser sur l'appareil : rien ne doit partir.
5. Modifier l'adresse dans le programme : l'écran doit la montrer, et la signature doit être refusée.
6. Débrancher pendant un échange, rebrancher : reprise. Appareil perdu : retour par sa phrase sur un second appareil.
7. Rejouer `pairs`, `crash` et `faults` (scénario « signer unplugged ») pour chaque monnaie, sur réseau de test.
8. Garder photos, version du micrologiciel et journaux.

ETH, SOL et les signatures préparées pour les gardiens demandent un travail à part : beaucoup d'appareils refusent de signer un contrat inconnu.
