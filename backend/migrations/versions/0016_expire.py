"""Only allow purging expired private prompts and browser sessions."""

from alembic import op

revision = "0016"
down_revision = "0015"


def upgrade():
    op.execute("""
        CREATE FUNCTION public.expire_workspace_data() RETURNS void
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
        BEGIN
            DELETE FROM public.saved_questions WHERE created_at<=statement_timestamp()-interval '30 days';
            DELETE FROM public.browser_sessions WHERE expires_at<=statement_timestamp();
        END $$;
        REVOKE ALL ON FUNCTION public.expire_workspace_data() FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION public.expire_workspace_data() TO synapse_worker;
    """)


def downgrade():
    op.execute("DROP FUNCTION public.expire_workspace_data()")
