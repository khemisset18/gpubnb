-- The name that the renter gives to the owner with a free request. Only these two people see it.
ALTER TABLE "FreeGpuRentalRequest" ADD COLUMN "renterLabel" VARCHAR(40);
