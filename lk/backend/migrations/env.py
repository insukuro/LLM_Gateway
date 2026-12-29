from alembic import context
from app.core.settings import DatabaseSettings
from sqlalchemy import create_engine
from sqlalchemy.engine import Connection


def migrate(conn: Connection) -> None:
    context.configure(connection=conn)
    context.run_migrations()


# При восстановлении используем только переданное соединение с копией.
connection = context.config.attributes.get("connection")
if connection is not None:
    migrate(connection)
else:
    engine = create_engine(str(DatabaseSettings().database_url), hide_parameters=True)
    with engine.begin() as conn:
        migrate(conn)
