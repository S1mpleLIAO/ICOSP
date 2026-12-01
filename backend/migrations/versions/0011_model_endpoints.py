"""Admin-approved inference endpoints."""
from alembic import op

revision = "0011_model_endpoints"
down_revision = "0010_knowledge"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE asset_model_endpoint (
            base_url varchar(512) PRIMARY KEY,
            use_proxy boolean NOT NULL DEFAULT false,
            added_by varchar(64) REFERENCES platform_user(id) ON DELETE SET NULL,
            created_at timestamptz NOT NULL DEFAULT statement_timestamp()
        )
    """)


def downgrade():
    op.execute("""
        LOCK TABLE asset_model_endpoint IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS (SELECT FROM asset_model_endpoint) THEN
                RAISE EXCEPTION 'Archive trusted model endpoints before downgrade';
            END IF;
        END $$;
        DROP TABLE asset_model_endpoint
    """)
