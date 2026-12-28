from alembic import context
from app.core.settings import DatabaseSettings
from sqlalchemy import create_engine

engine = create_engine(str(DatabaseSettings().database_url), hide_parameters=True)
with engine.begin() as conn:
    context.configure(connection=conn)
    context.run_migrations()
