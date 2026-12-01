"""Bind private Agent drafts to knowledge bases."""
from alembic import op

revision = "0013_agent_knowledge"
down_revision = "0012_knowledge_progress"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE agent_app_knowledge (
            app_id varchar(64) NOT NULL REFERENCES agent_app(id) ON DELETE CASCADE,
            base_id varchar(64) NOT NULL REFERENCES knowledge_base(id) ON DELETE CASCADE,
            PRIMARY KEY (app_id, base_id)
        );
        CREATE INDEX agent_app_knowledge_base ON agent_app_knowledge(base_id);
    """)


def downgrade():
    op.execute("""
        LOCK TABLE agent_app_knowledge IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS (SELECT FROM agent_app_knowledge) THEN
                RAISE EXCEPTION 'Archive Agent knowledge bindings before downgrade';
            END IF;
        END $$;
        DROP TABLE agent_app_knowledge;
    """)
