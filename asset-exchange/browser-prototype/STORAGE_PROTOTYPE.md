# Prototype de stockage du moteur dans le navigateur

Ce chantier de l'exchange répond au point « stockage du navigateur » de
`docs/asset-exchange/BROWSER_ONLY_PLAN.md`. Il ne modifie aucune page servie
en production, ne traite ni clé ni transaction et n'importe aucune nouvelle
dépendance au runtime.

## Interface

`openExchangeStorage()` ouvre une base IndexedDB dédiée au prototype.

- `initialize(identity, sealedBytes)` crée explicitement un premier état.
- `read(identity)` renvoie une copie de l'état et sa révision.
- `commit(identity, expectedRevision, sealedBytes)` vérifie la révision
  avant d'écrire. Deux onglets écrivant depuis la même révision ne peuvent
  pas tous deux réussir.
- `close()` ferme la connexion.

`identity` désigne un identifiant non secret de 32 caractères hexadécimaux.
Le contenu est un tableau d'octets opaque. Le futur moteur doit effectuer
lui-même le chiffrement authentifié et vérifier son résultat à la lecture.
Le prototype n'effectue aucun chiffrement et les essais n'utilisent que des
tableaux fictifs.

L'écriture utilise une transaction unique, exige le mode de durabilité
`strict` et attend `complete`. Ce mode reste une indication de durabilité
du navigateur. Il ne garantit pas la survie à toutes les pannes matérielles.
L'absence, une identité divergente, une révision obsolète ou un état
corrompu interdisent la continuation. Aucun effacement ni remplacement
automatique n'est proposé.

Références : [IndexedDB 3.0](https://www.w3.org/TR/IndexedDB/) et
[durabilité de la transaction](https://developer.mozilla.org/en-US/docs/Web/API/IDBTransaction/durability).

## Test indépendant

```sh
cd asset-exchange/browser-prototype
CHROMIUM_PATH=/chemin/vers/chromium python3 test_storage.py
```

Le test de développement nécessite Python et Playwright avec Chromium.
Il crée un serveur HTTP sur une adresse de boucle locale et un profil
navigateur temporaire, avec effacement du profil à la fin.

Exécution locale le 1er janvier 2027, Chromium 131.0.6778.0, Playwright
1.62.0 :

- Initialisation concurrente et refus d'une écriture sans état : PASS.
- Écritures concurrentes depuis deux onglets : une seule réussit, PASS.
- Identité différente, état obsolète, entrée invalide : PASS.
- Nouvelle ouverture après fermeture du processus navigateur : PASS.
- État corrompu : refus de lecture, modification et réinitialisation, PASS.
- Stockage supprimé : refus de poursuivre, PASS.

## Restant avant raccordement au moteur

Il faut qualifier les navigateurs actuels, notamment Safari sur iOS et
Chrome Android, le stockage persistant, les interruptions brutales et
l'éviction. La suppression de la base ne prouve jamais l'absence d'un
échange antérieur. Un mécanisme de sauvegarde et de récupération externe
vérifié est indispensable avant toute utilisation réelle.

Le contrôle des révisions protège les écritures concurrentes ; il ne rend
pas les actions externes atomiques avec la base locale. La coordination
de l'exécution, le coffre chiffré, l'identité des échanges après restauration,
la récupération après réponse réseau perdue et les gardiens indépendants
restent à raccorder et à vérifier. Aucun fonds réel n'est engagé.
