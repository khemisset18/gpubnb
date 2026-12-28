-- Which space the renter asked for, and whether the owner accepted it by hand. Running
-- one's own programs (Developer) is automatic only for a renter the owner accepted before.
ALTER TABLE "FreeGpuRentalRequest" ADD COLUMN "workspaceSlug" TEXT NOT NULL DEFAULT 'compute';
ALTER TABLE "FreeGpuRentalRequest" ADD CONSTRAINT "FreeGpuRentalRequest_workspace"
  CHECK ("workspaceSlug" IN ('compute','developer'));
ALTER TABLE "FreeGpuRentalRequest" ADD COLUMN "acceptedAutomatically" BOOLEAN NOT NULL DEFAULT false;
-- Automatic acceptance already existed without this mark: it decided within the request.
UPDATE "FreeGpuRentalRequest" SET "acceptedAutomatically" = true
  WHERE "status" = 'ACCEPTED' AND "decidedAt" - "requestedAt" < INTERVAL '3 seconds';
