"""Install personal and platform-shared configurations of approved tool sources."""
from alembic import op

revision = "0016_configured_agent_tools"
down_revision = "0015_agent_materials"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE configured_agent_tool (
            id varchar(64) PRIMARY KEY,
            owner_id varchar(64) REFERENCES platform_user(id) ON DELETE CASCADE,
            scope varchar(8) NOT NULL CHECK (scope IN ('personal','shared')),
            source_id varchar(64) NOT NULL,
            name varchar(80) NOT NULL CHECK (btrim(name) <> ''),
            description varchar(1000) NOT NULL DEFAULT '',
            fixed_args jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(fixed_args)='object'),
            revision bigint NOT NULL DEFAULT 1 CHECK (revision > 0),
            CHECK ((scope='personal')=(owner_id IS NOT NULL))
        );
        CREATE INDEX ix_configured_agent_tool_owner ON configured_agent_tool(owner_id)
    """)


def downgrade():
    op.execute("""
        LOCK TABLE configured_agent_tool IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS (SELECT FROM configured_agent_tool) THEN
                RAISE EXCEPTION 'Archive configured Agent tools before downgrade';
            END IF;
        END $$;
        DROP TABLE configured_agent_tool;
    """)
