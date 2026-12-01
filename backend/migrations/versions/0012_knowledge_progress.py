"""Persist current build progress without exposing a partially indexed document."""
from alembic import op

revision = "0012_knowledge_progress"
down_revision = "0011_model_endpoints"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE kb_document
            ADD COLUMN processed_chunks integer NOT NULL DEFAULT 0 CHECK (processed_chunks >= 0),
            ADD COLUMN total_chunks integer CHECK (total_chunks >= processed_chunks);
        UPDATE kb_document SET processed_chunks=chunk_count,total_chunks=chunk_count WHERE status='ready';
    """)


def downgrade():
    op.execute("ALTER TABLE kb_document DROP COLUMN processed_chunks,DROP COLUMN total_chunks")
