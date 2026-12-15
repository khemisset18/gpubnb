# Droits d'hébergement commercial et responsabilités

## Les douze droits du profil

`compliance/open-policy.json` les définit : usage commercial, hébergement pour des tiers, location, exécution des charges des locataires, distribution binaire, distribution OCI/ISO, modification, redistribution modifiée, accès distant ou virtualisé, absence de redevance, absence de contrat additionnel, absence d'autorisation préalable.

Valeurs possibles : ALLOWED, DENIED, CONDITIONAL, UNKNOWN, NOT_APPLICABLE. Une valeur UNKNOWN refuse le composant. NOT_APPLICABLE exige une justification écrite.

## Composants dont l'hébergement ou la location est refusé par leur licence

| Composant | Clause | Preuve |
|---|---|---|
| Pilote NVIDIA (toutes gammes) | 2.7 : pas de vente, de location ni de « commercial hosting services » | `d088d505751b` |
| Pilote NVIDIA GeForce/Titan | 2.8 : pas de déploiement en datacenter | `d088d505751b` |
| Firmware NVIDIA (GSP, signé) | « No Rental » ; usage limité à l'entreprise du client | `bc5225a57f49` |
| CUDA | « you may not … rent … » | `ad6f5853fba0` |
| Docker Desktop (fournisseurs Windows/macOS) | abonnement payant au-delà de 250 salariés ou 10 M$ de CA | `44c39c5e346d` |
| SDK Android de Google (image Mobile) | redistribution interdite (3.4), usage limité au développement Android (3.1) | `3013df6b7133` |
| lolMiner | binaire fermé avec frais de développeur de 1 à 2 % | `b505355c4ec2` |
| XMRig (binaire officiel) | donation minimale de 1 % du temps de calcul (`kMinimumDonateLevel = 1`) | `43db798a411d` |

## Séparation des responsabilités

| Acteur | Ce qu'il exploite | Ce qu'il doit établir |
|---|---|---|
| **Opérateur (GPUbnb)** | API, passerelle de contrôle, site web, registre d'admission, ISO GPUbnb OS, Host Desktop, agent, images Workspace publiées | Les droits de tout ce qu'il distribue (installateurs, ISO, images) et de tout ce qu'il opère (services) ; les notices et le code source ; le refus des combinaisons non qualifiées (admission serveur, déclencheurs PostgreSQL) |
| **Fournisseur** | Sa machine, son matériel, son système (Windows/macOS hors offre), ses pilotes s'il les installe lui-même | Les licences de ce qu'il installe hors GPUbnb : un pilote NVIDIA installé par le fournisseur reste soumis à la clause 2.7 et ne rend pas la location admissible, car l'admission exige la combinaison complète |
| **Locataire** | Ses données, son code, ses modèles, les logiciels qu'il installe dans sa session | Les licences de ce qu'il apporte ; l'offre Zero Royalty ne garantit que ce qui est fourni par GPUbnb dans la combinaison admise |

## Territoire

- Les textes sont lus en version originale, soumise au droit qu'ils désignent : Californie pour NVIDIA.
- La qualification vise d'abord la France et l'UE. Le droit d'auteur, les brevets, les marques et les contrats y sont distincts : un brevet logiciel ou de codec peut s'appliquer même si la licence de droit d'auteur est libre (voir CODEC_PATENT_RISK.md).
- Les États-Unis sont concernés par les clauses de contrôle des exportations (EAR) des licences AMD et NVIDIA.
- Le Maroc n'a pas été analysé faute de source accessible.
- Le RGPD, le DSA, la fiscalité et la régulation financière (paiements, escrow Solana) sortent du périmètre des licences. Ils ne sont pas traités ici, et aucun contrôle réglementaire ou de paiement n'a été retiré.
