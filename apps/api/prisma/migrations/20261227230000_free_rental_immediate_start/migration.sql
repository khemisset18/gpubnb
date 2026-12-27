-- An immediate request starts when the owner accepts it: its window is moved to the
-- acceptance. A scheduled request (default) keeps the start chosen by the renter.
ALTER TABLE "FreeGpuRentalRequest" ADD COLUMN "startsOnAcceptance" BOOLEAN NOT NULL DEFAULT false;
