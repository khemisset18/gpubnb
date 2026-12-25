# Application d'échange (mode test)

Pièces sans valeur, réseaux privés seulement. Voir `docs/asset-exchange/SECURITY_REVIEW.md` avant toute autre utilisation.

| Dossier | Rôle |
|---|---|
| `hub/nodes.py` | les huit réseaux d'essai, isolés de tout réseau réel, le robinet et le gardien |
| `hub/gateway.mjs` | accès aux réseaux, carnet d'offres et messages signés |
| `agent/vault.py` | les clés de l'utilisateur, et elles seules |
| `agent/lockbox.py` | le fichier du portefeuille, chiffré par le mot de passe |
| `agent/wallet.py` | soldes et moteur des échanges |
| `agent/server.mjs` | page locale `http://127.0.0.1:7411` et négociation |
| `windows/` | boutons DEMARRER, ARRETER, DIAGNOSTIC |

Essais, sous Linux ou WSL :

```sh
node --test app/test/app.test.mjs                          # règles, sans blockchain
python3 app/test/test_vault.py                               # demandes malveillantes au coffre
python3 app/test/test_wallet.py                              # le gardien avant le dépôt
node app/test/e2e.mjs <hub> 7411 7412 litecoin 1 dogecoin 500   # un échange entre deux utilisateurs
app/test/failures.sh late-b <hub> <dossier A> 7411 <dossier B> 7412 litecoin 1 dogecoin 500
node app/test/ui.mjs <navigateur> <dossier des captures>   # par la vraie page
```
