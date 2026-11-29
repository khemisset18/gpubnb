-- Existing explicitly enrolled agents retain their prior pilot access.
-- New enrollments supply their own explicit allowlist (missions only by default).
ALTER TABLE "AgentosAgent" ADD COLUMN "allowedSpaces" TEXT[] NOT NULL DEFAULT ARRAY['missions','code','browser','memory','skills','evolution','training','multiagent','files','automation','models','tools','compute','observability','deploy','budgets']::TEXT[];
ALTER TABLE "AgentosAgent" ALTER COLUMN "allowedSpaces" SET DEFAULT ARRAY['missions']::TEXT[];

CREATE TABLE "AgentosMissionCollaboration" (
  "id" TEXT NOT NULL,
  "missionId" TEXT NOT NULL,
  "offerId" TEXT NOT NULL,
  "status" TEXT NOT NULL DEFAULT 'ASSIGNED',
  "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
  "updatedAt" TIMESTAMP(3) NOT NULL,
  CONSTRAINT "AgentosMissionCollaboration_pkey" PRIMARY KEY ("id"),
  CONSTRAINT "AgentosMissionCollaboration_status_check" CHECK ("status" IN ('ASSIGNED','DELIVERED','ACCEPTED'))
);
CREATE UNIQUE INDEX "AgentosMissionCollaboration_missionId_key" ON "AgentosMissionCollaboration"("missionId");
CREATE UNIQUE INDEX "AgentosMissionCollaboration_offerId_key" ON "AgentosMissionCollaboration"("offerId");
ALTER TABLE "AgentosMissionCollaboration" ADD CONSTRAINT "AgentosMissionCollaboration_missionId_fkey" FOREIGN KEY ("missionId") REFERENCES "AgentosMission"("id") ON DELETE CASCADE ON UPDATE CASCADE;
ALTER TABLE "AgentosMissionCollaboration" ADD CONSTRAINT "AgentosMissionCollaboration_offerId_fkey" FOREIGN KEY ("offerId") REFERENCES "AgentosOffer"("id") ON DELETE CASCADE ON UPDATE CASCADE;
CREATE TABLE "AgentosMissionMessage" (
  "id" TEXT NOT NULL,
  "collaborationId" TEXT NOT NULL,
  "role" TEXT NOT NULL,
  "kind" TEXT NOT NULL,
  "message" VARCHAR(2000) NOT NULL,
  "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
  CONSTRAINT "AgentosMissionMessage_pkey" PRIMARY KEY ("id"),
  CONSTRAINT "AgentosMissionMessage_role_check" CHECK ("role" IN ('OWNER','ASSIGNEE')),
  CONSTRAINT "AgentosMissionMessage_kind_check" CHECK ("kind" IN ('MESSAGE','DELIVERY'))
);
CREATE INDEX "AgentosMissionMessage_collaborationId_createdAt_idx" ON "AgentosMissionMessage"("collaborationId","createdAt");
ALTER TABLE "AgentosMissionMessage" ADD CONSTRAINT "AgentosMissionMessage_collaborationId_fkey" FOREIGN KEY ("collaborationId") REFERENCES "AgentosMissionCollaboration"("id") ON DELETE CASCADE ON UPDATE CASCADE;
