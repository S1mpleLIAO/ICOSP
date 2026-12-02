"""Keep uploaded body drawings and optional parameter tables with their first version."""
from alembic import op

revision = "0026_robotics_body_files"
down_revision = "0025_robotics_body_draft"
branch_labels = depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE robotics_body_files (
            version_id text PRIMARY KEY REFERENCES robotics_body_draft(id) ON DELETE CASCADE,
            mime text NOT NULL, drawing bytea NOT NULL, sheet bytea
        )
    """)


def downgrade():
    op.execute("DROP TABLE robotics_body_files")
