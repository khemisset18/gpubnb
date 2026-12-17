# Dépendances à des services externes

Les conditions d'utilisation des services n'ont pas été lues : leurs sites ne sont pas accessibles depuis le réseau de qualification. Chaque service figure donc au registre avec des droits UNKNOWN.

| Service | Usage dans le dépôt | Risque Zero Royalty | Alternative auto-hébergeable |
|---|---|---|---|
| Supabase (auth) | `apps/web/auth.html` charge `@supabase/supabase-js@2` depuis cdn.jsdelivr.net, **sans version figée ni attribut `integrity`** | Téléchargement dynamique non qualifié (`UNQUALIFIED_DOWNLOAD`) ; contrat SaaS | Livrer supabase-js (MIT) depuis le paquet npm verrouillé, ou une auth propre dans l'API (PostgreSQL) |
| Netlify | hébergement de gpubnb.netlify.app | Contrat d'hébergement | Serveur statique propre (`@fastify/static` déjà présent dans l'API) |
| Solana RPC | `api.devnet.solana.com` | Fournisseur RPC (quotas, contrat en mainnet) | Nœud RPC Agave auto-hébergé |
| GitHub (code, Actions, GHCR) | CI, images ghcr.io | Contrat de service ; 22 actions de CI référencées par tag mobile | Forgejo/Gitea ; registre OCI auto-hébergé (distribution/distribution, Apache-2.0) ; épingler les actions par commit |
| quay.io | images Jupyter tirées par les fournisseurs | Registre tiers | Miroir dans un registre GPUbnb |
| Docker Hub | images de base | Limites de tirage, conditions | Miroir, ou reconstruction depuis les sources Debian |
| Redis | `docker-compose.yml` : `redis:7-alpine` (tag mobile) | Redis 8 passe à RSALv2/SSPLv1/AGPLv3 (`8681e4962ed3`) : un tag mobile peut changer de licence | **Valkey** (BSD-3-Clause, `9a67d40ae907`), déjà utilisé par `infra/docker-compose.yml` en 8.1.12 |
| PostgreSQL | `postgres:16-alpine` | Licence PostgreSQL permissive, mais image non épinglée | Épingler par empreinte |
| Prometheus, stockage S3 | (S3 via `@aws-sdk/client-s3`) | Le SDK est qualifié (npm) ; le service S3 est un contrat | Stockage compatible S3 auto-hébergé (ex. Garage, AGPL : vérifier l'offre de source réseau) |

## Recommandations prioritaires

1. Remplacer le chargement CDN de supabase-js par une version figée servie localement avec `integrity`.
2. Passer `docker-compose.yml` de `redis:7-alpine` à Valkey épinglé par empreinte.
3. Épingler les images de base et les actions de CI par empreinte ou par commit.
