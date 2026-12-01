"""Private Agent and workflow application drafts."""
from alembic import op


revision = "0008_agent_apps"
down_revision = "0007_agent_gateway"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE agent_app (
            id varchar(32) PRIMARY KEY,
            owner_id varchar(64) NOT NULL REFERENCES platform_user(id) ON DELETE CASCADE,
            kind varchar(16) NOT NULL CHECK (kind IN ('agent','workflow')),
            name varchar(80) NOT NULL CHECK (length(btrim(name)) > 0),
            description varchar(1000) NOT NULL DEFAULT '',
            status varchar(16) NOT NULL DEFAULT 'draft' CHECK (status = 'draft'),
            revision bigint NOT NULL DEFAULT 1 CHECK (revision > 0),
            created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
            updated_at timestamptz NOT NULL DEFAULT statement_timestamp(),
            request_key varchar(128),
            request_digest char(64),
            CHECK ((request_key IS NULL) = (request_digest IS NULL)),
            UNIQUE (owner_id,request_key)
        );
        CREATE INDEX ix_agent_app_owner_updated ON agent_app(owner_id,updated_at DESC,id DESC)
    """)


def downgrade():
    op.execute("""
        LOCK TABLE agent_app IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS (SELECT FROM agent_app) THEN
                RAISE EXCEPTION 'Archive application drafts before downgrade';
            END IF;
        END $$;
        DROP TABLE agent_app
    """)
