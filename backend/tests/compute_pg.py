"""Create a private migrated compute schema with two authenticated test accounts."""
import os
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
import psycopg
import pytest
from sqlalchemy import create_engine

from icosp.core import db as project_db
from icosp.modules.identity.auth import digest


@pytest.fixture(scope="module")
def compute_schema():
    if os.getenv("ICOSP_RUN_LIVE_TESTS") != "1":
        pytest.skip("requires ICOSP PostgreSQL")
    name = "compute_lifecycle_qa_" + uuid4().hex
    with psycopg.connect(autocommit=True) as control:
        assert control.execute("SELECT current_database(),current_user,inet_server_port()").fetchone() == (
            "icosp", "icosp", 55435)
        control.execute(f"CREATE SCHEMA {name}")
        isolated = create_engine(project_db.engine.url, connect_args={"options": "-c search_path=" + name})
        try:
            with pytest.MonkeyPatch.context() as patch:
                patch.setattr(project_db, "engine", isolated)
                cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
                command.upgrade(cfg, "0026_robotics_body_files")
                with psycopg.connect(options="-c search_path=" + name) as conn:
                    for owner in ("alpha", "bravo"):
                        conn.execute("""INSERT INTO platform_user(id,issuer,external_subject,login_name,display_name)
                                        VALUES (%s,'local',%s,%s,%s)""", (owner, owner, owner, owner))
                        conn.execute("INSERT INTO local_credential(user_id,password_hash) VALUES (%s,'test')", (owner,))
                        conn.execute("""INSERT INTO login_session (id,user_id,token_digest,issued_rev,expires_at)
                                        VALUES (%s,%s,%s,1,now()+interval '1 day')""",
                                     (owner, owner, digest("loc_" + owner)))
                    conn.execute("""INSERT INTO compute_job(id,name,owner_id,submit_key,kind,template,input_limit,state,started_at)
                                    VALUES ('legacy','旧容器','alpha','legacy','container','container',100000,'running',
                                            now()-interval '2 years')""")
                command.upgrade(cfg, "0027_compute_lifecycle")
                with psycopg.connect(options="-c search_path=" + name) as conn:
                    assert conn.execute("SELECT state,expires_at,lease_unit FROM compute_job").fetchone() == (
                        "running", None, None)
                    conn.execute("DELETE FROM compute_job WHERE id='legacy'")
                yield name, isolated
        finally:
            isolated.dispose()
            control.execute(f"DROP SCHEMA {name} CASCADE")
