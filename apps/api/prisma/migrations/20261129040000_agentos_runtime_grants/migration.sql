CREATE TABLE "AgentosRuntimeGrant" (
  "id" TEXT NOT NULL,
  "agentId" TEXT NOT NULL,
  "sessionId" TEXT NOT NULL,
  "expiresAt" TIMESTAMP(3) NOT NULL,
  "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
  CONSTRAINT "AgentosRuntimeGrant_pkey" PRIMARY KEY ("id")
);
CREATE UNIQUE INDEX "AgentosRuntimeGrant_agentId_sessionId_key" ON "AgentosRuntimeGrant"("agentId","sessionId");
CREATE INDEX "AgentosRuntimeGrant_sessionId_idx" ON "AgentosRuntimeGrant"("sessionId");
ALTER TABLE "AgentosRuntimeGrant" ADD CONSTRAINT "AgentosRuntimeGrant_agentId_fkey" FOREIGN KEY ("agentId") REFERENCES "AgentosAgent"("id") ON DELETE CASCADE ON UPDATE CASCADE;
ALTER TABLE "AgentosRuntimeGrant" ADD CONSTRAINT "AgentosRuntimeGrant_sessionId_fkey" FOREIGN KEY ("sessionId") REFERENCES "WorkspaceSession"("id") ON DELETE CASCADE ON UPDATE CASCADE;
