"""Local pool budgets, offerings and immutable job resource snapshots."""
from alembic import op

revision = "0006_resource_catalog"
down_revision = "0005_local_cpu_jobs"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE compute_pool (
            id varchar(64) PRIMARY KEY, name varchar(80) UNIQUE NOT NULL CHECK (btrim(name) <> ''),
            cpu integer NOT NULL CHECK (cpu > 0), memory_mb integer NOT NULL CHECK (memory_mb > 0),
            enabled boolean NOT NULL DEFAULT true
        );
        CREATE TABLE compute_spec (
            id varchar(64) PRIMARY KEY, pool_id varchar(64) NOT NULL REFERENCES compute_pool(id),
            name varchar(80) NOT NULL CHECK (btrim(name) <> ''),
            cpu integer NOT NULL CHECK (cpu > 0), memory_mb integer NOT NULL CHECK (memory_mb > 0),
            enabled boolean NOT NULL DEFAULT true, UNIQUE(pool_id,name)
        );
        INSERT INTO compute_pool VALUES ('local','11.7 本地 CPU 池',2,512,true);
        INSERT INTO compute_spec VALUES ('local-1c','local','CPU 基础型',1,128,true),
                                        ('local-2c','local','CPU 双核型',2,256,true);
        ALTER TABLE compute_job
            DROP CONSTRAINT compute_job_kind_check, DROP CONSTRAINT compute_job_state_check,
            DROP CONSTRAINT compute_job_check1,
            ADD COLUMN pool_id varchar(64) NOT NULL DEFAULT 'local' REFERENCES compute_pool(id),
            ADD COLUMN spec_id varchar(64) NOT NULL DEFAULT 'local-1c' REFERENCES compute_spec(id),
            ADD COLUMN spec_name varchar(80) NOT NULL DEFAULT 'CPU 基础型',
            ADD COLUMN cpu integer NOT NULL DEFAULT 1 CHECK (cpu > 0),
            ADD COLUMN memory_mb integer NOT NULL DEFAULT 128 CHECK (memory_mb > 0),
            ADD COLUMN template varchar(32) NOT NULL DEFAULT 'prime_count',
            ADD COLUMN stop_requested boolean NOT NULL DEFAULT false,
            ADD CONSTRAINT ck_work_kind CHECK (kind IN ('prime_count','slurm','container')),
            ADD CHECK (template IN ('prime_count','cpu_benchmark','container')),
            ADD CONSTRAINT ck_work_state CHECK (state IN ('accepted','running','succeeded','failed','cancelled')),
            ADD CONSTRAINT ck_job_ended CHECK ((state IN ('succeeded','failed','cancelled')) = (ended_at IS NOT NULL));
        CREATE INDEX ix_compute_pool_active ON compute_job(pool_id,state,created_at,id)
            WHERE state IN ('accepted','running')
    """)


def downgrade():
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM compute_job WHERE kind <> 'prime_count' OR state='cancelled'
                       OR (pool_id,spec_id,spec_name,cpu,memory_mb) <>
                          ('local','local-1c','CPU 基础型',1,128)) OR
               EXISTS (SELECT FROM compute_pool WHERE (id,name,cpu,memory_mb,enabled) <>
                       ('local','11.7 本地 CPU 池',2,512,true)) OR
               EXISTS (SELECT FROM compute_spec WHERE (id,pool_id,name,cpu,memory_mb,enabled) NOT IN
                       (('local-1c','local','CPU 基础型',1,128,true),
                        ('local-2c','local','CPU 双核型',2,256,true))) THEN
                RAISE EXCEPTION 'Archive workloads and configured offerings before downgrade';
            END IF;
        END $$;
        ALTER TABLE compute_job DROP CONSTRAINT ck_work_kind,
            DROP CONSTRAINT ck_work_state, DROP CONSTRAINT ck_job_ended,
            DROP COLUMN stop_requested, DROP COLUMN template, DROP COLUMN cpu, DROP COLUMN memory_mb,
            DROP COLUMN spec_name, DROP COLUMN spec_id, DROP COLUMN pool_id,
            ADD CONSTRAINT compute_job_kind_check CHECK (kind='prime_count'),
            ADD CONSTRAINT compute_job_state_check CHECK (state IN ('accepted','running','succeeded','failed')),
            ADD CONSTRAINT compute_job_check1 CHECK ((state IN ('succeeded','failed')) = (ended_at IS NOT NULL));
        DROP TABLE compute_spec, compute_pool
    """)
