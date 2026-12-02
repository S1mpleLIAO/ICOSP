"""User-owned E1 assets, worlds and immutable experiment configurations."""
from alembic import op

revision = "0023_robotics_workspace"
down_revision = "0022_aigc_video_inputs"
branch_labels = depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE robotics_asset (
            id text PRIMARY KEY, owner text NOT NULL REFERENCES platform_user(id) ON DELETE CASCADE,
            name text NOT NULL, kind text NOT NULL, format text NOT NULL,
            details jsonb NOT NULL, content bytea NOT NULL, digest text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner, format, digest)
        );
        CREATE TABLE robotics_world (
            id text PRIMARY KEY, owner text NOT NULL REFERENCES platform_user(id) ON DELETE CASCADE,
            config jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE TABLE robotics_run (
            id text PRIMARY KEY, owner text NOT NULL REFERENCES platform_user(id) ON DELETE CASCADE,
            config jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX robotics_world_owner ON robotics_world(owner, created_at DESC);
        CREATE INDEX robotics_run_owner ON robotics_run(owner, created_at DESC);
    """)


def downgrade():
    op.execute("DROP TABLE robotics_run, robotics_world, robotics_asset")
