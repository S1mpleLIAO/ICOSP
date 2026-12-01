"""Platform-wide roles and username-only operator accounts."""
from alembic import op

revision = "0002_platform_admin"
down_revision = "0001_identity"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE local_credential
        ALTER COLUMN email_key DROP NOT NULL,
        ALTER COLUMN email_verified_at DROP NOT NULL,
        ALTER COLUMN email_verified_at DROP DEFAULT,
        ADD CONSTRAINT ck_credential_verified_address
            CHECK ((email_key IS NULL) = (email_verified_at IS NULL))
    """)
    op.execute("""
        CREATE TABLE platform_role (
            id varchar(64) PRIMARY KEY, code varchar(128) NOT NULL UNIQUE,
            name varchar(128) NOT NULL, scope varchar(128) NOT NULL CHECK (scope IN ('platform', 'tenant')),
            enabled boolean NOT NULL DEFAULT true,
            created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
        )
    """)
    op.execute("""
        INSERT INTO platform_role (id, code, name, scope)
        VALUES ('platform-superadmin', 'superadmin', '超级管理员', 'platform')
    """)
    op.execute("""
        CREATE TABLE platform_user_role (
            user_id varchar(64) NOT NULL REFERENCES platform_user(id) ON DELETE CASCADE,
            role_id varchar(64) NOT NULL REFERENCES platform_role(id) ON DELETE RESTRICT,
            created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY (user_id, role_id)
        )
    """)


def downgrade():
    # Preserve accounts and assignments. Operators must explicitly resolve them before downgrade.
    op.execute("""
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM platform_user_role) OR
             EXISTS (SELECT 1 FROM local_credential WHERE email_key IS NULL) THEN
            RAISE EXCEPTION 'Resolve platform role grants and username-only accounts before downgrade';
          END IF;
        END $$
    """)
    op.drop_table("platform_user_role")
    op.drop_table("platform_role")
    op.execute("""
        ALTER TABLE local_credential DROP CONSTRAINT ck_credential_verified_address,
        ALTER COLUMN email_key SET NOT NULL, ALTER COLUMN email_verified_at SET NOT NULL,
        ALTER COLUMN email_verified_at SET DEFAULT now()
    """)
