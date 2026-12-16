# ZEC Sapling et Orchard : étude séparée (2026-12-15)

**Statut : recherche.** Rien dans ce document n'est implémenté ni testé.

Tout ce que l'échange fait aujourd'hui avec ZEC passe par le pool **transparent** (P2SH, V5, ZIP 244, NU7 sur Zebra 7.1.0). Trois échanges ont été testés en laboratoire, chacun 4 sur 4 :
- ZEC/LTC (run 49447188367) ;
- ZEC/BTC (run 49447910374) ;
- ZEC/DOGE (run 49448860668).

Ce document n'est pas un avis juridique.

## 1. Pourquoi le HTLC ne s'applique pas au ZEC blindé

- Les notes Sapling et Orchard n'ont pas de script. Une dépense est autorisée par une signature RedJubjub (Sapling) ou RedPallas (Orchard) et une preuve zk-SNARK. On ne peut y poser ni verrou par hash, ni verrou temporel CLTV.
- Le HTLC publie le même hash SHA-256 sur les deux chaînes. Même avec une jambe ZEC blindée, ce hash relierait les deux jambes et annulerait l'essentiel de la confidentialité.
- La ZIP 300 (échanges atomiques inter-chaînes) est toujours au statut **Proposed** et ne couvre que le transparent. Le démonstrateur zbxcat est expérimental.

## 2. Routes possibles

**S0 : échange transparent, puis blindage par l'utilisateur** (route recommandée).
- Principe : l'échange reste sur notre HTLC transparent déjà testé. L'utilisateur envoie ensuite ses ZEC vers Sapling ou Orchard depuis son propre portefeuille.
- État : fonctionne aujourd'hui. Nos preuves couvrent l'échange. Le blindage est fait par le portefeuille de l'utilisateur, pas par GPUbnb.
- Coût : rien de nouveau à développer. L'interface doit seulement expliquer les étapes.
- Verdict : c'est la seule route qui a des preuves.

**S1 : signatures adaptatrices sur RedPallas.**
- Principe : comme pour Monero, une clé partagée en 2-sur-2, une signature adaptatrice et des remboursements présignés.
- État : propositions communautaires seulement (« Zwap », forum, 2026). Il n'existe ni ZIP ni audit indépendant. Orchard n'a pas de verrou temporel, donc le remboursement repose sur une transaction présignée ou sur le délai de l'autre chaîne.
- Coût : élevé. Il faut de la cryptographie nouvelle, un audit obligatoire et une intégration de librustzcash ou de Zallet.
- Verdict : veille seulement, sans adoption.

**S2 : preuve ZK de connaissance du préimage.**
- Principe : remplacer la révélation du secret par une preuve à divulgation nulle, pour que les deux jambes ne soient plus liées.
- État : simple esquisse. Il faudrait une nouvelle ZIP et un changement de consensus.
- Verdict : cela ne dépend pas de nous.

**S3 : ZSA et actifs NU7 et suivants.**
- Principe : des actifs blindés à l'intérieur de Zcash.
- État : feuille de route NU7 / Ironwood. Ce n'est pas un échange inter-chaînes.
- Verdict : hors périmètre.

## 3. Ce qui bloque techniquement le ZEC blindé en laboratoire

1. Zebra n'a pas de portefeuille. Pour construire une transaction blindée, il faut librustzcash (MIT/Apache-2.0) ou Zallet. Aucun des deux n'est intégré au dépôt.
2. Les preuves diffèrent selon le pool. Orchard (Halo 2) n'a pas de cérémonie de confiance. Sapling utilise des paramètres Groth16 à télécharger, dont il faut vérifier l'empreinte.
3. Le Regtest de Zebra accepte les pools blindés à partir de NU5. Le scénario avec portefeuille blindé reste à écrire, sur le modèle de `pair_htlc.rs` avec un exemple librustzcash.

## 4. Réglementation (déterminante)

- **AMLR art. 79** (applicable vers juillet 2027) : il interdit aux CASP de traiter les crypto-actifs qui anonymisent « systématiquement ou en option ». Sapling et Orchard sont directement visés. ZEC transparent est aussi exposé, parce que le blindage est une option de la monnaie.
- **MiCA** : un service d'intermédiation a besoin d'un agrément CASP de l'AMF, exigé depuis le 1er juillet 2026. Le modèle non custodial (route A de `EXCHANGE_GO_NO_GO.md`) réduit l'exposition sans la supprimer, tant que GPUbnb opère l'appariement et perçoit des frais.
- **TFR (règle de voyage)** : une jambe blindée ne permet pas à un CASP de vérifier les données du donneur d'ordre et du bénéficiaire.

Conséquence : même un échange blindé qui fonctionne techniquement ne serait pas exploitable par un CASP dans l'UE après juillet 2027. La route S0 laisse le blindage à l'utilisateur, dans son propre portefeuille.

## 5. Décision proposée

- Garder ZEC en **transparent uniquement** dans le registre des paires (`pair-protocols.mjs`).
- Produit : proposer S0, c'est-à-dire l'échange transparent puis le blindage par l'utilisateur. Le documenter clairement. GPUbnb ne fait aucun blindage.
- S1 reste en veille. Elle n'entre pas dans le code sans une ZIP ou un audit indépendant.
- Le NO-GO commercial ZEC est maintenu jusqu'à un avis juridique sur l'article 79 de l'AMLR.

## Sources

- [ZIP 300, Cross-chain Atomic Transactions (Proposed)](https://gitea.interbiznw.com/zec/zips/src/branch/main/zip-0300.rst)
- [zbxcat (expérimental)](https://github.com/zcash/zbxcat), [ECC, An Update on Atomic Trades](https://electriccoin.co/blog/atomic-trades)
- [Zwap : Unlinkable Cross-Chain Atomic Swaps (forum)](https://forum.zcashcommunity.com/t/zwap-unlinkable-cross-chain-atomic-swaps/55104), [Zwap early access](https://forum.zcashcommunity.com/t/zwap-trustless-shielded-atomic-swaps-for-zcash-early-access/55874)
- [Esquisse « shielded atomic swap »](https://oxarbitrage.github.io/formal-market-mechanisms/mechanisms/shielded-atomic-swap.html)
- [IACR ePrint 2026/746, Atomic Swaps with Relaxed Assumptions](https://eprint.iacr.org/2026/746)
- AMLR (UE) 2024/1624 art. 79 ; MiCA (UE) 2023/1114 ; TFR (UE) 2023/1113 : voir `docs/compliance/EXCHANGE_GO_NO_GO.md`
