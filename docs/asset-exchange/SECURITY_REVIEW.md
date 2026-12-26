# Revue de sécurité interne de l'échange

État au 26 décembre 2026. Revue faite par l'auteur du code (Claude), donc **pas un audit indépendant**. Les dossiers destinés à l'auditeur sont `AUDIT_PACKAGE_2026-12-26.md` et `AUDIT_PACKAGE_2026-12-19.md`.

## Qui peut faire quoi

| Partie | Fichier | Clés | Ce qu'elle peut faire de pire si elle est piratée |
|---|---|---|---|
| Page | `apps/web/exchange.*` | aucune | tromper l'utilisateur sur ce qu'il accepte ; demander des échanges en son nom |
| Serveur local | `app/agent/server.mjs` | clé du compte (signe les offres) | publier ou accepter de mauvaises offres, dans les limites du portefeuille |
| Portefeuille | `app/agent/wallet.py` | aucune | bloquer un échange ; ouvrir un mauvais échange auprès du coffre |
| Coffre | `app/agent/vault.py` | **toutes** | tout prendre |
| Passerelle, carnet | `app/hub/gateway.mjs` | aucune | cacher des offres ou des messages ; mentir sur les blockchains |
| Gardien | `qualification/pairs/guardian.py`, `app/hub/watch.py`, `app/watching.py` | aucune clé d'utilisateur ; sa propre clé d'identité et un petit compte ETH et SOL pour les frais | dire qu'il suit et ne rien faire ; il ne peut payer que l'adresse du propriétaire |

Limite connue : un serveur local piraté peut faire ouvrir au coffre un échange au taux absurde. Le coffre vérifie la forme des conditions, pas le taux. En argent réel, la confirmation doit venir d'un écran que ce programme ne contrôle pas (portefeuille matériel ou extension).

## Perte par absence

Dans un échange par contrat à secret, B perd si A prend les pièces de B puis que B reste absent jusqu'à la date de remboursement de A. Un avertissement ne corrige pas cela.

Protection : B ne dépose rien tant que **chaque** gardien configuré n'a pas ses transactions signées d'avance et n'a pas prouvé, juste avant le dépôt, qu'il suit ce dossier précis (reçu signé, lié à l'échange, au dossier et à une question unique, vieux d'une minute au plus au laboratoire, cinq minutes sur les réseaux publics de test). Un gardien arrêté, tout juste relancé, sans vue récente des deux chaînes ou sans pièces pour les frais bloque le nouveau dépôt, jamais un remboursement. Les transactions ne peuvent payer que B. Si A disparaît avant d'avoir révélé le secret, le gardien rembourse A après le délai : il ne connaît pas le secret, il ne peut pas terminer à sa place.

Ce que cela ne couvre pas :

- **tous** les gardiens **et** B absents en même temps, jusqu'à la date de remboursement de A. La page le dit à B pendant l'échange ;
- un gardien qui s'arrête **après** le dépôt de B : la page l'affiche, mais le dépôt est déjà fait ;
- un gardien malhonnête qui signe « suivi actif » et ne fait rien ;
- frais de réseau supérieurs au plus haut palier signé d'avance ;
- mise à niveau de Zcash pendant l'échange : les signatures d'avance deviennent invalides. Le gardien refuse le paquet si elle est annoncée, donc B ne dépose pas ;
- Monero : aucune protection équivalente n'est qualifiée, toutes ses paires sont suspendues.

## Défauts trouvés pendant cette mission

| Défaut | Effet | Correction |
|---|---|---|
| Paires BTC, LTC, PRL et ZEC contre XMR encore ouvertes | perte possible après une longue absence | suspendues dans le moteur |
| Grands nombres (ETH, 18 décimales) relus par la passerelle | montant arrondi, échange refusé ou bloqué | texte transmis sans conversion |
| Réponse Zcash avec nombre décimal | échange en attente, erreur 502 | corrigé dans `app/common.py` |
| Réseau Ethereum d'essai impossible à redémarrer | échanges en attente après un redémarrage | corrigé dans `app/hub/nodes.py` |
| La page disait à A que le gardien terminerait à sa place | fausse assurance | texte corrigé |
| Alice donne ETH ou SOL et son PC s'éteint juste après le dépôt : le gardien n'avait encore rien reçu (14 directions sur 56 en échec) | pièces bloquées jusqu'à son retour, pas de perte | dossier remis au gardien **avant** le dépôt, sinon dépôt refusé ; `app/test/test_wallet.py` |
| Tests de mutation du moteur : deux modifications ne s'appliquaient plus depuis l'ajout d'ETH et SOL | contrôle incomplet, aucun effet sur les pièces | modifications réécrites, campagne relancée |
| Contrôle des montants DOGE mal lu par le coffre | dépôt toujours refusé, sans perte | corrigé dans `app/agent/vault.py` |
| Deux serveurs bloqués sur le même vieux bloc étaient crus | dépôt avec un délai trop court, ou secret révélé trop tard : perte possible | âge du dernier bloc contrôlé avant tout nouveau risque, réseaux publics ; `app/test/test_wallet.py` |
| Celui qui connaît l'échange et le code du carnet pouvait remplacer le dossier de l'autre personne chez le gardien par un dossier vide | gardien neutralisé : B absent au mauvais moment pouvait perdre | dossier signé par la clé de l'échange et numéroté, les autres et les anciens sont refusés ; `app/watching.py`, `app/test/test_wallet.py` |
| Un dossier remis une fois suffisait pour déposer, même si le gardien s'était arrêté depuis | dépôt sans protection réelle | reçu récent et signé exigé avant le dépôt |
| Un seul dossier illisible empêchait le gardien de redémarrer | plus de gardien pour personne | dossier mis de côté, les autres sont suivis |
| Bouton « Envoyer » : après une réponse perdue, recommencer signait un second paiement | payer deux fois | un numéro par confirmation, transaction enregistrée par le coffre avant diffusion |
| Le reste trop petit pour revenir était ajouté aux frais sans être affiché | frais réels un peu plus élevés que les frais montrés | affiché, et le coffre refuse des frais supérieurs à ceux approuvés |
| Le secret de A était écrit en clair dans le dossier de l'échange | un programme qui lit ce fichier pouvait prendre le dépôt de A | gardé en mémoire, ancien fichier effacé |
| Application démarrée deux fois sur le même dossier : un second coffre effaçait les clés en mémoire du premier | plus de signature jusqu'au redémarrage : échange bloqué, au pire remboursé ou terminé par le gardien | la page réserve son port avant tout, un seul coffre et un seul portefeuille par dossier, et ils s'arrêtent avec le programme qui les a lancés ; `app/test/test_vault.py`, `app/test/start.test.mjs` |

## Composants cryptographiques

| Composant | Origine | Audit connu de nous | État |
|---|---|---|---|
| ECDSA secp256k1, SHA-256, Ed25519 | OpenSSL 3.5.5 | bibliothèque largement utilisée ; aucun audit vérifié ici | laboratoire |
| Signatures du coffre, preuves et reçus du gardien (ECDSA, Ed25519) | bibliothèque `cryptography` 46.0.5 | bibliothèque largement utilisée ; aucun audit vérifié ici | laboratoire |
| Signature Schnorr/Taproot (Pearl) | notre code Python | **aucun**, pas à temps constant | laboratoire seulement |
| Contrat Ethereum EtherSwap | Boltz, non modifié | non vérifié pour cette version | laboratoire |
| Programme Solana | **notre code** Rust | **aucun** | expérimental jusqu'à un audit spécialisé |
| Contrat BTC, LTC, DOGE, BCH, ZEC, PRL | notre script, schéma HTLC classique | aucun | laboratoire |
| Fichier du portefeuille (scrypt, AES-256-GCM) | `hashlib` de Python et bibliothèque `cryptography` 46.0.5 du système (Apache-2.0 ou BSD-3-Clause) ; assemblage maison | aucun pour l'assemblage | laboratoire |
| Dérivation des clés (HKDF, RFC 5869) | notre code, `hmac` de Python | aucun | laboratoire |
| Signatures adaptatrices (XMR) | BasicSwap et notre code pour Pearl | aucun | désactivées |

Versions, empreintes et licences : `compliance/`, `docs/compliance/LICENSE_AUDIT.md` et les fichiers `node-binaries.sha256` des preuves.

## Avant tout argent réel

1. Audit indépendant du moteur, du gardien, du coffre, du programme Solana et de l'application.
2. Coffre audité. La graine est chiffrée par un mot de passe (scrypt, AES-256-GCM, `app/agent/lockbox.py`). Coffre ouvert, les clés ne sont plus dans des fichiers : elles restent dans la mémoire du coffre, que les autres programmes du même utilisateur ne peuvent pas lire. Mais un programme malveillant de cet utilisateur peut toujours attendre le mot de passe, remplacer ces fichiers ou demander au coffre ce que le portefeuille a le droit de demander. La mémoire peut aussi être écrite sur le disque si l'ordinateur manque de place.
3. Signature et affichage testés sur un vrai portefeuille matériel.
4. Au moins deux sources indépendantes par blockchain réelle, et des frais suivis en direct.
5. Confirmations adaptées à chaque chaîne et à chaque montant (2 et 3 aujourd'hui, pour toutes).
