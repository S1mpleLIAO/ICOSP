"""Workflow graphs and private test history."""
from alembic import op

revision = "0018_workflow_graph"
down_revision = "0017_mcp_connections"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE workflow_graph (
            app_id varchar(32) PRIMARY KEY REFERENCES agent_app ON DELETE CASCADE,
            revision bigint NOT NULL CHECK (revision > 0),
            nodes jsonb NOT NULL, edges jsonb NOT NULL, annotations jsonb NOT NULL DEFAULT '[]',
            updated_at timestamptz NOT NULL DEFAULT statement_timestamp()
        );
        CREATE TABLE workflow_run (
            id varchar(32) PRIMARY KEY, app_id varchar(32) NOT NULL REFERENCES agent_app ON DELETE CASCADE,
            revision bigint NOT NULL, status text NOT NULL CHECK(status IN ('running','failed','succeeded')),
            inputs jsonb NOT NULL, output jsonb, error text, steps jsonb NOT NULL,
            created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
            updated_at timestamptz NOT NULL DEFAULT statement_timestamp(), finished_at timestamptz,
            CHECK ((status='running')=(finished_at IS NULL))
        );
        CREATE INDEX workflow_run_app ON workflow_run(app_id,created_at DESC,id DESC);
    """)


def downgrade():
    op.execute("""
        LOCK TABLE workflow_graph,workflow_run IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS (SELECT FROM workflow_graph) OR EXISTS (SELECT FROM workflow_run) THEN
                RAISE EXCEPTION 'Archive workflow graphs and runs before downgrade';
            END IF;
        END $$;
        DROP TABLE workflow_run,workflow_graph;
    """)
