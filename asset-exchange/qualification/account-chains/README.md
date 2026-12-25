# Contrats des échanges ETH et SOL

Aucun de ces contrats n'a été audité dans notre intégration. Laboratoire et réseaux d'essai seulement.

- `ethereum/boltz-core` : `EtherSwap` de Boltz, non modifié (boltz-core v5.0.0, commit
  `7612d67102ad370673c26be000ecc8804a5bec45`, licence MIT). `EtherSwap.json` : solc 0.8.33, optimiseur 10 000 000
  passes, `bytecodeHash: none`.
- `solana` : petit programme écrit ici. Aucun programme publié ne convenait (sans licence, ou délai relatif).

## Recompiler le programme Solana

Outils : platform-tools v1.59. Dans `solana/` :

    cargo build --locked --release --target sbpfv3-solana-solana

Le format v3 est obligatoire : Devnet et Mainnet refusent tout nouveau programme v0, v1 ou v2 (SIMD-0500). Un premier
fichier en v0 fonctionnait dans le laboratoire, qui charge le programme sans le déployer ; il a été remplacé le
25/12/2026 après une répétition du vrai déploiement.
