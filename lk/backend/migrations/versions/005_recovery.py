"""Версия подписи команды, строковые цели аудита и очередь удалений."""

from alembic import op

revision = "005"
down_revision = "004"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE audit_log ALTER COLUMN target_id TYPE text USING target_id::text;
        ALTER TABLE requests ADD COLUMN payload_hmac_version integer NOT NULL
            DEFAULT 1 CHECK (payload_hmac_version > 0);

        CREATE TABLE deletion_journal (
            singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            initialized boolean NOT NULL DEFAULT false
        );
        INSERT INTO deletion_journal DEFAULT VALUES;
        CREATE TABLE pending_deletions (
            kind text NOT NULL CHECK (kind IN ('chat', 'file')),
            object_id uuid NOT NULL,
            PRIMARY KEY (kind, object_id)
        );
        INSERT INTO pending_deletions SELECT 'chat', id FROM chats WHERE deleted_at IS NOT NULL;

        -- В очередь попадают только зафиксированные удаления, включая очистку по сроку.
        CREATE FUNCTION public.queue_deletion() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            INSERT INTO public.pending_deletions VALUES (TG_ARGV[0], OLD.id)
            ON CONFLICT DO NOTHING;
            RETURN NULL;
        END $$;
        CREATE TRIGGER chat_deleted AFTER UPDATE OF deleted_at ON chats
            FOR EACH ROW WHEN (OLD.deleted_at IS NULL AND NEW.deleted_at IS NOT NULL)
            EXECUTE FUNCTION public.queue_deletion('chat');
        CREATE TRIGGER file_deleted AFTER DELETE ON attachments
            FOR EACH ROW EXECUTE FUNCTION public.queue_deletion('file');

        DO $$ BEGIN
            IF EXISTS (SELECT FROM pg_roles WHERE rolname='lk_app') THEN
                GRANT SELECT, UPDATE(initialized) ON deletion_journal TO lk_app;
                GRANT SELECT, DELETE ON pending_deletions TO lk_app;
            END IF;
        END $$;
    """)


def downgrade() -> None:
    # Не подменяем строковые идентификаторы моделей при откате.
    op.execute("""
        ALTER TABLE audit_log ALTER COLUMN target_id TYPE uuid USING target_id::uuid;
        ALTER TABLE requests DROP COLUMN payload_hmac_version;
        DROP TRIGGER chat_deleted ON chats;
        DROP TRIGGER file_deleted ON attachments;
        DROP FUNCTION public.queue_deletion();
        DROP TABLE pending_deletions, deletion_journal;
    """)
