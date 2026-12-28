-- More spaces for the free rental. Which ones are really offered is decided by the
-- admission registry, not by this list.
ALTER TABLE "FreeGpuRentalRequest" DROP CONSTRAINT "FreeGpuRentalRequest_workspace";
ALTER TABLE "FreeGpuRentalRequest" ADD CONSTRAINT "FreeGpuRentalRequest_workspace"
  CHECK ("workspaceSlug" IN ('compute','developer','data','ai','video','audio','security-lab'));
