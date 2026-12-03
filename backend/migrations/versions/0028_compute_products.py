"""Describe product hardware and record requested catalog images."""
from alembic import op

revision = "0028_compute_products"
down_revision = "0027_compute_lifecycle"
branch_labels = depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE compute_pool ADD COLUMN gpu_count integer NOT NULL DEFAULT 0 CHECK (gpu_count BETWEEN 0 AND 1024),
            ADD COLUMN gpu_model varchar(80) NOT NULL DEFAULT '',
            ADD CHECK (gpu_count > 0 OR gpu_model = '');
        ALTER TABLE compute_spec ADD COLUMN gpu_count integer NOT NULL DEFAULT 0 CHECK (gpu_count BETWEEN 0 AND 1024),
            ADD COLUMN cpu_type varchar(80) NOT NULL DEFAULT '通用 CPU',
            ADD COLUMN memory_type varchar(80) NOT NULL DEFAULT '系统内存',
            ADD COLUMN scenario varchar(80) NOT NULL DEFAULT '通用计算';
        CREATE TABLE compute_image (
            tag varchar(64) PRIMARY KEY, family varchar(32) NOT NULL, version varchar(32) NOT NULL,
            enabled boolean NOT NULL DEFAULT true
        );
        INSERT INTO compute_image(tag,family,version) VALUES
            ('ubuntu:22.04','Ubuntu','22.04'),('ubuntu:24.04','Ubuntu','24.04'),('centos:7','CentOS','7');
        ALTER TABLE compute_job ADD COLUMN requested_image varchar(64) REFERENCES compute_image(tag),
            ADD COLUMN product_details jsonb;
        INSERT INTO compute_pool(id,name,cpu,memory_mb,enabled,gpu_count,gpu_model)
            VALUES ('gpu-catalog','GPU 示例池（未接入）',32,131072,true,4,'通用 GPU');
        INSERT INTO compute_spec(id,pool_id,name,cpu,memory_mb,gpu_count,scenario) VALUES
            ('gpu-single','gpu-catalog','GPU 单卡型',8,32768,1,'模型推理'),
            ('gpu-dual','gpu-catalog','GPU 双卡型',16,65536,2,'模型训练');
        INSERT INTO compute_spec(id,pool_id,name,cpu,memory_mb)
            SELECT 'local-memory','local','CPU 内存型',1,256 FROM compute_pool
            WHERE id='local' AND cpu>=1 AND memory_mb>=256
            ON CONFLICT DO NOTHING;
    """)


def downgrade():
    op.execute("""
        DELETE FROM compute_spec WHERE id IN ('gpu-single','gpu-dual','local-memory');
        DELETE FROM compute_pool WHERE id='gpu-catalog';
        ALTER TABLE compute_job DROP COLUMN requested_image, DROP COLUMN product_details;
        DROP TABLE compute_image;
        ALTER TABLE compute_spec DROP COLUMN gpu_count, DROP COLUMN cpu_type, DROP COLUMN memory_type, DROP COLUMN scenario;
        ALTER TABLE compute_pool DROP COLUMN gpu_count, DROP COLUMN gpu_model;
    """)
