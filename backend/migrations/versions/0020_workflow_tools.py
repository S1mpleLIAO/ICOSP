"""Private workflow publications with immutable, versioned graphs."""
from alembic import op

revision = "0020_workflow_tools"
down_revision = "0019_openapi_import"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE workflow_tool (
            id varchar(64) PRIMARY KEY, app_id varchar(32) NOT NULL REFERENCES agent_app ON DELETE CASCADE,
            revision bigint NOT NULL CHECK(revision > 0),
            created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX workflow_tool_app ON workflow_tool(app_id);
        CREATE TABLE workflow_tool_version (
            tool_id varchar(64) NOT NULL REFERENCES workflow_tool ON DELETE CASCADE, revision bigint NOT NULL,
            name varchar(80) NOT NULL, description varchar(1000) NOT NULL, graph_revision bigint NOT NULL,
            graph jsonb NOT NULL, node_order jsonb NOT NULL, input_schema jsonb NOT NULL,
            PRIMARY KEY(tool_id, revision)
        );
    """)


def downgrade():
    op.execute("""
        LOCK TABLE workflow_tool,workflow_tool_version IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS (SELECT FROM workflow_tool) THEN
                RAISE EXCEPTION 'Archive published workflow tools before downgrade';
            END IF;
        END $$;
        DROP TABLE workflow_tool_version,workflow_tool
    """)
