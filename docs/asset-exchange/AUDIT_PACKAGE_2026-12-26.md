# Exchange : dossier de relecture

État au 26 décembre 2026, branche `qualification/exchange-finish`. Pour une personne qui n'a pas écrit ce code. Durcissement du même jour (gardien, envoi, coffre, passerelle) : `HARDENING_2026-12-26.md`. Il complète `AUDIT_PACKAGE_2026-12-19.md` (moteur et scripts BTC, LTC, DOGE, ZEC, BCH, PRL) avec Ethereum, Solana, le gardien et l'application. L'auteur est une IA (Claude) : aucune relecture indépendante n'a encore eu lieu.

Le programme n'accepte que des réseaux de test. Aucun fonds réel n'a été utilisé.

## Le principe en cinq phrases

1. Alice (elle a créé l'offre) dépose la première, dans un contrat que Bob ne peut ouvrir qu'avec un secret connu d'elle seule.
2. Bob dépose à son tour, dans un contrat ouvert par le même secret, avec un délai de remboursement plus court.
3. Alice prend les pièces de Bob, ce qui publie le secret ; Bob s'en sert pour prendre celles d'Alice.
4. Si l'un disparaît, chacun reprend son dépôt après le délai.
5. Un gardien garde des transactions signées d'avance, qui ne peuvent payer que leur propriétaire, et les envoie si un ordinateur est éteint.

## Par où commencer

Chemins sous `asset-exchange/`. Environ 4 000 lignes pour cette partie.

| Ordre | Fichier | Question à trancher |
|---|---|---|
| 1 | `qualification/account-chains/solana/src` | **Code maison, jamais audité.** Peut-on sortir les pièces autrement qu'avec le secret, ou après la date vers le déposant ? Un compte falsifié est-il accepté ? |
| 2 | `app/agent/vault.py` | Seul fichier qui a les clés. Un portefeuille piraté peut-il obtenir une signature hors d'un échange accepté ou d'un envoi confirmé par mot de passe ? |
| 3 | `app/agent/lockbox.py` | Mot de passe et code de sauvegarde : scrypt, HKDF et AES-256-GCM sont-ils bien assemblés ? |
| 4 | `qualification/pairs/guardian.py` | Un gardien malhonnête peut-il faire plus que ne rien faire ? |
| 4b | `app/watching.py`, `app/hub/watch.py` | Un reçu peut-il être rejoué, falsifié, ou dire « suivi actif » à tort ? Un dossier peut-il être remplacé par un autre que son propriétaire ? |
| 5 | `app/agent/wallet.py` | `GuardedEngine` : un dépôt peut-il partir sans gardien, ou sur une vue périmée ? Un paiement peut-il partir deux fois ? |
| 6 | `qualification/pairs/account_nodes.py`, `eth_leg.py`, `sol_leg.py` | Finalité, confirmations et lecture des contrats |
| 7 | `app/agent/destination.py` | Une adresse fausse, ou d'un autre réseau, peut-elle être acceptée ? |
| 8 | `app/sources.py` | Les deux serveurs de chaque monnaie restent-ils deux avis indépendants ? |
| 9 | `app/agent/server.mjs`, `app/hub/gateway.mjs` | Une page web étrangère peut-elle agir sur le programme local ? Une offre peut-elle être modifiée en route ? |
| 10 | `apps/web/exchange.js` | Ce qui est affiché est-il toujours ce qui sera signé ? |

Le contrat Ethereum est `EtherSwap` de Boltz, non modifié (`qualification/account-chains/ethereum/`). Vérifier que le code déployé correspond : `eth_leg.runtime_matches`.

## Règles qui doivent toujours tenir

Celles du dossier du 19 décembre, plus :

1. Personne ne dépose ETH ou SOL, et Bob ne dépose rien, tant que chaque gardien n'a pas prouvé qu'il suit son dossier à cet instant.
2. Aucun dépôt et aucune première révélation du secret si les deux serveurs d'une monnaie ne montrent pas exactement le même état **récent**.
3. Le coffre ne signe pour une adresse étrangère qu'avec le mot de passe, et jamais plus que ce que l'échange a rapporté.
4. Demander deux fois le même paiement (même numéro d'ordre) donne la même transaction. Un ordre incertain n'est jamais remplacé par un nouveau sans l'utilisateur.
5. Une commission autre que 0 rend les conditions invalides.

## Points faibles connus

- **Tous les gardiens et Bob absents ensemble** jusqu'à la date d'Alice : Bob peut perdre.
- **Un seul gardien par défaut**, sur l'ordinateur qui tient le carnet. Dans l'essai à deux personnes sur un PC, l'éteindre arrête aussi le gardien.
- **Coffre ouvert** : un programme malveillant lancé sous le même utilisateur ne lit plus les clés, mais peut guetter le mot de passe ou remplacer les programmes.
- **Écran de confirmation** : la page et le programme local ne sont pas un écran indépendant. Un programme local piraté peut proposer un taux absurde.
- **Serveurs publics gratuits** : deux par monnaie, un troisième pour Solana. Une panne arrête les nouveaux dépôts. Ces services voient les adresses de l'utilisateur.
- **Frais et confirmations fixes** : non adaptés à de vraies sommes.
- **Option gratuite** : Alice peut renoncer si le cours change ; le dépôt de Bob lui revient après le délai.
- **Adresses sans contrôle de saisie** : une adresse Solana, ou Ethereum en minuscules, peut contenir une faute indétectable. La page prévient si l'adresse n'a jamais servi.
- **Horloge** : le contrôle de fraîcheur dépend de l'heure de l'ordinateur. Une horloge en avance bloque l'échange. En retard d'un peu moins de deux heures (dix minutes pour ETH et SOL), elle peut cacher un retard équivalent des serveurs.

## Dernier défaut trouvé en préparant ce dossier

Deux serveurs arrêtés au même vieux bloc étaient d'accord entre eux, donc crus. L'application pouvait déposer avec des délais déjà trop courts, ou publier le secret alors que Bob pouvait déjà se rembourser. Corrigé dans `app/agent/wallet.py` (`out_of_date`) ; `app/test/test_wallet.py` échoue si on retire la protection. Le contrôle ne s'applique pas au laboratoire, où les blocs ne sont faits que sur demande.

## Rejouer

Sous Linux (Python 3, `python3-cryptography`, OpenSSL 3.2 ou plus, Node 24) :

```sh
cd asset-exchange && npm ci && npm test && npm run check
for t in app/test/test_*.py; do python3 "$t"; done
bash app/run.sh essai   # deux personnes sur un PC, réseaux publics de test
```

Preuves, avec empreintes : `qualification/evidence/`. Résumé des essais : `FINALIZATION_CHECKLIST.md`. Autres défauts trouvés : `SECURITY_REVIEW.md`.

## Ce qu'on attend de la relecture

Pour chaque remarque : fichier et ligne, ce qu'un attaquant peut faire, gravité (perte de pièces, blocage, gêne), et la date et la version (`git rev-parse HEAD`) relues. Une relecture par une personne de confiance est utile, mais ne remplace pas un audit spécialisé du programme Solana.
