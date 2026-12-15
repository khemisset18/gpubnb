-- Server-side admission authority for the Open, Licensed and Experimental profiles.
-- A booking and a workspace session can only be inserted with a fresh, unrevoked
-- admission decision that matches it, and can only move into an active state while
-- that decision (and, for a session, the booking's decision) is still unrevoked.
-- Rows created before this migration have no decision: they cannot be (re)activated
-- and must be booked again.

CREATE TYPE "AdmissionProfile" AS ENUM ('OPEN', 'LICENSED', 'EXPERIMENTAL');
CREATE TYPE "AdmissionScope" AS ENUM ('BOOKING', 'LAUNCH');

CREATE TABLE "AdmissionDecision" (
    "id" TEXT NOT NULL,
    "scope" "AdmissionScope" NOT NULL,
    "profile" "AdmissionProfile" NOT NULL,
    "buyerId" TEXT NOT NULL,
    "listingId" TEXT NOT NULL,
    "bookingId" TEXT,
    "machineWorkspaceId" TEXT,
    "workspaceSlug" VARCHAR(64),
    "imageDigest" VARCHAR(80),
    "registrySha256" CHAR(64) NOT NULL,
    "subject" JSONB NOT NULL,
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    "expiresAt" TIMESTAMP(3) NOT NULL,
    "revokedAt" TIMESTAMP(3),
    "revocationReason" VARCHAR(120),
    CONSTRAINT "AdmissionDecision_pkey" PRIMARY KEY ("id"),
    CONSTRAINT "AdmissionDecision_scope_shape" CHECK (
      ("scope" = 'BOOKING' AND "bookingId" IS NULL AND "machineWorkspaceId" IS NULL AND "workspaceSlug" IS NULL)
      OR ("scope" = 'LAUNCH' AND "bookingId" IS NOT NULL AND "machineWorkspaceId" IS NOT NULL AND "workspaceSlug" IS NOT NULL AND "imageDigest" ~ '^sha256:[a-f0-9]{64}$')
    ),
    CONSTRAINT "AdmissionDecision_registry_sha256" CHECK ("registrySha256" ~ '^[a-f0-9]{64}$'),
    CONSTRAINT "AdmissionDecision_expiry" CHECK ("expiresAt" > "createdAt")
);
CREATE INDEX "AdmissionDecision_revokedAt_expiresAt_idx" ON "AdmissionDecision"("revokedAt", "expiresAt");
CREATE INDEX "AdmissionDecision_bookingId_idx" ON "AdmissionDecision"("bookingId");

ALTER TABLE "Booking" ADD COLUMN "admissionProfile" "AdmissionProfile",
                      ADD COLUMN "admissionDecisionId" TEXT;
CREATE UNIQUE INDEX "Booking_admissionDecisionId_key" ON "Booking"("admissionDecisionId");
ALTER TABLE "Booking" ADD CONSTRAINT "Booking_admissionDecisionId_fkey" FOREIGN KEY ("admissionDecisionId") REFERENCES "AdmissionDecision"("id") ON DELETE RESTRICT ON UPDATE CASCADE;

ALTER TABLE "WorkspaceSession" ADD COLUMN "admissionDecisionId" TEXT;
CREATE UNIQUE INDEX "WorkspaceSession_admissionDecisionId_key" ON "WorkspaceSession"("admissionDecisionId");
ALTER TABLE "WorkspaceSession" ADD CONSTRAINT "WorkspaceSession_admissionDecisionId_fkey" FOREIGN KEY ("admissionDecisionId") REFERENCES "AdmissionDecision"("id") ON DELETE RESTRICT ON UPDATE CASCADE;

-- Decisions are append-only apart from revocation.
CREATE FUNCTION gpubnb_admission_decision_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'admission_decision_immutable' USING ERRCODE = 'P0001';
  END IF;
  IF (to_jsonb(NEW) - 'revokedAt' - 'revocationReason') IS DISTINCT FROM (to_jsonb(OLD) - 'revokedAt' - 'revocationReason')
     OR (OLD."revokedAt" IS NOT NULL AND NEW."revokedAt" IS DISTINCT FROM OLD."revokedAt") THEN
    RAISE EXCEPTION 'admission_decision_immutable' USING ERRCODE = 'P0001';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER "AdmissionDecision_immutable" BEFORE UPDATE OR DELETE ON "AdmissionDecision"
  FOR EACH ROW EXECUTE FUNCTION gpubnb_admission_decision_immutable();

CREATE FUNCTION gpubnb_require_booking_admission() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE d "AdmissionDecision"%ROWTYPE;
BEGIN
  IF TG_OP = 'UPDATE' THEN
    IF NEW."admissionDecisionId" IS DISTINCT FROM OLD."admissionDecisionId"
       OR NEW."admissionProfile" IS DISTINCT FROM OLD."admissionProfile"
       OR NEW."listingId" IS DISTINCT FROM OLD."listingId"
       OR NEW."buyerId" IS DISTINCT FROM OLD."buyerId" THEN
      RAISE EXCEPTION 'booking_admission_immutable' USING ERRCODE = 'P0001';
    END IF;
    IF NEW."status" IS NOT DISTINCT FROM OLD."status"
       OR NEW."status" NOT IN ('FUNDED', 'STARTING', 'ACTIVE') THEN
      RETURN NEW;
    END IF;
  END IF;
  SELECT * INTO d FROM "AdmissionDecision" WHERE "id" = NEW."admissionDecisionId";
  IF NOT FOUND OR d."scope" <> 'BOOKING' OR d."profile" IS DISTINCT FROM NEW."admissionProfile"
     OR d."buyerId" <> NEW."buyerId" OR d."listingId" <> NEW."listingId"
     OR d."revokedAt" IS NOT NULL OR d."expiresAt" <= CURRENT_TIMESTAMP THEN
    RAISE EXCEPTION 'booking_admission_required' USING ERRCODE = 'P0001';
  END IF;
  IF TG_OP = 'INSERT' AND d."createdAt" < CURRENT_TIMESTAMP - INTERVAL '10 minutes' THEN
    RAISE EXCEPTION 'booking_admission_stale' USING ERRCODE = 'P0001';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER "Booking_require_admission" BEFORE INSERT OR UPDATE ON "Booking"
  FOR EACH ROW EXECUTE FUNCTION gpubnb_require_booking_admission();

CREATE FUNCTION gpubnb_require_session_admission() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE d "AdmissionDecision"%ROWTYPE;
DECLARE b "Booking"%ROWTYPE;
DECLARE bd "AdmissionDecision"%ROWTYPE;
DECLARE slug TEXT;
BEGIN
  IF TG_OP = 'UPDATE' THEN
    IF NEW."admissionDecisionId" IS DISTINCT FROM OLD."admissionDecisionId"
       OR NEW."bookingId" IS DISTINCT FROM OLD."bookingId"
       OR NEW."machineWorkspaceId" IS DISTINCT FROM OLD."machineWorkspaceId" THEN
      RAISE EXCEPTION 'session_admission_immutable' USING ERRCODE = 'P0001';
    END IF;
    IF NEW."status" IS NOT DISTINCT FROM OLD."status"
       OR NEW."status" NOT IN ('PREPARING', 'READY', 'RUNNING') THEN
      RETURN NEW;
    END IF;
  END IF;
  SELECT * INTO d FROM "AdmissionDecision" WHERE "id" = NEW."admissionDecisionId";
  SELECT * INTO b FROM "Booking" WHERE "id" = NEW."bookingId";
  SELECT * INTO bd FROM "AdmissionDecision" WHERE "id" = b."admissionDecisionId";
  SELECT w."slug" INTO slug FROM "MachineWorkspace" mw JOIN "WorkspaceDefinition" w ON w."id" = mw."workspaceId" WHERE mw."id" = NEW."machineWorkspaceId";
  IF d."id" IS NULL OR d."scope" <> 'LAUNCH' OR d."bookingId" <> NEW."bookingId"
     OR d."machineWorkspaceId" <> NEW."machineWorkspaceId" OR d."workspaceSlug" IS DISTINCT FROM slug
     OR d."buyerId" <> NEW."renterId" OR d."profile" IS DISTINCT FROM b."admissionProfile"
     OR d."revokedAt" IS NOT NULL OR d."expiresAt" <= CURRENT_TIMESTAMP
     OR bd."id" IS NULL OR bd."revokedAt" IS NOT NULL THEN
    RAISE EXCEPTION 'session_admission_required' USING ERRCODE = 'P0001';
  END IF;
  IF TG_OP = 'INSERT' AND d."createdAt" < CURRENT_TIMESTAMP - INTERVAL '10 minutes' THEN
    RAISE EXCEPTION 'session_admission_stale' USING ERRCODE = 'P0001';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER "WorkspaceSession_require_admission" BEFORE INSERT OR UPDATE ON "WorkspaceSession"
  FOR EACH ROW EXECUTE FUNCTION gpubnb_require_session_admission();
