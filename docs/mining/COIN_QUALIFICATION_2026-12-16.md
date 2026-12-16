# Qualification des cryptomonnaies du module de minage – 2026-12-16

Registre machine : `compliance/mining/coin-registry.json` (schéma 1). Ce document en est le résumé lisible.

## Méthode et limites

- Vérification du 2026-12-16. Sources primaires lues sur `raw.githubusercontent.com` : code des nœuds (`chainparams`, préfixes d'adresse), fichiers `LICENSE`, README des mineurs, `src/donate.h` de XMRig.
- `api.github.com` (et donc `gh api`) a été refusé dans cette session. La plupart des sites officiels (firo.org, getmonero.org, tari.com, docs.alephium.org, kas.fyi, whattomine, miningpoolstats…) sont bloqués par le proxy. Les faits qui ne viennent que d'une recherche web sont marqués **source secondaire** dans le JSON. Les faits sans aucune source récupérée sont marqués **non vérifié**.
- La domination des ASIC sur BTC, BCH, LTC, DOGE et ZEC est un fait notoire. Aucune statistique de hashrate n'a pu être ouverte aujourd'hui pour la confirmer.
- La rentabilité n'a été vérifiée pour aucune cryptomonnaie. « Non rentable » signifie : matériel dédié (ASIC) dominant d'après les sources citées.

## Tableau de synthèse

| Symbole | Consensus / algorithme | CPU | GPU | ASIC | Minage fusionné | Mineur open source sans frais (licence) | Mineurs à frais | Statut |
|---|---|---|---|---|---|---|---|---|
| BTC | PoW SHA-256d | non rentable | non rentable | oui | parent AuxPoW possible | – | – | ASIC_ONLY |
| BCH | PoW SHA-256d | non rentable | non rentable | oui | – | – | – | ASIC_ONLY |
| LTC | PoW Scrypt | non rentable | non rentable | oui | parent de DOGE (AuxPoW) | – | – | ASIC_ONLY |
| DOGE | PoW Scrypt + AuxPoW (depuis le bloc 371 337) | non rentable | non rentable | oui | fusionné avec LTC | – | – | ASIC_ONLY |
| ZEC | PoW Equihash 200,9 (Crosslink non actif) | non rentable | non rentable | oui | – | – | – | ASIC_ONLY |
| XMR | PoW RandomX | **oui** | non rentable | non | parent de Tari | XMRig (GPL-3.0-or-later), 0 % **seulement après recompilation** | XMRig officiel : 1 % minimum | MINEABLE_OPEN |
| TARI | PoW multi-algo : RandomX-M (fusionné XMR), RandomX-T, SHA3x, C29 | **oui** (RandomX) | oui (C29 ; SHA3x probablement ASIC) | oui (SHA3x) | fusionné avec XMR | XMRig recompilé ; minotari_miner (BSD-3-Clause) ; glytex (GPL-3.0, SHA3x) | lolMiner SHA3x 1 % | MINEABLE_OPEN |
| ETC | PoW Etchash | non | non rentable | oui | – | aucun vérifié (ethminer : support Etchash non vérifié) | lolMiner 0,7 %, T-Rex 1 % | MINEABLE_FEE_ONLY |
| KAS | PoW kHeavyHash | non | non rentable | oui | – | kaspa-miner (MIT OR Apache-2.0, devfund désactivé par défaut) | lolMiner 0,75 % | ASIC_ONLY |
| QUBIC | uPoW (entraînement IA), pas de PoW classique | oui | oui | non | « outsourced computing » (XMR, puis DOGE sur ASIC) | aucun : trainer binaire téléchargé automatiquement | frais de pool non vérifiés | UNVERIFIED |
| ALEO | PoS (validateurs) + puzzle PoSW pour les provers | non rentable | non rentable | oui | – | snarkOS prover (Apache-2.0), non compétitif | – | ASIC_ONLY |
| PRL (Pearl) | PoUW (multiplication matricielle) | non | oui (NVIDIA) | non | – | vllm-miner officiel (ISC), solo + nœud ; les tests annoncent sm90 (H100/H200) seulement | SRBMiner/BzMiner (fermés, non vérifiés) | UNVERIFIED |
| FIRO | PoW FiroPoW (ProgPoW) + masternodes | non | **oui** | non | – | firominer (GPL-3.0) | T-Rex 1 % | MINEABLE_OPEN |
| ALPH | PoW Blake3 | non | non rentable | oui | – | alephium/gpu-miner (LGPL-3.0, CUDA, solo via nœud) | lolMiner 0,75 %, T-Rex 1 % | ASIC_ONLY |
| CFX | PoW Octopus + finalité PoS | non | oui | non | – | aucun vérifié | lolMiner 2 %, T-Rex 2 % | MINEABLE_FEE_ONLY |
| RVN | PoW KawPoW | non | **oui** | non | – | kawpowminer (GPL-3.0) | T-Rex 1 %, TeamRedMiner 2 % | MINEABLE_OPEN |
| ERG | PoW Autolykos v2 | non | **oui** | non | – | Autolykos2_NV/AMD_Miner (MIT) + proxy Stratum à qualifier | lolMiner 1,5 %, T-Rex 2 % | MINEABLE_OPEN |
| FLUX | PoUW v2 / Proof of Nodes depuis le bloc 2 020 000 | non | **non** | non | – | – | – | NOT_MINEABLE |
| BEAM | PoW BeamHash III | non | oui | non | – | aucun maintenu (beam-cuda-miner « NOT TESTED YET ») | lolMiner 1 % | MINEABLE_FEE_ONLY |
| CTXC | PoW Cuckoo Cycle, Cuckaroo 30 | non | oui | non | – | aucun vérifié | lolMiner 2,5 % | MINEABLE_FEE_ONLY |
| NEOX | PoW KawPoW + Smartnodes (45 % aux mineurs) | non | oui | non | – | compatibilité de kawpowminer non vérifiée | – | UNVERIFIED |

Quand le CPU ou le GPU est marqué « non rentable » et l'ASIC « oui », lire : **ASIC dominant, minage GPU/CPU non rentable ou impossible**.

## Frais des mineurs et possibilité de les supprimer

- **XMRig** (GPL-3.0-or-later). `src/donate.h` contient `kDefaultDonateLevel = 1` et `kMinimumDonateLevel = 1`. Le binaire officiel donne donc toujours au moins 1 % du temps de hachage. La GPL autorise à recompiler avec `kMinimumDonateLevel = 0` et à lancer avec `--donate-level=0`. Si GPUbnb distribue ce binaire modifié, il doit fournir le source correspondant et les notices GPL. Le README d'XMRig précise que le don peut être « disabled in source code ».
- **lolMiner, T-Rex, TeamRedMiner** : sources fermées. Leurs frais ne peuvent pas être supprimés légalement.
- **kawpowminer, firominer, glytex, minotari_miner, mineurs Ergo MIT, alephium/gpu-miner, vllm-miner Pearl** : aucun frais de développeur trouvé dans le README ou le code consulté.
- **kaspa-miner** : le devfund est désactivé par défaut (« [default: Off] »). S'il est activé, il prélève 1 % par défaut.

## Formats d'adresse à valider

| Symbole | Format |
|---|---|
| BTC | base58 « 1… » (0x00) / « 3… » (0x05) ; bech32/bech32m HRP `bc` |
| BCH | cashaddr `bitcoincash:` ; base58 hérité 1/3 |
| LTC | base58 « L… » (48), « M… » (50), « 3… » (5) ; bech32 `ltc1` ; MWEB `ltcmweb1` |
| DOGE | base58 « D… » (30), P2SH (22) |
| ZEC | t-addr transparente `t1…` / `t3…` ; Sapling `zs` ; TEX `tex` ; Unified `u1` (non vérifié) |
| XMR | base58 Monero 95 caractères, préfixe 18 (« 4… ») ; sous-adresse 42 (« 8… ») ; adresse intégrée 19 (106 caractères) |
| TARI | adresse Tari base58 / emoji ID (non vérifié) |
| ETC, CTXC | hexadécimal `0x` + 40 caractères (CTXC non vérifié) |
| KAS | `kaspa:` + bech32 |
| QUBIC | ID de 60 lettres majuscules (non vérifié) |
| ALEO | `aleo1…` bech32m (non vérifié) |
| PRL | Taproot bech32m HRP `prl` (`prl1p…`) |
| FIRO | base58 « a… » (82), P2SH (7), EXX ; Spark (non vérifié) |
| ALPH | base58 Alephium (non vérifié) |
| CFX | CIP-37 `cfx:` (non vérifié) |
| RVN | base58 « R… » (60), « r… » (122) |
| ERG | base58 « 9… » (non vérifié) |
| NEOX | base58 « G… » (38), P2SH (122) |
| BEAM | non vérifié |

## Constats sur le code

| Gravité | Fichier | Constat |
|---|---|---|
| Haute | `apps/web/mining.js` | La liste GPU ne contient que des profils **désactivés** côté serveur (T-Rex, TeamRedMiner, `lolminer_etc_etchash`, ERG, FLUX). Les trois profils activés (`lolminer_blake3`, `lolminer_etchash`, `lolminer_octopus`) en sont absents. Tout enregistrement GPU actif est donc rejeté par l'API. |
| Haute | `apps/web/mining.js` | L'interface propose « Flux (FLUX) · ZelHash », alors que Flux n'est plus minable depuis PoUW v2 (bloc 2 020 000, octobre 2025). |
| Haute | `apps/web/mining.js` | « Mon pool personnel — commission 0 % » est trompeur. XMRig officiel prélève au moins 1 %. lolMiner prélève 0,75 % (ALPH), 0,7 % (ETC) et 2 % (CFX). En mode géré, ces frais s'ajoutent au 1 % de GPUbnb. |
| Haute | `apps/api/src/mining-profile-catalog.ts` | Les profils activés reposent sur lolMiner. Ce binaire est classé `DENIED` dans `compliance/license-registry.json` (propriétaire, redevance). XMRig 6.26.0 y est aussi `DENIED` (notice et source manquantes, redevance). Le catalogue contredit le registre de conformité. |
| Moyenne | `apps/host-desktop/src-tauri/src/miner_process.rs` | XMRig est lancé sans `--donate-level`, donc à 1 %. Avec le binaire officiel, il est impossible de descendre sous 1 %. |
| Moyenne | `mining-profile-catalog.ts` / `mining_catalog.rs` | ALPH et ETC sont activés sur GPU alors que ces réseaux sont dominés par des ASIC. Aucun avertissement n'est affiché. |
| Moyenne | `mining-profile-catalog.ts` / `mining_catalog.rs` | `lolminer_ctxc_cuckatoo32` porte un mauvais algorithme : Cortex utilise **Cuckaroo 30**, alors que Cuckatoo 32 est l'algorithme de Grin. |
| Moyenne | `mining-profile-catalog.ts` / `mining_catalog.rs` | Le profil FLUX est encore présent. Les profils RVN utilisent des mineurs fermés et payants, alors que kawpowminer (GPL-3.0, sans frais) existe. |
| Moyenne | `mining_configuration.rs` | `approved_profile()` accepte KAS/`lolminer_kaspa`, RVN/`trex_kawpow` et ERG/`lolminer_autolykos`. Ces identifiants n'existent dans aucun catalogue et n'ont pas de manifeste. KAS est en pratique réservé aux ASIC, et sert pourtant d'exemple dans les tests et fixtures. |
| Moyenne | `mining_configuration.rs`, `mining-config-policy.ts` | La validation du portefeuille se limite à la longueur et aux caractères. Aucun contrôle du format par cryptomonnaie n'est fait, ce qui expose à la perte des récompenses. |
| Faible | `mining-profile-catalog.ts` | Doublon ETC : `lolminer_etchash` et `lolminer_etc_etchash`. |
| Faible | `docs/PERSONAL_MINING_HARDWARE_VALIDATION.md` | La validation ALPH sur GTX 1650 (70–339 MH/s) prouve l'intégration. Elle ne prouve pas l'intérêt économique face aux ASIC Blake3 (centaines de GH/s). Il faut le préciser. |

## Liste recommandée pour l'outil gratuit (sans frais obligatoires)

### CPU

1. **XMR (Monero)** – RandomX, avec XMRig **recompilé à partir du source GPL** (`kMinimumDonateLevel = 0`) et lancé avec `--donate-level=0`. Il faut publier le source correspondant et les notices. Tant que le binaire officiel est utilisé, afficher « frais du mineur : 1 % ».
2. **TARI** – RandomX, en minage fusionné avec XMR (merge-mining proxy Tari) ou en RandomX-T, avec le même XMRig recompilé. À activer après une intégration de test.

### GPU (NVIDIA et AMD)

1. **RVN (Ravencoin)** – KawPoW avec **kawpowminer** (GPL-3.0, sans frais, CUDA + OpenCL). Sa maintenance et sa compatibilité avec les pilotes récents restent à vérifier.
2. **FIRO** – FiroPoW avec **firominer** (GPL-3.0, sans frais, CUDA + OpenCL, Stratum).
3. **ERG (Ergo)** – Autolykos v2 avec les mineurs **MIT** NVIDIA et AMD. Le proxy Stratum `ErgoStratumProxy` doit d'abord être qualifié (source et licence).

### À surveiller, pas encore à proposer

- **PRL (Pearl)** : mineur officiel ISC sans frais, NVIDIA uniquement. Les tests annoncent seulement le support sm90 (H100/H200), et le mineur fonctionne en solo avec un nœud complet. Le support des RTX grand public n'est pas prouvé.
- **TARI C29** sur GPU : aucun mineur open source vérifié.

### À ne pas proposer comme minable sur CPU ou GPU

- **ASIC dominant** : BTC, BCH, LTC, DOGE, ZEC, KAS, ALEO, ALPH, ETC.
- **Non minable** : FLUX.
- **Frais obligatoires uniquement** (lolMiner / T-Rex, sans alternative open source vérifiée) : CFX, BEAM, CTXC.
- **Non qualifiable** : QUBIC (binaire mis à jour automatiquement, aucun source) et NEOX (mineur compatible non vérifié).
