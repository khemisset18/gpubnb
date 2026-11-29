CREATE TABLE "AgentosReadQuota" (
  "ownerId" TEXT NOT NULL,
  "day" VARCHAR(10) NOT NULL,
  "count" INTEGER NOT NULL,
  "updatedAt" TIMESTAMP(3) NOT NULL,
  CONSTRAINT "AgentosReadQuota_pkey" PRIMARY KEY ("ownerId"),
  CONSTRAINT "AgentosReadQuota_count_check" CHECK ("count" BETWEEN 0 AND 30)
);
ALTER TABLE "AgentosReadQuota" ADD CONSTRAINT "AgentosReadQuota_ownerId_fkey" FOREIGN KEY ("ownerId") REFERENCES "User"("id") ON DELETE CASCADE ON UPDATE CASCADE;
