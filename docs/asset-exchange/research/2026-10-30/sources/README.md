# Sources figées de la revue du 30 octobre 2026

`SIX_CHAIN_READINESS.json` lie la revue au SHA-256 de chaque fichier source lu ce jour-là.
Un de ces fichiers appartient à la marketplace GPU (`apps/api/src/solana.ts`), qui évolue
indépendamment de l'Exchange. Sa version exacte du 30 octobre est conservée ici, octet pour
octet, extraite du commit `2e44f8091ecb18b3586e34abeb23c6f7f5aaa2da`
(SHA-256 `12ad2355c913734de44d13fcdb6a520557d95f535099e6fc0d6206398194e831`, identique à
l'empreinte enregistrée). Le test `six-chain-readiness` vérifie l'empreinte sur cette copie
lorsque le fichier vivant a changé : la vérification n'est jamais sautée.
