"""Keep input files with their job until the provider accepts them."""
from alembic import op

revision = "0022_aigc_video_inputs"
down_revision = "0021_aigc_video"
branch_labels = depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE aigc_video_input (
            job_id uuid NOT NULL REFERENCES aigc_video(id) ON DELETE CASCADE,
            position smallint NOT NULL, content bytea NOT NULL,
            PRIMARY KEY (job_id, position)
        )
    """)


def downgrade():
    op.execute("""
        LOCK TABLE aigc_video_input IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN IF EXISTS (SELECT FROM aigc_video_input) THEN
            RAISE EXCEPTION 'Finish queued video submissions before downgrade';
        END IF; END $$;
        DROP TABLE aigc_video_input
    """)
