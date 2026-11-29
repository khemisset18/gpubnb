CREATE TABLE "AgentosSchedule" (
  "id" TEXT NOT NULL,
  "ownerId" TEXT NOT NULL,
  "actorKey" TEXT NOT NULL,
  "agentId" TEXT,
  "title" VARCHAR(120) NOT NULL,
  "operation" VARCHAR(32) NOT NULL,
  "inputText" TEXT NOT NULL,
  "intervalSeconds" INTEGER,
  "maxRuns" INTEGER NOT NULL,
  "runCount" INTEGER NOT NULL DEFAULT 0,
  "status" TEXT NOT NULL DEFAULT 'ACTIVE',
  "nextRunAt" TIMESTAMP(3),
  "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
  "updatedAt" TIMESTAMP(3) NOT NULL,
  CONSTRAINT "AgentosSchedule_pkey" PRIMARY KEY ("id"),
  CONSTRAINT "AgentosSchedule_status_check" CHECK ("status" IN ('ACTIVE','PAUSED','COMPLETED','FAILED')),
  CONSTRAINT "AgentosSchedule_operation_check" CHECK ("operation" IN ('normalize-text','sha256','json-validate','word-count','keywords')),
  CONSTRAINT "AgentosSchedule_bounds_check" CHECK ("maxRuns" BETWEEN 1 AND 100 AND "runCount" BETWEEN 0 AND "maxRuns" AND (("intervalSeconds" IS NULL AND "maxRuns"=1) OR ("intervalSeconds" IS NOT NULL AND "intervalSeconds" BETWEEN 60 AND 86400))),
  CONSTRAINT "AgentosSchedule_next_run_check" CHECK (("status"='ACTIVE' AND "nextRunAt" IS NOT NULL) OR ("status"<>'ACTIVE' AND "nextRunAt" IS NULL)),
  CONSTRAINT "AgentosSchedule_input_size_check" CHECK (char_length("inputText") <= 8000),
  CONSTRAINT "AgentosSchedule_actor_check" CHECK (("agentId" IS NULL AND "actorKey"='human:'||"ownerId") OR ("agentId" IS NOT NULL AND "actorKey"='agent:'||"agentId"))
);
CREATE INDEX "AgentosSchedule_status_nextRunAt_idx" ON "AgentosSchedule"("status","nextRunAt");
CREATE INDEX "AgentosSchedule_ownerId_actorKey_idx" ON "AgentosSchedule"("ownerId","actorKey");
ALTER TABLE "AgentosSchedule" ADD CONSTRAINT "AgentosSchedule_ownerId_fkey" FOREIGN KEY ("ownerId") REFERENCES "User"("id") ON DELETE CASCADE ON UPDATE CASCADE;
ALTER TABLE "AgentosSchedule" ADD CONSTRAINT "AgentosSchedule_agentId_fkey" FOREIGN KEY ("agentId") REFERENCES "AgentosAgent"("id") ON DELETE CASCADE ON UPDATE CASCADE;
CREATE TABLE "AgentosScheduleRun" (
  "id" TEXT NOT NULL,
  "scheduleId" TEXT NOT NULL,
  "sequence" INTEGER NOT NULL,
  "output" TEXT NOT NULL,
  "executedAt" TIMESTAMP(3) NOT NULL,
  CONSTRAINT "AgentosScheduleRun_pkey" PRIMARY KEY ("id")
);
CREATE UNIQUE INDEX "AgentosScheduleRun_scheduleId_sequence_key" ON "AgentosScheduleRun"("scheduleId","sequence");
ALTER TABLE "AgentosScheduleRun" ADD CONSTRAINT "AgentosScheduleRun_scheduleId_fkey" FOREIGN KEY ("scheduleId") REFERENCES "AgentosSchedule"("id") ON DELETE CASCADE ON UPDATE CASCADE;
