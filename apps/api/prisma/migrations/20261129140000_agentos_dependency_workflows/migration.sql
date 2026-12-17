BEGIN;

ALTER TABLE "AgentosWorkflow"
  ADD COLUMN "stepTimeoutSeconds" INTEGER,
  DROP CONSTRAINT "AgentosWorkflow_strategy_check",
  DROP CONSTRAINT "AgentosWorkflow_status_check",
  ADD CONSTRAINT "AgentosWorkflow_strategy_check"
    CHECK ("strategy" IN ('SEQUENTIAL', 'PARALLEL', 'DAG')),
  ADD CONSTRAINT "AgentosWorkflow_status_check"
    CHECK ("status" IN ('DRAFT', 'RUNNING', 'COMPLETED', 'CANCELLED', 'FAILED')),
  ADD CONSTRAINT "AgentosWorkflow_timeout_check"
    CHECK (
      ("strategy" = 'DAG' AND "stepTimeoutSeconds" IS NOT NULL AND "stepTimeoutSeconds" BETWEEN 30 AND 3600)
      OR ("strategy" <> 'DAG' AND "stepTimeoutSeconds" IS NULL)
    );

ALTER TABLE "AgentosWorkflowStep"
  ADD COLUMN "dependsOn" INTEGER[] NOT NULL DEFAULT ARRAY[]::INTEGER[],
  ADD COLUMN "attempt" INTEGER NOT NULL DEFAULT 0,
  ADD COLUMN "leaseExpiresAt" TIMESTAMP(3),
  ADD COLUMN "lastFailure" VARCHAR(24),
  DROP CONSTRAINT "AgentosWorkflowStep_status_check",
  ADD CONSTRAINT "AgentosWorkflowStep_status_check"
    CHECK ("status" IN ('INVITED', 'ACCEPTED', 'DECLINED', 'RUNNING', 'COMPLETED', 'FAILED')),
  ADD CONSTRAINT "AgentosWorkflowStep_dependencies_check"
    CHECK (array_position("dependsOn", NULL) IS NULL AND cardinality("dependsOn") <= 9
      AND 0 < ALL("dependsOn") AND "position" > ALL("dependsOn")),
  ADD CONSTRAINT "AgentosWorkflowStep_attempt_check"
    CHECK ("attempt" BETWEEN 0 AND 3 AND ("status" <> 'FAILED' OR "attempt" = 3) AND
      CASE WHEN "status" = 'RUNNING' AND "attempt" > 0
        THEN "claimedAt" IS NOT NULL AND "leaseExpiresAt" IS NOT NULL AND "leaseExpiresAt" > "claimedAt"
        ELSE "leaseExpiresAt" IS NULL
      END),
  ADD CONSTRAINT "AgentosWorkflowStep_failure_check"
    CHECK ("lastFailure" IN ('LEASE_EXPIRED', 'EXECUTION_FAILED', 'TEMPORARY_UNAVAILABLE'));

COMMIT;
