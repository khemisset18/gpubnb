# Campagne de qualification de l'exchange — 19 décembre 2026

Réseaux privés locaux uniquement (Regtest, Simnet pour Pearl). Aucun fonds réel, aucune clé de réseau principal, commission 0 %.

## Ce qui a été lancé

- **HTLC** : moteur `swap_engine.py`, deux vrais nœuds par chaîne, signataire dans un processus séparé. Règlement et remboursement dans les deux sens, coupure brutale à chaque étape, pannes, blocs pleins, mise à niveau ZEC.
- **XMR** : BasicSwap sur le commit épinglé, avec de vrais nœuds. Réorganisations et nœuds tués : scénarios GPUbnb.
- **Protections retirées une à une** : chaque retrait doit faire échouer le scénario correspondant.

## Deux passages, un même moteur

Le premier passage (commit `f75b1e89`) a montré quatre défauts dans les scénarios, aucun dans le moteur :

- trois protections pouvaient être retirées sans qu'un test le voie ;
- la mise à niveau ZEC arrivait avant le verrou quand l'autre chaîne était BTC.

Les scénarios ont été réparés (commit `0a0ab096`). Les pannes, les mises à niveau et les protections retirées ont été relancées en entier. Les sorties d'origine sont dans `first-run/`. Le contrôle vérifie que moteur, accès aux nœuds et signataire sont identiques dans les deux commits.

Les contrôles annexes de `extra/` (outils Rust pour ZEC, règles des nœuds, `npm test`, tests Python) ont tourné sur `872d7929`.

## Échec XMR du premier essai

`test_bids_offline` (paire PART/XMR, hors périmètre) a échoué une fois : deux offres acceptées en même temps ont pris la même pièce Particl (« Input not found or already spent »). L'une est passée en erreur avant l'envoi d'un verrou, donc sans fonds exposés. Cause dans BasicSwap non établie avec certitude. Nouvel essai seul : réussi.

## Échec pendant la veille du PC

Au second passage, le dernier scénario de BCH/PRL a échoué : les deux nœuds BCH ne se sont pas resynchronisés à temps. Windows a mis le PC en veille de 17:49:32 à 18:29:25, et l'échec date de 18:30:27 après 65 s d'essai : la veille est tombée au milieu. Rejoué trois fois, 16/16 à chaque fois. Sortie d'origine : `first-run/pc-asleep/`.

## Limites

- Les deux parties partagent les deux mêmes nœuds de chaque chaîne.
- Congestion simulée avec des blocs limités à 100 ko, pas mesurée sur un réseau public. Non essayée pour PRL.
- Signet et Testnet non essayés : pas de pièces de test.
- Signataire factice : la clé est dans un fichier, pas dans un appareil.
- PRL : Simnet seulement. pearld 1.5.8 et 1.6.3 ne peuvent pas partager une chaîne, chaque version est donc testée avec elle-même.
- zcashd n'est testé qu'avec les règles Zcash antérieures à NU7, avec Zebra 7.1.0.
- Journaux BasicSwap complets non versionnés (ils peuvent contenir des clés de test) : empreintes dans `xmr/full-logs.sha256`.


## Échanges HTLC

Tableaux calculés par `evidence/summarize.py` depuis les fichiers bruts de `htlc/`.

### Nœuds « main »

| Paire | Règlement et remboursement | Coupures brutales | Pannes | Mise à niveau ZEC |
|---|---|---|---|---|
| LTC/BTC | 6/6 | 22/22 | 16/16 | — |
| LTC/DOGE | 6/6 | 22/22 | 16/16 | — |
| LTC/ZEC | 6/6 | 22/22 | 16/16 | 2/2 |
| LTC/BCH | 6/6 | 22/22 | 16/16 | — |
| LTC/PRL | 6/6 | 22/22 | 16/16 | — |
| BTC/DOGE | 6/6 | 22/22 | 16/16 | — |
| BTC/ZEC | 6/6 | 22/22 | 16/16 | 2/2 |
| BTC/BCH | 6/6 | 22/22 | 16/16 | — |
| BTC/PRL | 6/6 | 22/22 | 16/16 | — |
| DOGE/ZEC | 6/6 | 22/22 | 16/16 | 2/2 |
| DOGE/BCH | 6/6 | 22/22 | 16/16 | — |
| DOGE/PRL | 6/6 | 22/22 | 16/16 | — |
| ZEC/BCH | 6/6 | 22/22 | 16/16 | — |
| ZEC/PRL | 6/6 | 22/22 | 16/16 | — |
| BCH/PRL | 6/6 | 22/22 | 16/16 | — |

| Essai | Résultat |
|---|---|
| BCH refund through full blocks | PASS, 1 bloc(s) d'attente |
| BTC refund through full blocks | PASS, 3 bloc(s) d'attente |
| BTC refund evicted then sent again | PASS, 1 bloc(s) d'attente |
| DOGE refund through full blocks | PASS, 3 bloc(s) d'attente |
| LTC refund through full blocks | PASS, 3 bloc(s) d'attente |
| LTC refund evicted then sent again | PASS, 1 bloc(s) d'attente |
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

### Nœuds « pearl158 »

| Paire | Règlement et remboursement | Coupures brutales | Pannes | Mise à niveau ZEC |
|---|---|---|---|---|
| LTC/PRL | 6/6 | — | — | — |

### Nœuds « zcashd-zebra7 »

| Paire | Règlement et remboursement | Coupures brutales | Pannes | Mise à niveau ZEC |
|---|---|---|---|---|
| LTC/ZEC | 6/6 | 22/22 | 16/16 | — |

### Nœuds « zebra7-zebra8 »

| Paire | Règlement et remboursement | Coupures brutales | Pannes | Mise à niveau ZEC |
|---|---|---|---|---|
| LTC/ZEC | 6/6 | 22/22 | 16/16 | — |
| BTC/ZEC | 3/3 | — | — | — |

### Versions

| Jeu | Chaîne | Nœuds |
|---|---|---|
| main | BTC | Bitcoin Core daemon version v31.1.0 bitcoind + Bitcoin Core daemon version v32.1.0 bitcoind |
| main | BCH | Bitcoin Cash Node Daemon version v29.2.0-07576013c + Bitcoin Cash Node Daemon version v29.1.0-b31ed10b4 |
| main | DOGE | Dogecoin Core Daemon version v1.14.9 + Dogecoin Core Daemon version v1.14.8 |
| main | LTC | Litecoin Core version v0.21.5.8 + Litecoin Core version v0.21.4 |
| main | PRL | pearld version 1.6.3+18ef9a0 + pearld version 1.6.3+18ef9a0 |
| main | ZEC | zebrad 8.0.1+git.ffb7970 + zebrad 8.0.1+git.ffb7970 |
| pearl158 | LTC | Litecoin Core version v0.21.5.8 + Litecoin Core version v0.21.4 |
| pearl158 | PRL | pearld version 1.5.8+3db05e0 + pearld version 1.5.8+3db05e0 |
| zcashd-zebra7 | LTC | Litecoin Core version v0.21.5.8 + Litecoin Core version v0.21.4 |
| zcashd-zebra7 | ZEC | Zcash Daemon version v6.20.0 + zebrad 7.1.0+git.534549f |
| zebra7-zebra8 | BTC | Bitcoin Core daemon version v31.1.0 bitcoind + Bitcoin Core daemon version v32.1.0 bitcoind |
| zebra7-zebra8 | LTC | Litecoin Core version v0.21.5.8 + Litecoin Core version v0.21.4 |
| zebra7-zebra8 | ZEC | zebrad 7.1.0+git.534549f + zebrad 8.0.1+git.ffb7970 |

Commit testé : `0a0ab09657c6a0fdf050f90612ef964cfdb53382`, `f75b1e894cbd7c1727fac39521e5851b6418fb27`


Anomalies relevées par le contrôle : aucune.

## Échanges XMR (BasicSwap `ba9db2e55f6a409ef571fa3f7b10481e51039fd7`)

| Groupe | Test | Résultat |
|---|---|---|
| btc-xmr-1 | `test_01_0_lock_bad_prevouts` | réussi |
| btc-xmr-1 | `test_01_a_full_swap` | réussi |
| btc-xmr-1 | `test_01_b_full_swap_reverse` | réussi |
| btc-xmr-1 | `test_02_a_leader_recover_a_lock_tx` | réussi |
| btc-xmr-1 | `test_03_a_follower_recover_a_lock_tx` | réussi |
| btc-xmr-1 | `test_04_a_follower_recover_b_lock_tx` | réussi |
| btc-xmr-1 | `test_11_fee_validation` | réussi |
| btc-xmr-adversarial-1 | `test_017_lock_spend_not_replaceable` | réussi |
| btc-xmr-adversarial-1 | `test_01_e_dropped_lock_spend` | réussi |
| btc-xmr-adversarial-1 | `test_02_e_leader_confirm_refund_before_spend` | réussi |
| btc-xmr-adversarial-1 | `test_03_e_follower_recover_a_lock_tx_mercy_release` | réussi |
| btc-xmr-adversarial-1 | `test_03_g_follower_recover_a_lock_tx_invalid_mercy` | réussi |
| btc-xmr-adversarial-1 | `test_03_h_follower_sweeps_stranded_swipe_payout` | réussi |
| btc-xmr-adversarial-1 | `test_04_b_follower_recover_b_lock_tx_reverse` | réussi |
| btc-xmr-reorg-1 | `test_gpubnb_a_lock_reorged_mid_swap` | réussi |
| btc-xmr-reorg-1 | `test_gpubnb_a_lock_reorged_with_watcher` | réussi |
| btc-xmr-reorg-1 | `test_gpubnb_nodes_killed_mid_swap` | réussi |
| btc-xmr-reorg-1 | `test_gpubnb_xmr_lock_reorged_after_release` | réussi |
| btc-xmr-reorg-1 | `test_gpubnb_xmr_lock_reorged_mid_swap` | réussi |
| doge-xmr-1 | `test_gpubnb_btc_xmr_still_allowed_on_same_harness` | réussi |
| doge-xmr-1 | `test_gpubnb_refuses_doge_xmr_both_directions` | réussi |
| ltc-xmr-1 | `test_01_0_lock_bad_prevouts` | réussi |
| ltc-xmr-1 | `test_01_a_full_swap` | réussi |
| ltc-xmr-1 | `test_01_b_full_swap_reverse` | réussi |
| ltc-xmr-1 | `test_02_a_leader_recover_a_lock_tx` | réussi |
| ltc-xmr-1 | `test_03_a_follower_recover_a_lock_tx` | réussi |
| ltc-xmr-1 | `test_04_a_follower_recover_b_lock_tx` | réussi |
| ltc-xmr-nodekill-1 | `test_gpubnb_nodes_killed_mid_swap` | réussi |
| ltc-xmr-reorg-1 | `test_gpubnb_a_lock_reorged_mid_swap` | réussi |
| ltc-xmr-reorg-1 | `test_gpubnb_a_lock_reorged_with_watcher` | réussi |
| ltc-xmr-reorg-1 | `test_gpubnb_xmr_lock_reorged_after_release` | réussi |
| ltc-xmr-reorg-1 | `test_gpubnb_xmr_lock_reorged_mid_swap` | réussi |
| offline-rerun-1 | `test_bids_offline` | réussi |
| recovery-units-1 | `test_found_while_syncing_returns_tx` | réussi |
| recovery-units-1 | `test_not_found_daemon_syncing_raises` | réussi |
| recovery-units-1 | `test_not_found_synced_returns_none` | réussi |
| recovery-units-1 | `test_not_found_wallet_behind_raises` | réussi |
| recovery-units-2 | `test_evicted_refund_reverts_to_mempool_state` | réussi |
| recovery-units-2 | `test_fresh_confirmation_still_recorded` | réussi |
| recovery-units-2 | `test_query_failure_keeps_confirmed_state` | réussi |
| recovery-units-2 | `test_reorged_refund_reverts_cached_state` | réussi |
| recovery-units-2 | `test_reorged_unconfirmed_refund_takes_the_new_block` | réussi |
| recovery-units-2 | `test_still_confirmed_no_state_change` | réussi |
| recovery-units-2 | `test_unconfirmed_refund_back_in_mempool_clears_block` | réussi |
| recovery-units-3 | `test_replayed_message_does_not_error_bid` | réussi |
| recovery-units-3 | `test_errored_bid_does_not_publish_coin_a` | réussi |
| recovery-units-3 | `test_expected_state_proceeds` | réussi |
| recovery-units-4 | `test_existing_action_not_duplicated` | réussi |
| recovery-units-4 | `test_not_recreated_in_prerefund_state` | réussi |
| recovery-units-4 | `test_purged_action_is_recreated` | réussi |
| recovery-units-5 | `test_accepts_sighash_all` | réussi |
| recovery-units-5 | `test_rejects_empty_sig` | réussi |
| recovery-units-5 | `test_rejects_relabelled_hashtypes` | réussi |
| recovery-units-6 | `test_follower_refund_accepts_recovered_key` | réussi |
| recovery-units-6 | `test_follower_refund_rejects_wrong_key` | réussi |
| recovery-units-6 | `test_redeem_errors_bid_on_wrong_key` | réussi |
| xmr-restart-offline-1 | `test_reload` | réussi |
| xmr-restart-offline-2 | `test_bids_offline` | ÉCHEC |

## Règles des nœuds et secret de taille anormale

| Chaîne ou essai | Cas | Résultat |
|---|---|---|
| Bitcoin Core daemon version v31.1.0 bitcoind | replacement | PASS |
| Bitcoin Core daemon version v32.1.0 bitcoind | replacement | PASS |
| Litecoin Core version v0.21.5.8 | replacement | PASS |
| Litecoin Core version v0.21.4 | replacement | PASS |
| Dogecoin Core Daemon version v1.14.9 | replacement | PASS |
| Dogecoin Core Daemon version v1.14.8 | replacement | PASS |
| zebrad 8.0.1+git.ffb7970 | replacement | PASS |
| zebrad 8.0.1+git.ffb7970 | relative lock | PASS |
| zebrad 8.0.1+git.ffb7970 | replacement | PASS |
| zebrad 8.0.1+git.ffb7970 | relative lock | PASS |
| Bitcoin Cash Node Daemon version v29.2.0-07576013c | replacement | PASS |
| Bitcoin Cash Node Daemon version v29.1.0-b31ed10b4 | replacement | PASS |
| pearld version 1.6.3+18ef9a0 | replacement | PASS |
| pearld version 1.6.3+18ef9a0 | replacement | PASS |
| - | provenance | PASS |
| - | old_template_allows_theft | PASS |
| - | shared_template_stops_it | PASS |
