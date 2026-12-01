"""Create a username-only platform administrator from the trusted operator shell."""
import argparse
from getpass import getpass
from uuid import uuid4

from sqlalchemy import text

from icosp.core.db import engine
from icosp.modules.identity.credentials import passwords
from icosp.modules.identity.schemas import USERNAME


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("username")
    username = parser.parse_args().username.lower()
    if not USERNAME.fullmatch(username):
        parser.error("Username must contain 3-32 letters, digits or underscores.")
    password = getpass("Initial password: ")
    if not 1 <= len(password) <= 128 or password != getpass("Confirm password: "):
        parser.error("Password is empty, exceeds 128 characters, or confirmation did not match.")
    password_hash = passwords.hash(password)
    user_id = uuid4().hex
    with engine.begin() as conn:
        if conn.execute(text("SELECT current_database(), current_user")).one() != ("icosp", "icosp"):
            parser.error("Connect to the icosp database as the icosp role.")
        created = conn.execute(text("""
            INSERT INTO platform_user (id, issuer, external_subject, login_name, display_name)
            VALUES (:id, 'local', :id, :name, :name)
            ON CONFLICT DO NOTHING RETURNING id
        """), {"id": user_id, "name": username}).scalar_one_or_none()
        if created is None:
            parser.error("Username already exists; existing credentials and permissions were preserved.")
        conn.execute(text("""
            INSERT INTO local_credential (user_id, password_hash) VALUES (:id, :hash)
        """), {"id": user_id, "hash": password_hash})
        conn.execute(text("INSERT INTO user_profile (user_id) VALUES (:id)"), {"id": user_id})
        role_id = conn.execute(text("""
            SELECT id FROM platform_role WHERE scope='platform' AND code='superadmin' AND enabled
            FOR SHARE
        """)).scalar_one()
        conn.execute(text("""
            INSERT INTO platform_user_role (user_id, role_id) VALUES (:id,:role)
        """), {"id": user_id, "role": role_id})
    print(f"Created ICOSP platform administrator {username}.")


if __name__ == "__main__":
    main()
