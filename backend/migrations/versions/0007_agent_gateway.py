"""Local text preview service, endpoint settings, access grants and invocation history."""
from alembic import op

revision = "0007_agent_gateway"
down_revision = "0006_resource_catalog"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE gateway_model (
            id varchar(64) PRIMARY KEY, name varchar(80) NOT NULL,
            limit_per_minute integer NOT NULL CHECK (limit_per_minute BETWEEN 1 AND 600),
            last_endpoint_id varchar(64)
        );
        CREATE TABLE gateway_endpoint (
            id varchar(64) PRIMARY KEY, target_version_id varchar(64) NOT NULL REFERENCES gateway_model(id),
            name varchar(80) NOT NULL, enabled boolean NOT NULL DEFAULT true
        );
        INSERT INTO gateway_model(id,name,limit_per_minute) VALUES ('text-preview-v1','本地文本统计',30);
        INSERT INTO gateway_endpoint(id,target_version_id,name) VALUES
            ('text-local-a','text-preview-v1','本地端点 A'), ('text-local-b','text-preview-v1','本地端点 B');
        CREATE TABLE gateway_grant (
            target_version_id varchar(64) NOT NULL REFERENCES gateway_model(id),
            user_id varchar(64) NOT NULL REFERENCES platform_user(id) ON DELETE CASCADE,
            enabled boolean NOT NULL, PRIMARY KEY(target_version_id,user_id)
        );
        CREATE TABLE gateway_invocation (
            call_id varchar(32) PRIMARY KEY, owner_id varchar(64) NOT NULL REFERENCES platform_user(id) ON DELETE CASCADE,
            target_version_id varchar(64) NOT NULL,
            created_at timestamptz NOT NULL, elapsed_ms integer NOT NULL CHECK (elapsed_ms >= 0),
            status varchar(16) NOT NULL CHECK (status IN ('succeeded','denied')), error_code varchar(64),
            endpoint_id varchar(64) REFERENCES gateway_endpoint(id), result_text text,
            request_key varchar(128), input_digest char(64),
            CHECK ((status='succeeded') = (error_code IS NULL)),
            CHECK ((status='succeeded') = (endpoint_id IS NOT NULL)),
            CHECK ((status='succeeded') = (result_text IS NOT NULL)),
            CHECK ((request_key IS NULL) = (input_digest IS NULL)),
            CHECK (request_key IS NULL OR status='succeeded')
        );
        CREATE UNIQUE INDEX uq_gateway_request ON gateway_invocation(owner_id,request_key) WHERE request_key IS NOT NULL;
        CREATE INDEX ix_gateway_history ON gateway_invocation(owner_id,created_at DESC,call_id DESC);
        CREATE INDEX ix_gateway_window ON gateway_invocation(owner_id,target_version_id,created_at)
            WHERE status='succeeded'
    """)


def downgrade():
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM gateway_invocation) OR EXISTS (SELECT FROM gateway_grant) OR
               EXISTS (SELECT FROM gateway_model WHERE limit_per_minute <> 30) OR
               EXISTS (SELECT FROM gateway_endpoint WHERE NOT enabled) THEN
                RAISE EXCEPTION 'Archive gateway history and settings before downgrade';
            END IF;
        END $$;
        DROP TABLE gateway_invocation, gateway_grant, gateway_endpoint, gateway_model
    """)
