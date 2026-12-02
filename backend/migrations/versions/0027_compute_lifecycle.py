"""Persist job lease, execution and replacement history."""
from alembic import op

revision = "0027_compute_lifecycle"
down_revision = "0026_robotics_body_files"
branch_labels = depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE compute_pool ADD COLUMN draining boolean NOT NULL DEFAULT false CHECK (NOT draining OR enabled);
        ALTER TABLE compute_job
            ADD COLUMN pool_name varchar(80),
            ADD COLUMN container_image varchar(128),
            ADD COLUMN cleanup_pending boolean NOT NULL DEFAULT false
                CHECK (NOT cleanup_pending OR (kind='container' AND state='running' AND stop_requested)),
            ADD COLUMN lease_unit varchar(5),
            ADD COLUMN lease_value integer,
            ADD COLUMN expires_at timestamptz,
            ADD COLUMN end_reason varchar(20)
                CHECK (end_reason IN ('user_stop','lease_expired','runtime_exit','start_failed','replaced')),
            ADD COLUMN replaces_job_id varchar(64) UNIQUE REFERENCES compute_job(id) ON DELETE SET NULL,
            ADD COLUMN timeout_seconds double precision CHECK (timeout_seconds BETWEEN 1 AND 60),
            ADD CONSTRAINT ck_compute_job_lease CHECK (
                (lease_unit IS NULL AND lease_value IS NULL AND expires_at IS NULL) OR
                (kind='container' AND lease_value IS NOT NULL AND lease_unit IS NOT NULL AND
                  ((lease_unit='day' AND lease_value BETWEEN 1 AND 30) OR
                   (lease_unit='month' AND lease_value BETWEEN 1 AND 12) OR
                   (lease_unit='year' AND lease_value BETWEEN 1 AND 3)))
            );
        UPDATE compute_job j SET pool_name=p.name FROM compute_pool p WHERE p.id=j.pool_id;
        -- Existing running containers retain their open-ended lease; queued containers get
        -- their first one-day term on actual admission. No historical job is stopped.
        UPDATE compute_job SET container_image='icosp-local-busybox:1' WHERE kind='container';
        UPDATE compute_job SET lease_unit='day',lease_value=1 WHERE kind='container' AND state='accepted';
        UPDATE compute_job SET end_reason='user_stop' WHERE stop_requested;
        CREATE INDEX ix_compute_lease_due ON compute_job(expires_at)
            WHERE kind='container' AND state='running' AND expires_at IS NOT NULL;
    """)


def downgrade():
    op.execute("""
        ALTER TABLE compute_pool DROP COLUMN draining;
        ALTER TABLE compute_job DROP COLUMN timeout_seconds, DROP COLUMN replaces_job_id,
            DROP COLUMN end_reason, DROP COLUMN expires_at, DROP COLUMN lease_unit,
            DROP COLUMN lease_value, DROP COLUMN cleanup_pending, DROP COLUMN container_image, DROP COLUMN pool_name;
    """)
