"""Local registration, credentials, profiles, sessions and shared rate counters."""
from alembic import op

revision = "0001_identity"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE platform_user (
            id varchar(64) PRIMARY KEY,
            issuer varchar(128) NOT NULL,
            external_subject varchar(128) NOT NULL,
            login_name varchar(128) NOT NULL,
            display_name varchar(80) NOT NULL,
            enabled boolean NOT NULL DEFAULT true,
            last_seen_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (issuer, external_subject),
            CHECK (issuer <> 'local' OR login_name ~ '^[a-z0-9_]{3,32}$')
        )
    """)
    op.execute("CREATE UNIQUE INDEX uq_local_login ON platform_user(login_name) WHERE issuer='local'")
    op.execute("""
        CREATE TABLE local_credential (
            user_id varchar(64) PRIMARY KEY REFERENCES platform_user(id) ON DELETE CASCADE,
            email_key varchar(254) NOT NULL UNIQUE,
            email_verified_at timestamptz NOT NULL DEFAULT now(),
            password_hash varchar(255) NOT NULL,
            credential_rev bigint NOT NULL DEFAULT 1 CHECK (credential_rev > 0),
            password_changed_at timestamptz NOT NULL DEFAULT now(),
            created_at timestamptz NOT NULL DEFAULT now()
        )
    """)
    op.execute("""
        CREATE TABLE user_profile (
            user_id varchar(64) PRIMARY KEY REFERENCES platform_user(id) ON DELETE CASCADE,
            full_name varchar(80), phone varchar(32), organization varchar(128),
            department varchar(128), avatar_ref varchar(512),
            profile_rev bigint NOT NULL DEFAULT 1 CHECK (profile_rev > 0),
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now()
        )
    """)
    op.execute("""
        CREATE TABLE auth_challenge (
            id varchar(64) PRIMARY KEY,
            purpose varchar(16) NOT NULL CHECK (purpose IN ('register','reset')),
            email_key varchar(254) NOT NULL,
            user_id varchar(64) REFERENCES platform_user(id) ON DELETE CASCADE,
            issued_rev bigint, token_digest char(64) NOT NULL UNIQUE,
            created_at timestamptz NOT NULL DEFAULT now(),
            expires_at timestamptz NOT NULL, used_at timestamptz, revoked_at timestamptz,
            CHECK (expires_at > created_at)
        )
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_active_challenge ON auth_challenge(purpose,email_key)
        WHERE used_at IS NULL AND revoked_at IS NULL
    """)
    op.execute("""
        CREATE TABLE login_session (
            id varchar(64) PRIMARY KEY, user_id varchar(64) NOT NULL REFERENCES platform_user(id) ON DELETE CASCADE,
            token_digest char(64) NOT NULL UNIQUE, issued_rev bigint NOT NULL,
            issued_at timestamptz NOT NULL DEFAULT now(), expires_at timestamptz NOT NULL, revoked_at timestamptz,
            CHECK (expires_at > issued_at)
        )
    """)
    op.execute("CREATE INDEX ix_login_session_user ON login_session(user_id,revoked_at)")
    op.execute("""
        CREATE TABLE auth_rate_limit (
            bucket_key varchar(80) PRIMARY KEY, window_start timestamptz NOT NULL, hits integer NOT NULL CHECK (hits >= 0)
        )
    """)


def downgrade():
    for table in ("auth_rate_limit", "login_session", "auth_challenge", "user_profile", "local_credential", "platform_user"):
        op.drop_table(table)
