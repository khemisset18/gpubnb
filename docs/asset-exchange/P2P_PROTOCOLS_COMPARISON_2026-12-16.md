# Protocoles d'échange pair à pair existants : comparaison technique et licences

16 décembre 2026 · complément de `docs/compliance/EXCHANGE_MICA_DECENTRALISATION_DOSSIER.md` (section B).

**Document préparatoire, pas un avis juridique.** Ce document décrit des logiciels tiers pour éclairer un choix d'architecture. Il ne dit pas si leur usage ou leur publication est licite dans un pays donné.

## 0. Méthode et limites

- **Code lu directement** (clone Git superficiel du dépôt public, 16/12/2026) : BasicSwap, Bisq 1, Bisq 2, Haveno, eigenwallet (ex-UnstoppableSwap), COMIT xmr-btc-swap, Farcaster, Serai, Mostro. Les licences, versions et extraits de code cités ici viennent de ces clones. Ces clones ont été faits dans `/tmp/ext`, hors du dépôt GPUbnb, et rien n'a été exécuté.
- **Non accessible** : l'API GitHub (`gh api repos/basicswap/basicswap/releases`) a répondu HTTP 403 (« GitHub access to this repository is not enabled for this session »). Les versions viennent donc des tags Git (`git ls-remote --tags`), pas de la page « Releases ». Les notes de version de BasicSwap ont été lues dans `doc/release-notes.md` du dépôt.
- **Sites web** des projets (bisq.wiki, haveno.exchange, eigenwallet.org, particl.io) : non ouverts. Les points qui en dépendent sont marqués **NON VÉRIFIÉ**.
- Légende des statuts de paire : **OUI** = permis par le code lu ; **NON** = refusé ou absent du code lu ; **?** = non déterminé.
- Les numéros de run CI GPUbnb cités viennent de `docs/asset-exchange/AUDIT_CONSOLIDATION_2026-12-15.md` et `asset-exchange/core/src/pair-protocols.mjs` (branche `origin/claude/project-thread-ufditx`).

## 1. Synthèse

| Projet | Licence (fichier lu) | Dernière version (tag) | Partie centrale ? | Frais protocole | Paires prioritaires couvertes | Réutilisable par GPUbnb |
|---|---|---|---|---|---|---|
| **BasicSwap** | MIT | v0.19.6 (commit `ba9db2e`, 10/12/2026) | Aucune pour l'échange ; réseau de messages SMSG (Particl), relais Nostr et SimpleX choisis par l'utilisateur | Aucun (README : « No trading fees ») | XMR/BTC, XMR/LTC, LTC/BTC ; LTC/DOGE probable. **Pas XMR/DOGE, pas ZEC** | Oui, MIT. Meilleure base |
| **Bisq 1** | AGPL-3.0 | v1.10.13 | Médiateurs, arbitres, DAO BSQ, « burning man » | Oui (frais de maker et de taker en BTC ou BSQ) | Aucune paire prioritaire en atomique (BTC contre fiat ou altcoins, jambe altcoin hors protocole) | Code oui (AGPL) ; modèle non adapté |
| **Bisq 2** | AGPL-3.0 | v2.1.16 | Rôles « bonded » (médiateurs, nœuds seed) ; protocole MuSig en développement | Bisq Easy : NON VÉRIFIÉ ; MuSig : collecte de frais en discussion | Aucune paire prioritaire | Code oui (AGPL) ; modèle non adapté |
| **Haveno** | AGPL-3.0 | v1.14.0 | Arbitre détenteur de la 3e clé d'un 2-sur-3, clés « developer » qui signent le filtre réseau, nœuds seed de l'opérateur | Oui, fixés par l'opérateur du réseau (code : maker 0,15 %, taker 0,5 % en crypto) | XMR contre BTC, LTC (jambe non-XMR envoyée hors protocole) ; pas DOGE, pas ZEC | Code oui (AGPL) ; modèle incompatible avec « aucun admin » |
| **eigenwallet** (ex-UnstoppableSwap) | GPL-3.0 | 5.1.0 (02/12/2026) | Points de rendez-vous libp2p (communautaires, dont un du projet) ; makers « ASB » | Pas de frais protocole ; « developer_tip » optionnel, désactivé par défaut | XMR/BTC seulement | Oui sous GPL-3.0 ; BTC/XMR seulement |
| **COMIT xmr-btc-swap** | GPL-3.0 | dernier commit 22/07/2025 | idem eigenwallet | Aucun | XMR/BTC | Abandonné (README : « THIS REPO IS UNMAINTAINED ») |
| **Farcaster** | MIT | dernier commit 12/08/2024 | Aucune | Aucun | XMR/BTC | Inactif depuis 2024 |
| **Serai** | MIT ou AGPL-3.0 selon la crate | dernier commit 28/04/2026 | Portefeuille multisig à seuil tenu par des validateurs (garde collective) | Modèle de pools (NON VÉRIFIÉ) | BTC, ETH, DAI, XMR prévus | Bibliothèques crypto (DLEq, FROST) réutilisables ; modèle incompatible (garde par validateurs) |
| **Mostro** (Nostr) | GPL-3.0 | v0.20.4 | Un « nœud Mostro » qui tient l'escrow Lightning (factures « hold ») | NON VÉRIFIÉ | Aucune (BTC Lightning contre fiat) | Idée de carnet d'ordres Nostr (NIP-69) ; pas de règlement réutilisable |

**Conclusion courte.** BasicSwap est le seul projet libre, actif, sans frais et sans arbitre qui couvre plusieurs paires prioritaires. Il ne couvre ni ZEC ni XMR/DOGE dans sa dernière version (v0.19.6). Les autres projets dépendent d'un arbitre, d'un opérateur de réseau ou d'une DAO, ou ne font que BTC/XMR.

## 2. BasicSwap

### 2.1 Identité

- Dépôt : https://github.com/basicswap/basicswap (cloné le 16/12/2026).
- Licence : `LICENSE`, « The MIT License (MIT) Copyright (c) 2019-2024 tecnovert ». Pas de redevance, obligation de conserver la notice.
- Version : tag `v0.19.6` pointe sur `ba9db2e55f6a409ef571fa3f7b10481e51039fd7` (10/12/2026, « build: update guix packed version »). `master` et `dev` pointent sur le même commit. C'est aussi le commit que GPUbnb a testé (run 49454189123, voir `pair-protocols.mjs`).
- Builds : le paquet est construit avec Guix (« guix packed version ») et les binaires de nœuds sont vérifiés par signatures (`signers` dans chaque `prepare_module`).

### 2.2 Réseau et carnet d'ordres

- README : « decentralized order book, letting you create or accept swap offers without any fees, counterparties, or the need for accounts » ; « BasicSwap does not process, initiate, or execute swaps; it merely enables peers to communicate with each other ».
- Notes de version 0.19.6 (`doc/release-notes.md`) : messages SMSG 2.3 avec Particl Core 27.2.7 ou plus ; preuve de travail anti-spam calculée par BasicSwap ; copies relayées vers **Nostr** et **SimpleX**.
- Relais Nostr par défaut dans `basicswap/network/nostr/nostr.py` : `wss://relay.primal.net`, `wss://nos.lol`, `wss://relay.damus.io`, `wss://relay.momostr.pink`, `wss://nostr.mom`. Ce sont des relais publics tiers ; l'utilisateur peut les changer (`nostr_relays` dans `ui/page_settings.py`).
- Conséquence : le carnet d'ordres est répliqué chez chaque nœud. Aucun serveur de BasicSwap n'est nécessaire. Le réseau dépend en revanche de Particl (SMSG) et de relais tiers.

### 2.3 Protocoles et paires (code lu)

Extraits de `basicswap/chainparams.py` à v0.19.6 :

```python
coins_without_segwit = (Coins.PIVX, Coins.DASH)
scriptless_coins = (Coins.XMR, Coins.WOW, Coins.PART_ANON, Coins.FIRO, Coins.DOGE)
```

Et de `basicswap/basicswap.py`, `validateSwapType` :

```python
if itx_coin in self.coins_without_segwit + self.scriptless_coins:
    if ptx_coin in self.coins_without_segwit + self.scriptless_coins:
        raise ValueError(f"{coin_from.name} -> {coin_to.name} is not currently supported")
```

Lecture : dans un échange par signatures adaptatrices, une jambe doit être sur une chaîne à script avec SegWit (verrou 2-sur-2 et remboursements présignés non malléables) et l'autre peut être « sans script » (verrou B). **DOGE est classé « sans script »** : il ne peut être que la jambe B. XMR aussi. Un échange XMR/DOGE met donc deux jambes B face à face et est refusé. DOGE est aussi dans `adaptor_swap_only_coins` : pas d'échange HTLC (secret-hash) avec DOGE dans BasicSwap.

Monnaies déclarées (`class Coins`) : PART, BTC, LTC, DCR, NMC, XMR, PART_BLIND, PART_ANON, WOW, PIVX, DASH, FIRO, LTC_MWEB, BCH, DOGE, ETH, STABLE (USDC/USDT), ARC. Interfaces : `basicswap/interface/{arc,bch,btc,dash,dcr,doge,eth,evm,firo,ltc,nmc,part,pivx,stable,wow,xmr}`.

**ZEC** : aucune occurrence de « zcash » ou « zec » dans le code Python, à part deux faux positifs (`--noreleasesizecheck`). Aucune branche distante ne porte ce nom (`git ls-remote --heads`). Une recherche web n'a trouvé qu'une note de juin 2025 (Hush/DragonX) qui décrit un travail en cours, non intégré : https://duke.hush.is/memos/12 (vu seulement dans un résumé de moteur de recherche, page non ouverte).

**DOGE dans BasicSwap** : `basicswap/interface/doge/core.py` télécharge `DOGECOIN_VERSION = "23.2.1"` depuis `https://github.com/tecnovert/dogecoin/releases/...`, signé par la clé `8E517DC12EC1CC37F6423A8A13F13651C9CF0D6B` (tecnovert). Ce n'est **pas** Dogecoin Core 1.14.9 (le client officiel que GPUbnb a qualifié). La nature de ce fork (base Bitcoin Core récente ? compatibilité de consensus ?) n'a pas été vérifiée. **NON VÉRIFIÉ : à auditer avant toute utilisation de BasicSwap pour DOGE.**

| Paire prioritaire | BasicSwap v0.19.6 | Base |
|---|---|---|
| ZEC/LTC | **NON** | aucune interface ZEC |
| ZEC/BTC | **NON** | idem |
| ZEC/DOGE | **NON** | idem |
| LTC/BTC | **OUI** (HTLC ou adaptateur) | deux chaînes SegWit ; non testé par GPUbnb via BasicSwap (GPUbnb a son propre HTLC, run 49444835052) |
| LTC/DOGE | **OUI selon le code** (adaptateur, DOGE en jambe B) | `validateSwapType` l'autorise ; non testé par GPUbnb via BasicSwap. BTC/DOGE l'a été (5/5, run 49444350719) |
| XMR/BTC | **OUI** (adaptateur) | testé par GPUbnb 7/7 (run 49444350719) |
| XMR/LTC | **OUI** (adaptateur) | testé par GPUbnb 6/6 |
| XMR/DOGE | **NON** (« not currently supported ») | deux jambes sans script ; testé par GPUbnb, refus confirmé (run 49454189123) |
| ZEC/XMR | **NON** | aucune interface ZEC |

### 2.4 Frais, garde, arbitrage

- Pas de frais de protocole (README : « No trading fees — Only pay the typical cryptocurrency network fee »). Le code a une page « donation » (`http_server.py`, `page_donation`), sans prélèvement sur les échanges (recherche de `dev_fee`, `developer fee`, `platform fee` : aucun résultat).
- Pas d'arbitre, pas de médiateur : la sécurité repose sur les verrous et les remboursements présignés.
- Chaque utilisateur fait tourner ses nœuds (ou des serveurs Electrum pour certaines chaînes, voir notes 0.19.6) et garde ses clés.

### 2.5 Réutilisation par GPUbnb

- Licence MIT : réutilisation, modification et redistribution libres, notice conservée. Compatible avec toute licence pour le code GPUbnb.
- Deux façons de l'utiliser :
  1. **Contribuer en amont** (interface ZEC transparente, rediffusion du verrou A après réorganisation déjà prototypée dans `gpubnb_lock_watcher.py`) et laisser BasicSwap être le logiciel. GPUbnb n'est alors qu'un contributeur. Option la moins exposée.
  2. **Intégrer** le moteur d'échange adaptatif dans un client GPUbnb. GPUbnb devient éditeur d'un logiciel d'échange complet.
- Ce qui manque pour nos paires : interface ZEC (aucune), conception XMR/DOGE résistante à la malléabilité (DOGE n'a pas SegWit), audit du fork Dogecoin de tecnovert, récupération indépendante (déjà listée dans `AUDIT_CONSOLIDATION_2026-12-15.md`).

## 3. Bisq 1

- Dépôt : https://github.com/bisq-network/bisq. Licence `LICENSE` : GNU AGPL v3. Dernier commit lu : `c277a8a` (11/12/2026), tag le plus haut v1.10.13.
- README : « Bisq uses peer-to-peer networking and multi-signature escrow to facilitate trading without a third party ».
- Frais : `core/src/main/java/bisq/core/provider/fee/FeeService.java` lit `DEFAULT_MAKER_FEE_BTC`, `DEFAULT_TAKER_FEE_BTC`, `DEFAULT_MAKER_FEE_BSQ`, `DEFAULT_TAKER_FEE_BSQ`. Il y a donc des frais de maker et de taker payables en BTC ou en BSQ (jeton de la DAO Bisq). Leur montant est un paramètre de la DAO (NON VÉRIFIÉ dans le code de la DAO).
- Parties centrales : médiateurs et arbitres (rôles à caution), DAO et jeton BSQ, contributeur « burning man » qui reçoit les frais en BTC (selon la discussion Bisq 2 #3345, vue en résumé de recherche seulement : https://github.com/bisq-network/bisq2/discussions/3345).
- Paires : base BTC. Les échanges BTC/altcoin ne sont pas atomiques pour l'altcoin, qui est envoyé hors protocole (NON VÉRIFIÉ pour la version actuelle). Aucune paire prioritaire sans BTC n'est possible.
- Réutilisation GPUbnb : code réutilisable sous AGPL. Le modèle (frais, DAO, arbitrage) contredit les contraintes du propriétaire.

## 4. Bisq 2

- Dépôt : https://github.com/bisq-network/bisq2. Licence AGPL v3. Dernier commit lu : `59a6312` (04/12/2026), tag le plus haut v2.1.16.
- README : Bisq 2 « will support multiple trade protocols » ; version initiale avec « Bisq Easy » seulement (sécurité fondée sur la réputation du vendeur de BTC).
- Le dépôt contient un module `mu-sig` (332 fichiers dont le chemin contient « musig ») : le protocole MuSig, successeur de Bisq 1, est en développement. Sa collecte de frais (canaux de paiement unidirectionnels vers un « burning man ») était encore en discussion (https://github.com/bisq-network/bisq2/discussions/3345 et https://bisq-network.github.io/bisq-musig/concept/tradefees/tradefeepayment.md.html, vus en résumé de recherche seulement).
- Parties centrales : rôles « bonded » (module `bonded-roles`), médiation (`support`), nœuds seed.
- Paires prioritaires : aucune.
- Réutilisation GPUbnb : code AGPL réutilisable ; le réseau P2P (Tor, I2P, identités multiples) peut inspirer la découverte d'offres. Le modèle de frais et de rôles ne convient pas.

## 5. Haveno

- Dépôt : https://github.com/haveno-dex/haveno. Licence AGPL v3. Dernier commit lu : `9fb42ba` (16/12/2026), tag le plus haut v1.14.0.
- README : « The official Haveno repository does not support making real trades directly. To make real trades with Haveno, first find a third party network ». Le projet fournit un logiciel ; des **opérateurs de réseau** tiers le déploient.
- Protocole (`docs/trade_protocol/trade-protocol.md`) : « A 2/3 multisignature wallet is created between the maker, taker and arbitrator. The arbitrator holds the third key ». Les deux parties déposent des XMR en garantie. La jambe non-XMR (fiat ou crypto) est payée hors protocole.
- Pouvoirs d'administration (`docs/create-mainnet.md`) : l'opérateur génère des paires de clés pour l'arbitrage et la « developer private key » qui signe un **objet filtre** réseau (« filter object for offers, onions, currencies, payment methods »). C'est un pouvoir de censure.
- Frais (`HavenoUtils.java`) : `MAKER_FEE_PCT_CRYPTO = 0.0015`, `TAKER_FEE_PCT_CRYPTO = 0.005`, `PENALTY_FEE_PCT = 0.25`, `ARBITRATOR_ASSIGNS_TRADE_FEE_ADDRESS = true`. L'opérateur peut les modifier.
- Cryptos principales (`CurrencyUtil.java`) : BTC, BCH, ETH, LTC, DAI-ERC20, USDT-ERC20, USDT-TRC20, USDC-ERC20. Ni DOGE ni ZEC.
- Réutilisation GPUbnb : code AGPL ; modèle incompatible avec « pas de pouvoir d'admin » et « aucun intermédiaire ».

## 6. eigenwallet (ex-UnstoppableSwap) et COMIT xmr-btc-swap

- eigenwallet : https://github.com/eigenwallet/core. Licence GPL v3. Dernier commit lu `5026c2e` (16/12/2026) ; `CHANGELOG.md` : « [5.1.0] - 2026-12-02 ». `UnstoppableSwap/core` redirige vers le même dépôt (même commit).
- Protocole : BTC/XMR par signatures adaptatrices (papier https://arxiv.org/abs/2101.12332, cité par le README COMIT). Sens unique historique : l'acheteur envoie BTC et reçoit XMR (README COMIT).
- Rôles : « maker » (`asb`, backend de swap automatisé, fixe ses prix) et « taker » (CLI ou GUI). Découverte des makers par **points de rendez-vous libp2p**. Le CHANGELOG cite `discovery.eigenwallet.org` (opéré par le projet, NON VÉRIFIÉ) et des points communautaires (`rendezvous.atomicworld.fun`).
- Frais : pas de frais protocole. Le CHANGELOG décrit un `maker.developer_tip` « disabled by default » : un maker peut choisir de donner une part de chaque swap à l'adresse de dons du projet, via une sortie ajoutée à la transaction de verrou XMR. Le revenu des makers vient de leur écart de prix.
- COMIT xmr-btc-swap : https://github.com/comit-network/xmr-btc-swap, GPL v3, README « THIS REPO IS UNMAINTAINED … PLEASE USE eigenwallet », dernier commit 22/07/2025.
- Paires prioritaires : XMR/BTC seulement.
- Réutilisation GPUbnb : possible sous GPL-3.0 (copyleft : le code GPUbnb lié devient GPL). Le dossier `EXCHANGE_GO_NO_GO.md` le classe déjà « CONDITIONAL, non intégré ».

## 7. Farcaster

- https://github.com/farcaster-project/farcaster-node. Licence MIT. Dernier commit `48dad68` (12/08/2024). README : « This work is still evolving, use it on mainnet at your own risk! » ; microservices `farcasterd`, `swapd`, `walletd`, `peerd`, `syncerd`.
- Paires : BTC/XMR.
- Réutilisation : possible (MIT), mais projet inactif depuis plus de deux ans. Intérêt : les RFC du protocole (https://github.com/farcaster-project/RFCs, non ouvertes).

## 8. Serai

- https://github.com/serai-dex/serai. Licence : « either MIT or AGPL-3.0, depending on the crate ». Dernier commit `4b89cf0` (28/04/2026).
- README : DEX à pools de liquidité ; « Funds are stored in an economically secured threshold-multisig wallet ». La garde est donc collective, tenue par des validateurs. Ce n'est pas un échange direct entre deux utilisateurs.
- Utile pour GPUbnb : bibliothèques sous MIT, par exemple la preuve DLEq « as needed for Bitcoin-Monero atomic swaps » (dossier `crypto`). Statut de lancement sur Mainnet : NON VÉRIFIÉ.

## 9. Carnets d'ordres sur Nostr

- **Mostro** : https://github.com/MostroP2P/mostro, licence GPL v3 (fichier lu), tag v0.20.4. D'après les résumés de recherche (pages non ouvertes : https://opensats.org/projects/mostro, https://docs.rs/crate/mostro/0.16.1/source/README.md), Mostro publie des ordres comme événements Nostr et tient un escrow par factures Lightning « hold ». Un nœud Mostro est un coordinateur. Pas de paire prioritaire.
- **NIP-69** (événements d'ordres P2P) : standard d'ordres utilisé par plusieurs agrégateurs, selon https://github.com/bilthon/p2psats (résumé de recherche seulement). Texte de la NIP non lu.
- **BasicSwap** relaie déjà ses messages vers Nostr (section 2.2). C'est la voie la plus directe pour un carnet d'ordres GPUbnb sur Nostr sans serveur opéré par GPUbnb.

## 10. Couverture des paires prioritaires par l'existant

| Paire | Meilleure option libre existante | Prouvé chez GPUbnb (Regtest) | Ce qui manque pour un échange sans opérateur |
|---|---|---|---|
| ZEC/LTC | aucune | HTLC GPUbnb, 4/4 (run 49447188367) | Moteur P2P (négociation, carnet d'ordres) autour du HTLC GPUbnb, ou interface ZEC dans BasicSwap ; audit |
| ZEC/BTC | aucune | HTLC GPUbnb, 4/4 (run 49447910374) | idem |
| ZEC/DOGE | aucune | HTLC GPUbnb, 4/4 (run 49448860668) | idem ; claim DOGE suivi par outpoint (txid malléable) |
| LTC/BTC | BasicSwap (MIT) | HTLC GPUbnb, 6/6 (run 49444835052) | Choisir BasicSwap ou le HTLC GPUbnb ; LTC Core 0.21 refuse les remplacements RBF (CPFP testé) |
| LTC/DOGE | BasicSwap selon le code (adaptateur, fork Dogecoin de tecnovert) | HTLC GPUbnb, 6/6 (run 49448860668) | Essai BasicSwap LTC/DOGE ; audit du fork Dogecoin |
| XMR/BTC | BasicSwap (MIT), eigenwallet (GPL) | via BasicSwap, 7/7 + réorganisations | Outil de récupération indépendant ; le veilleur GPUbnb doit tourner chez l'utilisateur |
| XMR/LTC | BasicSwap (MIT) | via BasicSwap, 6/6 | idem ; validation des frais propre à LTC |
| XMR/DOGE | **aucune** | refus BasicSwap confirmé | Nouvelle conception résistante à la malléabilité (DOGE sans SegWit), puis audit. Pas de solution existante |
| ZEC/XMR | **aucune** | recherche | Interface ZEC transparente (sighash ZIP 244) pour le protocole adaptatif ; portefeuille ZEC (Zebra n'en a pas) ; audit |

## 11. Sources (consultées le 16/12/2026)

Lues directement (clone Git) :
- https://github.com/basicswap/basicswap (LICENSE, README.md, doc/release-notes.md, basicswap/chainparams.py, basicswap/basicswap.py, basicswap/interface/doge/core.py, basicswap/network/nostr/nostr.py)
- https://github.com/bisq-network/bisq (LICENSE, README.md, core/.../FeeService.java)
- https://github.com/bisq-network/bisq2 (LICENSE, README.md, arborescence)
- https://github.com/haveno-dex/haveno (LICENSE, README.md, docs/create-mainnet.md, docs/trade_protocol/trade-protocol.md, HavenoUtils.java, CurrencyUtil.java)
- https://github.com/eigenwallet/core (LICENSE, README.md, CHANGELOG.md)
- https://github.com/comit-network/xmr-btc-swap (LICENSE, README.md)
- https://github.com/farcaster-project/farcaster-node (LICENSE, README.md)
- https://github.com/serai-dex/serai (LICENSE, README.md)
- https://github.com/MostroP2P/mostro (LICENSE)

Vues seulement dans des résumés de moteur de recherche (pages non ouvertes) :
- https://github.com/bisq-network/bisq2/discussions/3345
- https://bisq-network.github.io/bisq-musig/concept/tradefees/tradefeepayment.md.html
- https://duke.hush.is/memos/12
- https://opensats.org/projects/mostro
- https://github.com/bilthon/p2psats

Non accessibles depuis l'environnement : API GitHub pour basicswap/basicswap (HTTP 403).
