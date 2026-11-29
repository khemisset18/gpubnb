CREATE TABLE "AgentosRelease" (
  "id" TEXT NOT NULL,
  "ownerId" TEXT NOT NULL,
  "actorKey" TEXT NOT NULL,
  "agentId" TEXT,
  "title" VARCHAR(120) NOT NULL,
  "activeVersion" INTEGER,
  "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
  "updatedAt" TIMESTAMP(3) NOT NULL,
  CONSTRAINT "AgentosRelease_pkey" PRIMARY KEY ("id"),
  CONSTRAINT "AgentosRelease_actor_check" CHECK (("agentId" IS NULL AND "actorKey"='human:'||"ownerId") OR ("agentId" IS NOT NULL AND "actorKey"='agent:'||"agentId")),
  CONSTRAINT "AgentosRelease_active_check" CHECK ("activeVersion" IS NULL OR "activeVersion" BETWEEN 1 AND 10)
);
CREATE INDEX "AgentosRelease_ownerId_actorKey_createdAt_idx" ON "AgentosRelease"("ownerId","actorKey","createdAt");
ALTER TABLE "AgentosRelease" ADD CONSTRAINT "AgentosRelease_ownerId_fkey" FOREIGN KEY ("ownerId") REFERENCES "User"("id") ON DELETE CASCADE ON UPDATE CASCADE;
ALTER TABLE "AgentosRelease" ADD CONSTRAINT "AgentosRelease_agentId_fkey" FOREIGN KEY ("agentId") REFERENCES "AgentosAgent"("id") ON DELETE CASCADE ON UPDATE CASCADE;
CREATE TABLE "AgentosReleaseVersion" (
  "releaseId" TEXT NOT NULL,
  "version" INTEGER NOT NULL,
  "operation" VARCHAR(32) NOT NULL,
  "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
  CONSTRAINT "AgentosReleaseVersion_pkey" PRIMARY KEY ("releaseId","version"),
  CONSTRAINT "AgentosReleaseVersion_version_check" CHECK ("version" BETWEEN 1 AND 10),
  CONSTRAINT "AgentosReleaseVersion_operation_check" CHECK ("operation" IN ('normalize-text','sha256','json-validate','word-count','keywords'))
);
ALTER TABLE "AgentosReleaseVersion" ADD CONSTRAINT "AgentosReleaseVersion_releaseId_fkey" FOREIGN KEY ("releaseId") REFERENCES "AgentosRelease"("id") ON DELETE CASCADE ON UPDATE CASCADE;
