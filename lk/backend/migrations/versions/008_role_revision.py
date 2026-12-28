"""Версия списка ролей и поиск исключений по пользователю и его ролям."""

from alembic import op

revision = "008"
down_revision = "007"


def upgrade() -> None:
    # Сохраняем ETag, выданный до обновления приложения.
    op.execute("""
        ALTER TABLE rbac_revision ADD COLUMN roles_version bigint;
        UPDATE rbac_revision SET roles_version = version;
        ALTER TABLE rbac_revision ALTER COLUMN roles_version SET NOT NULL;
        CREATE INDEX overrides_subject ON resource_overrides (subject_type, subject_id);
    """)


def downgrade() -> None:
    op.execute("""
        DROP INDEX overrides_subject;
        ALTER TABLE rbac_revision DROP COLUMN roles_version;
    """)
