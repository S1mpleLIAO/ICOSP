"""Persist user-owned text-to-video jobs and upstream reconciliation state."""
from alembic import op

revision = "0021_aigc_video"
down_revision = "0020_workflow_tools"
branch_labels = depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE aigc_video (
            id uuid PRIMARY KEY, owner text NOT NULL REFERENCES platform_user(id),
            request_key uuid NOT NULL, params jsonb NOT NULL, upstream_id text,
            status text NOT NULL DEFAULT 'pending', message text NOT NULL DEFAULT '',
            attempts integer NOT NULL DEFAULT 0, due timestamptz NOT NULL DEFAULT now(),
            created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner, request_key)
        );
        CREATE INDEX aigc_video_owner ON aigc_video(owner, created_at DESC);
        CREATE INDEX aigc_video_due ON aigc_video(due)
            WHERE status NOT IN ('completed','failed');
    """)


def downgrade():
    op.execute("""
        LOCK TABLE aigc_video IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN IF EXISTS (SELECT FROM aigc_video) THEN
            RAISE EXCEPTION 'Archive video jobs before downgrade';
        END IF; END $$;
        DROP TABLE aigc_video
    """)
