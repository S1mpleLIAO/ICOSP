"""Requests to join or create platform user groups."""
from alembic import op

revision = "0004_group_requests"
down_revision = "0003_user_groups"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE group_request (
            id varchar(64) PRIMARY KEY,
            applicant_id varchar(64) NOT NULL REFERENCES platform_user(id) ON DELETE CASCADE,
            kind varchar(8) NOT NULL CHECK (kind IN ('join','create')),
            group_id varchar(64) REFERENCES user_group(id) ON DELETE SET NULL,
            group_name varchar(128) NOT NULL CHECK (group_name=btrim(group_name) AND group_name <> ''),
            status varchar(8) NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','rejected')),
            reason varchar(500), review_note varchar(500),
            reviewer_id varchar(64) REFERENCES platform_user(id) ON DELETE SET NULL,
            created_at timestamptz NOT NULL DEFAULT now(), reviewed_at timestamptz,
            CHECK ((status='pending') = (reviewed_at IS NULL)),
            CHECK (status <> 'pending' OR (reviewer_id IS NULL AND review_note IS NULL)),
            CHECK (status <> 'rejected' OR (review_note IS NOT NULL AND btrim(review_note) <> '')),
            CHECK (kind <> 'create' OR status='approved' OR group_id IS NULL)
        )
    """)
    op.execute("""CREATE UNIQUE INDEX uq_pending_join ON group_request (applicant_id,group_id)
                  WHERE status='pending' AND kind='join'""")
    op.execute("""CREATE UNIQUE INDEX uq_pending_create ON group_request (applicant_id, lower(group_name))
                  WHERE status='pending' AND kind='create'""")
    op.execute("CREATE INDEX ix_group_request_queue ON group_request (status,created_at DESC,id DESC)")
    op.execute("CREATE INDEX ix_group_request_applicant ON group_request (applicant_id,created_at DESC,id DESC)")


def downgrade():
    op.drop_table("group_request")
