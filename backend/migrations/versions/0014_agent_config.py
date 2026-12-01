"""Persist the model, instructions and tools configured on a private Agent draft."""
from alembic import op

revision = "0014_agent_config"
down_revision = "0013_agent_knowledge"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE agent_app
            ADD COLUMN model_id varchar(64) REFERENCES asset_model(id),
            ADD COLUMN instructions varchar(16000) NOT NULL DEFAULT '',
            ADD COLUMN tool_ids text[] NOT NULL DEFAULT '{}',
            ADD CONSTRAINT agent_config_kind CHECK (
                kind='agent' OR (model_id IS NULL AND instructions='' AND cardinality(tool_ids)=0)
            );
    """)


def downgrade():
    op.execute("""
        LOCK TABLE agent_app IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS (SELECT FROM agent_app WHERE model_id IS NOT NULL OR instructions<>'' OR cardinality(tool_ids)>0) THEN
                RAISE EXCEPTION 'Archive Agent configurations before downgrade';
            END IF;
        END $$;
        ALTER TABLE agent_app DROP CONSTRAINT agent_config_kind,
            DROP COLUMN model_id, DROP COLUMN instructions, DROP COLUMN tool_ids;
    """)
