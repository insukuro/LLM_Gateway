"""Очистка по серверному времени без выдачи приложению права DELETE на аудит."""

from alembic import op

revision = "004"
down_revision = "003"


def upgrade() -> None:
    op.execute("""
        CREATE INDEX audit_history ON audit_log(occurred_at DESC, id DESC);
        CREATE INDEX chat_retention ON chats(created_at) WHERE deleted_at IS NULL;
        CREATE INDEX attachment_retention ON attachments(expires_at);
        CREATE INDEX usage_time ON usage_records(occurred_at);

        CREATE FUNCTION public.expire_lk_data() RETURNS void
        LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp
        AS $$
        DECLARE
            expired uuid[];
            cutoff timestamptz := current_timestamp - interval '90 days';
        BEGIN
            -- Форсировать другую дату через аргументы вызывающая роль не может.
            PERFORM version FROM public.rbac_revision FOR UPDATE;
            SELECT array_agg(id) INTO expired FROM (
                SELECT c.id FROM public.chats c
                WHERE c.deleted_at IS NULL
                  AND c.created_at <= current_timestamp - interval '30 days'
                  AND NOT EXISTS (
                      SELECT FROM public.requests r
                      WHERE r.chat_id=c.id AND r.delivery_state='pending'
                  )
                FOR UPDATE SKIP LOCKED
            ) AS stale;

            IF expired IS NOT NULL THEN
                DELETE FROM public.messages WHERE chat_id=ANY(expired);
                DELETE FROM public.attachments WHERE chat_id=ANY(expired);
                UPDATE public.requests SET snapshot=NULL, result=NULL WHERE chat_id=ANY(expired);
                UPDATE public.chats SET title='', deleted_at=current_timestamp WHERE id=ANY(expired);
                DELETE FROM public.resource_overrides
                    WHERE scope_type='chat' AND scope_id=ANY(expired::text[]);
                UPDATE public.rbac_revision SET version=version+1;
            END IF;

            DELETE FROM public.attachments a
                WHERE expires_at<=current_timestamp AND NOT EXISTS (
                    SELECT FROM public.request_attachments ra
                    JOIN public.requests r USING(request_id)
                    WHERE ra.attachment_id=a.id AND r.delivery_state='pending'
                );
            DELETE FROM public.usage_records WHERE occurred_at<=cutoff;
            DELETE FROM public.incidents WHERE occurred_at<=cutoff;
            DELETE FROM public.audit_log WHERE occurred_at<=cutoff;
            DELETE FROM public.event_dlq WHERE received_at<=current_timestamp - interval '7 days';
        END $$;

        REVOKE ALL ON FUNCTION public.expire_lk_data() FROM PUBLIC;
        DO $$ BEGIN
            IF EXISTS (SELECT FROM pg_roles WHERE rolname='lk_app') THEN
                GRANT EXECUTE ON FUNCTION public.expire_lk_data() TO lk_app;
            END IF;
        END $$;
    """)


def downgrade() -> None:
    op.execute("""
        DROP FUNCTION public.expire_lk_data();
        DROP INDEX audit_history, chat_retention, attachment_retention, usage_time;
    """)
