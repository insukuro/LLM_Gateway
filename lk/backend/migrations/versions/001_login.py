"""Initial accounts and private chats."""

from alembic import op

revision = "001"
down_revision = None


def upgrade() -> None:
    op.execute("""
    CREATE TABLE users (
      id uuid PRIMARY KEY, username text UNIQUE NOT NULL, password_hash text NOT NULL,
      active boolean NOT NULL DEFAULT true, must_change_password boolean NOT NULL DEFAULT true,
      authz_version bigint NOT NULL DEFAULT 1, created_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE TABLE roles (
      id uuid PRIMARY KEY, name text NOT NULL UNIQUE, position integer UNIQUE NOT NULL,
      protected boolean NOT NULL, version bigint NOT NULL DEFAULT 1
    );
    CREATE TABLE user_roles (
      user_id uuid REFERENCES users, role_id uuid REFERENCES roles, PRIMARY KEY(user_id,role_id)
    );
    CREATE TABLE role_permissions (
      role_id uuid REFERENCES roles, permission_key text NOT NULL,
      effect text NOT NULL CHECK(effect IN ('allow','deny')), PRIMARY KEY(role_id,permission_key)
    );
    CREATE TABLE audit_log (
      id uuid PRIMARY KEY, actor_id uuid NOT NULL REFERENCES users, action text NOT NULL,
      target_id uuid NOT NULL, outcome text NOT NULL, reason_code text,
      occurred_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE TABLE chats (
      id uuid PRIMARY KEY, owner_id uuid NOT NULL REFERENCES users, title text NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
      deleted_at timestamptz
    );
    CREATE INDEX chats_owner ON chats(owner_id,updated_at);
    DO $$ BEGIN
      IF EXISTS(SELECT FROM pg_roles WHERE rolname='lk_app') THEN
        GRANT SELECT ON users,roles,user_roles,role_permissions,chats TO lk_app;
        GRANT UPDATE(password_hash,must_change_password,authz_version) ON users TO lk_app;
        GRANT INSERT ON audit_log,chats TO lk_app;
      END IF;
    END $$;
    """)


def downgrade() -> None:
    op.execute("DROP TABLE chats,audit_log,user_roles,role_permissions,roles,users")
