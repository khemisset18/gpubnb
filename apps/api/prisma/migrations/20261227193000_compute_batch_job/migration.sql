ALTER TYPE "JobType" ADD VALUE 'COMPUTE_BATCH';
ALTER TABLE "Job" ADD COLUMN "computeBatchSessionId" TEXT;
ALTER TABLE "Job" ADD CONSTRAINT "Job_computeBatchSessionId_fkey"
  FOREIGN KEY ("computeBatchSessionId") REFERENCES "WorkspaceSession"("id")
  ON DELETE RESTRICT ON UPDATE CASCADE;
CREATE INDEX "Job_computeBatchSessionId_status_idx" ON "Job"("computeBatchSessionId", "status");
