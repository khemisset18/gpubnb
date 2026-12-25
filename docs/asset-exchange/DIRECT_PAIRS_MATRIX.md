# Paires directes

Fichier généré par `asset-exchange/tools/pairs-matrix.mjs`. Ne pas modifier à la main.

36 paires possibles entre 9 monnaies : **28 ouvertes en laboratoire**, 8 fermées. Aucune en argent réel.
Une paire fermée est refusée par le moteur, le carnet, l'API et la page. Aucun détour par une autre monnaie n'est proposé.

| Paire | Méthode | Laboratoire | Réseau public de test | Argent réel | Motif si fermée |
|---|---|---|---|---|---|
| BTC/XMR | signature adaptatrice | non | non | non | suspendue : une personne absente trop longtemps peut perdre ses pièces |
| LTC/XMR | signature adaptatrice | non | non | non | suspendue : une personne absente trop longtemps peut perdre ses pièces |
| BCH/XMR | signature adaptatrice | non | non | non | suspendue : une personne absente trop longtemps peut perdre ses pièces |
| PRL/XMR | signature adaptatrice | non | non | non | suspendue : une personne absente trop longtemps peut perdre ses pièces |
| DOGE/XMR | signature adaptatrice | non | non | non | aucun échange direct assez sûr |
| ZEC/XMR | signature adaptatrice | non | non | non | suspendue : une personne absente trop longtemps peut perdre ses pièces |
| BTC/DOGE | contrat à secret | **oui** | oui | non |  |
| BTC/LTC | contrat à secret | **oui** | oui | non |  |
| DOGE/LTC | contrat à secret | **oui** | non | non |  |
| BTC/ZEC | contrat à secret | **oui** | oui | non |  |
| LTC/ZEC | contrat à secret | **oui** | non | non |  |
| DOGE/ZEC | contrat à secret | **oui** | non | non |  |
| BTC/BCH | contrat à secret | **oui** | oui | non |  |
| BCH/DOGE | contrat à secret | **oui** | non | non |  |
| BCH/LTC | contrat à secret | **oui** | non | non |  |
| BCH/ZEC | contrat à secret | **oui** | non | non |  |
| BTC/PRL | contrat à secret | **oui** | oui | non |  |
| DOGE/PRL | contrat à secret | **oui** | non | non |  |
| LTC/PRL | contrat à secret | **oui** | non | non |  |
| PRL/ZEC | contrat à secret | **oui** | oui | non |  |
| BCH/PRL | contrat à secret | **oui** | non | non |  |
| BTC/ETH | contrat à secret | **oui** | oui | non |  |
| BTC/SOL | contrat à secret | **oui** | non | non |  |
| BCH/ETH | contrat à secret | **oui** | non | non |  |
| BCH/SOL | contrat à secret | **oui** | non | non |  |
| DOGE/ETH | contrat à secret | **oui** | non | non |  |
| DOGE/SOL | contrat à secret | **oui** | non | non |  |
| LTC/ETH | contrat à secret | **oui** | non | non |  |
| LTC/SOL | contrat à secret | **oui** | non | non |  |
| PRL/ETH | contrat à secret | **oui** | non | non |  |
| PRL/SOL | contrat à secret | **oui** | non | non |  |
| ZEC/ETH | contrat à secret | **oui** | non | non |  |
| ZEC/SOL | contrat à secret | **oui** | non | non |  |
| ETH/SOL | contrat à secret | **oui** | oui | non |  |
| ETH/XMR | signature adaptatrice | non | non | non | aucun échange direct assez sûr |
| XMR/SOL | signature adaptatrice | non | non | non | aucun échange direct assez sûr |
