"""Store reviewed robot joint trees as immutable, user-owned draft versions."""
from alembic import op

revision = "0025_robotics_body_draft"
down_revision = "0024_robotics_recording"
branch_labels = depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE robotics_body_draft (
            id text PRIMARY KEY, owner text NOT NULL REFERENCES platform_user(id) ON DELETE CASCADE,
            name text NOT NULL, version integer NOT NULL, config jsonb NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner, name, version)
        )
    """)


def downgrade():
    op.execute("DROP TABLE robotics_body_draft")
