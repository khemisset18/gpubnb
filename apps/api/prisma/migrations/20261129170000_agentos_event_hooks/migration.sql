BEGIN;

CREATE TABLE "AgentosEventHook" (
  "id" TEXT NOT NULL,
  "ownerId" TEXT NOT NULL REFERENCES "User"("id") ON DELETE CASCADE ON UPDATE CASCADE,
  "agentId" TEXT REFERENCES "AgentosAgent"("id") ON DELETE CASCADE ON UPDATE CASCADE,
  "actorKey" TEXT NOT NULL,
  "title" VARCHAR(120) NOT NULL,
  "operation" VARCHAR(32) NOT NULL,
  "status" VARCHAR(16) NOT NULL DEFAULT 'ACTIVE',
  "maxRuns" INTEGER NOT NULL CHECK ("maxRuns" BETWEEN 1 AND 100),
  "runCount" INTEGER NOT NULL DEFAULT 0,
  "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
  "updatedAt" TIMESTAMP(3) NOT NULL,
  CONSTRAINT "AgentosEventHook_pkey" PRIMARY KEY ("id"),
  CONSTRAINT "AgentosEventHook_status_check" CHECK ("status" IN ('ACTIVE', 'PAUSED', 'COMPLETED', 'CANCELLED')),
  CONSTRAINT "AgentosEventHook_limit_check" CHECK ("runCount" BETWEEN 0 AND "maxRuns" AND
    ("status" = 'COMPLETED') = ("runCount" = "maxRuns")),
  CONSTRAINT "AgentosEventHook_operation_check" CHECK
    ("operation" IN ('normalize-text', 'sha256', 'json-validate', 'word-count', 'keywords'))
);
CREATE INDEX "AgentosEventHook_ownerId_actorKey_idx" ON "AgentosEventHook" ("ownerId", "actorKey");

CREATE TABLE "AgentosEventDelivery" (
  "hookId" TEXT NOT NULL REFERENCES "AgentosEventHook"("id") ON DELETE CASCADE ON UPDATE CASCADE,
  "eventId" VARCHAR(80) NOT NULL,
  "inputHash" VARCHAR(64) NOT NULL,
  "output" TEXT NOT NULL,
  "executedAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
  CONSTRAINT "AgentosEventDelivery_pkey" PRIMARY KEY ("hookId", "eventId")
);

REVOKE ALL ON TABLE "AgentosEventHook", "AgentosEventDelivery" FROM PUBLIC;
DO $$
DECLARE
  client_role TEXT;
BEGIN
  FOREACH client_role IN ARRAY ARRAY['anon', 'authenticated'] LOOP
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = client_role) THEN
      EXECUTE format('REVOKE ALL ON TABLE "AgentosEventHook", "AgentosEventDelivery" FROM %I', client_role);
    END IF;
  END LOOP;
END
$$;
ALTER TABLE "AgentosEventHook" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "AgentosEventDelivery" ENABLE ROW LEVEL SECURITY;

COMMIT;
