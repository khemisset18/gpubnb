BEGIN;

-- Apply the same API-only boundary as the original AgentOS tables. The
-- Supabase schema-level restrictions are a separate layer of enforcement.
DO $$
DECLARE
  private_table TEXT;
  client_role TEXT;
BEGIN
  FOREACH private_table IN ARRAY ARRAY[
    'AgentosMissionCollaboration', 'AgentosMissionMessage',
    'AgentosRuntimeGrant', 'AgentosSchedule', 'AgentosScheduleRun',
    'AgentosWorkflow', 'AgentosWorkflowStep', 'AgentosReadQuota',
    'AgentosUpload', 'AgentosUploadChunk', 'AgentosRelease', 'AgentosReleaseVersion'
  ] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', private_table);
    EXECUTE format('REVOKE ALL ON TABLE %I FROM PUBLIC', private_table);
    FOREACH client_role IN ARRAY ARRAY['anon', 'authenticated'] LOOP
      IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = client_role) THEN
        EXECUTE format('REVOKE ALL ON TABLE %I FROM %I', private_table, client_role);
      END IF;
    END LOOP;
  END LOOP;
END
$$;

COMMIT;
