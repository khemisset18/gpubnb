BEGIN;

CREATE TABLE "AgentosConnectorCredential" (
  "ownerId" TEXT NOT NULL REFERENCES "User"("id") ON DELETE CASCADE ON UPDATE CASCADE,
  "endpointId" VARCHAR(40) NOT NULL,
  "endpointUrl" VARCHAR(1000) NOT NULL,
  "projectionHash" VARCHAR(64) NOT NULL,
  "version" VARCHAR(32) NOT NULL,
  "keyId" VARCHAR(32) NOT NULL,
  "nonce" BYTEA NOT NULL CHECK (octet_length("nonce") = 12),
  "tag" BYTEA NOT NULL CHECK (octet_length("tag") = 16),
  "ciphertext" BYTEA NOT NULL CHECK (octet_length("ciphertext") BETWEEN 8 AND 2048),
  "updatedAt" TIMESTAMP(3) NOT NULL,
  CONSTRAINT "AgentosConnectorCredential_pkey" PRIMARY KEY ("ownerId", "endpointId")
);

CREATE TABLE "AgentosConnectorGrant" (
  "ownerId" TEXT NOT NULL,
  "endpointId" VARCHAR(40) NOT NULL,
  "agentId" TEXT NOT NULL REFERENCES "AgentosAgent"("id") ON DELETE CASCADE ON UPDATE CASCADE,
  "expiresAt" TIMESTAMP(3) NOT NULL,
  CONSTRAINT "AgentosConnectorGrant_pkey" PRIMARY KEY ("ownerId", "endpointId", "agentId"),
  CONSTRAINT "AgentosConnectorGrant_ownerId_endpointId_fkey" FOREIGN KEY ("ownerId", "endpointId")
    REFERENCES "AgentosConnectorCredential"("ownerId", "endpointId") ON DELETE CASCADE ON UPDATE CASCADE
);
CREATE INDEX "AgentosConnectorGrant_agentId_expiresAt_idx" ON "AgentosConnectorGrant" ("agentId", "expiresAt");

REVOKE ALL ON TABLE "AgentosConnectorCredential", "AgentosConnectorGrant" FROM PUBLIC;
DO $$
DECLARE
  client_role TEXT;
BEGIN
  FOREACH client_role IN ARRAY ARRAY['anon', 'authenticated'] LOOP
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = client_role) THEN
      EXECUTE format('REVOKE ALL ON TABLE "AgentosConnectorCredential", "AgentosConnectorGrant" FROM %I', client_role);
    END IF;
  END LOOP;
END
$$;
ALTER TABLE "AgentosConnectorCredential" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "AgentosConnectorGrant" ENABLE ROW LEVEL SECURITY;

COMMIT;
