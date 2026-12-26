# Application d'échange (mode test)

Pièces sans valeur seulement : réseaux privés, ou réseaux publics de test avec `GPUBNB_NETWORKS=public-test`. Voir `docs/asset-exchange/SECURITY_REVIEW.md` avant toute autre utilisation.

| Dossier | Rôle |
|---|---|
| `hub/nodes.py` | les huit réseaux d'essai, isolés de tout réseau réel, le robinet et le gardien |
| `hub/gateway.mjs` | accès aux réseaux, carnet d'offres et messages signés |
| `hub/watch.py` | le gardien sur les réseaux publics de test, ou un second au laboratoire, sans clé des utilisateurs |
| `watching.py` | la preuve qu'un gardien suit un échange, et celle que le dossier vient bien de son propriétaire |
| `sources.py` | lecture directe de deux services publics de test par monnaie |
| `agent/destination.py` | contrôle des adresses avant un envoi |
| `agent/vault.py` | les clés de l'utilisateur, et elles seules |
| `agent/lockbox.py` | le fichier du portefeuille, chiffré par le mot de passe |
| `agent/wallet.py` | soldes et moteur des échanges |
| `agent/server.mjs` | page locale `http://127.0.0.1:7411` et négociation |
| `windows/` | boutons DEMARRER (deux personnes sur un PC, réseaux publics de test), ARRETER, DIAGNOSTIC, LABORATOIRE (réseaux privés) |
| `../tools/package.py` | fabrique le dossier à télécharger, toujours identique |

Essais, sous Linux ou WSL :

```sh
node --test app/test/app.test.mjs                          # règles, sans blockchain
python3 app/test/test_vault.py                               # demandes malveillantes au coffre
python3 app/test/test_public.py                              # réseaux publics de test, sans réseau
python3 app/test/test_wallet.py                              # le gardien avant le dépôt
node app/test/e2e.mjs <hub> 7411 7412 litecoin 1 dogecoin 500   # un échange entre deux utilisateurs
app/test/failures.sh late-b <hub> <dossier A> 7411 <dossier B> 7412 litecoin 1 dogecoin 500
node app/test/send.mjs 7411 7412                           # chaque monnaie envoyée de A à B
node app/test/public.mjs setup <hub> 7411 7412              # deux utilisateurs sur les réseaux publics de test
node app/test/ui.mjs <navigateur> <dossier des captures>   # par la vraie page
```
