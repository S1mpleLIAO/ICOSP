"""Use libpq settings supplied by the deployment environment."""
from sqlalchemy import create_engine

engine = create_engine("postgresql+psycopg://", pool_pre_ping=True)
