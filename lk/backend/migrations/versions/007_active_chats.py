"""Срок доступа к чату не зависит от расписания фоновой очистки."""

from alembic import op

revision = "007"
down_revision = "006"


def upgrade() -> None:
    op.execute("""
        CREATE VIEW active_chats WITH (security_invoker = true) AS
            SELECT id, owner_id, title, created_at, updated_at
            FROM chats
            WHERE deleted_at IS NULL
              AND created_at > statement_timestamp() - interval '30 days';

        DO $$ BEGIN
            IF EXISTS (SELECT FROM pg_roles WHERE rolname='lk_app') THEN
                -- UPDATE нужен для блокировки строки через SELECT FOR UPDATE.
                GRANT SELECT, UPDATE(title) ON active_chats TO lk_app;
            END IF;
        END $$;
    """)


def downgrade() -> None:
    op.execute("DROP VIEW active_chats")
