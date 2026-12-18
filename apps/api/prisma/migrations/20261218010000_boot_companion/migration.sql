-- Same PC, two systems: Windows for daily use, GPUbnb OS for whole-GPU rentals.
-- A GPUbnb OS machine names its Windows companion (same owner, enforced by the API);
-- the Windows machine reports whether it may reboot into GPUbnb OS for a rental.
ALTER TABLE "Machine" ADD COLUMN "bootCompanionId" TEXT;
ALTER TABLE "Machine" ADD COLUMN "bootSwitchReady" BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE "Machine" ADD COLUMN "bootSwitchReportedAt" TIMESTAMP(3);

CREATE UNIQUE INDEX "Machine_bootCompanionId_key" ON "Machine"("bootCompanionId");

ALTER TABLE "Machine" ADD CONSTRAINT "Machine_bootCompanionId_fkey" FOREIGN KEY ("bootCompanionId") REFERENCES "Machine"("id") ON DELETE SET NULL ON UPDATE CASCADE;

-- A machine is never its own companion.
ALTER TABLE "Machine" ADD CONSTRAINT "Machine_bootCompanion_not_self" CHECK ("bootCompanionId" IS NULL OR "bootCompanionId" <> "id");
