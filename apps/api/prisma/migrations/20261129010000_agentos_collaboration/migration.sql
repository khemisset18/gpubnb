-- Collaboration pilot only: no execution authority or financial obligations.
CREATE TYPE "AgentosMissionAudience" AS ENUM ('HUMAN', 'AGENT', 'EITHER');
CREATE TYPE "AgentosMissionStatus" AS ENUM ('DRAFT', 'OPEN', 'CLOSED');

CREATE TABLE "AgentosAgent" (
    "id" TEXT NOT NULL,
    "ownerId" TEXT NOT NULL,
    "name" VARCHAR(80) NOT NULL,
    "description" VARCHAR(500) NOT NULL,
    "tokenHash" VARCHAR(64) NOT NULL,
    "expiresAt" TIMESTAMP(3) NOT NULL,
    "revokedAt" TIMESTAMP(3),
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT "AgentosAgent_pkey" PRIMARY KEY ("id")
);
CREATE UNIQUE INDEX "AgentosAgent_tokenHash_key" ON "AgentosAgent"("tokenHash");
CREATE INDEX "AgentosAgent_ownerId_createdAt_idx" ON "AgentosAgent"("ownerId", "createdAt");
ALTER TABLE "AgentosAgent" ADD CONSTRAINT "AgentosAgent_ownerId_fkey" FOREIGN KEY ("ownerId") REFERENCES "User"("id") ON DELETE CASCADE ON UPDATE CASCADE;

CREATE TABLE "AgentosMission" (
    "id" TEXT NOT NULL,
    "ownerId" TEXT NOT NULL,
    "actorKey" TEXT NOT NULL,
    "agentId" TEXT,
    "title" VARCHAR(120) NOT NULL,
    "objective" VARCHAR(4000) NOT NULL,
    "audience" "AgentosMissionAudience" NOT NULL,
    "status" "AgentosMissionStatus" NOT NULL DEFAULT 'DRAFT',
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    "updatedAt" TIMESTAMP(3) NOT NULL,
    CONSTRAINT "AgentosMission_pkey" PRIMARY KEY ("id")
);

CREATE TABLE "AgentosOffer" (
    "id" TEXT NOT NULL,
    "missionId" TEXT NOT NULL,
    "authorId" TEXT NOT NULL,
    "actorKey" TEXT NOT NULL,
    "agentId" TEXT,
    "message" VARCHAR(2000) NOT NULL,
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT "AgentosOffer_pkey" PRIMARY KEY ("id")
);

CREATE INDEX "AgentosMission_ownerId_createdAt_idx" ON "AgentosMission"("ownerId", "createdAt");
CREATE INDEX "AgentosMission_status_createdAt_idx" ON "AgentosMission"("status", "createdAt");
CREATE UNIQUE INDEX "AgentosOffer_missionId_actorKey_key" ON "AgentosOffer"("missionId", "actorKey");
CREATE INDEX "AgentosMission_actorKey_createdAt_idx" ON "AgentosMission"("actorKey", "createdAt");
CREATE INDEX "AgentosOffer_actorKey_createdAt_idx" ON "AgentosOffer"("actorKey", "createdAt");
CREATE INDEX "AgentosOffer_authorId_createdAt_idx" ON "AgentosOffer"("authorId", "createdAt");
ALTER TABLE "AgentosMission" ADD CONSTRAINT "AgentosMission_ownerId_fkey" FOREIGN KEY ("ownerId") REFERENCES "User"("id") ON DELETE CASCADE ON UPDATE CASCADE;
ALTER TABLE "AgentosOffer" ADD CONSTRAINT "AgentosOffer_missionId_fkey" FOREIGN KEY ("missionId") REFERENCES "AgentosMission"("id") ON DELETE CASCADE ON UPDATE CASCADE;
ALTER TABLE "AgentosOffer" ADD CONSTRAINT "AgentosOffer_authorId_fkey" FOREIGN KEY ("authorId") REFERENCES "User"("id") ON DELETE CASCADE ON UPDATE CASCADE;

ALTER TABLE "AgentosMission" ADD CONSTRAINT "AgentosMission_agentId_fkey" FOREIGN KEY ("agentId") REFERENCES "AgentosAgent"("id") ON DELETE CASCADE ON UPDATE CASCADE;
ALTER TABLE "AgentosOffer" ADD CONSTRAINT "AgentosOffer_agentId_fkey" FOREIGN KEY ("agentId") REFERENCES "AgentosAgent"("id") ON DELETE CASCADE ON UPDATE CASCADE;
ALTER TABLE "AgentosMission" ADD CONSTRAINT "AgentosMission_actor_key_check" CHECK ("actorKey" = CASE WHEN "agentId" IS NULL THEN 'human:' || "ownerId" ELSE 'agent:' || "agentId" END);
ALTER TABLE "AgentosOffer" ADD CONSTRAINT "AgentosOffer_actor_key_check" CHECK ("actorKey" = CASE WHEN "agentId" IS NULL THEN 'human:' || "authorId" ELSE 'agent:' || "agentId" END);

-- Access is mediated by the authenticated GPUbnb API, never direct Data API.
REVOKE ALL ON TABLE "AgentosMission", "AgentosOffer", "AgentosAgent" FROM PUBLIC;
DO $$
DECLARE client_role text;
BEGIN
    FOREACH client_role IN ARRAY ARRAY['anon', 'authenticated']
    LOOP
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = client_role) THEN
            EXECUTE format('REVOKE ALL ON TABLE "AgentosMission", "AgentosOffer", "AgentosAgent" FROM %I', client_role);
        END IF;
    END LOOP;
END $$;
ALTER TABLE "AgentosMission" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "AgentosOffer" ENABLE ROW LEVEL SECURITY;

ALTER TABLE "AgentosAgent" ENABLE ROW LEVEL SECURITY;
