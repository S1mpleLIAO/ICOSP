"""Keep the actual simulated trajectory alongside its experiment configuration."""
from alembic import op

revision = "0024_robotics_recording"
down_revision = "0023_robotics_workspace"
branch_labels = depends_on = None


def upgrade():
    op.execute("ALTER TABLE robotics_run ADD COLUMN recording bytea")


def downgrade():
    op.execute("""
        LOCK TABLE robotics_run IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN IF EXISTS (SELECT FROM robotics_run WHERE config ? 'recorded_frames') THEN
            RAISE EXCEPTION 'Archive saved trajectories before downgrade';
        END IF; END $$;
        ALTER TABLE robotics_run DROP COLUMN recording
    """)
