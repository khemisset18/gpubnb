-- Additive, private workspace data. No executable authority or financial state.
CREATE TABLE "AgentosRecord" (
 "id" TEXT NOT NULL PRIMARY KEY,
 "ownerId" TEXT NOT NULL REFERENCES "User"("id") ON DELETE CASCADE ON UPDATE CASCADE,
 "actorKey" TEXT NOT NULL,
 "agentId" TEXT REFERENCES "AgentosAgent"("id") ON DELETE CASCADE ON UPDATE CASCADE,
 "space" VARCHAR(32) NOT NULL,
 "title" VARCHAR(120) NOT NULL,
 "payload" JSONB NOT NULL,
 "fileName" VARCHAR(120),
 "fileSize" INTEGER,
 "fileSha256" VARCHAR(64),
 "fileData" BYTEA,
 "version" INTEGER NOT NULL DEFAULT 1,
 "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
 "updatedAt" TIMESTAMP(3) NOT NULL,
 CONSTRAINT "AgentosRecord_actor_key_check" CHECK ("actorKey" = CASE WHEN "agentId" IS NULL THEN 'human:' || "ownerId" ELSE 'agent:' || "agentId" END),
 CONSTRAINT "AgentosRecord_space_check" CHECK ("space" IN ('code','browser','memory','skills','evolution','training','multiagent','files','automation','models','tools','compute','observability','deploy','budgets')),
 CONSTRAINT "AgentosRecord_version_check" CHECK ("version" > 0),
 CONSTRAINT "AgentosRecord_file_check" CHECK (
 ("space" = 'files' AND "fileName" IS NOT NULL AND "fileSize" IS NOT NULL AND "fileSha256" IS NOT NULL AND "fileData" IS NOT NULL AND "fileSize" BETWEEN 1 AND 131072 AND octet_length("fileData") = "fileSize" AND "fileSha256" ~ '^[0-9a-f]{64}$')
 OR ("space" <> 'files' AND "fileName" IS NULL AND "fileSize" IS NULL AND "fileSha256" IS NULL AND "fileData" IS NULL))
);
CREATE INDEX "AgentosRecord_ownerId_space_idx" ON "AgentosRecord"("ownerId","space");
CREATE INDEX "AgentosRecord_actorKey_space_updatedAt_idx" ON "AgentosRecord"("actorKey","space","updatedAt");
CREATE TABLE "AgentosEvent" (
 "id" TEXT NOT NULL PRIMARY KEY,
 "ownerId" TEXT NOT NULL REFERENCES "User"("id") ON DELETE CASCADE ON UPDATE CASCADE,
 "actorKey" TEXT NOT NULL,
 "agentId" TEXT REFERENCES "AgentosAgent"("id") ON DELETE CASCADE ON UPDATE CASCADE,
 "action" VARCHAR(32) NOT NULL,
 "space" VARCHAR(32) NOT NULL,
 "recordId" TEXT NOT NULL,
 "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
 CONSTRAINT "AgentosEvent_actor_key_check" CHECK ("actorKey" = CASE WHEN "agentId" IS NULL THEN 'human:' || "ownerId" ELSE 'agent:' || "agentId" END)
);
CREATE INDEX "AgentosEvent_ownerId_createdAt_idx" ON "AgentosEvent"("ownerId","createdAt");
CREATE INDEX "AgentosEvent_actorKey_createdAt_idx" ON "AgentosEvent"("actorKey","createdAt");
REVOKE ALL ON TABLE "AgentosRecord","AgentosEvent" FROM PUBLIC;
DO $$
DECLARE client_role text;
BEGIN
 FOREACH client_role IN ARRAY ARRAY['anon','authenticated'] LOOP
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = client_role) THEN
   EXECUTE format('REVOKE ALL ON TABLE "AgentosRecord","AgentosEvent" FROM %I', client_role);
  END IF;
 END LOOP;
END $$;
ALTER TABLE "AgentosRecord" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "AgentosEvent" ENABLE ROW LEVEL SECURITY;
