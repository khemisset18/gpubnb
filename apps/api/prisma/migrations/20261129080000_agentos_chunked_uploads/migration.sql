CREATE TABLE "AgentosUpload" (
  "id" TEXT NOT NULL,
  "ownerId" TEXT NOT NULL,
  "actorKey" TEXT NOT NULL,
  "agentId" TEXT,
  "name" VARCHAR(120) NOT NULL,
  "size" INTEGER NOT NULL,
  "sha256" VARCHAR(64) NOT NULL,
  "status" VARCHAR(16) NOT NULL DEFAULT 'UPLOADING',
  "expiresAt" TIMESTAMP(3),
  "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
  "updatedAt" TIMESTAMP(3) NOT NULL,
  CONSTRAINT "AgentosUpload_pkey" PRIMARY KEY ("id"),
  CONSTRAINT "AgentosUpload_size_check" CHECK ("size" BETWEEN 1 AND 8388608),
  CONSTRAINT "AgentosUpload_sha_check" CHECK ("sha256" ~ '^[a-f0-9]{64}$'),
  CONSTRAINT "AgentosUpload_state_check" CHECK (("status"='UPLOADING' AND "expiresAt" IS NOT NULL) OR ("status"='READY' AND "expiresAt" IS NULL)),
  CONSTRAINT "AgentosUpload_actor_check" CHECK (("agentId" IS NULL AND "actorKey"='human:'||"ownerId") OR ("agentId" IS NOT NULL AND "actorKey"='agent:'||"agentId"))
);
CREATE INDEX "AgentosUpload_ownerId_actorKey_createdAt_idx" ON "AgentosUpload"("ownerId","actorKey","createdAt");
CREATE INDEX "AgentosUpload_status_expiresAt_idx" ON "AgentosUpload"("status","expiresAt");
ALTER TABLE "AgentosUpload" ADD CONSTRAINT "AgentosUpload_ownerId_fkey" FOREIGN KEY ("ownerId") REFERENCES "User"("id") ON DELETE CASCADE ON UPDATE CASCADE;
ALTER TABLE "AgentosUpload" ADD CONSTRAINT "AgentosUpload_agentId_fkey" FOREIGN KEY ("agentId") REFERENCES "AgentosAgent"("id") ON DELETE CASCADE ON UPDATE CASCADE;
CREATE TABLE "AgentosUploadChunk" (
  "uploadId" TEXT NOT NULL,
  "position" INTEGER NOT NULL,
  "size" INTEGER NOT NULL,
  "sha256" VARCHAR(64) NOT NULL,
  "data" BYTEA NOT NULL,
  CONSTRAINT "AgentosUploadChunk_pkey" PRIMARY KEY ("uploadId","position"),
  CONSTRAINT "AgentosUploadChunk_position_check" CHECK ("position" BETWEEN 0 AND 63),
  CONSTRAINT "AgentosUploadChunk_size_check" CHECK ("size" BETWEEN 1 AND 131072 AND octet_length("data")="size"),
  CONSTRAINT "AgentosUploadChunk_sha_check" CHECK ("sha256" ~ '^[a-f0-9]{64}$')
);
ALTER TABLE "AgentosUploadChunk" ADD CONSTRAINT "AgentosUploadChunk_uploadId_fkey" FOREIGN KEY ("uploadId") REFERENCES "AgentosUpload"("id") ON DELETE CASCADE ON UPDATE CASCADE;
