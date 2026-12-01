"""Reusable Agent skills, private documents and draft bindings."""
from alembic import op

revision = "0015_agent_materials"
down_revision = "0014_agent_config"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE agent_material (
            id varchar(64) PRIMARY KEY,
            kind text NOT NULL CHECK (kind IN ('skills','files')),
            owner_id varchar(64) REFERENCES platform_user ON DELETE CASCADE,
            scope text NOT NULL CHECK (scope IN ('private','shared')),
            name varchar(255) NOT NULL, description varchar(1000) NOT NULL DEFAULT '',
            filename varchar(255) NOT NULL, content text,
            upload_id varchar(64) UNIQUE REFERENCES kb_upload DEFERRABLE INITIALLY DEFERRED,
            created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
            CHECK ((scope='shared')=(owner_id IS NULL)),
            CHECK (kind='skills' OR scope='private'),
            CHECK ((content IS NULL)=(upload_id IS NOT NULL)),
            CHECK (kind='files' OR upload_id IS NULL)
        );
        CREATE INDEX agent_material_owner ON agent_material(kind,owner_id);
        CREATE TABLE agent_app_material (
            app_id varchar(32) NOT NULL REFERENCES agent_app ON DELETE CASCADE,
            material_id varchar(64) NOT NULL REFERENCES agent_material DEFERRABLE INITIALLY DEFERRED,
            PRIMARY KEY (app_id,material_id)
        );
        CREATE INDEX agent_app_material_usage ON agent_app_material(material_id);
    """)


def downgrade():
    op.execute("""
        LOCK TABLE agent_material,agent_app_material IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS (SELECT FROM agent_material) THEN
                RAISE EXCEPTION 'Archive Agent materials before downgrade';
            END IF;
        END $$;
        DROP TABLE agent_app_material,agent_material;
    """)
