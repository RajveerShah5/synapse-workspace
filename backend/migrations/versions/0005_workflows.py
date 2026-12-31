"""Approval-bound workflow outbox and a separately committed synthetic destination."""

from alembic import op

revision = "0005"
down_revision = "0004"


def upgrade():
    op.execute("""
        CREATE TABLE runs (
            id uuid PRIMARY KEY, org text NOT NULL, requester text NOT NULL,
            FOREIGN KEY(org,requester) REFERENCES memberships,
            destination text NOT NULL, body text NOT NULL, evidence jsonb NOT NULL,
            revision integer NOT NULL DEFAULT 1, digest text NOT NULL, approved_digest text,
            state text NOT NULL CHECK (state IN
              ('review','approved','executing','retry','completed','rejected','cancelled','failed','stale')),
            attempts integer NOT NULL DEFAULT 0, available_at timestamptz NOT NULL DEFAULT now(),
            lease uuid, created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(), reason text
        );
        CREATE INDEX ready_jobs ON runs(available_at) WHERE state IN ('approved','retry','executing');
        CREATE TABLE run_events (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, run_id uuid REFERENCES runs,
            action text NOT NULL, actor text NOT NULL, revision integer NOT NULL, digest text NOT NULL,
            recorded_at timestamptz NOT NULL DEFAULT clock_timestamp()
        );
        CREATE TABLE sandbox_comments (
            receipt uuid DEFAULT gen_random_uuid() PRIMARY KEY,
            run_id uuid UNIQUE NOT NULL REFERENCES runs, destination text NOT NULL,
            digest text NOT NULL, body text NOT NULL, posted_at timestamptz NOT NULL DEFAULT now()
        );
        ALTER TABLE runs ENABLE ROW LEVEL SECURITY;
        ALTER TABLE run_events ENABLE ROW LEVEL SECURITY;
        ALTER TABLE sandbox_comments ENABLE ROW LEVEL SECURITY;
        CREATE POLICY personal ON runs TO synapse_coordinator USING (
            org=current_setting('synapse.org',true) AND requester=current_setting('synapse.viewer',true)
        );
        CREATE POLICY history ON run_events TO synapse_coordinator USING (
            EXISTS (SELECT FROM runs WHERE runs.id=run_id)
        );
        CREATE POLICY receipts ON sandbox_comments FOR SELECT TO synapse_coordinator USING (
            EXISTS (SELECT FROM runs WHERE runs.id=run_id)
        );
        CREATE POLICY jobs ON runs TO synapse_worker USING (true);
        CREATE POLICY audit ON run_events TO synapse_worker USING (true);
        CREATE POLICY sandbox ON sandbox_comments TO synapse_worker USING (true);
        GRANT SELECT,INSERT,UPDATE ON runs TO synapse_coordinator;
        GRANT SELECT,UPDATE ON runs TO synapse_worker;
        GRANT SELECT,INSERT ON run_events TO synapse_worker,synapse_coordinator;
        GRANT SELECT ON sandbox_comments TO synapse_coordinator;
        GRANT SELECT,INSERT ON sandbox_comments TO synapse_worker;

        -- The sandbox destination has a fixed private audience. Expose a boolean,
        -- never the grant list. Serialize this check with both source imports.
        CREATE FUNCTION public.escalation_allowed() RETURNS boolean
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
        BEGIN
          IF current_setting('synapse.org',true) IS DISTINCT FROM 'northstar'
             OR coalesce(current_setting('synapse.viewer',true),'') NOT IN ('maya','sarah')
          THEN RETURN false; END IF;
          PERFORM 1 FROM public.sync_state WHERE org='northstar' ORDER BY provider FOR SHARE;
          RETURN EXISTS (
            SELECT FROM public.memberships WHERE org='northstar' AND user_id=current_setting('synapse.viewer')
              AND role IN ('Support engineer','Platform lead')
          ) AND NOT EXISTS (
            SELECT FROM public.access_grants WHERE org='northstar'
              AND resource_id='platform-1842' AND user_id NOT IN ('maya','sarah')
          ) AND 4=(
            SELECT count(*) FROM public.access_grants WHERE org='northstar'
              AND resource_id IN ('acme-report','platform-1842') AND user_id IN ('maya','sarah')
          );
        END $$;
        REVOKE ALL ON FUNCTION public.escalation_allowed() FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION public.escalation_allowed() TO synapse_coordinator,synapse_worker;
    """)


def downgrade():
    op.execute(
        "DROP FUNCTION public.escalation_allowed(); DROP TABLE sandbox_comments,run_events,runs"
    )
