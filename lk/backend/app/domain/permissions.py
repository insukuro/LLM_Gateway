"""Правила доступа. Для вычисления достаточно загруженных ролей и исключений."""

from collections import defaultdict
from collections.abc import Collection
from uuid import UUID

from app.domain.models import Effect


def effective(
    base: Collection[Effect],
    everyone: Effect = "inherit",
    roles: Collection[Effect] = (),
    member: Effect = "inherit",
) -> bool:
    """Проверяем правила от самого точного к общему."""
    if member != "inherit":
        return member == "allow"

    # Для исключений на ресурсе достаточно разрешения одной из ролей.
    if "allow" in roles:
        return True
    if "deny" in roles:
        return False

    if everyone != "inherit":
        return everyone == "allow"

    # В базовых правах ролей приоритет обратный.
    return "allow" in base and "deny" not in base


class Permissions:
    def __init__(self, user_id: UUID) -> None:
        self.user_id = user_id
        self.highest_position = 0
        self.role_ids: set[UUID] = set()
        self.base: dict[str, list[Effect]] = defaultdict(list)
        self.overrides: dict[tuple[str, str, str], dict[str, list[Effect]]] = {}

    def can(self, permission: str, scope: str = "", resource: str = "") -> bool:
        # Для вложения нужна отправка, а для отправки нужно чтение чата.
        if permission == "chat.send" and not self.can("chat.read_own", scope, resource):
            return False
        if permission == "attachment.upload" and not self.can("chat.send", scope, resource):
            return False

        rules = self.overrides.get((scope, resource, permission), {})
        return effective(
            base=self.base.get(permission, []),
            everyone=rules.get("everyone", ["inherit"])[0],
            roles=rules.get("role", []),
            member=rules.get("user", ["inherit"])[0],
        )

    def chat_read_exceptions(self, default: bool) -> list[UUID]:
        """Для SQL нужны только чаты, где итоговое право отличается от базового."""
        return [
            UUID(chat_id)
            for scope, chat_id, permission in self.overrides
            if scope == "chat"
            and permission == "chat.read_own"
            and self.can(permission, scope, chat_id) != default
        ]
