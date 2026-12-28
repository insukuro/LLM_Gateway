"""Отличаем отказ Router от обрыва связи даже после перезапуска."""

from alembic import op

revision = "006"
down_revision = "005"


def upgrade() -> None:
    op.execute(
        "ALTER TABLE requests ADD COLUMN submit_rejected boolean NOT NULL DEFAULT false"
    )
    # Событие могло подтвердить выполнение раньше, чем worker получил ответ.
    op.execute("""
        UPDATE requests SET accepted=true
        WHERE delivery_state='pending' AND processing_state <> 'pending'
    """)


def downgrade() -> None:
    op.execute("ALTER TABLE requests DROP COLUMN submit_rejected")
