"""Local CPU jobs, owner-scoped submission keys and sequence logs."""
from alembic import op

revision = "0005_local_cpu_jobs"
down_revision = "0004_group_requests"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE compute_job (
            id varchar(64) PRIMARY KEY,
            owner_id varchar(64) NOT NULL REFERENCES platform_user(id) ON DELETE CASCADE,
            submit_key varchar(128) NOT NULL CHECK (length(btrim(submit_key)) > 0),
            name varchar(80) NOT NULL CHECK (name=btrim(name) AND name <> ''),
            kind varchar(32) NOT NULL CHECK (kind='prime_count'),
            input_limit integer NOT NULL CHECK (input_limit BETWEEN 1000 AND 5000000),
            state varchar(16) NOT NULL DEFAULT 'accepted'
                CHECK (state IN ('accepted','running','succeeded','failed')),
            executor varchar(32) NOT NULL DEFAULT 'local_cpu' CHECK (executor='local_cpu'),
            attempt integer NOT NULL DEFAULT 0 CHECK (attempt>=0),
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            started_at timestamptz, ended_at timestamptz, result jsonb, error text,
            UNIQUE (owner_id,submit_key),
            CHECK (state <> 'running' OR started_at IS NOT NULL),
            CHECK ((state IN ('succeeded','failed')) = (ended_at IS NOT NULL)),
            CHECK ((state='succeeded') = (result IS NOT NULL)),
            CHECK (result IS NULL OR jsonb_typeof(result)='object'),
            CHECK ((state='failed') = (error IS NOT NULL)),
            CHECK (error IS NULL OR btrim(error) <> '')
        )
    """)
    op.execute("CREATE INDEX ix_job_owner_created ON compute_job (owner_id,created_at DESC,id DESC)")
    op.execute("CREATE INDEX ix_job_owner_active ON compute_job (owner_id) WHERE state IN ('accepted','running')")
    op.execute("CREATE INDEX ix_job_accepted ON compute_job (created_at,id) WHERE state='accepted'")
    op.execute("""
        CREATE TABLE job_log_chunk (
            job_id varchar(64) NOT NULL REFERENCES compute_job(id) ON DELETE CASCADE,
            sequence bigint NOT NULL CHECK (sequence > 0),
            stream varchar(16) NOT NULL CHECK (stream IN ('system','stdout','stderr')),
            text varchar(4096) NOT NULL,
            recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            PRIMARY KEY (job_id,sequence)
        )
    """)


def downgrade():
    op.drop_table("job_log_chunk")
    op.drop_table("compute_job")
