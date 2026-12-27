ALTER TABLE "GpuListing" ADD COLUMN "freeRentalEnabled" BOOLEAN NOT NULL DEFAULT false;
CREATE TYPE "FreeRentalRequestStatus" AS ENUM ('PENDING','ACCEPTED','REFUSED');
CREATE TABLE "FreeGpuRentalRequest" (
  "id" TEXT NOT NULL,
  "listingId" TEXT NOT NULL,
  "ownerId" TEXT NOT NULL,
  "renterId" TEXT NOT NULL,
  "durationMinutes" INTEGER NOT NULL,
  "requestedAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
  "startsAt" TIMESTAMP(3) NOT NULL,
  "endsAt" TIMESTAMP(3) NOT NULL,
  "expiresAt" TIMESTAMP(3) NOT NULL,
  "status" "FreeRentalRequestStatus" NOT NULL DEFAULT 'PENDING',
  "decidedAt" TIMESTAMP(3),
  "decidedBy" TEXT,
  "bookingId" TEXT,
  CONSTRAINT "FreeGpuRentalRequest_pkey" PRIMARY KEY ("id"),
  CONSTRAINT "FreeGpuRentalRequest_duration" CHECK ("durationMinutes" BETWEEN 5 AND 1600
    AND "endsAt" - "startsAt" = "durationMinutes" * INTERVAL '1 minute'),
  CONSTRAINT "FreeGpuRentalRequest_schedule" CHECK ("requestedAt" < "expiresAt"
    AND "expiresAt" <= "startsAt"),
  CONSTRAINT "FreeGpuRentalRequest_distinct_accounts" CHECK ("ownerId" <> "renterId"),
  CONSTRAINT "FreeGpuRentalRequest_decision" CHECK (
    ("status" = 'PENDING' AND "decidedAt" IS NULL AND "decidedBy" IS NULL AND "bookingId" IS NULL)
    OR ("decidedAt" IS NOT NULL AND "decidedAt" >= "requestedAt"
      AND "decidedBy" IS NOT NULL AND "decidedBy" = "ownerId" AND (
        ("status" = 'ACCEPTED' AND "bookingId" IS NOT NULL AND "decidedAt" < "expiresAt")
        OR ("status" = 'REFUSED' AND "bookingId" IS NULL)
      ))
  )
);
CREATE UNIQUE INDEX "FreeGpuRentalRequest_bookingId_key" ON "FreeGpuRentalRequest"("bookingId");
CREATE INDEX "FreeGpuRentalRequest_listingId_status_expiresAt_idx" ON "FreeGpuRentalRequest"("listingId","status","expiresAt");
CREATE INDEX "FreeGpuRentalRequest_ownerId_status_requestedAt_idx" ON "FreeGpuRentalRequest"("ownerId","status","requestedAt");
CREATE INDEX "FreeGpuRentalRequest_renterId_requestedAt_idx" ON "FreeGpuRentalRequest"("renterId","requestedAt");
ALTER TABLE "FreeGpuRentalRequest" ADD CONSTRAINT "FreeGpuRentalRequest_listingId_fkey" FOREIGN KEY ("listingId")
  REFERENCES "GpuListing"("id") ON DELETE RESTRICT ON UPDATE CASCADE;
ALTER TABLE "FreeGpuRentalRequest" ADD CONSTRAINT "FreeGpuRentalRequest_ownerId_fkey" FOREIGN KEY ("ownerId")
  REFERENCES "User"("id") ON DELETE RESTRICT ON UPDATE CASCADE;
ALTER TABLE "FreeGpuRentalRequest" ADD CONSTRAINT "FreeGpuRentalRequest_renterId_fkey" FOREIGN KEY ("renterId")
  REFERENCES "User"("id") ON DELETE RESTRICT ON UPDATE CASCADE;
ALTER TABLE "FreeGpuRentalRequest" ADD CONSTRAINT "FreeGpuRentalRequest_bookingId_fkey" FOREIGN KEY ("bookingId")
  REFERENCES "Booking"("id") ON DELETE RESTRICT ON UPDATE CASCADE;

-- This relation contains consent between two accounts, not catalogue information.
REVOKE ALL ON TABLE "FreeGpuRentalRequest" FROM PUBLIC;
DO $$
DECLARE client_role TEXT;
BEGIN
  FOREACH client_role IN ARRAY ARRAY['anon','authenticated','service_role']
  LOOP
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = client_role) THEN
      EXECUTE format('REVOKE ALL ON TABLE "FreeGpuRentalRequest" FROM %I', client_role);
    END IF;
  END LOOP;
END $$;
ALTER TABLE "FreeGpuRentalRequest" ENABLE ROW LEVEL SECURITY;
