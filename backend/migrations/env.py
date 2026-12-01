import os

from alembic import context
from sqlalchemy import text

from icosp.core.db import engine

if context.is_offline_mode():
    context.configure(url="postgresql+psycopg://", literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    with engine.begin() as connection:
        target = connection.execute(
            text("select current_database(), current_user, inet_server_port()")
        ).one()
        if tuple(target) != ("icosp", "icosp", int(os.environ["PGPORT"])):
            raise RuntimeError("Migration target must be the configured ICOSP database and role")
        connection.execute(text("select pg_advisory_xact_lock(hashtext('icosp.schema.migrations'))"))
        context.configure(connection=connection)
        context.run_migrations()
