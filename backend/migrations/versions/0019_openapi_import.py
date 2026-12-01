"""User-imported OpenAPI GET collections and compiled discovery metadata."""
from alembic import op

revision = "0019_openapi_import"
down_revision = "0018_workflow_graph"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE agent_openapi_import (
            id varchar(32) PRIMARY KEY,
            owner_id varchar(64) REFERENCES platform_user(id) ON DELETE CASCADE,
            scope text NOT NULL CHECK (scope IN ('personal','shared')),
            name varchar(80) NOT NULL CHECK (btrim(name)<>''),
            endpoint_hint text NOT NULL, has_key boolean NOT NULL, trust_internal boolean NOT NULL,
            encrypted_config bytea NOT NULL, tools jsonb NOT NULL CHECK(jsonb_typeof(tools)='array'),
            skipped_methods integer NOT NULL CHECK(skipped_methods>=0),
            CHECK ((scope='personal')=(owner_id IS NOT NULL))
        );
        CREATE INDEX ix_openapi_import_owner ON agent_openapi_import(owner_id)
    """)


def downgrade():
    op.execute("""
        LOCK TABLE agent_openapi_import IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS (SELECT FROM agent_openapi_import) THEN
                RAISE EXCEPTION 'Archive OpenAPI imports before downgrade';
            END IF;
        END $$;
        DROP TABLE agent_openapi_import;
    """)
