"""Private and shared MCP connections with encrypted destinations and credentials."""
from alembic import op

revision = "0017_mcp_connections"
down_revision = "0016_configured_agent_tools"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE agent_mcp_connection (
            id varchar(32) PRIMARY KEY, name varchar(80) NOT NULL CHECK (btrim(name)<>''),
            scope text NOT NULL CHECK (scope IN ('personal','shared')),
            owner_id varchar(64) REFERENCES platform_user ON DELETE CASCADE,
            endpoint_hint text NOT NULL, encrypted_config bytea NOT NULL,
            has_bearer boolean NOT NULL, has_headers boolean NOT NULL,
            timeout_seconds integer NOT NULL CHECK (timeout_seconds BETWEEN 1 AND 60),
            revision bigint NOT NULL DEFAULT 1 CHECK (revision>0),
            tools jsonb NOT NULL CHECK (jsonb_typeof(tools)='array'),
            last_refreshed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            CHECK ((scope='personal')=(owner_id IS NOT NULL))
        );
        CREATE INDEX ix_agent_mcp_owner ON agent_mcp_connection(owner_id);
    """)


def downgrade():
    op.execute("""
        LOCK TABLE agent_mcp_connection IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS (SELECT FROM agent_mcp_connection) THEN
                RAISE EXCEPTION 'Archive MCP connections before downgrade';
            END IF;
        END $$;
        DROP TABLE agent_mcp_connection;
    """)
