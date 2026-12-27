"""Вложения, учёт запросов и журнал доставки событий."""

from alembic import op

revision = "003"
down_revision = "002"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE attachments (
            id uuid PRIMARY KEY,
            chat_id uuid NOT NULL REFERENCES chats,
            owner_id uuid NOT NULL REFERENCES users,
            original_filename text NOT NULL,
            internal_path text NOT NULL,
            media_type text NOT NULL,
            size integer NOT NULL,
            state text NOT NULL DEFAULT 'pending',
            generation integer NOT NULL DEFAULT 0,
            lease_until timestamptz NOT NULL DEFAULT now(),
            extracted_text text,
            error_code text,
            expires_at timestamptz NOT NULL DEFAULT now() + interval '30 days'
        );
        CREATE INDEX attachments_pending ON attachments(lease_until) WHERE state='pending';
        CREATE INDEX attachments_chat ON attachments(chat_id);
        CREATE TABLE request_attachments (
            request_id text REFERENCES requests,
            attachment_id uuid REFERENCES attachments ON DELETE CASCADE,
            PRIMARY KEY(request_id, attachment_id)
        );
        CREATE TABLE event_inbox (
            event_id uuid PRIMARY KEY,
            event_type text NOT NULL,
            received_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE TABLE event_ack (
            stream_id text PRIMARY KEY,
            consumer_group text NOT NULL,
            acked_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE TABLE event_dlq (
            stream_id text PRIMARY KEY,
            error_code text NOT NULL,
            received_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE TABLE usage_records (
            request_id text PRIMARY KEY,
            user_id uuid NOT NULL,
            chat_id uuid NOT NULL,
            model_id text,
            status text NOT NULL,
            input_tokens bigint,
            output_tokens bigint,
            provider_outcome text NOT NULL,
            occurred_at timestamptz NOT NULL
        );
        CREATE INDEX usage_user ON usage_records(user_id, occurred_at);
        CREATE INDEX usage_chat ON usage_records(chat_id, occurred_at);
        CREATE TABLE incidents (
            event_id uuid PRIMARY KEY,
            request_id text UNIQUE NOT NULL,
            user_id uuid NOT NULL,
            chat_id uuid NOT NULL,
            verdict text NOT NULL,
            entity_counts jsonb NOT NULL,
            policy_ids jsonb NOT NULL,
            occurred_at timestamptz NOT NULL
        );
        CREATE INDEX incidents_time ON incidents(occurred_at);
        DO $$ BEGIN
            IF EXISTS (SELECT FROM pg_roles WHERE rolname='lk_app') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON attachments TO lk_app;
                GRANT SELECT, INSERT ON request_attachments, event_inbox, event_ack,
                    event_dlq, usage_records, incidents TO lk_app;
            END IF;
        END $$;
    """)


def downgrade() -> None:
    op.execute("""
        DROP TABLE request_attachments, attachments, event_inbox, event_ack,
            event_dlq, usage_records, incidents;
    """)
