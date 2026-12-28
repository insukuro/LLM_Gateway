"""Подтверждения Redis, которые нужно завершить после перезапуска."""

from alembic import op

revision = "009"
down_revision = "008"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE pending_event_ack (
            stream_id text PRIMARY KEY,
            consumer_group text NOT NULL
        );
        DO $$ BEGIN
            IF EXISTS (SELECT FROM pg_roles WHERE rolname='lk_app') THEN
                GRANT SELECT, INSERT, DELETE ON pending_event_ack TO lk_app;
            END IF;
        END $$;
    """)


def downgrade() -> None:
    op.execute("DROP TABLE pending_event_ack")
