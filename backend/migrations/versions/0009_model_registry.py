"""Owner-scoped OpenAI-compatible model registrations."""
from alembic import op

revision = "0009_model_registry"
down_revision = "0008_agent_apps"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE asset_model (
            id varchar(64) PRIMARY KEY,
            name varchar(80) NOT NULL CHECK (length(btrim(name)) > 0),
            kind varchar(12) NOT NULL CHECK (kind IN ('llm','embedding')),
            scope varchar(12) NOT NULL CHECK (scope IN ('shared','private')),
            owner_id varchar(64) REFERENCES platform_user(id) ON DELETE CASCADE,
            base_url varchar(512) NOT NULL,
            provider_model varchar(160) NOT NULL,
            encrypted_key bytea,
            created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
            CHECK ((scope='shared') = (owner_id IS NULL))
        );
        CREATE UNIQUE INDEX uq_asset_model_name ON asset_model (scope, coalesce(owner_id,''), lower(name));
        CREATE INDEX ix_asset_model_owner ON asset_model(owner_id);
        INSERT INTO asset_model(id,name,kind,scope,base_url,provider_model)
        VALUES ('siliconflow-bge-m3','BAAI/bge-m3','embedding','shared','https://api.siliconflow.cn/v1','BAAI/bge-m3')
    """)


def downgrade():
    op.execute("""
        LOCK TABLE asset_model IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS (SELECT FROM asset_model WHERE id <> 'siliconflow-bge-m3') THEN
                RAISE EXCEPTION 'Archive model registrations before downgrade';
            END IF;
        END $$;
        DROP TABLE asset_model
    """)
