"""Права пользователя с учётом ролей и исключений для конкретного ресурса."""

import json
from uuid import UUID, uuid4

from redis import Redis
from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.domain.permissions import Permissions


class Access(Permissions):
    """Загружаем правила из Redis или БД для текущей версии прав."""

    def __init__(
        self, db: Connection, user_id: UUID, cache: Redis | None = None, version: str = ""
    ) -> None:
        super().__init__(user_id)

        # При изменении прав меняется версия ключа. Старые правила больше не читаются.
        cache_key = f"access:{user_id}:{version}"
        cached = cache.get(cache_key) if cache is not None else None
        if isinstance(cached, str):
            self._restore(cached)
            return

        self._load_roles(db)
        self._load_overrides(db)
        if cache is not None:
            cache.setex(cache_key, 300, self._serialize())

    def _load_roles(self, db: Connection) -> None:
        # LEFT JOIN сохраняет позицию роли, даже когда у неё нет явных прав.
        query = text("""
            SELECT r.position, r.id, p.permission_key, p.effect
            FROM user_roles AS u
            JOIN roles AS r ON r.id = u.role_id
            LEFT JOIN role_permissions AS p ON p.role_id = r.id
            WHERE u.user_id = :user_id
        """)
        for row in db.execute(query, {"user_id": self.user_id}):
            self.highest_position = max(self.highest_position, row.position)
            self.role_ids.add(row.id)
            if row.effect:
                self.base[row.permission_key].append(row.effect)

    def _load_overrides(self, db: Connection) -> None:
        query = text("""
            SELECT o.*, r.position
            FROM resource_overrides AS o
            LEFT JOIN roles AS r ON o.subject_type = 'role' AND r.id = o.subject_id
            WHERE (o.subject_type = 'user' AND o.subject_id = :user_id)
               OR (o.subject_type = 'role' AND o.subject_id = ANY(:roles))
        """)
        # Роли уже загружены. По их ID база может сразу найти исключения по индексу.
        params = {"user_id": self.user_id, "roles": list(self.role_ids)}
        for row in db.execute(query, params):
            key = (row.scope_type, row.scope_id, row.permission_key)
            source = "everyone" if row.position == 0 else row.subject_type
            rules = self.overrides.setdefault(key, {})
            rules.setdefault(source, []).append(row.effect)

    def _serialize(self) -> str:
        # JSON не принимает кортежи в качестве ключей. Каждое правило храним строкой списка.
        rules = [
            [scope, resource, permission, effects]
            for (scope, resource, permission), effects in self.overrides.items()
        ]
        return json.dumps(
            {
                "top": self.highest_position,
                "roles": [str(role_id) for role_id in self.role_ids],
                "base": self.base,
                "rules": rules,
            }
        )

    def _restore(self, cached: str) -> None:
        data = json.loads(cached)
        self.highest_position = data["top"]
        self.role_ids = {UUID(role_id) for role_id in data["roles"]}
        self.base.update(data["base"])
        for scope, resource, permission, effects in data["rules"]:
            self.overrides[scope, resource, permission] = effects


def revision(db: Connection, write: bool = False) -> int:
    """Читатели делят блокировку, изменение прав ждёт завершения чтения."""
    lock = "UPDATE" if write else "SHARE"
    return int(
        db.execute(text("SELECT version FROM rbac_revision FOR " + lock)).scalar_one()
    )


def bump_revision(db: Connection, *, roles_changed: bool = False) -> None:
    """Привязки и исключения сбрасывают кэш, но не меняют сам список ролей."""
    db.execute(
        text("""
            UPDATE rbac_revision
            SET version = version + 1, roles_version = roles_version + :increment
        """),
        {"increment": int(roles_changed)},
    )


def audit(
    db: Connection,
    uid: UUID,
    action: str,
    target: UUID | str,
    outcome: str = "allowed",
    reason: str | None = None,
) -> None:
    db.execute(
        text("""
            INSERT INTO audit_log (id, actor_id, action, target_id, outcome, reason_code)
            VALUES (:id, :uid, :action, :target, :outcome, :reason)
        """),
        dict(
            id=uuid4(),
            uid=uid,
            action=action,
            target=str(target),
            outcome=outcome,
            reason=reason,
        ),
    )
