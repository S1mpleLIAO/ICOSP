"""Platform user groups, independent of access roles."""
from alembic import op

revision = "0003_user_groups"
down_revision = "0002_platform_admin"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE user_group (
            id varchar(64) PRIMARY KEY, name varchar(128) NOT NULL CHECK (name=btrim(name) AND name <> ''),
            created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
        )
    """)
    op.execute("CREATE UNIQUE INDEX uq_user_group_name ON user_group (lower(name))")
    op.execute("""
        CREATE TABLE group_member (
            group_id varchar(64) NOT NULL REFERENCES user_group(id) ON DELETE CASCADE,
            user_id varchar(64) NOT NULL REFERENCES platform_user(id) ON DELETE CASCADE,
            created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY (group_id,user_id)
        )
    """)
    op.execute("CREATE INDEX ix_group_member_user ON group_member(user_id)")


def downgrade():
    op.drop_table("group_member")
    op.drop_table("user_group")
