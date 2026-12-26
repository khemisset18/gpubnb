# Durcissement de l'échange, 26 décembre 2026

**NO-GO commercial maintenu.** Commission GPUbnb 0 %, aucun fonds réel, aucun Mainnet, aucun déploiement. Monero reste désactivé, Solana reste limité aux réseaux de test. Travail et essais faits par l'auteur du code (une IA, Claude) : ce n'est pas un audit indépendant.

| | |
|---|---|
| Point de départ audité | `7eb49a5adee3cba07f2e8b631a3c48d718bc8bf6` (HEAD identique au début du travail) |
| Code testé | `a7821c1527732c7a3476fc7fc325f16dda3ba551`, branche locale `security/exchange-hardening-20261226`, non poussée |
| Commits | `54b422a4` (les quatre points), `a7821c15` (défauts trouvés en relisant le premier) |
| Preuves | `asset-exchange/qualification/evidence/2026-12-26-hardening/` |

Aucun des quatre constats n'était déjà corrigé au point de départ.

## Ce qui a changé

### 1. Gardien

Trois états distincts, plus « terminé » : **inconnu**, **dossier reçu**, **suivi actif**. Avant chaque dépôt qui a besoin d'un gardien (tous ceux de Bob, et ceux d'Alice en ETH ou SOL), le portefeuille pose une question avec un nombre aléatoire neuf. Le dépôt ne part que si **chaque** gardien configuré répond par un reçu signé (Ed25519), lié à l'échange, à l'empreinte exacte du dossier et à la question, avec une lecture réussie des deux chaînes depuis moins de 60 s au laboratoire, 300 s sur les réseaux publics de test. Le dépôt d'Alice en BTC, LTC, DOGE, ZEC, BCH ou PRL n'en a pas besoin : si elle disparaît, ses pièces l'attendent.

| Fichier | Lignes | Rôle |
|---|---|---|
| `app/watching.py` | 50, 57-113, 116-153 | preuve du propriétaire, reçu du gardien, vérification par le portefeuille |
| `app/agent/wallet.py` | 132, 255, 311, 331 | refus de déposer, remise du dossier, question juste avant le dépôt, suivi pendant l'échange |
| `app/hub/watch.py` | 73, 106, 120, 150 | contrôle du propriétaire, gardien sans pièces pour les frais ou sans bloc récent, second gardien de laboratoire |
| `app/hub/nodes.py` | 261-301, 382 | mêmes règles pour le gardien du laboratoire |
| `apps/web/exchange.js` | 291-300 | état de chaque gardien et risque restant |

Un reçu absent, ancien, faux, rejoué, d'un autre échange ou d'un autre gardien bloque le nouveau dépôt. Les remboursements et les réceptions ne posent jamais la question ; un gardien figé est interrogé à part et ne les retarde pas.

**Défaut non cité par la mission** : celui qui connaît l'échange et le code du carnet (donc l'autre personne) pouvait remplacer le dossier de son partenaire par un dossier vide. Chaque dossier est maintenant signé par la clé de l'échange et numéroté.

### 2. Bouton « Envoyer »

La page crée un numéro au moment de la confirmation. Le coffre enregistre sous ce numéro le réseau, l'adresse, le montant, les frais approuvés et la transaction signée, **avant** de la rendre. Le même numéro redonne toujours la même transaction ; avec d'autres détails, il est refusé. Après une réponse perdue, le portefeuille regarde d'abord le réseau, puis rediffuse la même transaction si elle est encore valable. Il ne dit « expiré » que si les deux serveurs l'affirment ; sinon l'état reste « inconnu ». Il ne signe jamais seul un remplacement.

`app/agent/vault.py` 355-399 · `app/agent/wallet.py` 542-640, 682 · `app/agent/server.mjs` 394-403 · `apps/web/exchange.js` 402 et suivantes.

Le coffre calcule lui-même les frais réels et refuse s'ils dépassent ceux approuvés. Le reste trop petit pour revenir, auparavant ajouté aux frais sans le dire, est maintenant affiché.

### 3. Coffre

- Plus aucun fichier de clé, même dans `/dev/shm` : les clés restent dans la mémoire du coffre (`app/agent/vault.py` 81-116). Signatures ECDSA et Ed25519 par la bibliothèque `cryptography`. Aucune primitive nouvelle.
- Pas d'image mémoire en cas de plantage, et le système refuse aux autres programmes du même utilisateur de lire cette mémoire (543).
- Le secret d'Alice n'est plus écrit dans le dossier de l'échange.

**Ce que cela n'empêche pas** : un programme malveillant du même utilisateur peut guetter le mot de passe, remplacer les programmes, ou demander au coffre ce que le portefeuille a le droit de demander. La page n'est pas un écran indépendant. La signature Schnorr de Pearl reste notre code Python, sans temps constant.

### 4. Passerelle

Écoute sur `127.0.0.1` seulement ; toute autre adresse est refusée au démarrage (`app/hub/gateway.mjs` 96, 114). Le portefeuille, la page et le lanceur refusent un lien vers un autre ordinateur (`app/agent/server.mjs` 82 et 125, `app/hublink.py` 18, `app/run.sh` 126). Un site web étranger ne peut pas parler à la passerelle (contrôle Host et Origin). Le mode distant chiffré n'a pas été construit : il n'est pas nécessaire à l'essai actuel.

## Effets à connaître

- Un ancien code de liaison ne dit pas qui est le gardien : il est refusé. Sur un même PC, relancer DEMARRER suffit.
- Sur les réseaux publics de test, un gardien sans pièces pour les frais bloque les dépôts des échanges avec ETH ou SOL. DEMARRER affiche ses adresses. Le 26 décembre, le compte du gardien de notre installation publique était à 0 ETH et 0 SOL : avant ce changement, un dépôt serait parti sans secours réel.

## Résultats

Preuves : `asset-exchange/qualification/evidence/2026-12-26-hardening/`. Sauf mention contraire, code `a7821c15`.

### Réussi

| Essai | Résultat exact |
|---|---|
| Campagne du gardien, les 56 directions, 4 scénarios chacune, **un seul commit** (11 h 30 à 13 h 26) | 56 sur 56 ; fichiers testés recontrôlés après le dernier essai (`guardian-56/sources.sha256`) |
| `npm test`, `npm run check` sur l'arbre exact du commit | 379 sur 379 ; 149 fichiers |
| Coffre, portefeuille, réseaux publics, moteur | 26, 25, 12 et 35 tests, aucun échec |
| Protections cassées exprès (`unit/mutations.py`) | 26 sur 26 détectées (`unit/mutations.txt`) ; 4 ne l'étaient pas au premier passage, les tests ont été renforcés |
| Gardien arrêté avant le dépôt, relancé, puis premier gardien et ordinateur de Bob arrêtés (BTC/LTC) | Bob ne dépose pas, puis dépose, puis est payé par le second gardien seul |
| Coupure brutale des deux utilisateurs (LTC/BTC) | réglé |
| Bob absent au pire moment (BTC/LTC et LTC/SOL) | réglé, 2 sur 2 |
| Alice arrêtée une minute (LTC/BTC) | réglé |
| Bob ne dépose jamais (BTC/LTC) | Alice remboursée après le délai |
| Alice disparaît après son dépôt (ETH/LTC et SOL/LTC) | remboursée par le gardien pendant son absence, 2 sur 2 |
| Envois réels de laboratoire en LTC, ETH et SOL : double clic, réponse perdue, ordre modifié, second paiement voulu | un seul paiement par ordre, le second paiement voulu passe |
| Reçu expiré, faux, rejoué ; coupure entre signature et diffusion ; redémarrage du portefeuille ; blocs trop vieux | tests automatiques `test_wallet.py` et `test_public.py` |
| Page réelle dans Chrome, réponse perdue puis nouvel appui | un seul paiement ; échange confirmé puis réglé, aucune erreur dans la page (`page/ui.txt`) |
| Programme Solana de Devnet, lu sur deux serveurs | SHA-256 `1b586944…d90abd` identique au binaire testé, aucune autorité de mise à jour |

### Échoué, puis corrigé

- Première version du durcissement (`54b422a4`) : juste après un envoi Solana, une réponse perdue pouvait afficher « expiré » à tort et pousser à payer une seconde fois. Trouvé en relisant, corrigé dans `a7821c15`, avec des tests.
- Mon script de panne du gardien a d'abord annoncé une réussite alors que l'échange n'avait pas commencé. Script corrigé, essai rejoué en entier.

Aucun échec restant connu.

### Bloqué

- **Portefeuille matériel et confirmation sur un écran indépendant** : aucun appareil physique. Un émulateur ne compte pas.

### Non exécuté

- **Deux ordinateurs séparés** : non fait. Le mode distant est refusé, faute de transport chiffré.
- **Redondance des gardiens : non acquise.** Deux gardiens indépendants ont été essayés, mais sur le même PC et les mêmes nœuds. L'essai public n'en lance qu'un.
- **Échange sur les réseaux publics de test avec le nouveau code** : non fait. Les échanges publics précédents datent d'avant.
- **Audit spécialisé du programme Solana** et audit indépendant.

### Risque qui reste

Si Bob et **tous** les gardiens sont absents jusqu'à la date de remboursement d'Alice, Bob peut perdre son dépôt. La page le dit à Bob. Un gardien peut aussi s'arrêter juste après avoir signé son reçu, ou mentir.

### Rejouer

```sh
cd asset-exchange && npm ci --ignore-scripts && npm test && npm run check
python3 app/test/test_vault.py && python3 app/test/test_wallet.py && python3 app/test/test_public.py
cd qualification/pairs && python3 -m unittest test_guardian test_swap_engine test_esplora_node test_steady_dns
python3 qualify_guardian.py <nodes.json> <preuve.jsonl> <long:court>      # dans un réseau isolé (unshare)
GUARD2=<second gardien> app/test/failures.sh guard <hub> <dossier A> <port A> <dossier B> <port B> bitcoin 0.03 litecoin 0.2
```

## Avant tout argent réel

Rien n'est levé. Il manque au moins : un audit indépendant, un audit spécialisé du programme Solana (condition distincte), un portefeuille matériel physique, un second gardien sur une autre machine, et des frais et confirmations adaptés aux vrais réseaux.
