CREATE TABLE "AgentosWorkflow" (
  "id" TEXT NOT NULL,
  "ownerId" TEXT NOT NULL,
  "title" VARCHAR(120) NOT NULL,
  "objective" VARCHAR(2000) NOT NULL,
  "strategy" VARCHAR(16) NOT NULL,
  "status" VARCHAR(16) NOT NULL DEFAULT 'DRAFT',
  "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
  "updatedAt" TIMESTAMP(3) NOT NULL,
  CONSTRAINT "AgentosWorkflow_pkey" PRIMARY KEY ("id"),
  CONSTRAINT "AgentosWorkflow_strategy_check" CHECK ("strategy" IN ('SEQUENTIAL','PARALLEL')),
  CONSTRAINT "AgentosWorkflow_status_check" CHECK ("status" IN ('DRAFT','RUNNING','COMPLETED','CANCELLED'))
);
CREATE INDEX "AgentosWorkflow_ownerId_createdAt_idx" ON "AgentosWorkflow"("ownerId","createdAt");
ALTER TABLE "AgentosWorkflow" ADD CONSTRAINT "AgentosWorkflow_ownerId_fkey" FOREIGN KEY ("ownerId") REFERENCES "User"("id") ON DELETE CASCADE ON UPDATE CASCADE;
CREATE TABLE "AgentosWorkflowStep" (
  "id" TEXT NOT NULL,
  "workflowId" TEXT NOT NULL,
  "agentId" TEXT NOT NULL,
  "position" INTEGER NOT NULL,
  "instruction" VARCHAR(2000) NOT NULL,
  "status" VARCHAR(16) NOT NULL DEFAULT 'INVITED',
  "output" VARCHAR(8000),
  "claimedAt" TIMESTAMP(3),
  "completedAt" TIMESTAMP(3),
  CONSTRAINT "AgentosWorkflowStep_pkey" PRIMARY KEY ("id"),
  CONSTRAINT "AgentosWorkflowStep_position_check" CHECK ("position" BETWEEN 1 AND 10),
  CONSTRAINT "AgentosWorkflowStep_status_check" CHECK ("status" IN ('INVITED','ACCEPTED','DECLINED','RUNNING','COMPLETED')),
  CONSTRAINT "AgentosWorkflowStep_result_check" CHECK (("status"='COMPLETED' AND "output" IS NOT NULL AND "completedAt" IS NOT NULL AND "claimedAt" IS NOT NULL) OR ("status"<>'COMPLETED' AND "output" IS NULL AND "completedAt" IS NULL))
);
CREATE UNIQUE INDEX "AgentosWorkflowStep_workflowId_position_key" ON "AgentosWorkflowStep"("workflowId","position");
CREATE UNIQUE INDEX "AgentosWorkflowStep_workflowId_agentId_key" ON "AgentosWorkflowStep"("workflowId","agentId");
CREATE INDEX "AgentosWorkflowStep_agentId_status_idx" ON "AgentosWorkflowStep"("agentId","status");
ALTER TABLE "AgentosWorkflowStep" ADD CONSTRAINT "AgentosWorkflowStep_workflowId_fkey" FOREIGN KEY ("workflowId") REFERENCES "AgentosWorkflow"("id") ON DELETE CASCADE ON UPDATE CASCADE;
ALTER TABLE "AgentosWorkflowStep" ADD CONSTRAINT "AgentosWorkflowStep_agentId_fkey" FOREIGN KEY ("agentId") REFERENCES "AgentosAgent"("id") ON DELETE CASCADE ON UPDATE CASCADE;
