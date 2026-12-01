"""Private knowledge bases with generation-consistent vector and text retrieval."""
from alembic import op

revision = "0010_knowledge"
down_revision = "0009_model_registry"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE kb_upload (
            id varchar(64) PRIMARY KEY,
            owner_id varchar(64) NOT NULL REFERENCES platform_user ON DELETE CASCADE,
            filename varchar(255) NOT NULL, original bytea NOT NULL, sections jsonb,
            status text NOT NULL CHECK (status IN ('queued','parsing','ready','failed')),
            error text, task_id text, created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE TABLE knowledge_base (
            id varchar(64) PRIMARY KEY,
            owner_id varchar(64) NOT NULL REFERENCES platform_user ON DELETE CASCADE,
            name varchar(80) NOT NULL, description varchar(1000) NOT NULL DEFAULT '',
            model_id varchar(64) REFERENCES asset_model, pending_model_id varchar(64) REFERENCES asset_model,
            generation varchar(64) NOT NULL,
            reindex_status text CHECK (reindex_status IN ('queued','indexing','failed')),
            reindex_error text, pending_mode text CHECK (pending_mode IN ('vector','fulltext','hybrid')),
            separator varchar(64) NOT NULL DEFAULT E'\\n\\n' CHECK(length(separator)>0),
            normalize_whitespace boolean NOT NULL DEFAULT true, remove_urls_emails boolean NOT NULL DEFAULT false,
            chunk_size integer NOT NULL CHECK (chunk_size BETWEEN 100 AND 4000),
            chunk_overlap integer NOT NULL CHECK (chunk_overlap BETWEEN 0 AND 1000 AND chunk_overlap < chunk_size),
            mode text NOT NULL CHECK (mode IN ('vector','fulltext','hybrid')),
            top_k integer NOT NULL CHECK (top_k BETWEEN 1 AND 50),
            score_threshold double precision CHECK (score_threshold BETWEEN 0 AND 1),
            semantic_weight double precision NOT NULL CHECK (semantic_weight BETWEEN 0 AND 1),
            created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX kb_owner ON knowledge_base(owner_id,updated_at);
        CREATE TABLE kb_document (
            id varchar(64) PRIMARY KEY, kb_id varchar(64) NOT NULL REFERENCES knowledge_base ON DELETE CASCADE,
            upload_id varchar(64) NOT NULL UNIQUE REFERENCES kb_upload ON DELETE CASCADE,
            separator varchar(64) NOT NULL DEFAULT E'\\n\\n' CHECK(length(separator)>0),
            normalize_whitespace boolean NOT NULL DEFAULT true, remove_urls_emails boolean NOT NULL DEFAULT false,
            chunk_size integer NOT NULL, chunk_overlap integer NOT NULL,
            status text NOT NULL CHECK (status IN ('queued','indexing','ready','failed')), error text,
            enabled boolean NOT NULL DEFAULT true, chunk_count integer NOT NULL DEFAULT 0,
            created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX kb_document_kb ON kb_document(kb_id);
        CREATE TABLE kb_chunk (
            document_id varchar(64) NOT NULL REFERENCES kb_document ON DELETE CASCADE,
            generation varchar(64) NOT NULL, position integer NOT NULL,
            content text NOT NULL, chapter text NOT NULL, page integer,
            terms tsvector NOT NULL, embedding public.vector,
            PRIMARY KEY(document_id,generation,position)
        );
        CREATE INDEX kb_chunk_terms ON kb_chunk USING gin(terms);
    """)


def downgrade():
    op.execute("""
        LOCK TABLE knowledge_base,kb_upload IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS (SELECT FROM knowledge_base) OR EXISTS (SELECT FROM kb_upload) THEN
                RAISE EXCEPTION 'Archive knowledge bases and uploaded documents before downgrade';
            END IF;
        END $$;
        DROP TABLE kb_chunk,kb_document,knowledge_base,kb_upload
    """)
