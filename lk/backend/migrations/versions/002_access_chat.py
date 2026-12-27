"""Access policies, history and durable delivery queue."""

from alembic import op

revision = "002"
down_revision = "001"


def upgrade() -> None:
    op.execute("""
    ALTER TABLE roles DROP CONSTRAINT roles_position_key,
      ADD CONSTRAINT roles_position_key UNIQUE(position) DEFERRABLE INITIALLY IMMEDIATE;
    CREATE TABLE rbac_revision(singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton), version bigint NOT NULL);
    INSERT INTO rbac_revision(version) VALUES(1);
    CREATE TABLE resource_overrides(
        scope_type text NOT NULL CHECK(scope_type IN ('chat','model')), scope_id text NOT NULL,
        subject_type text NOT NULL CHECK(subject_type IN ('role','user')), subject_id uuid NOT NULL,
        permission_key text NOT NULL, effect text NOT NULL CHECK(effect IN ('allow','deny')),
        PRIMARY KEY(scope_type,scope_id,subject_type,subject_id,permission_key)
    );
    CREATE TABLE requests(
        request_id text PRIMARY KEY, user_id uuid NOT NULL REFERENCES users, chat_id uuid NOT NULL REFERENCES chats,
        client_payload_hmac text NOT NULL, router_request_id uuid NOT NULL UNIQUE,
        snapshot jsonb, result jsonb, model_id text, safe_error text,
        processing_state text NOT NULL DEFAULT 'pending', delivery_state text NOT NULL DEFAULT 'pending',
        lease_until timestamptz NOT NULL DEFAULT now(), generation bigint NOT NULL DEFAULT 0,
        first_sent_at timestamptz, accepted boolean NOT NULL DEFAULT false,
        created_at timestamptz NOT NULL DEFAULT now(), terminal_at timestamptz
    );
    CREATE UNIQUE INDEX one_active ON requests(chat_id) WHERE delivery_state='pending';
    CREATE INDEX due ON requests(lease_until) WHERE delivery_state='pending';
    CREATE INDEX chat_requests ON requests(chat_id);
    CREATE TABLE messages(
        id uuid PRIMARY KEY, chat_id uuid NOT NULL REFERENCES chats, request_id text NOT NULL REFERENCES requests,
        role text NOT NULL CHECK(role IN ('user','assistant')),content text NOT NULL,seq bigint NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(chat_id,seq), UNIQUE(request_id,role)
    );
    CREATE TABLE demo_usage(user_id uuid PRIMARY KEY REFERENCES users, used_chars integer NOT NULL CHECK(used_chars BETWEEN 0 AND 100000));
    UPDATE audit_log SET outcome='allowed' WHERE outcome='success';
    DO $$ BEGIN
      IF EXISTS(SELECT FROM pg_roles WHERE rolname='lk_app') THEN
        GRANT INSERT,UPDATE(active,authz_version) ON users TO lk_app;
        GRANT INSERT,DELETE,UPDATE ON roles,role_permissions,user_roles TO lk_app;
        GRANT SELECT,UPDATE ON rbac_revision TO lk_app;
        GRANT SELECT,INSERT,DELETE ON resource_overrides,messages TO lk_app;
        GRANT SELECT,INSERT,UPDATE ON requests,demo_usage TO lk_app;
        GRANT UPDATE ON chats TO lk_app;
        GRANT SELECT ON audit_log TO lk_app;
      END IF;
    END $$;
    """)


def downgrade() -> None:
    op.execute("""
    DROP TABLE demo_usage,messages,requests,resource_overrides,rbac_revision;
    ALTER TABLE roles DROP CONSTRAINT roles_position_key, ADD UNIQUE(position);
    DO $$ BEGIN
      IF EXISTS(SELECT FROM pg_roles WHERE rolname='lk_app') THEN
        REVOKE INSERT,UPDATE(active) ON users FROM lk_app;
        REVOKE INSERT,DELETE,UPDATE ON roles,role_permissions,user_roles FROM lk_app;
        REVOKE UPDATE ON chats FROM lk_app;
        REVOKE SELECT ON audit_log FROM lk_app;
      END IF;
    END $$;
    """)
