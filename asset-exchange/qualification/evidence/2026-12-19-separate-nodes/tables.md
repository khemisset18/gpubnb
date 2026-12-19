
### Nœuds « separate »

| Paire | Règlement et remboursement | Coupures brutales | Pannes | Mise à niveau ZEC |
|---|---|---|---|---|
| LTC/BTC | 6/6 | 22/22 | 16/16 | — |
| LTC/DOGE | 6/6 | — | 16/16 | — |
| LTC/ZEC | 6/6 | 22/22 | 16/16 | — |
| LTC/BCH | 6/6 | — | 16/16 | — |
| LTC/PRL | 6/6 | — | 16/16 | — |
| BTC/DOGE | 6/6 | — | 16/16 | — |
| BTC/ZEC | 6/6 | 22/22 | 16/16 | — |
| BTC/BCH | 6/6 | — | 16/16 | — |
| BTC/PRL | 6/6 | — | 16/16 | — |
| DOGE/ZEC | 6/6 | — | 16/16 | — |
| DOGE/BCH | 6/6 | — | 16/16 | — |
| DOGE/PRL | 6/6 | — | 16/16 | — |
| ZEC/BCH | 6/6 | — | 16/16 | — |
| ZEC/PRL | 6/6 | — | 16/16 | — |
| BCH/PRL | 6/6 | 22/22 | 16/16 | — |

### Nœuds « shared »

| Paire | Règlement et remboursement | Coupures brutales | Pannes | Mise à niveau ZEC |
|---|---|---|---|---|

| Essai | Résultat |
|---|---|
| BCH refund through full blocks | PASS, 1 bloc(s) d'attente |
| BTC refund through full blocks | PASS, 3 bloc(s) d'attente |
| BTC refund evicted then sent again | PASS, 1 bloc(s) d'attente |
| DOGE refund through full blocks | PASS, 3 bloc(s) d'attente |
| LTC refund through full blocks | PASS, 3 bloc(s) d'attente |
| LTC refund evicted then sent again | PASS, 1 bloc(s) d'attente |
| PRL refund through full blocks | PASS, 3 bloc(s) d'attente |
| ZEC refund through full blocks | PASS, 1 bloc(s) d'attente |
| Protection retirée : funding is not sent again (litecoin:bitcoin) | CAUGHT |
| Protection retirée : funding is signed again instead of replayed (litecoin:bitcoin) | CAUGHT |
| Protection retirée : secret revealed without time margin (litecoin:bitcoin) | CAUGHT |
| Protection retirée : observers may disagree (litecoin:bitcoin) | CAUGHT |
| Protection retirée : recovery mode may fund (litecoin:bitcoin) | CAUGHT |
| Protection retirée : no refund after the time-lock (litecoin:bitcoin) | CAUGHT |
| Protection retirée : claim does not survive a reorganisation (litecoin:bitcoin) | CAUGHT |
| Protection retirée : funding is not sent again (litecoin:zcash) | CAUGHT |
| Protection retirée : funding is signed again instead of replayed (litecoin:zcash) | CAUGHT |
| Protection retirée : secret revealed without time margin (litecoin:zcash) | CAUGHT |
| Protection retirée : observers may disagree (litecoin:zcash) | CAUGHT |
| Protection retirée : recovery mode may fund (litecoin:zcash) | CAUGHT |
| Protection retirée : no refund after the time-lock (litecoin:zcash) | CAUGHT |
| Protection retirée : claim does not survive a reorganisation (litecoin:zcash) | CAUGHT |

### Versions

| Jeu | Chaîne | Nœuds |
|---|---|---|
| separate | BTC | Bitcoin Core daemon version v31.1.0 bitcoind + Bitcoin Core daemon version v32.1.0 bitcoind + Bitcoin Core daemon version v31.1.0 bitcoind + Bitcoin Core daemon version v32.1.0 bitcoind |
| separate | BCH | Bitcoin Cash Node Daemon version v29.2.0-07576013c + Bitcoin Cash Node Daemon version v29.1.0-b31ed10b4 + Bitcoin Cash Node Daemon version v29.2.0-07576013c + Bitcoin Cash Node Daemon version v29.1.0-b31ed10b4 |
| separate | DOGE | Dogecoin Core Daemon version v1.14.9 + Dogecoin Core Daemon version v1.14.8 + Dogecoin Core Daemon version v1.14.9 + Dogecoin Core Daemon version v1.14.8 |
| separate | LTC | Litecoin Core version v0.21.5.8 + Litecoin Core version v0.21.4 + Litecoin Core version v0.21.5.8 + Litecoin Core version v0.21.4 |
| separate | PRL | pearld version 1.6.3+18ef9a0 + pearld version 1.6.3+18ef9a0 + pearld version 1.6.3+18ef9a0 + pearld version 1.6.3+18ef9a0 |
| separate | ZEC | zebrad 8.0.1+git.ffb7970 + zebrad 8.0.1+git.ffb7970 + zebrad 8.0.1+git.ffb7970 + zebrad 8.0.1+git.ffb7970 |

Commit testé : `3c9628efe4701dfd86a2408ea68a70c66af66e56`, `e712ccbaba3c8eab00ecee5146df616b2b289c12`
