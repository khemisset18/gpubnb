BEGIN;

CREATE TABLE "AgentosModelQuota" (
  "ownerId" TEXT NOT NULL REFERENCES "User"("id") ON DELETE CASCADE ON UPDATE CASCADE,
  "day" VARCHAR(10) NOT NULL,
  "count" INTEGER NOT NULL CHECK ("count" BETWEEN 1 AND 30),
  CONSTRAINT "AgentosModelQuota_pkey" PRIMARY KEY ("ownerId")
);

CREATE TABLE "AgentosMemoryEmbedding" (
  "recordId" TEXT NOT NULL REFERENCES "AgentosRecord"("id") ON DELETE CASCADE ON UPDATE CASCADE,
  "recordVersion" INTEGER NOT NULL CHECK ("recordVersion" > 0),
  "modelId" VARCHAR(40) NOT NULL,
  "revision" VARCHAR(64) NOT NULL,
  "vector" DOUBLE PRECISION[] NOT NULL CHECK (cardinality("vector") BETWEEN 2 AND 1536),
  CONSTRAINT "AgentosMemoryEmbedding_pkey" PRIMARY KEY ("recordId")
);

REVOKE ALL ON TABLE "AgentosModelQuota", "AgentosMemoryEmbedding" FROM PUBLIC;
DO $$
DECLARE
  client_role TEXT;
BEGIN
  FOREACH client_role IN ARRAY ARRAY['anon', 'authenticated'] LOOP
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = client_role) THEN
      EXECUTE format('REVOKE ALL ON TABLE "AgentosModelQuota", "AgentosMemoryEmbedding" FROM %I', client_role);
    END IF;
  END LOOP;
END
$$;
ALTER TABLE "AgentosModelQuota" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "AgentosMemoryEmbedding" ENABLE ROW LEVEL SECURITY;

COMMIT;
