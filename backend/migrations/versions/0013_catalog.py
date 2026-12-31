"""Index lexemes and ticket numbers using equality predicates under reader RLS."""

from alembic import op

revision = "0013"
down_revision = "0012"


def upgrade():
    op.execute("""
        DROP INDEX issue_lookup;
        ALTER TABLE resources ADD COLUMN issue_number text GENERATED ALWAYS AS
            (CASE WHEN provider='github' THEN split_part(external_id,'/',-1) END) STORED;
        CREATE INDEX issue_number_lookup ON resources(org,issue_number) WHERE deleted_at IS NULL;
        CREATE TABLE catalog_terms (
            org text NOT NULL, resource_id text NOT NULL, revision integer NOT NULL, lexeme text NOT NULL,
            PRIMARY KEY (org,resource_id,revision,lexeme),
            FOREIGN KEY(org,resource_id,revision) REFERENCES resource_versions ON DELETE CASCADE
        );
        CREATE INDEX catalog_lookup ON catalog_terms(org,lexeme);
        ALTER TABLE catalog_terms ENABLE ROW LEVEL SECURITY;
        CREATE POLICY visible_terms ON catalog_terms FOR SELECT TO synapse_reader USING (
            org=current_setting('synapse.org',true) AND EXISTS (
                SELECT FROM resource_versions v WHERE (v.org,v.resource_id,v.revision)=
                  (catalog_terms.org,catalog_terms.resource_id,catalog_terms.revision)
            )
        );
        GRANT SELECT ON catalog_terms TO synapse_reader;
        INSERT INTO catalog_terms SELECT org,resource_id,revision,unnest(tsvector_to_array(terms))
            FROM resource_versions;
        CREATE FUNCTION public.index_revision() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
        BEGIN
            IF TG_OP='UPDATE' THEN
                DELETE FROM public.catalog_terms WHERE (org,resource_id,revision)=(OLD.org,OLD.resource_id,OLD.revision);
            END IF;
            INSERT INTO public.catalog_terms SELECT NEW.org,NEW.resource_id,NEW.revision,
                unnest(tsvector_to_array(NEW.terms));
            RETURN NEW;
        END $$;
        REVOKE ALL ON FUNCTION public.index_revision() FROM PUBLIC;
        CREATE TRIGGER revision_search AFTER INSERT OR UPDATE OF title,body ON resource_versions
            FOR EACH ROW EXECUTE FUNCTION public.index_revision();
    """)


def downgrade():
    op.execute("""
        DROP TRIGGER revision_search ON resource_versions;
        DROP FUNCTION public.index_revision();
        DROP TABLE catalog_terms;
        ALTER TABLE resources DROP COLUMN issue_number;
        CREATE INDEX issue_lookup ON resources(org,split_part(external_id,'/',-1))
            WHERE provider='github' AND deleted_at IS NULL;
    """)
