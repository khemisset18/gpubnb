-- The Mobile and 3D plans spaces join the free rental. The admission registry still decides what is offered.
ALTER TABLE "FreeGpuRentalRequest" DROP CONSTRAINT "FreeGpuRentalRequest_workspace";
ALTER TABLE "FreeGpuRentalRequest" ADD CONSTRAINT "FreeGpuRentalRequest_workspace"
  CHECK ("workspaceSlug" IN ('compute','developer','data','ai','video','audio','security-lab','gaming','cloud-desktop','creator','mobile','cad'));
